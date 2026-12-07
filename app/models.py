"""Document models (MongoDB). One collection per model; integer ids; related ids stored as fields."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from .db import Field, Model


def utcnow() -> datetime:
    """Naive UTC, truncated to milliseconds (MongoDB's datetime precision)."""
    now = datetime.now(timezone.utc)
    return now.replace(tzinfo=None, microsecond=(now.microsecond // 1000) * 1000)


class Role(str, Enum):
    MANAGER = "manager"
    EMPLOYEE = "employee"


class Status(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    SUBMITTED = "submitted"          # Submitted for Approval
    APPROVED = "approved"
    NEEDS_CHANGES = "needs_changes"


STATUS_LABELS = {
    Status.NOT_STARTED: "Not Started",
    Status.IN_PROGRESS: "In Progress",
    Status.BLOCKED: "Blocked",
    Status.SUBMITTED: "Submitted for Approval",
    Status.APPROVED: "Approved",
    Status.NEEDS_CHANGES: "Needs Changes",
}

OPEN_STATUSES = {Status.NOT_STARTED, Status.IN_PROGRESS, Status.BLOCKED, Status.NEEDS_CHANGES, Status.SUBMITTED}


class Priority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class User(Model):
    __collection__ = "users"
    email = Field("")
    full_name = Field("")
    password_hash = Field("")
    role = Field(Role.EMPLOYEE.value)
    manager_id = Field(None)
    job_title = Field(None)
    is_active = Field(True)
    failed_logins = Field(0)
    session_version = Field(0)          # bump to sign out everywhere
    must_change_password = Field(False)
    locked_until = Field(None, "datetime")
    # Reminder preferences
    notify_in_app = Field(True)
    notify_email = Field(False)
    due_soon_hours = Field(24)
    overdue_reminders = Field(True)
    created_at = Field(utcnow, "datetime")

    @property
    def is_manager(self) -> bool:
        return self.role == Role.MANAGER.value

    @property
    def manager(self) -> User | None:
        return self._related(User, "manager_id")


class Task(Model):
    __collection__ = "tasks"
    title = Field("")
    description = Field("")
    assignee_id = Field(None)
    creator_id = Field(None)
    parent_id = Field(None)
    priority = Field(Priority.MEDIUM.value)
    category = Field("General")
    estimated_hours = Field(None)
    actual_hours = Field(None)
    start_date = Field(None, "date")
    due_date = Field(None, "date")
    reminder_at = Field(None, "datetime")
    status = Field(Status.NOT_STARTED.value)
    # assigned = by a manager; self = employee-identified; proposed = unassigned, awaiting manager
    source = Field("assigned")
    requires_review = Field(True)
    # Manager acceptance of employee-created tasks: not_required | pending | accepted | declined
    intake_status = Field("not_required")
    intake_note = Field(None)
    intake_reviewed_by_id = Field(None)
    intake_reviewed_at = Field(None, "datetime")
    submitted_at = Field(None, "datetime")
    completed_at = Field(None, "datetime")  # approval time
    reviewed_by_id = Field(None)
    created_at = Field(utcnow, "datetime")
    updated_at = Field(utcnow, "datetime")

    @property
    def assignee(self) -> User | None:
        return self._related(User, "assignee_id")

    @property
    def creator(self) -> User | None:
        return self._related(User, "creator_id")

    @property
    def reviewed_by(self) -> User | None:
        return self._related(User, "reviewed_by_id")


class TaskComment(Model):
    __collection__ = "task_comments"
    task_id = Field(None)
    author_id = Field(None)
    kind = Field("comment")  # comment | progress | blocker | review
    body = Field("")
    via_ai = Field(False)
    created_at = Field(utcnow, "datetime")

    @property
    def author(self) -> User | None:
        return self._related(User, "author_id")


class TaskEvent(Model):
    """Immutable history: status changes, assignments, edits, comments, approvals."""
    __collection__ = "task_events"
    task_id = Field(None)
    actor_id = Field(None)
    event_type = Field("")
    from_value = Field(None)
    to_value = Field(None)
    note = Field(None)
    via_ai = Field(False)
    created_at = Field(utcnow, "datetime")

    @property
    def actor(self) -> User | None:
        return self._related(User, "actor_id")


class Approval(Model):
    __collection__ = "approvals"
    task_id = Field(None)
    submitted_by_id = Field(None)
    submitted_at = Field(utcnow, "datetime")
    submission_note = Field("")
    actual_hours = Field(None)
    decision = Field("pending")  # pending | approved | changes_requested | withdrawn
    reviewer_id = Field(None)
    decision_comment = Field(None)
    decided_at = Field(None, "datetime")

    @property
    def submitted_by(self) -> User | None:
        return self._related(User, "submitted_by_id")

    @property
    def reviewer(self) -> User | None:
        return self._related(User, "reviewer_id")


class Reminder(Model):
    """A user-configured reminder for a task (one-off)."""
    __collection__ = "reminders"
    user_id = Field(None)
    task_id = Field(None)
    remind_at = Field(None, "datetime")
    note = Field("")
    source = Field("user")  # user | task
    status = Field("pending")  # pending | sent | cancelled
    created_by_id = Field(None)
    created_at = Field(utcnow, "datetime")
    sent_at = Field(None, "datetime")


class Notification(Model):
    """Delivered notifications. `dedupe_key` has a unique index, which prevents duplicate reminders."""
    __collection__ = "notifications"
    user_id = Field(None)
    task_id = Field(None)
    kind = Field("message")  # reminder | due_soon | overdue | approval_request | review_result | assigned | message
    title = Field("")
    body = Field("")
    dedupe_key = Field("")
    created_at = Field(utcnow, "datetime")
    read_at = Field(None, "datetime")
    emailed_at = Field(None, "datetime")


class AuditEvent(Model):
    __collection__ = "audit_events"
    actor_id = Field(None)
    action = Field("")
    entity_type = Field(None)
    entity_id = Field(None)
    details = Field(dict)
    ai_related = Field(False)
    ip = Field(None)
    created_at = Field(utcnow, "datetime")

    @property
    def actor(self) -> User | None:
        return self._related(User, "actor_id")


class AIProposal(Model):
    """An action the AI suggested. Nothing happens until the user confirms it."""
    __collection__ = "ai_proposals"
    user_id = Field(None)
    conversation_id = Field(None)
    kind = Field("")  # create_task | update_task | assign_task | create_subtasks | add_comment | send_notification
    payload = Field(dict)
    summary = Field("")
    rationale = Field("")
    status = Field("pending")  # pending | confirmed | discarded | failed
    result = Field(dict)
    created_at = Field(utcnow, "datetime")
    decided_at = Field(None, "datetime")


class AIMessage(Model):
    __collection__ = "ai_messages"
    conversation_id = Field("")
    user_id = Field(None)
    role = Field("user")  # user | assistant
    content = Field("")
    provider = Field(None)
    created_at = Field(utcnow, "datetime")


class PerformanceSummary(Model):
    """A saved snapshot of an employee's metrics for a period (for coaching, not ranking)."""
    __collection__ = "performance_summaries"
    subject_user_id = Field(None)
    period_start = Field(None, "date")
    period_end = Field(None, "date")
    metrics = Field(dict)
    task_ids = Field(list)
    note = Field("")
    created_by_id = Field(None)
    created_at = Field(utcnow, "datetime")

    @property
    def subject(self) -> User | None:
        return self._related(User, "subject_user_id")
