"""Recurring tasks: when a repeating task is approved, its next occurrence is created automatically.

The rule moves to the new task, so the series continues until the end date (or until someone stops it).
Creating the next occurrence is idempotent: it happens at most once per task, even if a task is reopened
and approved again.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import (
    STATUS_LABELS, ChecklistItem, Status, Task, TaskCompletion, TaskEvent, TaskRecurrence, User, utcnow,
)
from .audit import audit
from .notify import notify

FREQUENCIES = ("daily", "weekly", "monthly")
FREQ_LABEL = {"daily": "day", "weekly": "week", "monthly": "month"}


def add_months(d: date, months: int) -> date:
    """Same day N months later, clamped to the month's last day (31 Jan + 1 month = 28/29 Feb)."""
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def shift(d: date, frequency: str, interval: int) -> date:
    if frequency == "daily":
        return d + timedelta(days=interval)
    if frequency == "weekly":
        return d + timedelta(weeks=interval)
    if frequency == "monthly":
        return add_months(d, interval)
    raise ValueError(f"Unknown frequency: {frequency}")


def describe(rule: TaskRecurrence | None) -> str | None:
    if rule is None or not rule.active:
        return None
    unit = FREQ_LABEL[rule.frequency]
    text = f"Every {unit}" if rule.interval == 1 else f"Every {rule.interval} {unit}s"
    return text + (f" until {rule.until.isoformat()}" if rule.until else "")


def get_rule(db: Session, task: Task) -> TaskRecurrence | None:
    return db.get(TaskRecurrence, task.id)


def state(db: Session, viewer: User, task: Task) -> dict:
    rule = get_rule(db, task)
    nxt = shift(task.due_date, rule.frequency, rule.interval) if (rule and rule.active and task.due_date) else None
    if nxt and rule.until and nxt > rule.until:
        nxt = None
    return {
        "task_id": task.id,
        "active": bool(rule and rule.active),
        "frequency": rule.frequency if rule else None,
        "interval": rule.interval if rule else None,
        "until": rule.until.isoformat() if rule and rule.until else None,
        "summary": describe(rule),
        "next_due_date": nxt.isoformat() if nxt else None,
        "next_task_id": rule.next_task_id if rule else None,
        "can_edit": perm.can_edit_core_fields(db, viewer, task) and task.status != Status.APPROVED.value,
    }


def set_rule(db: Session, actor: User, task: Task, frequency: str, interval: int, until: date | None) -> TaskRecurrence:
    perm.require(perm.can_edit_core_fields(db, actor, task), "You cannot change how this task repeats")
    if task.status == Status.APPROVED.value or task.intake_status == "declined":
        raise HTTPException(409, "This task is closed; set the repeat on an open task")
    if frequency not in FREQUENCIES:
        raise HTTPException(422, "Frequency must be daily, weekly or monthly")
    if task.due_date is None:
        raise HTTPException(422, "Give the task a due date before making it repeat")
    if until is not None and until < task.due_date:
        raise HTTPException(422, "The end date cannot be before the task's due date")
    rule = get_rule(db, task)
    if rule is None:
        rule = TaskRecurrence(task_id=task.id, created_by_id=actor.id)
        db.add(rule)
    rule.frequency, rule.interval, rule.until, rule.active = frequency, interval, until, True
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type="recurrence", to_value=describe(rule)))
    task.updated_at = utcnow()
    audit(db, actor.id, "task.recurrence_set", "task", task.id, {"frequency": frequency, "interval": interval,
                                                                 "until": until.isoformat() if until else None})
    db.commit()
    return rule


def stop(db: Session, actor: User, task: Task) -> None:
    perm.require(perm.can_edit_core_fields(db, actor, task), "You cannot change how this task repeats")
    rule = get_rule(db, task)
    if rule is None or not rule.active:
        return
    rule.active = False
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type="recurrence", from_value=describe(
        TaskRecurrence(frequency=rule.frequency, interval=rule.interval, until=rule.until, active=True)), to_value="Does not repeat"))
    task.updated_at = utcnow()
    audit(db, actor.id, "task.recurrence_stop", "task", task.id, {})
    db.commit()


def on_approved(db: Session, actor: User, task: Task) -> Task | None:
    """Create the next occurrence of a repeating task. Called (before commit) when a task is approved."""
    rule = get_rule(db, task)
    if rule is None or not rule.active or rule.next_task_id is not None or task.due_date is None:
        return None
    due = shift(task.due_date, rule.frequency, rule.interval)
    # A task approved late should not create an occurrence that is already overdue: catch up to today or later.
    today = date.today()
    guard = 0
    while due < today and guard < 1000:
        due, guard = shift(due, rule.frequency, rule.interval), guard + 1
    if rule.until and due > rule.until:
        rule.active = False
        db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type="recurrence",
                         note=f"Series finished (end date {rule.until.isoformat()})"))
        return None
    start = None
    if task.start_date:
        start = due - (task.due_date - task.start_date)
    assignee = db.get(User, task.assignee_id) if task.assignee_id else None
    assignee_id = assignee.id if assignee and assignee.is_active and assignee.deleted_at is None else None
    nxt = Task(
        title=task.title, description=task.description, priority=task.priority, category=task.category,
        estimated_hours=task.estimated_hours, start_date=start, due_date=due, assignee_id=assignee_id,
        creator_id=task.creator_id, parent_id=task.parent_id,
        source=task.source if assignee_id else "proposed", status=Status.NOT_STARTED.value,
        intake_status="not_required",  # the series was already accepted
    )
    db.add(nxt)
    db.flush()
    old_comp = db.get(TaskCompletion, task.id)
    if old_comp and old_comp.evidence_required:
        db.add(TaskCompletion(task_id=nxt.id, progress_pct=0, evidence_required=True, completion_note=""))
    for i, item in enumerate(db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task.id)
                                        .order_by(ChecklistItem.position, ChecklistItem.id))):
        db.add(ChecklistItem(task_id=nxt.id, text=item.text, position=i, done=False, created_by_id=actor.id))
    db.add(TaskRecurrence(task_id=nxt.id, frequency=rule.frequency, interval=rule.interval, until=rule.until,
                          active=True, created_by_id=rule.created_by_id))
    rule.next_task_id = nxt.id
    db.add(TaskEvent(task_id=nxt.id, actor_id=actor.id, event_type="created", to_value=STATUS_LABELS[Status.NOT_STARTED],
                     note=f"Next occurrence of #{task.id} ({describe(rule)})"))
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type="recurrence",
                     note=f"Next occurrence created: #{nxt.id}, due {due.isoformat()}"))
    if assignee_id:
        notify(db, assignee, "assigned", f"Next occurrence: {nxt.title}",
               f"This repeating task is due again on {due.isoformat()}.", f"recur:{task.id}:{nxt.id}", nxt.id)
    audit(db, actor.id, "task.recur", "task", nxt.id, {"previous": task.id, "due": due.isoformat()})
    return nxt
