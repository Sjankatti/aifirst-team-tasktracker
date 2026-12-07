"""Reporting. Every metric carries the task IDs and date range it was computed from.

Workload rows are sorted alphabetically: metrics are context for coaching and planning,
not an employee ranking.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import STATUS_LABELS, Status, Task, TaskEvent, User
from .tasks import flags

STOP = set("""a an the and or but to of in on for with at by from is are was were be been it this that
these those we i you they he she our your their as not no can cant can't could would should will
waiting wait still need needs needed on-hold blocked block blocker task until yet any some get got
have has had do does did into about after before because due""".split())


def _dt_range(start: date, end: date) -> tuple[datetime, datetime]:
    return datetime.combine(start, datetime.min.time()), datetime.combine(end, datetime.max.time())


def build_report(db: Session, viewer: User, start: date, end: date,
                 user_id: int | None = None, category: str | None = None) -> dict:
    q = perm.visible_tasks_query(db, viewer).where(Task.intake_status != "declined")
    if user_id is not None:
        perm.require(perm.can_view_user(db, viewer, user_id), "You cannot view that person's data")
        q = q.where(Task.assignee_id == user_id)
    if category:
        q = q.where(Task.category == category)
    tasks = db.scalars(q).all()
    by_id = {t.id: t for t in tasks}
    s_dt, e_dt = _dt_range(start, end)

    # Snapshot (current state) ------------------------------------------------
    status_counts = {s.value: {"label": STATUS_LABELS[s], "count": 0, "task_ids": []} for s in Status}
    overdue, due_soon = [], []
    for t in tasks:
        status_counts[t.status]["count"] += 1
        status_counts[t.status]["task_ids"].append(t.id)
        f = flags(t)
        if f["overdue"]:
            overdue.append(t.id)
        if f["due_soon"]:
            due_soon.append(t.id)

    completed = [t for t in tasks if t.completed_at and s_dt <= t.completed_at <= e_dt]
    created = [t for t in tasks if s_dt <= t.created_at <= e_dt]

    # Workload per person (alphabetical) --------------------------------------
    people_ids = perm.visible_user_ids(db, viewer) if user_id is None else [user_id]
    with_tasks = {t.assignee_id for t in tasks}
    people = sorted((u for u in db.scalars(select(User).where(User.id.in_(people_ids))).all()
                     if u.deleted_at is None or u.id in with_tasks), key=lambda u: u.full_name.lower())
    workload = []
    for u in people:
        mine = [t for t in tasks if t.assignee_id == u.id]
        open_ = [t for t in mine if t.status != Status.APPROVED.value]
        done = [t for t in completed if t.assignee_id == u.id]
        on_time = [t for t in done if t.due_date and t.completed_at.date() <= t.due_date]
        with_due = [t for t in done if t.due_date]
        both = [t for t in done if t.estimated_hours is not None and t.actual_hours is not None]
        workload.append({
            "user_id": u.id, "name": u.full_name, "job_title": u.job_title,
            "open_count": len(open_), "open_estimated_hours": round(sum(t.estimated_hours or 0 for t in open_), 1),
            "open_task_ids": [t.id for t in open_],
            "completed_count": len(done), "completed_task_ids": [t.id for t in done],
            "completed_with_due_date": len(with_due), "completed_on_time": len(on_time),
            "overdue_count": sum(1 for t in open_ if flags(t)["overdue"]),
            "blocked_count": sum(1 for t in open_ if t.status == Status.BLOCKED.value),
            "estimated_hours_completed": round(sum(t.estimated_hours for t in both), 1),
            "actual_hours_completed": round(sum(t.actual_hours for t in both), 1),
            "effort_sample_size": len(both),
        })

    # Weekly trend -------------------------------------------------------------
    weeks = []
    cursor = start - timedelta(days=start.weekday())
    while cursor <= end:
        w_end = cursor + timedelta(days=6)
        ws, we = _dt_range(max(cursor, start), min(w_end, end))
        weeks.append({
            "week_start": cursor.isoformat(),
            "created": sum(1 for t in tasks if ws <= t.created_at <= we),
            "completed": sum(1 for t in tasks if t.completed_at and ws <= t.completed_at <= we),
        })
        cursor += timedelta(days=7)

    # Recurring blockers ---------------------------------------------------------
    ids = list(by_id)
    blocked_events = db.scalars(select(TaskEvent).where(
        TaskEvent.task_id.in_(ids) if ids else false(), TaskEvent.event_type == "status_changed",
        TaskEvent.to_value == STATUS_LABELS[Status.BLOCKED], TaskEvent.created_at.between(s_dt, e_dt))).all()
    by_cat: dict[str, list[int]] = defaultdict(list)
    words: Counter = Counter()
    word_tasks: dict[str, set[int]] = defaultdict(set)
    notes = []
    for ev in blocked_events:
        t = by_id[ev.task_id]
        by_cat[t.category].append(t.id)
        notes.append({"task_id": t.id, "title": t.title, "note": ev.note, "date": ev.created_at.date().isoformat()})
        for w in set(re.findall(r"[a-zA-Z][a-zA-Z\-]{2,}", (ev.note or "").lower())) - STOP:
            words[w] += 1
            word_tasks[w].add(t.id)
    recurring_terms = [{"term": w, "count": c, "task_ids": sorted(word_tasks[w])} for w, c in words.most_common(10) if c >= 2]

    # Estimated vs actual --------------------------------------------------------
    effort_rows = [{"task_id": t.id, "title": t.title, "assignee": t.assignee.full_name if t.assignee else None,
                    "estimated_hours": t.estimated_hours, "actual_hours": t.actual_hours}
                   for t in completed if t.estimated_hours is not None and t.actual_hours is not None]
    est_total = sum(r["estimated_hours"] for r in effort_rows)
    act_total = sum(r["actual_hours"] for r in effort_rows)

    return {
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "filters": {"user_id": user_id, "category": category},
        "scope_task_count": len(tasks),
        "status_counts": status_counts,
        "overdue": {"count": len(overdue), "task_ids": overdue, "basis": "current state; open tasks past due date"},
        "due_soon": {"count": len(due_soon), "task_ids": due_soon},
        "completed_in_range": {"count": len(completed), "task_ids": [t.id for t in completed],
                               "basis": "tasks approved by a manager within the date range"},
        "created_in_range": {"count": len(created), "task_ids": [t.id for t in created]},
        "workload": workload,
        "trend": weeks,
        "blockers": {
            "events": len(blocked_events),
            "by_category": [{"category": c, "count": len(v), "task_ids": sorted(set(v))}
                            for c, v in sorted(by_cat.items(), key=lambda kv: -len(kv[1]))],
            "recurring_terms": recurring_terms,
            "notes": notes[-25:],
        },
        "effort": {"rows": effort_rows, "estimated_total": round(est_total, 1), "actual_total": round(act_total, 1),
                   "sample_size": len(effort_rows),
                   "ratio": round(act_total / est_total, 2) if est_total else None},
        "notes": [
            "Metrics describe task data only. They do not capture task difficulty, interruptions, or work done outside the tracker.",
            "People are listed alphabetically. Use these numbers to start coaching and planning conversations, not to rank employees.",
        ],
    }
