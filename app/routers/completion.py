"""Task completion API: progress, checklist and evidence."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from .. import permissions as perm
from ..db import get_db
from ..schemas import NoNulModel
from ..models import TaskAttachment, User
from ..security import current_user
from ..services import completion as C

router = APIRouter(prefix="/api/tasks", tags=["completion"])


class CompletionIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    progress_pct: int | None = Field(default=None, ge=0, le=100)
    completion_note: str | None = Field(default=None, max_length=2000)
    evidence_required: bool | None = None


class ChecklistIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=300)


class ChecklistPatch(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    done: bool | None = None
    text: str | None = Field(default=None, min_length=1, max_length=300)


class LinkIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=1000)
    note: str = Field(default="", max_length=300)


@router.get("/{task_id}/completion")
def get_completion(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return C.state(db, user, perm.get_visible_task(db, user, task_id))


@router.put("/{task_id}/completion")
def put_completion(task_id: int, data: CompletionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    C.update(db, user, task, data.progress_pct, data.completion_note, data.evidence_required)
    return C.state(db, user, task)


@router.post("/{task_id}/checklist", status_code=201)
def add_checklist(task_id: int, data: ChecklistIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    C.add_item(db, user, task, data.text)
    return C.state(db, user, task)


@router.patch("/{task_id}/checklist/{item_id}")
def patch_checklist(task_id: int, item_id: int, data: ChecklistPatch, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    C.edit_item(db, user, task, item_id, data.done, data.text)
    return C.state(db, user, task)


@router.delete("/{task_id}/checklist/{item_id}")
def delete_checklist(task_id: int, item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    C.delete_item(db, user, task, item_id)
    return C.state(db, user, task)


@router.post("/{task_id}/attachments", status_code=201)
async def upload_attachment(task_id: int, request: Request, filename: str = Query(min_length=1, max_length=200),
                            note: str = Query(default="", max_length=300),
                            user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Upload one evidence file. The request body is the raw file (no multipart encoding)."""
    task = perm.get_visible_task(db, user, task_id)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > C.MAX_FILE_BYTES:
        raise HTTPException(413, f"The file is too large (limit {C.MAX_FILE_BYTES / 1_000_000:.1f} MB)")
    data = await request.body()
    C.add_file(db, user, task, filename, data, note)
    return C.state(db, user, task)


@router.post("/{task_id}/links", status_code=201)
def add_link(task_id: int, data: LinkIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    C.add_link(db, user, task, data.url, data.note)
    return C.state(db, user, task)


@router.delete("/{task_id}/attachments/{att_id}")
def delete_attachment(task_id: int, att_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    C.delete_attachment(db, user, task, att_id)
    return C.state(db, user, task)


@router.get("/{task_id}/attachments/{att_id}/download")
def download_attachment(task_id: int, att_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = perm.get_visible_task(db, user, task_id)
    att = db.scalar(select(TaskAttachment).options(undefer(TaskAttachment.data))
                    .where(TaskAttachment.id == att_id, TaskAttachment.task_id == task.id))
    if not att or att.kind != "file" or att.data is None:
        raise HTTPException(404, "File not found")
    # Always a download (never rendered inline), so an uploaded file cannot run in the app's origin.
    return Response(content=att.data, media_type=att.content_type, headers={
        "Content-Disposition": f"attachment; filename=\"{att.filename.encode('ascii', 'replace').decode()}\"; "
                               f"filename*=UTF-8''{quote(att.filename)}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
