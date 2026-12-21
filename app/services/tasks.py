"""Task domain logic: creation, edits, status state machine, assignment, comments, approvals.

All functions take the acting user and enforce permissions themselves, so the HTTP routes
and the AI proposal executor share exactly the same rules.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import (
    STATUS_LABELS, Approval, Reminder, Status, Task, TaskComment, TaskEvent, TaskRecurrence, User, utcnow,
)
from ..schemas import AssignIn, CommentIn, IntakeReviewIn, ReviewIn, StatusChange, SubmitIn, TaskCreate, TaskUpdate
from . import completion, recurrence
from .audit import audit
from .notify import notify

# Non-review transitions. Review states are reached only through submit()/review().
TRANSITIONS: dict[Status, set[Status]] = {
    Status.NOT_STARTED: {Status.IN_PROGRESS, Status.BLOCKED},
    Status.IN_PROGRESS: {Status.NOT_STARTED, Status.BLOCKED},
    Status.BLOCKED: {Status.IN_PROGRESS, Status.NOT_STARTED},
    Status.NEEDS_CHANGES: {Status.IN_PROGRESS, Status.BLOCKED},
    Status.SUBMITTED: {Status.IN_PROGRESS},   # withdraw submission
    Status.APPROVED: {Status.IN_PROGRESS},    # reopen (manager only)
}
SUBMITTABLE = {Status.NOT_STARTED, Status.IN_PROGRESS, Status.NEEDS_CHANGES}


def _event(db: Session, task: Task, actor: User, etype: str, frm=None, to=None, note=None, via_ai=False):
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type=etype,
                     from_value=None if frm is None else str(frm)[:200],
                     to_value=None if to is None else str(to)[:200], note=note, via_ai=via_ai))


def _sync_task_reminder(db: Session, task: Task, actor: User) -> None:
    existing = db.scalar(select(Reminder).where(Reminder.task_id == task.id, Reminder.source == "task",
                                                Reminder.status == "pending"))
    target_user = task.assignee_id or task.creator_id
    if task.reminder_at is None:
        if existing:
            existing.status = "cancelled"
        return
    if existing:
        existing.remind_at, existing.user_id = task.reminder_at, target_user
    else:
        db.add(Reminder(user_id=target_user, task_id=task.id, remind_at=task.reminder_at, source="task",
                        note="Task reminder", created_by_id=actor.id))


def _reviewer_for(db: Session, task: Task) -> User | None:
    assignee = db.get(User, task.assignee_id) if task.assignee_id else None
    if assignee and assignee.manager_id:
        return db.get(User, assignee.manager_id)
    creator = db.get(User, task.creator_id)
    if creator and creator.is_manager and creator.id != task.assignee_id:
        return creator
    return None


# ---------------------------------------------------------------- create / edit

def create_task(db: Session, actor: User, data: TaskCreate, via_ai: bool = False) -> Task:
    if data.parent_id is not None:
        perm.get_visible_task(db, actor, data.parent_id)

    if actor.is_manager:
        assignee_id = data.assignee_id
        if assignee_id is not None:
            perm.require(assignee_id in perm.assignable_user_ids(db, actor), "You can only assign to yourself or your team")
        source = "assigned" if assignee_id not in (None, actor.id) else "self"
    else:
        # Employees: either a self-identified task (assigned to themselves) or an unassigned proposal.
        perm.require(data.assignee_id in (None, actor.id), "Employees cannot assign tasks to others")
        mode = data.mode if data.mode != "auto" else ("proposed" if data.assignee_id is None else "self")
        assignee_id = actor.id if mode == "self" else None
        source = mode

    task = Task(
        title=data.title, description=data.description, priority=data.priority.value,
        category=data.category, estimated_hours=data.estimated_hours, start_date=data.start_date,
        due_date=data.due_date, reminder_at=data.reminder_at, assignee_id=assignee_id,
        creator_id=actor.id, parent_id=data.parent_id, source=source, status=Status.NOT_STARTED.value,
        intake_status="pending" if (not actor.is_manager and actor.manager_id) else "not_required",
    )
    db.add(task)
    db.flush()
    _event(db, task, actor, "created", to=STATUS_LABELS[Status.NOT_STARTED], note=f"source={source}", via_ai=via_ai)
    if assignee_id:
        _event(db, task, actor, "assigned", to=_name(db, assignee_id), via_ai=via_ai)
        if assignee_id != actor.id:
            notify(db, db.get(User, assignee_id), "assigned", f"New task: {task.title}",
                   f"{actor.full_name} assigned you a task due {task.due_date or 'with no due date'}.",
                   f"assigned:{task.id}:{assignee_id}:{utcnow().isoformat()}", task.id)
    if task.intake_status == "pending":
        what = "proposed a task that needs an owner" if source == "proposed" else "added a task they will do"
        notify(db, db.get(User, actor.manager_id), "approval_request", f"New task to review: {task.title}",
               f"{actor.full_name} {what}. Accept or decline it on the Approvals page.", f"intake:{task.id}", task.id)
    _sync_task_reminder(db, task, actor)
    audit(db, actor.id, "task.create", "task", task.id, {"title": task.title, "via_ai": via_ai}, ai_related=via_ai)
    db.commit()
    return task


def update_task(db: Session, actor: User, task: Task, data: TaskUpdate, via_ai: bool = False) -> Task:
    fields = data.model_dump(exclude_unset=True)
    clear_reminder = fields.pop("clear_reminder", False)
    core = {"title", "description", "priority", "category", "estimated_hours", "start_date", "due_date"}
    progress = {"actual_hours", "reminder_at"}
    if core & fields.keys():
        perm.require(perm.can_edit_core_fields(db, actor, task), "You cannot edit this task's details")
    if (progress & fields.keys()) or clear_reminder:
        perm.require(perm.can_update_progress(db, actor, task) or perm.can_edit_core_fields(db, actor, task))

    changed = []
    for key, value in fields.items():
        if hasattr(value, "value"):
            value = value.value
        old = getattr(task, key)
        if old != value:
            setattr(task, key, value)
            changed.append(key)
            _event(db, task, actor, "updated", f"{key}: {old}", f"{key}: {value}", via_ai=via_ai)
    if clear_reminder and task.reminder_at is not None:
        task.reminder_at = None
        changed.append("reminder_at")
    start, due = task.start_date, task.due_date
    if start and due and due < start:
        raise HTTPException(422, "Due date cannot be before the start date")
    if changed:
        task.updated_at = utcnow()
        _sync_task_reminder(db, task, actor)
        audit(db, actor.id, "task.update", "task", task.id, {"fields": changed, "via_ai": via_ai}, ai_related=via_ai)
    db.commit()
    return task


def _not_declined(task: Task) -> None:
    if task.intake_status == "declined":
        raise HTTPException(409, "This task was declined by a manager and is closed")


def change_status(db: Session, actor: User, task: Task, data: StatusChange, via_ai: bool = False) -> Task:
    perm.require(perm.can_update_progress(db, actor, task), "You cannot change this task's status")
    _not_declined(task)
    cur, new = Status(task.status), data.status
    if new == cur:
        return task
    if new not in TRANSITIONS.get(cur, set()):
        raise HTTPException(409, f"Cannot move from {STATUS_LABELS[cur]} to {STATUS_LABELS[new]}")
    if cur == Status.APPROVED:
        perm.require(perm.is_manager_of_task(db, actor, task) and actor.id != task.assignee_id,
                     "Only a manager can reopen approved work")
    if new == Status.BLOCKED and len(data.note.strip()) < 3:
        raise HTTPException(422, "Please describe what is blocking this task")
    if cur == Status.SUBMITTED:
        perm.require(actor.id == task.assignee_id, "Only the assignee can withdraw a submission")
        pending = _pending_approval(db, task)
        if pending:
            pending.decision, pending.decided_at = "withdrawn", utcnow()
    task.status = new.value
    task.updated_at = utcnow()
    if new == Status.IN_PROGRESS and task.start_date is None:
        task.start_date = date.today()
    _event(db, task, actor, "status_changed", STATUS_LABELS[cur], STATUS_LABELS[new], data.note or None, via_ai)
    if data.note.strip():
        db.add(TaskComment(task_id=task.id, author_id=actor.id, body=data.note.strip(),
                           kind="blocker" if new == Status.BLOCKED else "progress", via_ai=via_ai))
    if new == Status.BLOCKED:
        reviewer = _reviewer_for(db, task)
        if reviewer and reviewer.id != actor.id:
            notify(db, reviewer, "message", f"Blocked: {task.title}", data.note.strip()[:300],
                   f"blocked:{task.id}:{utcnow().isoformat()}", task.id)
    audit(db, actor.id, "task.status", "task", task.id, {"from": cur.value, "to": new.value, "via_ai": via_ai}, ai_related=via_ai)
    db.commit()
    return task


def assign(db: Session, actor: User, task: Task, data: AssignIn, via_ai: bool = False) -> Task:
    perm.require(perm.can_assign(db, actor, task, data.assignee_id), "You cannot assign this task to that person")
    if task.assignee_id == data.assignee_id:
        return task
    old = _name(db, task.assignee_id)
    task.assignee_id = data.assignee_id
    if task.source == "proposed" and data.assignee_id is not None:
        task.source = "assigned"
    task.updated_at = utcnow()
    _event(db, task, actor, "assigned" if old == "Unassigned" else "reassigned", old, _name(db, data.assignee_id),
           data.note or None, via_ai)
    _sync_task_reminder(db, task, actor)
    if data.assignee_id and data.assignee_id != actor.id:
        notify(db, db.get(User, data.assignee_id), "assigned", f"Task assigned to you: {task.title}",
               data.note or f"{actor.full_name} assigned you this task.",
               f"assigned:{task.id}:{data.assignee_id}:{utcnow().isoformat()}", task.id)
    audit(db, actor.id, "task.assign", "task", task.id, {"from": old, "to": data.assignee_id, "via_ai": via_ai}, ai_related=via_ai)
    db.commit()
    return task


def mention_candidates(db: Session, task: Task, exclude_id: int | None = None) -> list[User]:
    """People who can open this task and so may be @mentioned on it: assignee, creator and their managers."""
    ids: set[int] = set()
    for uid in (task.assignee_id, task.creator_id):
        if uid is None:
            continue
        ids.add(uid)
        u = db.get(User, uid)
        if u and u.manager_id:
            ids.add(u.manager_id)
    ids.discard(exclude_id)
    users = [db.get(User, i) for i in sorted(ids)]
    return [u for u in users if u and u.is_active and u.deleted_at is None and can_view(db, u, task)]


def can_view(db: Session, user: User, task: Task) -> bool:
    return perm.can_view_task(db, user, task)


_TITLES = re.compile(r"^\s*((dr|mr|ms|mrs|prof)\.?\s+)+", re.I)


def find_mentions(body: str, candidates: list[User]) -> list[User]:
    """Match @Full Name, @Name-without-title, @first name (when unique) or @email-local-part, case-insensitively."""
    if "@" not in body:
        return []
    text = " " + body.lower()
    found: list[User] = []
    firsts: dict[str, list[User]] = {}
    for u in candidates:
        plain = _TITLES.sub("", u.full_name).strip().lower()
        if plain:
            firsts.setdefault(plain.split()[0], []).append(u)
    for u in candidates:
        full = u.full_name.lower().strip()
        plain = _TITLES.sub("", u.full_name).strip().lower()
        local = u.email.split("@")[0].lower()
        first = plain.split()[0] if plain else ""
        keys = {full, plain, local} | ({first} if first and len(firsts.get(first, [])) == 1 else set())
        for k in keys:
            if k and re.search(r"(?<![\w@])@" + re.escape(k) + r"(?![\w])", text):
                found.append(u)
                break
    return found


def add_comment(db: Session, actor: User, task: Task, data: CommentIn, via_ai: bool = False) -> TaskComment:
    c = TaskComment(task_id=task.id, author_id=actor.id, body=data.body, kind=data.kind, via_ai=via_ai)
    db.add(c)
    task.updated_at = utcnow()
    _event(db, task, actor, "commented", note=data.body[:200], via_ai=via_ai)
    db.flush()
    for u in find_mentions(data.body, mention_candidates(db, task, exclude_id=actor.id)):
        notify(db, u, "mention", f"{actor.full_name} mentioned you: {task.title}", data.body[:300],
               f"mention:{c.id}:{u.id}", task.id)
    audit(db, actor.id, "task.comment", "task", task.id, {"kind": data.kind, "via_ai": via_ai}, ai_related=via_ai)
    db.commit()
    return c


# ---------------------------------------------------------------- approval workflow

def _pending_approval(db: Session, task: Task) -> Approval | None:
    return db.scalar(select(Approval).where(Approval.task_id == task.id, Approval.decision == "pending")
                     .order_by(Approval.id.desc()))


def submit(db: Session, actor: User, task: Task, data: SubmitIn) -> Task:
    perm.require(task.assignee_id == actor.id, "Only the assignee can submit this task for approval")
    _not_declined(task)
    cur = Status(task.status)
    if cur not in SUBMITTABLE:
        raise HTTPException(409, f"A task that is {STATUS_LABELS[cur]} cannot be submitted")
    completion.check_ready_to_submit(db, task)
    if data.actual_hours is not None:
        task.actual_hours = data.actual_hours
    reviewer = _reviewer_for(db, task)
    now = utcnow()
    new_appr = Approval(task_id=task.id, submitted_by_id=actor.id, submission_note=data.note,
                        actual_hours=task.actual_hours, submitted_at=now)
    db.add(new_appr)
    task.status, task.submitted_at, task.updated_at = Status.SUBMITTED.value, now, now
    _event(db, task, actor, "submitted", STATUS_LABELS[cur], STATUS_LABELS[Status.SUBMITTED], data.note or None)
    if data.note.strip():
        db.add(TaskComment(task_id=task.id, author_id=actor.id, body=data.note.strip(), kind="progress"))
    if reviewer:
        notify(db, reviewer, "approval_request", f"Approval requested: {task.title}",
               f"{actor.full_name} submitted this task for your review.", f"approval:{task.id}:{now.isoformat()}", task.id)
    elif actor.is_manager:
        # A top-level manager's own work has nobody above them to review it: record it as self-completed.
        appr = new_appr
        appr.decision, appr.reviewer_id, appr.decided_at = "approved", actor.id, now
        appr.decision_comment = "Self-completed: no reviewing manager above this user."
        task.status, task.completed_at, task.reviewed_by_id = Status.APPROVED.value, now, actor.id
        _event(db, task, actor, "approved", STATUS_LABELS[Status.SUBMITTED], STATUS_LABELS[Status.APPROVED], appr.decision_comment)
        recurrence.on_approved(db, actor, task)
    audit(db, actor.id, "task.submit", "task", task.id, {"reviewer_id": reviewer.id if reviewer else None})
    db.commit()
    return task


def review(db: Session, actor: User, task: Task, data: ReviewIn) -> Task:
    """Human-only. There is deliberately no AI tool that reaches this function."""
    perm.require(perm.can_review(db, actor, task), "Only the employee's manager can review this task")
    if task.status != Status.SUBMITTED.value:
        raise HTTPException(409, "This task is not awaiting approval")
    appr = _pending_approval(db, task)
    now = utcnow()
    new = Status.APPROVED if data.decision == "approve" else Status.NEEDS_CHANGES
    if appr:
        appr.decision = "approved" if new == Status.APPROVED else "changes_requested"
        appr.reviewer_id, appr.decision_comment, appr.decided_at = actor.id, data.comment, now
    task.status, task.reviewed_by_id, task.updated_at = new.value, actor.id, now
    if new == Status.APPROVED:
        task.completed_at = now
        recurrence.on_approved(db, actor, task)
    _event(db, task, actor, "approved" if new == Status.APPROVED else "changes_requested",
           STATUS_LABELS[Status.SUBMITTED], STATUS_LABELS[new], data.comment or None)
    if data.comment.strip():
        db.add(TaskComment(task_id=task.id, author_id=actor.id, body=data.comment.strip(), kind="review"))
    if task.assignee_id:
        notify(db, db.get(User, task.assignee_id), "review_result",
               f"{'Approved' if new == Status.APPROVED else 'Changes requested'}: {task.title}",
               data.comment or "", f"review:{task.id}:{now.isoformat()}", task.id)
    audit(db, actor.id, "task.review", "task", task.id, {"decision": data.decision})
    db.commit()
    return task


def review_intake(db: Session, actor: User, task: Task, data: IntakeReviewIn) -> Task:
    """Manager accepts or declines a task one of their employees created (human-only, no AI tool)."""
    perm.require(perm.can_review_intake(db, actor, task), "Only the employee's manager can accept or decline this task")
    if task.intake_status != "pending":
        raise HTTPException(409, "This task is not waiting for acceptance")
    now = utcnow()
    task.intake_reviewed_by_id, task.intake_reviewed_at = actor.id, now
    task.intake_note = data.comment.strip() or None
    creator = db.get(User, task.creator_id)
    if data.decision == "accept":
        task.intake_status = "accepted"
        target = data.assignee_id if data.assignee_id is not None else (task.assignee_id or task.creator_id)
        if target != task.assignee_id:
            perm.require(target in perm.assignable_user_ids(db, actor), "You can only assign to yourself or your team")
            _event(db, task, actor, "assigned" if task.assignee_id is None else "reassigned",
                   _name(db, task.assignee_id), _name(db, target), None)
            task.assignee_id = target
            _sync_task_reminder(db, task, actor)
        if task.source == "proposed":
            task.source = "assigned"
        _event(db, task, actor, "task_accepted", "Awaiting acceptance", "Accepted", data.comment or None)
        title, body = f"Task accepted: {task.title}", data.comment or f"{actor.full_name} accepted this task."
    else:
        task.intake_status = "declined"
        for r in db.scalars(select(Reminder).where(Reminder.task_id == task.id, Reminder.status == "pending")):
            r.status = "cancelled"
        _event(db, task, actor, "task_declined", "Awaiting acceptance", "Declined", data.comment)
        title, body = f"Task declined: {task.title}", data.comment
    if data.comment.strip():
        db.add(TaskComment(task_id=task.id, author_id=actor.id, body=data.comment.strip(), kind="review"))
    task.updated_at = now
    if creator and creator.id != actor.id:
        notify(db, creator, "review_result", title, body, f"intake_result:{task.id}:{now.isoformat()}", task.id)
    audit(db, actor.id, "task.intake_review", "task", task.id, {"decision": data.decision})
    db.commit()
    return task


# ---------------------------------------------------------------- serialization

def _name(db: Session, user_id: int | None) -> str:
    if user_id is None:
        return "Unassigned"
    u = db.get(User, user_id)
    return u.full_name if u else f"User {user_id}"


def flags(task: Task, today: date | None = None, due_soon_days: int = 2) -> dict:
    today = today or date.today()
    open_ = task.status not in {Status.APPROVED.value} and task.intake_status != "declined"
    overdue = bool(task.due_date and open_ and task.status != Status.SUBMITTED.value and task.due_date < today)
    due_soon = bool(task.due_date and open_ and not overdue and task.status != Status.SUBMITTED.value
                    and today <= task.due_date <= today + timedelta(days=due_soon_days))
    return {"overdue": overdue, "due_soon": due_soon, "blocked": task.status == Status.BLOCKED.value,
            "awaiting_approval": task.status == Status.SUBMITTED.value}


def serialize(db: Session, task: Task, viewer: User | None = None, detail: bool = False) -> dict:
    d = {
        "id": task.id, "title": task.title, "description": task.description,
        "assignee_id": task.assignee_id, "assignee_name": _name(db, task.assignee_id),
        "creator_id": task.creator_id, "creator_name": _name(db, task.creator_id),
        "parent_id": task.parent_id, "priority": task.priority, "category": task.category,
        "estimated_hours": task.estimated_hours, "actual_hours": task.actual_hours,
        "start_date": task.start_date.isoformat() if task.start_date else None,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "reminder_at": _iso(task.reminder_at),
        "status": task.status, "status_label": STATUS_LABELS[Status(task.status)], "source": task.source,
        "submitted_at": _iso(task.submitted_at), "completed_at": _iso(task.completed_at),
        "reviewed_by_name": _name(db, task.reviewed_by_id) if task.reviewed_by_id else None,
        "created_at": _iso(task.created_at), "updated_at": _iso(task.updated_at),
        "intake_status": task.intake_status, "intake_note": task.intake_note,
        "intake_reviewed_by_name": _name(db, task.intake_reviewed_by_id) if task.intake_reviewed_by_id else None,
        "intake_reviewed_at": _iso(task.intake_reviewed_at),
        "repeats": recurrence.describe(db.get(TaskRecurrence, task.id)),
        **flags(task),
    }
    if viewer is not None:
        d["can"] = {
            "edit": perm.can_edit_core_fields(db, viewer, task),
            "progress": perm.can_update_progress(db, viewer, task),
            "assign": perm.is_manager_of_task(db, viewer, task),
            "submit": task.assignee_id == viewer.id and Status(task.status) in SUBMITTABLE and task.intake_status != "declined",
            "review": perm.can_review(db, viewer, task) and task.status == Status.SUBMITTED.value,
            "intake_review": task.intake_status == "pending" and perm.can_review_intake(db, viewer, task),
            "transitions": _allowed_transitions(db, viewer, task),
        }
    if detail:
        d["comments"] = [{"id": c.id, "author": c.author.full_name, "kind": c.kind, "body": c.body,
                          "via_ai": c.via_ai, "created_at": _iso(c.created_at)}
                         for c in db.scalars(select(TaskComment).where(TaskComment.task_id == task.id).order_by(TaskComment.id))]
        d["history"] = [{"id": e.id, "actor": e.actor.full_name, "event_type": e.event_type, "from": e.from_value,
                         "to": e.to_value, "note": e.note, "via_ai": e.via_ai, "created_at": _iso(e.created_at)}
                        for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id).order_by(TaskEvent.id))]
        d["approvals"] = [{"id": a.id, "submitted_by": a.submitted_by.full_name, "submitted_at": _iso(a.submitted_at),
                           "note": a.submission_note, "actual_hours": a.actual_hours, "decision": a.decision,
                           "reviewer": a.reviewer.full_name if a.reviewer else None,
                           "comment": a.decision_comment, "decided_at": _iso(a.decided_at)}
                          for a in db.scalars(select(Approval).where(Approval.task_id == task.id).order_by(Approval.id))]
        subq = perm.visible_tasks_query(db, viewer).where(Task.parent_id == task.id) if viewer else select(Task).where(Task.parent_id == task.id)
        d["subtasks"] = [{"id": s.id, "title": s.title, "status": s.status,
                          "status_label": STATUS_LABELS[Status(s.status)], "assignee_name": _name(db, s.assignee_id)}
                         for s in db.scalars(subq.order_by(Task.id))]
    return d


def _allowed_transitions(db: Session, viewer: User, task: Task) -> list[str]:
    if task.intake_status == "declined":
        return []
    cur = Status(task.status)
    if cur == Status.SUBMITTED and viewer.id != task.assignee_id:
        return []
    if cur == Status.APPROVED and not (perm.is_manager_of_task(db, viewer, task) and viewer.id != task.assignee_id):
        return []
    return sorted(s.value for s in TRANSITIONS.get(cur, set()))


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None
