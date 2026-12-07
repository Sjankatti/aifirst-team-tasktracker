from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..models import Notification, Reminder, Task, User, utcnow
from ..schemas import ReminderIn
from ..security import current_user, require_manager
from ..services.audit import audit
from ..services.reminders import run_reminders

router = APIRouter(prefix="/api", tags=["reminders"])


def _rem_out(db: Session, r: Reminder) -> dict:
    t = db.get(Task, r.task_id) if r.task_id else None
    return {"id": r.id, "task_id": r.task_id, "task_title": t.title if t else None, "remind_at": r.remind_at.isoformat() + "Z",
            "note": r.note, "source": r.source, "status": r.status, "sent_at": r.sent_at.isoformat() + "Z" if r.sent_at else None}


@router.get("/reminders")
def list_reminders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Reminder).where(Reminder.user_id == user.id, Reminder.status != "cancelled")
                      .order_by(Reminder.status.desc(), Reminder.remind_at)).all()
    return {"reminders": [_rem_out(db, r) for r in rows]}


@router.post("/reminders", status_code=201)
def create_reminder(data: ReminderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.task_id is not None:
        perm.get_visible_task(db, user, data.task_id)
    remind_at = data.remind_at  # already normalised to naive UTC by the schema
    dup = db.scalar(select(Reminder).where(Reminder.user_id == user.id, Reminder.task_id == data.task_id,
                                           Reminder.remind_at == remind_at, Reminder.status == "pending"))
    if dup:
        raise HTTPException(409, "You already have a reminder at that time for this task")
    pending = db.scalar(select(func.count(Reminder.id)).where(Reminder.user_id == user.id, Reminder.status == "pending")) or 0
    if pending >= 100:
        raise HTTPException(422, "Too many pending reminders")
    r = Reminder(user_id=user.id, task_id=data.task_id, remind_at=remind_at, note=data.note, created_by_id=user.id)
    db.add(r)
    db.flush()
    audit(db, user.id, "reminder.create", "reminder", r.id, {"task_id": data.task_id})
    db.commit()
    return _rem_out(db, r)


@router.delete("/reminders/{rid}")
def cancel_reminder(rid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.get(Reminder, rid)
    if not r or r.user_id != user.id:
        raise HTTPException(404, "Reminder not found")
    r.status = "cancelled"
    audit(db, user.id, "reminder.cancel", "reminder", r.id)
    db.commit()
    return {"ok": True}


@router.get("/notifications")
def notifications(user: User = Depends(current_user), db: Session = Depends(get_db), unread_only: bool = False):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = db.scalars(stmt.order_by(Notification.id.desc()).limit(50)).all()
    unread = db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id, Notification.read_at.is_(None))) or 0
    return {"unread": unread, "notifications": [
        {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "task_id": n.task_id,
         "created_at": n.created_at.isoformat() + "Z", "read": n.read_at is not None, "emailed": n.emailed_at is not None}
        for n in rows]}


@router.post("/notifications/read")
def mark_read(ids: list[int] | None = Body(default=None), user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if ids:
        stmt = stmt.where(Notification.id.in_(ids))
    db.execute(stmt.values(read_at=utcnow()))
    db.commit()
    return {"ok": True}


@router.post("/reminders/run")
def run_now(manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    """Manually trigger the reminder engine (useful in demos; it also runs on a schedule)."""
    return run_reminders(db)
