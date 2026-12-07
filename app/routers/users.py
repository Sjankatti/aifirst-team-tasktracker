from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..models import Role, Status, Task, User
from ..schemas import PasswordReset, UserCreate, UserUpdate
from ..security import (
    current_user, find_user_by_email, hash_password, require_manager, revoke_all_sessions, validate_password_strength,
)
from ..services.audit import audit
from .auth import user_out

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("")
def list_people(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """People the user may see: managers see themselves + their team; employees see themselves + their manager."""
    ids = perm.visible_user_ids(db, user)
    users = db.scalars(select(User).where(User.id.in_(ids)).order_by(User.full_name)).all()
    out = []
    for u in users:
        row = {"id": u.id, "full_name": u.full_name, "role": u.role, "job_title": u.job_title, "is_active": u.is_active,
               "is_me": u.id == user.id}
        if user.is_manager:
            row["email"] = u.email
            row["open_tasks"] = db.scalar(select(func.count(Task.id)).where(
                Task.assignee_id == u.id, Task.status != Status.APPROVED.value)) or 0
        out.append(row)
    mgr = db.get(User, user.manager_id) if user.manager_id else None
    return {"people": out, "assignable_ids": sorted(perm.assignable_user_ids(db, user)),
            "my_manager": {"id": mgr.id, "full_name": mgr.full_name} if mgr else None}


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
    u = db.get(User, user_id)
    if not u or u.manager_id != manager.id:
        raise HTTPException(404, "Employee not found in your team")
    changes = data.model_dump(exclude_none=True)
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
    u = db.get(User, user_id)
    if not u or u.manager_id != manager.id:
        raise HTTPException(404, "Employee not found in your team")
    validate_password_strength(data.temporary_password)
    u.password_hash = hash_password(data.temporary_password)
    u.must_change_password = True
    u.failed_logins, u.locked_until = 0, None
    revoke_all_sessions(u)
    audit(db, manager.id, "user.password_reset", "user", u.id)
    db.commit()
    return {"ok": True}
