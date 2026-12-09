from __future__ import annotations

import secrets
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..models import STATUS_LABELS, Approval, Reminder, Role, Status, Task, TaskEvent, User, UserProfile, utcnow
from ..schemas import PasswordReset, UserCreate, UserUpdate
from ..security import (
    current_user, find_user_by_email, hash_password, require_manager, revoke_all_sessions, validate_password_strength,
)
from ..services.audit import audit
from .auth import user_out

router = APIRouter(prefix="/api/users", tags=["users"])


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None


def account_status(u: User) -> tuple[str, str]:
    """(code, plain-English label) describing where a person's account stands."""
    if u.deleted_at:
        return "deleted", "Deleted"
    if not u.is_active:
        return "deactivated", "Deactivated"
    if u.locked_until and u.locked_until > utcnow():
        return "locked", "Locked after failed sign-ins"
    if u.last_login_at is None:
        return "invited", "Hasn't signed in yet"
    if u.must_change_password:
        return "temp_password", "Signed in; still on the temporary password"
    return "active", "Active"


def _task_stats(tasks: list[Task]) -> dict:
    today = date.today()
    live = [t for t in tasks if t.intake_status != "declined"]
    open_ = [t for t in live if t.status != Status.APPROVED.value]
    return {
        "open_tasks": len(open_),
        "overdue_tasks": sum(1 for t in open_ if t.due_date and t.due_date < today and t.status != Status.SUBMITTED.value),
        "blocked_tasks": sum(1 for t in open_ if t.status == Status.BLOCKED.value),
        "awaiting_approval": sum(1 for t in open_ if t.status == Status.SUBMITTED.value),
        "approved_last_30_days": sum(1 for t in live if t.completed_at and t.completed_at.date() >= today - timedelta(days=30)),
    }


@router.get("")
def list_people(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """People the user may see: managers see themselves + their team; employees see themselves + their manager.

    Managers also get each person's account status (signed in yet? still on the temporary password?) and task counts.
    Deleted accounts are not listed.
    """
    ids = perm.visible_user_ids(db, user)
    users = db.scalars(select(User).where(User.id.in_(ids), User.deleted_at.is_(None)).order_by(User.full_name)).all()
    tasks_by_user: dict[int, list[Task]] = {}
    if user.is_manager:
        for t in db.scalars(select(Task).where(Task.assignee_id.in_([u.id for u in users]))):
            tasks_by_user.setdefault(t.assignee_id, []).append(t)
    out = []
    for u in users:
        row = {"id": u.id, "full_name": u.full_name, "role": u.role, "job_title": u.job_title, "is_active": u.is_active,
               "is_me": u.id == user.id}
        if user.is_manager:
            code, label = account_status(u)
            row.update({"email": u.email, "status": code, "status_label": label,
                        "added_at": _iso(u.created_at), "last_login_at": _iso(u.last_login_at),
                        **_task_stats(tasks_by_user.get(u.id, []))})
        out.append(row)
    mgr = db.get(User, user.manager_id) if user.manager_id else None
    return {"people": out, "assignable_ids": sorted(perm.assignable_user_ids(db, user)),
            "my_manager": {"id": mgr.id, "full_name": mgr.full_name} if mgr else None}


def _team_member(db: Session, manager: User, user_id: int) -> User:
    u = db.get(User, user_id)
    if not u or u.manager_id != manager.id or u.deleted_at is not None:
        raise HTTPException(404, "Employee not found in your team")
    return u


@router.get("/{user_id}")
def employee_detail(user_id: int, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    """A manager's view of one team member: account status, task counts and their current open tasks."""
    u = _team_member(db, manager, user_id)
    tasks = db.scalars(select(Task).where(Task.assignee_id == u.id)).all()
    code, label = account_status(u)
    open_ = sorted((t for t in tasks if t.status != Status.APPROVED.value and t.intake_status != "declined"),
                   key=lambda t: (t.due_date or date.max, t.id))
    prof = db.get(UserProfile, u.id)
    return {**user_out(u), "status": code, "status_label": label, "added_at": _iso(u.created_at),
            "last_login_at": _iso(u.last_login_at), **_task_stats(tasks),
            "profile": {f: getattr(prof, f) if prof else "" for f in ("phone", "department", "location", "staff_id", "expertise", "bio")},
            "open_task_list": [{"id": t.id, "title": t.title, "status": t.status,
                                "status_label": STATUS_LABELS[Status(t.status)],
                                "due_date": t.due_date.isoformat() if t.due_date else None} for t in open_[:50]]}


@router.post("", status_code=201)
def add_employee(data: UserCreate, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    validate_password_strength(data.password)
    if find_user_by_email(db, data.email):
        raise HTTPException(409, "A user with that email already exists")
    u = User(email=data.email.lower(), full_name=data.full_name, job_title=data.job_title,
             password_hash=hash_password(data.password), role=Role(data.role).value, manager_id=manager.id,
             must_change_password=True)
    db.add(u)
    db.flush()
    audit(db, manager.id, "user.create", "user", u.id, {"role": u.role})
    db.commit()
    return user_out(u)


@router.patch("/{user_id}")
def update_employee(user_id: int, data: UserUpdate, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    u = _team_member(db, manager, user_id)
    changes = data.model_dump(exclude_none=True)
    if "email" in changes:
        changes["email"] = changes["email"].strip().lower()
        other = find_user_by_email(db, changes["email"])
        if other and other.id != u.id:
            raise HTTPException(409, "A user with that email already exists")
    for k, v in changes.items():
        setattr(u, k, v)
    if changes.get("is_active") is False:
        revoke_all_sessions(u)
    audit(db, manager.id, "user.update", "user", u.id, changes)
    db.commit()
    return user_out(u)


@router.post("/{user_id}/reset-password")
def reset_password(user_id: int, data: PasswordReset, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    """A manager sets a temporary password for a team member, who must change it at next sign-in."""
    u = _team_member(db, manager, user_id)
    validate_password_strength(data.temporary_password)
    u.password_hash = hash_password(data.temporary_password)
    u.must_change_password = True
    u.failed_logins, u.locked_until = 0, None
    revoke_all_sessions(u)
    audit(db, manager.id, "user.password_reset", "user", u.id)
    db.commit()
    return {"ok": True}


@router.delete("/{user_id}")
def delete_employee(user_id: int, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    """Delete a team member's account.

    * They are signed out everywhere and can no longer sign in; their email address becomes free to reuse.
    * Their unfinished tasks are reassigned to the manager (pending submissions are withdrawn first).
    * Past work, approvals and the audit log keep their name, so history and reports stay accurate.
    """
    u = _team_member(db, manager, user_id)
    if u.id == manager.id:
        raise HTTPException(409, "You cannot delete your own account")
    if db.scalar(select(User.id).where(User.manager_id == u.id, User.deleted_at.is_(None)).limit(1)):
        raise HTTPException(409, f"{u.full_name} manages other people. Delete or move their team members first.")
    now = utcnow()
    moved = []
    for t in db.scalars(select(Task).where(Task.assignee_id == u.id, Task.status != Status.APPROVED.value)):
        if t.intake_status == "declined":
            continue
        if t.status == Status.SUBMITTED.value:
            for a in db.scalars(select(Approval).where(Approval.task_id == t.id, Approval.decision == "pending")):
                a.decision, a.decided_at = "withdrawn", now
            db.add(TaskEvent(task_id=t.id, actor_id=manager.id, event_type="status_changed",
                             from_value=STATUS_LABELS[Status.SUBMITTED], to_value=STATUS_LABELS[Status.IN_PROGRESS],
                             note="Submission withdrawn: the assignee's account was deleted"))
            t.status = Status.IN_PROGRESS.value
        db.add(TaskEvent(task_id=t.id, actor_id=manager.id, event_type="reassigned", from_value=u.full_name,
                         to_value=manager.full_name, note="Previous assignee's account was deleted"))
        t.assignee_id, t.updated_at = manager.id, now
        moved.append(t.id)
    for r in db.scalars(select(Reminder).where(Reminder.user_id == u.id, Reminder.status == "pending")):
        r.status = "cancelled"
    u.deleted_at, u.is_active = now, False
    u.email = f"deleted-{u.id}-{secrets.token_hex(4)}@deleted.invalid"
    u.password_hash = "!deleted"  # matches no password
    u.must_change_password = False
    revoke_all_sessions(u)
    audit(db, manager.id, "user.delete", "user", u.id, {"name": u.full_name, "reassigned_task_ids": moved})
    db.commit()
    return {"ok": True, "reassigned_task_ids": moved}
