"""Time log, recurring tasks, bulk actions, duplicate, calendar export and @mention suggestions.

Included before the tasks router so fixed paths such as /api/tasks/bulk and /api/tasks/export.ics are not
captured by /api/tasks/{task_id}.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..config import settings
from ..db import get_db
from ..models import ChecklistItem, Priority, Status, Task, TaskCompletion, User
from ..schemas import AssignIn, CommentIn, StatusChange, Strict, TaskCreate, TaskUpdate
from ..security import current_user, require_manager
from ..services import recurrence as rec
from ..services import tasks as svc
from ..services import worklog
from ..services.audit import audit

router = APIRouter(prefix="/api/tasks", tags=["task extras"])

DbId = int  # IDs out of the database's range are turned into 422 by the handlers in main.py


# ---------------------------------------------------------------- request models

class TimeLogIn(Strict):
    hours: float = Field(gt=0, le=24)
    work_date: date | None = None
    note: str = Field(default="", max_length=300)


class RecurrenceIn(Strict):
    frequency: Literal["daily", "weekly", "monthly"]
    interval: int = Field(default=1, ge=1, le=12)
    until: date | None = None


class BulkIn(Strict):
    task_ids: list[int] = Field(min_length=1, max_length=100)
    action: Literal["assign", "priority", "due_date", "status", "comment"]
    assignee_id: int | None = None
    priority: Priority | None = None
    due_date: date | None = None
    status: Status | None = None
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _needs(self):
        if len(set(self.task_ids)) != len(self.task_ids):
            raise ValueError("Each task can appear only once")
        need = {"priority": self.priority, "due_date": self.due_date, "status": self.status}
        if self.action in need and need[self.action] is None:
            raise ValueError(f"Choose a value for {self.action.replace('_', ' ')}")
        if self.action == "comment" and len(self.note.strip()) < 1:
            raise ValueError("Write the comment to add")
        return self


class DuplicateIn(Strict):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    include_checklist: bool = True


# ---------------------------------------------------------------- calendar export (fixed paths first)

def _ics_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _fold(line: str) -> str:
    """RFC 5545: lines longer than 75 octets are folded with CRLF + space, never inside a UTF-8 sequence."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode())
            cur = b""
        cur += b
    out.append(cur.decode())
    return "\r\n ".join(out)


@router.get("/export.ics", response_class=Response)
def export_ics(user: User = Depends(current_user), db: Session = Depends(get_db),
               scope: Literal["mine", "all"] = "mine", include_done: bool = False):
    """Open tasks with a due date as all-day calendar events (import into Google Calendar, Outlook…)."""
    stmt = perm.visible_tasks_query(db, user).where(Task.due_date.is_not(None))
    if scope == "mine":
        stmt = stmt.where(Task.assignee_id == user.id)
    tasks = [t for t in db.scalars(stmt.order_by(Task.due_date, Task.id))
             if t.intake_status != "declined" and (include_done or t.status != Status.APPROVED.value)]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    host = hashlib.sha256(settings.app_name.encode()).hexdigest()[:8]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AI FIRST Team//TaskTracker//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{_ics_escape(f'Tasks - {user.full_name}')}"]
    for t in tasks:
        desc = f"{svc.STATUS_LABELS[Status(t.status)]} · priority {t.priority} · {t.category}"
        if t.assignee_id and t.assignee_id != user.id:
            desc += f" · assigned to {svc._name(db, t.assignee_id)}"
        if t.description:
            desc += "\n\n" + t.description[:1000]
        lines += ["BEGIN:VEVENT", f"UID:task-{t.id}-{host}@tasktracker", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{t.due_date:%Y%m%d}", f"DTEND;VALUE=DATE:{t.due_date + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_ics_escape(f'[#{t.id}] {t.title}')}", f"DESCRIPTION:{_ics_escape(desc)}",
                  f"CATEGORIES:{_ics_escape(t.category)}", "TRANSP:TRANSPARENT",
                  f"STATUS:{'COMPLETED' if t.status == Status.APPROVED.value else 'CONFIRMED'}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    body = "\r\n".join(_fold(x) for x in lines) + "\r\n"
    return Response(body, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="tasks.ics"'})


# ---------------------------------------------------------------- bulk actions

@router.post("/bulk")
def bulk(data: BulkIn, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    """Apply one change to many tasks. Each task is checked and saved on its own; failures are reported per task."""
    done, failed = [], []
    for tid in data.task_ids:
        try:
            t = perm.get_visible_task(db, manager, tid)
            if data.action == "assign":
                svc.assign(db, manager, t, AssignIn(assignee_id=data.assignee_id, note=data.note))
            elif data.action == "priority":
                svc.update_task(db, manager, t, TaskUpdate(priority=data.priority))
            elif data.action == "due_date":
                svc.update_task(db, manager, t, TaskUpdate(due_date=data.due_date))
            elif data.action == "status":
                svc.change_status(db, manager, t, StatusChange(status=data.status, note=data.note))
            else:
                svc.add_comment(db, manager, t, CommentIn(body=data.note, kind="comment"))
            done.append(tid)
        except HTTPException as e:
            db.rollback()
            failed.append({"id": tid, "error": e.detail if isinstance(e.detail, str) else "Not allowed"})
        except ValueError as e:  # pydantic validation of the per-task payload (e.g. a review-only status)
            db.rollback()
            failed.append({"id": tid, "error": str(e).split("\n")[-1].strip() or "Invalid value"})
    if done:
        audit(db, manager.id, "task.bulk", "task", None, {"action": data.action, "count": len(done), "task_ids": done[:100]})
        db.commit()
    return {"action": data.action, "updated": done, "failed": failed}


# ---------------------------------------------------------------- per-task: duplicate

@router.post("/{task_id}/duplicate", status_code=201)
def duplicate(task_id: DbId, data: DuplicateIn | None = None, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    src = perm.get_visible_task(db, user, task_id)
    data = data or DuplicateIn()
    title = data.title or ("Copy of " + src.title)[:200]
    if user.is_manager:
        assignee = src.assignee_id if src.assignee_id in perm.assignable_user_ids(db, user) else None
        payload = TaskCreate(title=title, description=src.description, priority=src.priority, category=src.category,
                             estimated_hours=src.estimated_hours, start_date=src.start_date, due_date=src.due_date,
                             assignee_id=assignee)
    else:
        payload = TaskCreate(title=title, description=src.description, priority=src.priority, category=src.category,
                             estimated_hours=src.estimated_hours, start_date=src.start_date, due_date=src.due_date,
                             mode="self" if src.assignee_id == user.id else "proposed")
    new = svc.create_task(db, user, payload)
    if data.include_checklist:
        for i, item in enumerate(db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == src.id)
                                            .order_by(ChecklistItem.position, ChecklistItem.id))):
            db.add(ChecklistItem(task_id=new.id, text=item.text, position=i, created_by_id=user.id))
    comp = db.get(TaskCompletion, src.id)
    if comp and comp.evidence_required:
        db.add(TaskCompletion(task_id=new.id, evidence_required=True, progress_pct=0, completion_note=""))
    svc._event(db, new, user, "updated", note=f"Duplicated from #{src.id}")
    db.commit()
    return svc.serialize(db, new, user, detail=True)


# ---------------------------------------------------------------- per-task: time log

@router.get("/{task_id}/timelogs")
def list_timelogs(task_id: DbId, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return worklog.state(db, user, perm.get_visible_task(db, user, task_id))


@router.post("/{task_id}/timelogs", status_code=201)
def add_timelog(task_id: DbId, data: TimeLogIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    worklog.add_entry(db, user, task, data.hours, data.work_date, data.note)
    return worklog.state(db, user, task)


@router.delete("/{task_id}/timelogs/{entry_id}")
def delete_timelog(task_id: DbId, entry_id: DbId, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    worklog.delete_entry(db, user, task, entry_id)
    return worklog.state(db, user, task)


# ---------------------------------------------------------------- per-task: recurrence

@router.get("/{task_id}/recurrence")
def get_recurrence(task_id: DbId, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return rec.state(db, user, perm.get_visible_task(db, user, task_id))


@router.put("/{task_id}/recurrence")
def put_recurrence(task_id: DbId, data: RecurrenceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    rec.set_rule(db, user, task, data.frequency, data.interval, data.until)
    return rec.state(db, user, task)


@router.delete("/{task_id}/recurrence")
def delete_recurrence(task_id: DbId, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    rec.stop(db, user, task)
    return rec.state(db, user, task)


# ---------------------------------------------------------------- per-task: @mention suggestions

@router.get("/{task_id}/mentionable")
def mentionable(task_id: DbId, user: User = Depends(current_user), db: Session = Depends(get_db),
                q: str = Query(default="", max_length=60)):
    task = perm.get_visible_task(db, user, task_id)
    ql = q.strip().lower()
    people = [u for u in svc.mention_candidates(db, task, exclude_id=user.id)
              if not ql or ql in u.full_name.lower() or ql in u.email.lower()]
    return {"people": [{"id": u.id, "full_name": u.full_name, "handle": u.email.split("@")[0]} for u in people]}
