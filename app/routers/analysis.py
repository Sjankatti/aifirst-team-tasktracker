"""Task and team analysis API."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import ConfigDict
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..schemas import NoNulModel
from ..models import User
from ..security import current_user
from ..csvutil import safe_row
from ..services import analysis, person_analysis
from ..services.audit import audit

router = APIRouter(prefix="/api", tags=["analysis"])


class NarrativeIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["auto", "builtin", "local", "cloud"] = "auto"


@router.get("/tasks/{task_id}/analysis")
def task_analysis(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return analysis.task_analysis(db, user, perm.get_visible_task(db, user, task_id))


@router.post("/tasks/{task_id}/analysis/ai")
def task_narrative(task_id: int, data: NarrativeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return analysis.narrative(db, user, perm.get_visible_task(db, user, task_id), data.mode)


def _range(start: date | None, end: date | None, default_days: int = 30) -> tuple[date, date]:
    end = end or date.today()
    start = start or end - timedelta(days=default_days - 1)
    if start > end:
        raise HTTPException(422, "The start date must be on or before the end date")
    if (end - start).days > 366:
        raise HTTPException(422, "Choose a range of one year or less")
    return start, end


@router.get("/analysis")
def team_analysis(user: User = Depends(current_user), db: Session = Depends(get_db),
                  start: date | None = None, end: date | None = None, user_id: int | None = Query(default=None)):
    start, end = _range(start, end)
    return analysis.team_analysis(db, user, start, end, user_id)


# ---------------------------------------------------------------- detailed analysis of one person

@router.get("/analysis/people/{person_id}")
def person_detail(person_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                  start: date | None = None, end: date | None = None):
    """Workload, delivery, estimates, reviews, blockers, time log, weekly trend and per-task detail for one person.
    Employees can open their own; managers can open anyone in their team."""
    start, end = _range(start, end, 90)
    return person_analysis.person_analysis(db, user, person_id, start, end)


@router.post("/analysis/people/{person_id}/ai")
def person_detail_ai(person_id: int, data: NarrativeIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                     start: date | None = None, end: date | None = None):
    start, end = _range(start, end, 90)
    out = person_analysis.person_narrative(db, user, person_id, start, end, data.mode)
    audit(db, user.id, "analysis.person_ai", "user", person_id, {"provider": out["provider"]}, ai_related=True)
    db.commit()
    return out


@router.get("/analysis/people/{person_id}/export.csv")
def person_detail_csv(person_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                      start: date | None = None, end: date | None = None):
    start, end = _range(start, end, 90)
    a = person_analysis.person_analysis(db, user, person_id, start, end)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(safe_row([f"{a['person']['full_name']}: tasks {a['range']['start']} to {a['range']['end']}"]))
    for row in person_analysis.to_csv_rows(a):
        w.writerow(safe_row(row))
    audit(db, user.id, "analysis.person_export", "user", person_id, {"range": a["range"]})
    db.commit()
    name = "".join(ch if ch.isalnum() else "_" for ch in a["person"]["full_name"])[:40] or "person"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="analysis_{name}_{start}_{end}.csv"'})
