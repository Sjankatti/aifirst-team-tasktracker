"""Task and team analysis API."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ConfigDict
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..schemas import NoNulModel
from ..models import User
from ..security import current_user
from ..services import analysis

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


@router.get("/analysis")
def team_analysis(user: User = Depends(current_user), db: Session = Depends(get_db),
                  start: date | None = None, end: date | None = None, user_id: int | None = Query(default=None)):
    end = end or date.today()
    start = start or end - timedelta(days=29)
    if start > end:
        raise HTTPException(422, "The start date must be on or before the end date")
    if (end - start).days > 366:
        raise HTTPException(422, "Choose a range of one year or less")
    return analysis.team_analysis(db, user, start, end, user_id)
