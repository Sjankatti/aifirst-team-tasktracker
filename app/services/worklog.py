"""Time tracking: people log the hours they spend on a task; the task's actual effort is the total."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import Status, Task, TaskEvent, TaskTimeLog, User, utcnow
from .audit import audit

MAX_HOURS_PER_DAY = 24.0
MAX_BACKDATE_DAYS = 90
MAX_ENTRIES_PER_TASK = 500


def can_log(db: Session, user: User, task: Task) -> bool:
    if task.status == Status.APPROVED.value or task.intake_status == "declined":
        return False
    return perm.can_update_progress(db, user, task)


def can_delete(db: Session, user: User, task: Task, entry: TaskTimeLog) -> bool:
    if task.status == Status.APPROVED.value:
        return False
    return entry.user_id == user.id or perm.is_manager_of_task(db, user, task)


def total_hours(db: Session, task_id: int) -> float:
    return round(float(db.scalar(select(func.coalesce(func.sum(TaskTimeLog.hours), 0.0))
                                 .where(TaskTimeLog.task_id == task_id)) or 0.0), 2)


def _sync_actual(db: Session, task: Task, actor: User) -> None:
    db.flush()
    new = total_hours(db, task.id)
    old = task.actual_hours
    task.actual_hours = new if new > 0 else None
    if old != task.actual_hours:
        db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type="updated",
                         from_value=f"actual_hours: {old}", to_value=f"actual_hours: {task.actual_hours}",
                         note="From the time log"))
    task.updated_at = utcnow()


def add_entry(db: Session, actor: User, task: Task, hours: float, work_date: date | None, note: str) -> TaskTimeLog:
    perm.require(can_log(db, actor, task), "You cannot log time on this task")
    work_date = work_date or date.today()
    today = date.today()
    if work_date > today:
        raise HTTPException(422, "You cannot log time for a future date")
    if work_date < today - timedelta(days=MAX_BACKDATE_DAYS):
        raise HTTPException(422, f"Time can be logged for the last {MAX_BACKDATE_DAYS} days only")
    count = db.scalar(select(func.count(TaskTimeLog.id)).where(TaskTimeLog.task_id == task.id)) or 0
    if count >= MAX_ENTRIES_PER_TASK:
        raise HTTPException(409, "This task has reached the maximum number of time entries")
    logged_that_day = float(db.scalar(select(func.coalesce(func.sum(TaskTimeLog.hours), 0.0)).where(
        TaskTimeLog.user_id == actor.id, TaskTimeLog.work_date == work_date)) or 0.0)
    if logged_that_day + hours > MAX_HOURS_PER_DAY + 1e-9:
        left = max(0.0, MAX_HOURS_PER_DAY - logged_that_day)
        raise HTTPException(422, f"That would be more than 24 hours on {work_date.isoformat()} "
                                 f"(you can log {left:g} more hours for that day)")
    entry = TaskTimeLog(task_id=task.id, user_id=actor.id, work_date=work_date, hours=round(hours, 2), note=note.strip())
    db.add(entry)
    _sync_actual(db, task, actor)
    audit(db, actor.id, "task.time_log", "task", task.id, {"hours": entry.hours, "work_date": work_date.isoformat()})
    db.commit()
    return entry


def delete_entry(db: Session, actor: User, task: Task, entry_id: int) -> None:
    entry = db.get(TaskTimeLog, entry_id)
    if not entry or entry.task_id != task.id:
        raise HTTPException(404, "Time entry not found")
    perm.require(can_delete(db, actor, task, entry), "You cannot remove this time entry")
    db.delete(entry)
    _sync_actual(db, task, actor)
    audit(db, actor.id, "task.time_log_delete", "task", task.id, {"entry_id": entry_id, "hours": entry.hours})
    db.commit()


def state(db: Session, viewer: User, task: Task) -> dict:
    entries = db.scalars(select(TaskTimeLog).where(TaskTimeLog.task_id == task.id)
                         .order_by(TaskTimeLog.work_date.desc(), TaskTimeLog.id.desc())).all()
    by_person: dict[str, float] = {}
    for e in entries:
        by_person[e.user.full_name] = round(by_person.get(e.user.full_name, 0.0) + e.hours, 2)
    total = round(sum(e.hours for e in entries), 2)
    est = task.estimated_hours
    return {
        "task_id": task.id,
        "total_hours": total,
        "estimated_hours": est,
        "remaining_hours": round(est - total, 2) if est is not None else None,
        "over_estimate": bool(est is not None and total > est),
        "by_person": [{"name": k, "hours": v} for k, v in sorted(by_person.items())],
        "entries": [{"id": e.id, "user": e.user.full_name, "user_id": e.user_id, "work_date": e.work_date.isoformat(),
                     "hours": e.hours, "note": e.note, "can_delete": can_delete(db, viewer, task, e)} for e in entries],
        "can_log": can_log(db, viewer, task),
    }
