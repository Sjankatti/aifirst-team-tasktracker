from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import SessionToken, User, utcnow
from ..schemas import LoginIn, PasswordChange, PreferencesIn
from ..security import (
    create_session, current_user, destroy_session, find_user_by_email, get_session, hash_password,
    validate_password_strength, verify_password,
)
from ..services.audit import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])
_DUMMY_HASH = hash_password("timing-equaliser-Password1")


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "job_title": u.job_title,
            "manager_id": u.manager_id, "is_active": u.is_active,
            "preferences": {"notify_in_app": u.notify_in_app, "notify_email": u.notify_email,
                            "due_soon_hours": u.due_soon_hours, "overdue_reminders": u.overdue_reminders}}


@router.post("/login")
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = find_user_by_email(db, data.email)
    ip = request.client.host if request.client else None
    generic = HTTPException(401, "Incorrect email or password")
    if not user:
        verify_password(data.password, _DUMMY_HASH)  # equalise timing
        audit(db, None, "auth.login_failed", details={"email": data.email[:80]}, ip=ip)
        db.commit()
        raise generic
    if user.locked_until and user.locked_until > utcnow():
        raise HTTPException(429, "Too many failed attempts. Try again later.")
    if not user.is_active or not verify_password(data.password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= settings.login_max_attempts:
            user.locked_until = utcnow() + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_logins = 0
        audit(db, user.id, "auth.login_failed", "user", user.id, ip=ip)
        db.commit()
        raise generic
    user.failed_logins, user.locked_until = 0, None
    sess = create_session(db, user, request, response)
    audit(db, user.id, "auth.login", "user", user.id, ip=ip)
    db.commit()
    return {"user": user_out(user), "csrf_token": sess.csrf_token}


@router.post("/logout")
def logout(request: Request, response: Response, sess: SessionToken = Depends(get_session), db: Session = Depends(get_db)):
    audit(db, sess.user_id, "auth.logout", "user", sess.user_id)
    destroy_session(db, request, response)
    return {"ok": True}


@router.get("/me")
def me(sess: SessionToken = Depends(get_session), user: User = Depends(current_user)):
    return {"user": user_out(user), "csrf_token": sess.csrf_token,
            "features": {"llm": settings.llm_enabled, "llm_provider": settings.llm_provider if settings.llm_enabled else "builtin",
                         "email": settings.email_enabled}}


@router.patch("/preferences")
def preferences(data: PreferencesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    for k, v in data.model_dump(exclude_none=True).items():
        setattr(user, k, v)
    audit(db, user.id, "user.preferences", "user", user.id, data.model_dump(exclude_none=True))
    db.commit()
    return user_out(user)


@router.post("/password")
def change_password(data: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    validate_password_strength(data.new_password)
    user.password_hash = hash_password(data.new_password)
    audit(db, user.id, "user.password_changed", "user", user.id)
    db.commit()
    return {"ok": True}
