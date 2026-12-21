from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..csvutil import safe_row
from ..db import get_db
from ..models import PerformanceSummary, Task, User
from ..schemas import SummarySaveIn
from ..security import current_user, require_manager
from ..services.audit import audit
from ..services.reports import build_report
from ..services.tasks import serialize

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _range(start: date | None, end: date | None) -> tuple[date, date]:
    end = end or date.today()
    start = start or end - timedelta(days=29)
    if start > end:
        raise HTTPException(422, "Start date must be before end date")
    if (end - start).days > 366:
        raise HTTPException(422, "Date range is limited to one year")
    return start, end


@router.get("")
def report(user: User = Depends(current_user), db: Session = Depends(get_db),
           start: date | None = None, end: date | None = None, user_id: int | None = None, category: str | None = None):
    s, e = _range(start, end)
    if not user.is_manager:
        user_id = user.id  # employees only ever see their own metrics
    return build_report(db, user, s, e, user_id, category)


@router.get("/tasks")
def tasks_by_ids(ids: list[int] = Query(default=[]), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Drill-down: the underlying tasks behind a metric (permission-filtered)."""
    if len(ids) > 500:
        raise HTTPException(422, "Too many ids")
    rows = db.scalars(perm.visible_tasks_query(db, user).where(Task.id.in_(ids or [-1]))).all()
    return {"tasks": [serialize(db, t, user) for t in rows]}


@router.get("/export.csv")
def export_csv(user: User = Depends(current_user), db: Session = Depends(get_db),
               start: date | None = None, end: date | None = None, user_id: int | None = None):
    s, e = _range(start, end)
    if not user.is_manager:
        user_id = user.id
    rep = build_report(db, user, s, e, user_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(safe_row([f"Range {rep['range']['start']} to {rep['range']['end']}"]))
    w.writerow(["Name", "Open tasks", "Open est. hours", "Completed in range", "Completed with due date",
                "Completed on time", "Overdue now", "Blocked now", "Est. hours (completed)", "Actual hours (completed)"])
    for r in rep["workload"]:
        w.writerow(safe_row([r["name"], r["open_count"], r["open_estimated_hours"], r["completed_count"], r["completed_with_due_date"],
                    r["completed_on_time"], r["overdue_count"], r["blocked_count"], r["estimated_hours_completed"],
                    r["actual_hours_completed"]]))  # safe_row: formula-injection guard
    buf.seek(0)
    audit(db, user.id, "report.export", details={"range": rep["range"], "user_id": user_id})
    db.commit()
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="workload_{s}_{e}.csv"'})


@router.post("/summaries", status_code=201)
def save_summary(data: SummarySaveIn, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    perm.require(data.user_id in perm.team_ids(db, manager), "You can only save summaries for your team")
    s, e = _range(data.start, data.end)
    rep = build_report(db, manager, s, e, data.user_id)
    row = rep["workload"][0] if rep["workload"] else {}
    ids = sorted(set(row.get("open_task_ids", []) + row.get("completed_task_ids", [])))
    ps = PerformanceSummary(subject_user_id=data.user_id, period_start=s, period_end=e, created_by_id=manager.id,
                            metrics={k: v for k, v in row.items() if not k.endswith("_ids")}, task_ids=ids, note=data.note)
    db.add(ps)
    db.flush()
    audit(db, manager.id, "summary.create", "performance_summary", ps.id, {"subject": data.user_id})
    db.commit()
    return {"id": ps.id}


@router.get("/summaries")
def list_summaries(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = perm.visible_user_ids(db, user)
    rows = db.scalars(select(PerformanceSummary).where(PerformanceSummary.subject_user_id.in_(ids))
                      .order_by(PerformanceSummary.id.desc()).limit(50)).all()
    return {"summaries": [{"id": r.id, "subject": r.subject.full_name, "period_start": r.period_start.isoformat(),
                           "period_end": r.period_end.isoformat(), "metrics": r.metrics, "task_ids": r.task_ids,
                           "note": r.note, "created_at": r.created_at.isoformat() + "Z"} for r in rows]}
