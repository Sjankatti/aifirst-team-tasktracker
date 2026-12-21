"""Request validation models (shared by the HTTP API and the AI tools)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .models import Priority, Status

try:  # EmailStr needs the optional email-validator package; fall back to a regex check
    import email_validator  # noqa: F401
    EmailType = EmailStr
except ImportError:  # pragma: no cover
    EmailType = str  # type: ignore

_EMAIL_RE = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def to_naive_utc(v: datetime | None) -> datetime | None:
    """Browsers send ISO timestamps with an offset; the DB stores naive UTC."""
    if v is not None and v.tzinfo is not None:
        return v.astimezone(timezone.utc).replace(tzinfo=None)
    return v


def _reject_nul(v):
    if isinstance(v, str) and "\x00" in v:
        raise ValueError("Text cannot contain NUL characters")
    if isinstance(v, list):
        for x in v:
            _reject_nul(x)
    return v


class NoNulModel(BaseModel):
    """Rejects NUL characters in text: PostgreSQL cannot store them, so they would otherwise cause a server error."""

    @field_validator("*", mode="after")
    @classmethod
    def _no_nul(cls, v):
        return _reject_nul(v)


class Strict(NoNulModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("reminder_at", "remind_at", mode="after", check_fields=False)
    @classmethod
    def _utc(cls, v):
        return to_naive_utc(v)


class LoginIn(Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class UserCreate(Strict):
    email: str = Field(pattern=_EMAIL_RE, max_length=254)
    full_name: str = Field(min_length=2, max_length=120)
    job_title: str | None = Field(default=None, max_length=120)
    password: str = Field(min_length=10, max_length=200)
    role: str = Field(default="employee", pattern="^(employee|manager)$")


class UserUpdate(Strict):
    email: str | None = Field(default=None, pattern=_EMAIL_RE, max_length=254)
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    job_title: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None


class PreferencesIn(Strict):
    notify_in_app: bool | None = None
    notify_email: bool | None = None
    due_soon_hours: int | None = Field(default=None, ge=1, le=168)
    overdue_reminders: bool | None = None


class PasswordReset(Strict):
    temporary_password: str = Field(min_length=10, max_length=200)


class IntakeReviewIn(Strict):
    decision: str = Field(pattern="^(accept|decline)$")
    comment: str = Field(default="", max_length=2000)
    assignee_id: int | None = None

    @model_validator(mode="after")
    def _reason(self):
        if self.decision == "decline" and len(self.comment.strip()) < 3:
            raise ValueError("Please give a reason for declining")
        return self


class PasswordChange(Strict):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


class TaskBase(Strict):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    priority: Priority = Priority.MEDIUM
    category: str = Field(default="General", min_length=1, max_length=60)
    estimated_hours: float | None = Field(default=None, ge=0, le=1000)
    start_date: date | None = None
    due_date: date | None = None
    reminder_at: datetime | None = None

    @model_validator(mode="after")
    def _dates(self):
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("Due date cannot be before the start date")
        return self


class TaskCreate(TaskBase):
    assignee_id: int | None = None
    parent_id: int | None = None
    # employees: "self" (I'll do it) or "proposed" (unassigned, for my manager to assign)
    mode: str = Field(default="auto", pattern="^(auto|self|proposed)$")


class TaskUpdate(Strict):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    priority: Priority | None = None
    category: str | None = Field(default=None, min_length=1, max_length=60)
    estimated_hours: float | None = Field(default=None, ge=0, le=1000)
    actual_hours: float | None = Field(default=None, ge=0, le=1000)
    start_date: date | None = None
    due_date: date | None = None
    reminder_at: datetime | None = None
    clear_reminder: bool = False


class StatusChange(Strict):
    status: Status
    note: str = Field(default="", max_length=2000)

    @field_validator("status")
    @classmethod
    def _no_review_states(cls, v: Status):
        if v in {Status.APPROVED, Status.NEEDS_CHANGES, Status.SUBMITTED}:
            raise ValueError("Use the submit / review actions for this status")
        return v


class AssignIn(Strict):
    assignee_id: int | None
    note: str = Field(default="", max_length=1000)


class CommentIn(Strict):
    body: str = Field(min_length=1, max_length=5000)
    kind: str = Field(default="comment", pattern="^(comment|progress|blocker)$")


class SubmitIn(Strict):
    note: str = Field(default="", max_length=5000)
    actual_hours: float | None = Field(default=None, ge=0, le=1000)


class ReviewIn(Strict):
    decision: str = Field(pattern="^(approve|request_changes)$")
    comment: str = Field(default="", max_length=5000)

    @model_validator(mode="after")
    def _comment_required(self):
        if self.decision == "request_changes" and len(self.comment.strip()) < 3:
            raise ValueError("Please explain what needs to change")
        return self


class ReminderIn(Strict):
    task_id: int | None = None
    remind_at: datetime
    note: str = Field(default="", max_length=300)


class SummarySaveIn(Strict):
    user_id: int
    start: date
    end: date
    note: str = Field(default="", max_length=2000)


class ChatIn(Strict):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, max_length=40)
    context_task_id: int | None = None
    mode: Literal["auto", "builtin", "local", "cloud"] = "auto"
