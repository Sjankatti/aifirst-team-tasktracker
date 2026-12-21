"""My profile: everyone can update their own name, contact details and sign-in email.

Job title and role are not editable here: they decide where a person appears on the manager's Team page,
so the manager changes them (Team page -> Edit).
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import NoNulModel
from ..models import User, UserProfile
from ..security import current_user, find_user_by_email, verify_password
from ..services.audit import audit
from .auth import user_out

router = APIRouter(prefix="/api/profile", tags=["profile"])

_EMAIL_RE = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
_PHONE_RE = re.compile(r"^[+0-9 ()\-./]{6,30}$")
FIELDS = ("phone", "department", "location", "staff_id", "expertise", "bio")


class ProfileIn(NoNulModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(default="", max_length=30)
    department: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=120)
    staff_id: str = Field(default="", max_length=40)
    expertise: str = Field(default="", max_length=300)
    bio: str = Field(default="", max_length=1000)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        if v and not _PHONE_RE.fullmatch(v):
            raise ValueError("Use digits, spaces, +, - or brackets (6 to 30 characters)")
        return v

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", v)
        if re.search(r"[<>{}]", v):
            raise ValueError("Names can't contain < > { }")
        return v


class EmailChangeIn(NoNulModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    new_email: str = Field(pattern=_EMAIL_RE, max_length=254)
    current_password: str = Field(min_length=1, max_length=200)


def profile_out(db: Session, user: User) -> dict:
    p = db.get(UserProfile, user.id)
    return {"user": user_out(user),
            "profile": {f: (getattr(p, f) if p else "") for f in FIELDS},
            "manager_name": user.manager.full_name if user.manager else None,
            "updated_at": p.updated_at.isoformat() + "Z" if p and p.updated_at else None}


@router.get("")
def get_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return profile_out(db, user)


@router.put("")
def update_profile(data: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(UserProfile, user.id)
    if p is None:
        p = UserProfile(user_id=user.id)
        db.add(p)
    changed = [f for f in FIELDS if (getattr(p, f) or "") != getattr(data, f)]
    for f in FIELDS:
        setattr(p, f, getattr(data, f))
    if data.full_name != user.full_name:
        audit(db, user.id, "user.name_changed", "user", user.id, {"from": user.full_name, "to": data.full_name})
        user.full_name = data.full_name
    if changed:
        audit(db, user.id, "user.profile_updated", "user", user.id, {"fields": changed})
    db.commit()
    return profile_out(db, user)


@router.post("/email")
def change_email(data: EmailChangeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The email is the sign-in name, so changing it needs the current password."""
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    new = data.new_email.lower()
    if new == user.email.lower():
        raise HTTPException(422, "That is already your sign-in email")
    other = find_user_by_email(db, new)
    if other is not None and other.id != user.id:
        raise HTTPException(409, "That email is already used by another account")
    audit(db, user.id, "user.email_changed", "user", user.id, {"from": user.email, "to": new})
    user.email = new
    db.commit()
    return profile_out(db, user)
