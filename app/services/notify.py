"""In-app notifications with de-duplication, plus optional email / webhook delivery."""
from __future__ import annotations

import logging
import smtplib
from datetime import timedelta
from email.message import EmailMessage

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Notification, User, utcnow

log = logging.getLogger("tasktracker.notify")

# Kinds that count toward the per-user hourly cap (automatic reminders, not workflow events)
THROTTLED_KINDS = {"reminder", "due_soon", "overdue"}


def recent_count(db: Session, user_id: int) -> int:
    since = utcnow() - timedelta(hours=1)
    return db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == user_id, Notification.created_at >= since,
            Notification.kind.in_(THROTTLED_KINDS))
    ) or 0


def notify(db: Session, user: User, kind: str, title: str, body: str, dedupe_key: str,
           task_id: int | None = None) -> Notification | None:
    """Create a notification once per dedupe_key. Returns None if suppressed (duplicate/throttled/opted out)."""
    if kind in THROTTLED_KINDS:
        if not user.notify_in_app and not user.notify_email:
            return None
        if recent_count(db, user.id) >= settings.reminder_max_per_user_per_hour:
            return None
    if db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key[:160])):
        return None
    n = Notification(user_id=user.id, task_id=task_id, kind=kind, title=title[:200], body=body, dedupe_key=dedupe_key[:160])
    try:
        # A savepoint, so a concurrent duplicate only discards this notification and not the caller's pending work.
        with db.begin_nested():
            db.add(n)
    except IntegrityError:  # concurrent duplicate
        return None
    if user.notify_email and settings.email_enabled:
        if send_email(user.email, title, body):
            n.emailed_at = utcnow()
    if settings.webhook_url and kind in {"overdue", "approval_request"}:
        send_webhook(f"{title} — {body}")
    return n


def send_email(to: str, subject: str, body: str) -> bool:
    if not settings.email_enabled:
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, f"[{settings.app_name}] {subject}"
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as s:
            if settings.smtp_starttls:
                s.starttls()
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)
        return True
    except Exception as exc:  # never break the request because email failed
        log.warning("Email delivery failed: %s", exc)
        return False


def send_webhook(text: str) -> bool:
    try:
        httpx.post(settings.webhook_url, json={"text": text}, timeout=5)
        return True
    except Exception as exc:
        log.warning("Webhook delivery failed: %s", exc)
        return False
