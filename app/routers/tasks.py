from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..models import Approval, Status, Task, User
from ..schemas import AssignIn, CommentIn, IntakeReviewIn, ReviewIn, StatusChange, SubmitIn, TaskCreate, TaskUpdate
from ..security import current_user, require_manager
from ..services import tasks as svc

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
PRIO_ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


@router.get("")
def list_tasks(
    user: User = Depends(current_user), db: Session = Depends(get_db),
    status: list[str] | None = Query(default=None), assignee_id: int | None = None,
    priority: str | None = None, category: str | None = None, q: str | None = Query(default=None, max_length=100),
    flag: Literal["overdue", "due_soon", "blocked", "awaiting_approval", "unassigned"] | None = None,
    scope: Literal["all", "mine", "created", "team"] = "all",
    sort: Literal["due", "priority", "updated", "created"] = "due",
    limit: int = Query(default=200, ge=1, le=500),
):
    stmt = perm.visible_tasks_query(db, user)
    if scope == "mine":
        stmt = stmt.where(Task.assignee_id == user.id)
    elif scope == "created":
        stmt = stmt.where(Task.creator_id == user.id)
    elif scope == "team":
        stmt = stmt.where(Task.assignee_id.in_(perm.team_ids(db, user) or [-1]))
    if status:
        stmt = stmt.where(Task.status.in_(status))
    if assignee_id is not None:
        stmt = stmt.where(Task.assignee_id == assignee_id)
    if priority:
        stmt = stmt.where(Task.priority == priority)
    if category:
        stmt = stmt.where(Task.category == category)
    if q:
        # Escape LIKE wildcards so a search for "100%" or "a_b" matches those characters literally
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(Task.title.ilike(like, escape="\\"), Task.description.ilike(like, escape="\\")))
    if flag == "unassigned":
        stmt = stmt.where(Task.assignee_id.is_(None))
    tasks = db.scalars(stmt).all()
    if flag and flag != "unassigned":
        tasks = [t for t in tasks if svc.flags(t)[flag]]
    keyfn = {
        "due": lambda t: (t.due_date is None, t.due_date or date.max, PRIO_ORDER.get(t.priority, 9)),
        "priority": lambda t: (PRIO_ORDER.get(t.priority, 9), t.due_date or date.max),
        "updated": lambda t: -t.updated_at.timestamp(),
        "created": lambda t: -t.created_at.timestamp(),
    }[sort]
    tasks = sorted(tasks, key=keyfn)[:limit]
    cats = sorted({c for c in db.scalars(select(Task.category).where(Task.id.in_(
        perm.visible_tasks_query(db, user).with_only_columns(Task.id))).distinct())})
    return {"tasks": [svc.serialize(db, t, user) for t in tasks], "categories": cats}


@router.get("/daily")
def daily(user: User = Depends(current_user), db: Session = Depends(get_db), team: bool = False):
    """The daily view: what needs attention today."""
    stmt = perm.visible_tasks_query(db, user)
    if not (team and user.is_manager):
        stmt = stmt.where(Task.assignee_id == user.id)
    tasks = [t for t in db.scalars(stmt) if t.status != Status.APPROVED.value and t.intake_status != "declined"]
    today = date.today()
    out = {k: [] for k in ["overdue", "due_today", "due_soon", "blocked", "needs_changes", "in_progress", "not_started", "awaiting_approval"]}
    for t in sorted(tasks, key=lambda t: (t.due_date or date.max, PRIO_ORDER.get(t.priority, 9))):
        f = svc.flags(t)
        s = svc.serialize(db, t, user)
        if f["awaiting_approval"]:
            out["awaiting_approval"].append(s)
        elif f["overdue"]:
            out["overdue"].append(s)
        elif t.status == Status.BLOCKED.value:
            out["blocked"].append(s)
        elif t.due_date == today:
            out["due_today"].append(s)
        elif f["due_soon"]:
            out["due_soon"].append(s)
        elif t.status == Status.NEEDS_CHANGES.value:
            out["needs_changes"].append(s)
        elif t.status == Status.IN_PROGRESS.value:
            out["in_progress"].append(s)
        else:
            out["not_started"].append(s)
    review_queue = []
    if user.is_manager:
        for t in db.scalars(perm.visible_tasks_query(db, user).where(Task.status == Status.SUBMITTED.value)):
            if perm.can_review(db, user, t):
                review_queue.append(svc.serialize(db, t, user))
    intake_queue = [svc.serialize(db, t, user) for t in _intake_pending(db, user)] if user.is_manager else []
    done_recent = sum(1 for t in db.scalars(stmt.where(Task.completed_at.is_not(None)))
                      if t.completed_at.date() >= today - timedelta(days=7))
    return {"today": today.isoformat(), "sections": out, "review_queue": review_queue, "intake_queue": intake_queue,
            "approved_last_7_days": done_recent}


def _intake_pending(db: Session, manager: User) -> list[Task]:
    rows = db.scalars(perm.visible_tasks_query(db, manager).where(Task.intake_status == "pending").order_by(Task.created_at)).all()
    return [t for t in rows if perm.can_review_intake(db, manager, t)]


@router.get("/approvals")
def approvals(manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    tasks = [t for t in db.scalars(perm.visible_tasks_query(db, manager).where(Task.status == Status.SUBMITTED.value))
             if perm.can_review(db, manager, t)]
    out = []
    for t in sorted(tasks, key=lambda t: t.submitted_at or t.updated_at):
        a = db.scalar(select(Approval).where(Approval.task_id == t.id, Approval.decision == "pending").order_by(Approval.id.desc()))
        out.append({**svc.serialize(db, t, manager), "submission_note": a.submission_note if a else ""})
    recent = db.scalars(select(Approval).where(Approval.reviewer_id == manager.id).order_by(Approval.decided_at.desc()).limit(15)).all()
    intake = [svc.serialize(db, t, manager) for t in _intake_pending(db, manager)]
    return {"pending": out, "intake_pending": intake, "recent_decisions": [
        {"task_id": a.task_id, "task_title": db.get(Task, a.task_id).title, "decision": a.decision,
         "comment": a.decision_comment, "decided_at": a.decided_at.isoformat() + "Z" if a.decided_at else None}
        for a in recent]}


@router.post("", status_code=201)
def create(data: TaskCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.serialize(db, svc.create_task(db, user, data), user, detail=True)


@router.get("/{task_id}")
def get(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.serialize(db, perm.get_visible_task(db, user, task_id), user, detail=True)


@router.patch("/{task_id}")
def update(task_id: int, data: TaskUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = perm.get_visible_task(db, user, task_id)
    return svc.serialize(db, svc.update_task(db, user, t, data), user, detail=True)


@router.post("/{task_id}/status")
def set_status(task_id: int, data: StatusChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = perm.get_visible_task(db, user, task_id)
    return svc.serialize(db, svc.change_status(db, user, t, data), user, detail=True)


@router.post("/{task_id}/assign")
def assign(task_id: int, data: AssignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = perm.get_visible_task(db, user, task_id)
    return svc.serialize(db, svc.assign(db, user, t, data), user, detail=True)


@router.post("/{task_id}/comments", status_code=201)
def comment(task_id: int, data: CommentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = perm.get_visible_task(db, user, task_id)
    svc.add_comment(db, user, t, data)
    return svc.serialize(db, t, user, detail=True)


@router.post("/{task_id}/submit")
def submit(task_id: int, data: SubmitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = perm.get_visible_task(db, user, task_id)
    return svc.serialize(db, svc.submit(db, user, t, data), user, detail=True)


@router.post("/{task_id}/review")
def review(task_id: int, data: ReviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = perm.get_visible_task(db, user, task_id)
    return svc.serialize(db, svc.review(db, user, t, data), user, detail=True)


@router.post("/{task_id}/intake")
def intake(task_id: int, data: IntakeReviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Manager accepts or declines a task created by one of their employees."""
    t = perm.get_visible_task(db, user, task_id)
    return svc.serialize(db, svc.review_intake(db, user, t, data), user, detail=True)
