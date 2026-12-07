"""Narrowly scoped tools the AI agent may call.

* READ tools return only data the signed-in user may access (checked here, in the backend).
* PROPOSE tools never change tasks. They store an AIProposal that the user must confirm in the UI.
* There is intentionally NO tool for approving or rejecting work, deleting data, or managing users.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import STATUS_LABELS, AIProposal, Approval, Status, Task, TaskComment, TaskEvent, User
from ..services.audit import audit
from ..services.reports import build_report
from ..services.tasks import SUBMITTABLE, TRANSITIONS, flags
from .privacy import redact


@dataclass
class ToolContext:
    db: Session
    user: User
    conversation_id: str | None = None
    proposals: list[AIProposal] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)


class ToolError(Exception):
    """Returned to the model as an error message (never raised to the user)."""


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- helpers

def _compact(db: Session, t: Task) -> dict:
    f = flags(t)
    return {
        "id": t.id, "title": redact(t.title, 200), "status": STATUS_LABELS[Status(t.status)],
        "priority": t.priority, "category": t.category,
        "assignee": t.assignee.full_name if t.assignee else "Unassigned", "assignee_id": t.assignee_id,
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "estimated_hours": t.estimated_hours, "actual_hours": t.actual_hours,
        **{k: v for k, v in f.items() if v},
    }


def _task(ctx: ToolContext, task_id: int) -> Task:
    t = ctx.db.get(Task, task_id)
    if not t or not perm.can_view_task(ctx.db, ctx.user, t):
        raise ToolError(f"Task {task_id} not found or not accessible to this user.")
    return t


def _propose(ctx: ToolContext, kind: str, payload: dict, summary: str, rationale: str = "") -> dict:
    p = AIProposal(user_id=ctx.user.id, conversation_id=ctx.conversation_id, kind=kind, payload=payload,
                   summary=summary[:300], rationale=redact(rationale, 1000))
    ctx.db.add(p)
    ctx.db.flush()
    audit(ctx.db, ctx.user.id, "ai.proposal.created", "ai_proposal", p.id, {"kind": kind, "summary": p.summary}, ai_related=True)
    ctx.proposals.append(p)
    return {"proposal_id": p.id, "status": "awaiting_user_confirmation", "summary": p.summary,
            "note": "Nothing has changed yet. The user must press Confirm in the app."}


# ---------------------------------------------------------------- READ tools

class ListTasksArgs(Args):
    scope: Literal["mine", "team", "all_visible"] = "all_visible"
    status: list[Literal["not_started", "in_progress", "blocked", "submitted", "approved", "needs_changes"]] | None = None
    overdue_only: bool = False
    assignee_id: int | None = None
    due_within_days: int | None = Field(default=None, ge=0, le=90)
    limit: int = Field(default=25, ge=1, le=50)


def list_tasks(ctx: ToolContext, a: ListTasksArgs) -> dict:
    q = perm.visible_tasks_query(ctx.db, ctx.user)
    if a.scope == "mine":
        q = q.where(Task.assignee_id == ctx.user.id)
    elif a.scope == "team":
        q = q.where(Task.assignee_id.in_(perm.team_ids(ctx.db, ctx.user) or [-1]))
    if a.assignee_id is not None:
        if not perm.can_view_user(ctx.db, ctx.user, a.assignee_id):
            raise ToolError("That person's tasks are not accessible to this user.")
        q = q.where(Task.assignee_id == a.assignee_id)
    if a.status:
        q = q.where(Task.status.in_(a.status))
    if a.due_within_days is not None:
        q = q.where(Task.due_date.is_not(None), Task.due_date <= date.today() + timedelta(days=a.due_within_days))
    tasks = ctx.db.scalars(q.order_by(Task.due_date.is_(None), Task.due_date, Task.id)).all()
    if a.overdue_only:
        tasks = [t for t in tasks if flags(t)["overdue"]]
    return {"count": len(tasks), "tasks": [_compact(ctx.db, t) for t in tasks[: a.limit]], "today": date.today().isoformat()}


class TaskIdArgs(Args):
    task_id: int


def get_task(ctx: ToolContext, a: TaskIdArgs) -> dict:
    t = _task(ctx, a.task_id)
    comments = ctx.db.scalars(select(TaskComment).where(TaskComment.task_id == t.id).order_by(TaskComment.id.desc()).limit(10)).all()
    events = ctx.db.scalars(select(TaskEvent).where(TaskEvent.task_id == t.id).order_by(TaskEvent.id.desc()).limit(12)).all()
    subtasks = ctx.db.scalars(perm.visible_tasks_query(ctx.db, ctx.user).where(Task.parent_id == t.id)).all()
    return {
        **_compact(ctx.db, t), "description": redact(t.description), "creator": t.creator.full_name,
        "start_date": t.start_date.isoformat() if t.start_date else None, "source": t.source,
        "allowed_next_statuses": [STATUS_LABELS[s] for s in TRANSITIONS.get(Status(t.status), set())],
        "can_be_submitted": Status(t.status) in SUBMITTABLE,
        "recent_comments": [{"author": c.author.full_name, "kind": c.kind, "body": redact(c.body, 600),
                             "date": c.created_at.date().isoformat()} for c in reversed(comments)],
        "recent_history": [{"actor": e.actor.full_name, "event": e.event_type, "from": e.from_value, "to": e.to_value,
                            "date": e.created_at.date().isoformat()} for e in reversed(events)],
        "subtasks": [_compact(ctx.db, s) for s in subtasks],
    }


class SearchArgs(Args):
    query: str = Field(min_length=2, max_length=100)
    limit: int = Field(default=15, ge=1, le=30)


def search_tasks(ctx: ToolContext, a: SearchArgs) -> dict:
    like = f"%{a.query}%"
    q = perm.visible_tasks_query(ctx.db, ctx.user).where(
        or_(Task.title.ilike(like), Task.description.ilike(like), Task.category.ilike(like)))
    tasks = ctx.db.scalars(q.limit(a.limit)).all()
    return {"count": len(tasks), "tasks": [_compact(ctx.db, t) for t in tasks]}


class DailyArgs(Args):
    user_id: int | None = Field(default=None, description="Optional: a team member (managers only)")


def daily_summary(ctx: ToolContext, a: DailyArgs) -> dict:
    q = perm.visible_tasks_query(ctx.db, ctx.user)
    if a.user_id is not None:
        if not perm.can_view_user(ctx.db, ctx.user, a.user_id):
            raise ToolError("Not accessible.")
        q = q.where(Task.assignee_id == a.user_id)
    elif not ctx.user.is_manager:
        q = q.where(Task.assignee_id == ctx.user.id)
    tasks = ctx.db.scalars(q).all()
    today = date.today()
    open_ = [t for t in tasks if t.status != Status.APPROVED.value]
    out = {
        "today": today.isoformat(),
        "open_count": len(open_),
        "overdue": [_compact(ctx.db, t) for t in open_ if flags(t)["overdue"]],
        "due_today": [_compact(ctx.db, t) for t in open_ if t.due_date == today and t.status != "submitted"],
        "due_soon": [_compact(ctx.db, t) for t in open_ if flags(t)["due_soon"] and t.due_date != today],
        "blocked": [_compact(ctx.db, t) for t in open_ if t.status == Status.BLOCKED.value],
        "awaiting_approval": [_compact(ctx.db, t) for t in open_ if t.status == Status.SUBMITTED.value],
        "in_progress": [_compact(ctx.db, t) for t in open_ if t.status == Status.IN_PROGRESS.value][:15],
        "needs_changes": [_compact(ctx.db, t) for t in open_ if t.status == Status.NEEDS_CHANGES.value],
        "approved_last_7_days": sum(1 for t in tasks if t.completed_at and t.completed_at.date() >= today - timedelta(days=7)),
    }
    return out


class WorkloadArgs(Args):
    days_ahead: int = Field(default=7, ge=1, le=30)


def workload_overview(ctx: ToolContext, a: WorkloadArgs) -> dict:
    today = date.today()
    horizon = today + timedelta(days=a.days_ahead)
    rep = build_report(ctx.db, ctx.user, today - timedelta(days=30), today)
    tasks = ctx.db.scalars(perm.visible_tasks_query(ctx.db, ctx.user)).all()
    conflicts = []
    capacity = 6.0 * max(1, sum(1 for i in range(a.days_ahead) if (today + timedelta(days=i)).weekday() < 5))
    for row in rep["workload"]:
        mine = [t for t in tasks if t.assignee_id == row["user_id"] and t.status not in ("approved", "submitted")]
        upcoming = [t for t in mine if t.due_date and t.due_date <= horizon]
        hours = sum(t.estimated_hours or 0 for t in upcoming)
        by_day: dict[date, list[Task]] = {}
        for t in upcoming:
            by_day.setdefault(t.due_date, []).append(t)
        for d, ts in by_day.items():
            if len(ts) >= 3:
                conflicts.append({"type": "many_due_same_day", "person": row["name"], "date": d.isoformat(),
                                  "task_ids": [t.id for t in ts]})
        if hours > capacity:
            conflicts.append({"type": "estimated_hours_exceed_capacity", "person": row["name"],
                              "estimated_hours": round(hours, 1), "assumed_capacity_hours": capacity,
                              "task_ids": [t.id for t in upcoming]})
        urgent = [t for t in mine if t.priority == "urgent"]
        if len(urgent) >= 2:
            conflicts.append({"type": "multiple_urgent", "person": row["name"], "task_ids": [t.id for t in urgent]})
    return {"horizon_days": a.days_ahead, "workload": [{k: v for k, v in r.items() if not k.endswith("_ids")} for r in rep["workload"]],
            "possible_conflicts": conflicts,
            "note": "Capacity assumes ~6 focused hours per working day; it is a heuristic, not a target."}


class BlockersArgs(Args):
    days: int = Field(default=30, ge=7, le=180)


def recurring_blockers(ctx: ToolContext, a: BlockersArgs) -> dict:
    today = date.today()
    rep = build_report(ctx.db, ctx.user, today - timedelta(days=a.days), today)
    b = rep["blockers"]
    return {"range": rep["range"], "blocked_events": b["events"], "by_category": b["by_category"],
            "recurring_terms": b["recurring_terms"],
            "notes": [{**n, "note": redact(n["note"], 300)} for n in b["notes"]],
            "currently_blocked": rep["status_counts"]["blocked"]["task_ids"]}


class NoArgs(Args):
    pass


def list_people(ctx: ToolContext, a: NoArgs) -> dict:
    ids = perm.visible_user_ids(ctx.db, ctx.user)
    users = ctx.db.scalars(select(User).where(User.id.in_(ids))).all()
    out = [{"id": u.id, "name": u.full_name, "job_title": u.job_title, "role": u.role, "is_me": u.id == ctx.user.id}
           for u in sorted(users, key=lambda u: u.full_name)]
    if ctx.user.manager_id:
        m = ctx.db.get(User, ctx.user.manager_id)
        out.append({"id": m.id, "name": m.full_name, "role": "manager", "is_my_manager": True})
    return {"people": out, "assignable_ids": sorted(perm.assignable_user_ids(ctx.db, ctx.user))}


def review_brief(ctx: ToolContext, a: TaskIdArgs) -> dict:
    t = _task(ctx, a.task_id)
    if not perm.can_review(ctx.db, ctx.user, t):
        raise ToolError("Only the reviewing manager can request a review brief for this task.")
    if t.status != Status.SUBMITTED.value:
        raise ToolError(f"Task #{t.id} is not awaiting approval (status: {STATUS_LABELS[Status(t.status)]}).")
    appr = ctx.db.scalar(select(Approval).where(Approval.task_id == t.id).order_by(Approval.id.desc()))
    prior = ctx.db.scalars(select(Approval).where(Approval.task_id == t.id, Approval.decision == "changes_requested")).all()
    data = get_task(ctx, a)
    data.update({
        "submission_note": redact(appr.submission_note if appr else ""),
        "submitted_at": appr.submitted_at.isoformat() if appr else None,
        "previous_change_requests": [redact(p.decision_comment, 400) for p in prior],
        "reminder": "Provide a neutral summary and review questions only. The manager decides; you cannot approve or reject.",
    })
    return data


# ---------------------------------------------------------------- PROPOSE tools

Prio = Literal["low", "medium", "high", "urgent"]


class ProposeCreateArgs(Args):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=3000)
    priority: Prio = "medium"
    category: str = Field(default="General", min_length=1, max_length=60)
    estimated_hours: float | None = Field(default=None, ge=0, le=500)
    start_date: date | None = None
    due_date: date | None = None
    assignee_id: int | None = None
    parent_id: int | None = None
    rationale: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _d(self):
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("due_date is before start_date")
        return self


def propose_create_task(ctx: ToolContext, a: ProposeCreateArgs) -> dict:
    if a.assignee_id is not None and a.assignee_id not in perm.assignable_user_ids(ctx.db, ctx.user):
        raise ToolError("This user cannot assign tasks to that person. Use list_people to see assignable_ids.")
    if a.parent_id is not None:
        _task(ctx, a.parent_id)
    payload = a.model_dump(mode="json", exclude={"rationale"})
    if not ctx.user.is_manager:
        payload["mode"] = "self" if a.assignee_id == ctx.user.id or a.assignee_id is None else "proposed"
    who = ctx.db.get(User, a.assignee_id).full_name if a.assignee_id else ("me" if not ctx.user.is_manager else "unassigned")
    return _propose(ctx, "create_task", payload, f"Create task “{a.title}” ({a.priority}, due {a.due_date or '—'}, for {who})", a.rationale)


class SubtaskItem(Args):
    title: str = Field(min_length=3, max_length=200)
    estimated_hours: float | None = Field(default=None, ge=0, le=200)
    due_date: date | None = None


class ProposeSubtasksArgs(Args):
    parent_task_id: int
    subtasks: list[SubtaskItem] = Field(min_length=1, max_length=12)
    rationale: str = Field(default="", max_length=1000)


def propose_subtasks(ctx: ToolContext, a: ProposeSubtasksArgs) -> dict:
    parent = _task(ctx, a.parent_task_id)
    if not (perm.can_edit_core_fields(ctx.db, ctx.user, parent) or parent.assignee_id == ctx.user.id):
        raise ToolError("This user cannot add subtasks to that task.")
    payload = {"parent_id": parent.id, "subtasks": [s.model_dump(mode="json") for s in a.subtasks]}
    return _propose(ctx, "create_subtasks", payload, f"Add {len(a.subtasks)} subtasks to #{parent.id} “{parent.title}”", a.rationale)


class Changes(Args):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=3000)
    priority: Prio | None = None
    category: str | None = Field(default=None, max_length=60)
    estimated_hours: float | None = Field(default=None, ge=0, le=500)
    actual_hours: float | None = Field(default=None, ge=0, le=500)
    start_date: date | None = None
    due_date: date | None = None


class ProposeUpdateArgs(Args):
    task_id: int
    changes: Changes | None = None
    new_status: Literal["not_started", "in_progress", "blocked"] | None = None
    status_note: str = Field(default="", max_length=1000)
    rationale: str = Field(default="", max_length=1000)


def propose_update_task(ctx: ToolContext, a: ProposeUpdateArgs) -> dict:
    t = _task(ctx, a.task_id)
    changes = a.changes.model_dump(mode="json", exclude_none=True) if a.changes else {}
    if not changes and not a.new_status:
        raise ToolError("No changes given.")
    core = set(changes) - {"actual_hours"}
    if core and not perm.can_edit_core_fields(ctx.db, ctx.user, t):
        raise ToolError("This user cannot edit those fields on this task (they may only update status/progress).")
    if (a.new_status or "actual_hours" in changes) and not perm.can_update_progress(ctx.db, ctx.user, t):
        raise ToolError("This user cannot update progress on this task.")
    if a.new_status and Status(a.new_status) not in TRANSITIONS.get(Status(t.status), set()):
        raise ToolError(f"Status change from {STATUS_LABELS[Status(t.status)]} to {a.new_status} is not allowed.")
    if a.new_status == "blocked" and len(a.status_note.strip()) < 3:
        raise ToolError("A blocker description (status_note) is required.")
    parts = [f"{k} → {v}" for k, v in changes.items()]
    if a.new_status:
        parts.append(f"status → {STATUS_LABELS[Status(a.new_status)]}")
    payload = {"task_id": t.id, "changes": changes, "new_status": a.new_status, "status_note": a.status_note}
    return _propose(ctx, "update_task", payload, f"Update #{t.id} “{t.title}”: " + "; ".join(parts), a.rationale)


class ProposeAssignArgs(Args):
    task_id: int
    assignee_id: int
    note: str = Field(default="", max_length=500)
    rationale: str = Field(default="", max_length=1000)


def propose_assign_task(ctx: ToolContext, a: ProposeAssignArgs) -> dict:
    t = _task(ctx, a.task_id)
    if not perm.can_assign(ctx.db, ctx.user, t, a.assignee_id):
        raise ToolError("This user cannot assign that task to that person.")
    who = ctx.db.get(User, a.assignee_id).full_name
    verb = "Reassign" if t.assignee_id else "Assign"
    return _propose(ctx, "assign_task", {"task_id": t.id, "assignee_id": a.assignee_id, "note": a.note},
                    f"{verb} #{t.id} “{t.title}” to {who}", a.rationale)


class ProposeCommentArgs(Args):
    task_id: int
    body: str = Field(min_length=1, max_length=3000)
    kind: Literal["comment", "progress", "blocker"] = "progress"


def propose_comment(ctx: ToolContext, a: ProposeCommentArgs) -> dict:
    t = _task(ctx, a.task_id)
    return _propose(ctx, "add_comment", a.model_dump(mode="json"), f"Post a {a.kind} note on #{t.id} “{t.title}”")


class ProposeNotifyArgs(Args):
    recipient_id: int
    task_id: int | None = None
    subject: str = Field(min_length=3, max_length=150)
    message: str = Field(min_length=3, max_length=2000)
    purpose: Literal["reminder", "status_update", "review_summary", "other"] = "reminder"


def propose_notification(ctx: ToolContext, a: ProposeNotifyArgs) -> dict:
    allowed = set(perm.visible_user_ids(ctx.db, ctx.user))
    if ctx.user.manager_id:
        allowed.add(ctx.user.manager_id)
    if a.recipient_id not in allowed:
        raise ToolError("This user can only message themselves, their team, or their own manager.")
    if a.task_id is not None:
        _task(ctx, a.task_id)
    who = ctx.db.get(User, a.recipient_id).full_name
    return _propose(ctx, "send_notification", a.model_dump(mode="json"), f"Send {a.purpose.replace('_', ' ')} to {who}: “{a.subject}”")


# ---------------------------------------------------------------- registry

@dataclass
class ToolSpec:
    name: str
    description: str
    args: type[Args]
    fn: Callable[[ToolContext, Any], dict]
    manager_only: bool = False


TOOLS: dict[str, ToolSpec] = {s.name: s for s in [
    ToolSpec("list_tasks", "List tasks the user can access, with filters. Use scope='team' for a manager's team.", ListTasksArgs, list_tasks),
    ToolSpec("get_task", "Get one task with recent comments, history, subtasks and allowed next statuses.", TaskIdArgs, get_task),
    ToolSpec("search_tasks", "Full-text search over accessible tasks (title, description, category).", SearchArgs, search_tasks),
    ToolSpec("daily_summary", "Today's overview: overdue, due today/soon, blocked, awaiting approval, needs changes.", DailyArgs, daily_summary),
    ToolSpec("workload_overview", "Workload per person plus possible conflicts (many items due same day, hours over capacity, several urgent tasks).", WorkloadArgs, workload_overview),
    ToolSpec("recurring_blockers", "Blocker events over a period, grouped by category and recurring terms.", BlockersArgs, recurring_blockers),
    ToolSpec("list_people", "People the user can see and the IDs they may assign tasks to.", NoArgs, list_people),
    ToolSpec("review_brief", "Managers only: details of a submitted task to write a neutral review summary and questions. Does NOT approve.", TaskIdArgs, review_brief, manager_only=True),
    ToolSpec("propose_create_task", "Propose a new task (draft). The user must confirm before it is created.", ProposeCreateArgs, propose_create_task),
    ToolSpec("propose_subtasks", "Propose subtasks for a large task. The user must confirm.", ProposeSubtasksArgs, propose_subtasks),
    ToolSpec("propose_update_task", "Propose field edits and/or a status change (not_started, in_progress, blocked). The user must confirm. Cannot submit, approve or request changes.", ProposeUpdateArgs, propose_update_task),
    ToolSpec("propose_assign_task", "Managers: propose assigning or reassigning a task. The user must confirm.", ProposeAssignArgs, propose_assign_task, manager_only=True),
    ToolSpec("propose_comment", "Propose a comment or progress note on a task. The user must confirm.", ProposeCommentArgs, propose_comment),
    ToolSpec("propose_notification", "Draft a reminder, status update or review summary to send to a person. Sent only after the user confirms.", ProposeNotifyArgs, propose_notification),
]}


def _inline_refs(schema: dict) -> dict:
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            return {k: walk(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node
    return walk(schema)


def tool_schemas(user: User) -> list[dict]:
    return [{"name": s.name, "description": s.description, "parameters": _inline_refs(s.args.model_json_schema())}
            for s in TOOLS.values() if user.is_manager or not s.manager_only]


def call_tool(ctx: ToolContext, name: str, raw_args: dict) -> dict:
    """Validate arguments, enforce role, run the tool. Errors are returned as data for the model."""
    spec = TOOLS.get(name)
    if spec is None:
        return {"error": f"Unknown tool '{name}'. Available: {', '.join(TOOLS)}"}
    if spec.manager_only and not ctx.user.is_manager:
        return {"error": "This tool is only available to managers."}
    try:
        args = spec.args.model_validate(raw_args or {})
    except ValidationError as exc:
        return {"error": "Invalid arguments", "details": [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()][:8]}
    ctx.tools_used.append(name)
    try:
        result = spec.fn(ctx, args)
    except ToolError as exc:
        result = {"error": str(exc)}
    audit(ctx.db, ctx.user.id, "ai.tool_call", None, None,
          {"tool": name, "args": {k: v for k, v in (raw_args or {}).items() if k not in {"description", "message", "body"}},
           "ok": "error" not in result}, ai_related=True)
    return result
