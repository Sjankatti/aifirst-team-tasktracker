"""Reminder engine. Runs periodically; idempotent thanks to notification dedupe keys.

Rules (each sends at most once per key, and every user has an hourly cap):
  * custom reminders  -> once per reminder row
  * due soon          -> once per task per due date, inside the user's due_soon_hours window
  * overdue           -> at most once per task per day for the assignee
                         and once per task (per due date) for the manager
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import Reminder, Status, Task, User, utcnow
from .notify import notify

log = logging.getLogger("tasktracker.reminders")
ACTIVE = [Status.NOT_STARTED.value, Status.IN_PROGRESS.value, Status.BLOCKED.value, Status.NEEDS_CHANGES.value]


def run_reminders(db: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    today = now.date()
    sent = {"custom": 0, "due_soon": 0, "overdue": 0}

    for r in db.scalars(select(Reminder).where(Reminder.status == "pending", Reminder.remind_at <= now)):
        user = db.get(User, r.user_id)
        task = db.get(Task, r.task_id) if r.task_id else None
        if task and task.status == Status.APPROVED.value:
            r.status = "cancelled"
            continue
        if user and user.is_active:
            title = f"Reminder: {task.title}" if task else "Reminder"
            body = r.note or (f"Due {task.due_date}" if task and task.due_date else "")
            if notify(db, user, "reminder", title, body, f"rem:{r.id}", task.id if task else None):
                sent["custom"] += 1
                r.status, r.sent_at = "sent", now
            # If throttled, it stays pending and is retried next cycle.

    tasks = db.scalars(select(Task).where(Task.status.in_(ACTIVE), Task.due_date.is_not(None),
                                          Task.assignee_id.is_not(None), Task.intake_status != "declined")).all()
    for t in tasks:
        user = db.get(User, t.assignee_id)
        if not user or not user.is_active:
            continue
        due_dt = datetime.combine(t.due_date, datetime.max.time())
        if t.due_date < today:
            if user.overdue_reminders and notify(
                db, user, "overdue", f"Overdue: {t.title}",
                f"This task was due {t.due_date.isoformat()} ({(today - t.due_date).days} day(s) ago).",
                f"overdue:{t.id}:{user.id}:{today.isoformat()}", t.id):
                sent["overdue"] += 1
            if user.manager_id:
                mgr = db.get(User, user.manager_id)
                if mgr and mgr.is_active:
                    notify(db, mgr, "overdue", f"Team task overdue: {t.title}",
                           f"Assigned to {user.full_name}; due {t.due_date.isoformat()}.",
                           f"overdue_mgr:{t.id}:{t.due_date.isoformat()}", t.id)
        elif due_dt - now <= timedelta(hours=user.due_soon_hours):
            if notify(db, user, "due_soon", f"Due soon: {t.title}", f"Due {t.due_date.isoformat()}.",
                      f"due_soon:{t.id}:{user.id}:{t.due_date.isoformat()}", t.id):
                sent["due_soon"] += 1
    db.commit()
    return sent


async def reminder_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(_run_once)
        except Exception:  # keep the loop alive
            log.exception("Reminder run failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.reminder_interval_seconds)
        except asyncio.TimeoutError:
            pass


def _run_once() -> None:
    with SessionLocal() as db:
        res = run_reminders(db)
        if any(res.values()):
            log.info("Reminders sent: %s", res)


def today() -> date:
    return utcnow().date()
