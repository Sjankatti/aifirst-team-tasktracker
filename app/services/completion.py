"""Task completion: progress, checklist and completion evidence (files or links).

Progress shown for a task is:
* 100 % once the manager has approved it;
* otherwise the share of checklist items ticked, when the task has a checklist;
* otherwise the value the assignee last set by hand.

A manager can require evidence (for example a certificate) before the task can be submitted for approval.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import ChecklistItem, Status, Task, TaskAttachment, TaskCompletion, TaskEvent, User, utcnow
from .audit import audit

MAX_FILE_BYTES = 3_500_000          # Vercel caps request bodies at 4.5 MB
MAX_ATTACHMENTS = 15
MAX_CHECKLIST = 50
# extension -> (content type, magic-byte prefixes or None for text)
ALLOWED_TYPES: dict[str, tuple[str, tuple[bytes, ...] | None]] = {
    "pdf": ("application/pdf", (b"%PDF",)),
    "png": ("image/png", (b"\x89PNG",)),
    "jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    "jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    "webp": ("image/webp", (b"RIFF",)),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", (b"PK\x03\x04",)),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", (b"PK\x03\x04",)),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", (b"PK\x03\x04",)),
    "txt": ("text/plain", None),
    "csv": ("text/csv", None),
    "md": ("text/markdown", None),
}


def _row(db: Session, task: Task) -> TaskCompletion:
    row = db.get(TaskCompletion, task.id)
    if row is None:
        row = TaskCompletion(task_id=task.id, progress_pct=0, evidence_required=False, completion_note="")
        db.add(row)
    return row


def _event(db: Session, task: Task, actor: User, etype: str, frm=None, to=None, note=None) -> None:
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, event_type=etype, from_value=frm, to_value=to, note=note))
    task.updated_at = utcnow()


def can_work_on(db: Session, user: User, task: Task) -> bool:
    """Assignee (or the manager of the task) may update progress, checklist and evidence."""
    if task.intake_status == "declined" or task.status == Status.APPROVED.value:
        return False
    return perm.can_update_progress(db, user, task) or perm.is_manager_of_task(db, user, task)


def effective_progress(task: Task, manual: int, done: int, total: int) -> tuple[int, str]:
    if task.status == Status.APPROVED.value:
        return 100, "approved"
    if total:
        return round(done * 100 / total), "checklist"
    return max(0, min(100, manual or 0)), "manual"


def bulk_progress(db: Session, tasks: list[Task]) -> dict[int, dict]:
    """Progress, checklist counts and evidence counts for many tasks in three queries."""
    ids = [t.id for t in tasks]
    if not ids:
        return {}
    comp = {c.task_id: c for c in db.scalars(select(TaskCompletion).where(TaskCompletion.task_id.in_(ids)))}
    checks = {tid: (int(total), int(done or 0)) for tid, total, done in db.execute(
        select(ChecklistItem.task_id, func.count(ChecklistItem.id),
               func.sum(case((ChecklistItem.done.is_(True), 1), else_=0)))
        .where(ChecklistItem.task_id.in_(ids)).group_by(ChecklistItem.task_id))}
    evidence = dict(db.execute(select(TaskAttachment.task_id, func.count(TaskAttachment.id))
                               .where(TaskAttachment.task_id.in_(ids)).group_by(TaskAttachment.task_id)).all())
    out = {}
    for t in tasks:
        c = comp.get(t.id)
        total, done = checks.get(t.id, (0, 0))
        pct, source = effective_progress(t, c.progress_pct if c else 0, done, total)
        out[t.id] = {"progress_pct": pct, "progress_source": source, "checklist_total": total, "checklist_done": done,
                     "evidence_count": int(evidence.get(t.id, 0)), "evidence_required": bool(c and c.evidence_required)}
    return out


def state(db: Session, viewer: User, task: Task) -> dict:
    c = db.get(TaskCompletion, task.id)
    items = db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task.id)
                       .order_by(ChecklistItem.position, ChecklistItem.id)).all()
    atts = db.scalars(select(TaskAttachment).where(TaskAttachment.task_id == task.id).order_by(TaskAttachment.id)).all()
    done = sum(1 for i in items if i.done)
    pct, source = effective_progress(task, c.progress_pct if c else 0, done, len(items))
    editable = can_work_on(db, viewer, task)
    is_mgr = perm.is_manager_of_task(db, viewer, task)
    names = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(
        {i.done_by_id for i in items if i.done_by_id} | {a.uploader_id for a in atts} | ({c.updated_by_id} if c and c.updated_by_id else set()))))}
    return {
        "task_id": task.id, "progress_pct": pct, "progress_source": source,
        "manual_progress_pct": c.progress_pct if c else 0,
        "evidence_required": bool(c and c.evidence_required), "completion_note": c.completion_note if c else "",
        "updated_by": names.get(c.updated_by_id) if c else None,
        "updated_at": c.updated_at.isoformat() + "Z" if c and c.updated_at else None,
        "checklist": [{"id": i.id, "text": i.text, "done": i.done, "done_by": names.get(i.done_by_id),
                       "done_at": i.done_at.isoformat() + "Z" if i.done_at else None} for i in items],
        "attachments": [{"id": a.id, "kind": a.kind, "filename": a.filename, "content_type": a.content_type,
                         "size_bytes": a.size_bytes, "url": a.url, "note": a.note, "uploader": names.get(a.uploader_id),
                         "created_at": a.created_at.isoformat() + "Z",
                         "can_delete": editable and (a.uploader_id == viewer.id or is_mgr)} for a in atts],
        "evidence_missing": bool(c and c.evidence_required and not atts),
        "can": {"edit": editable, "set_requirement": is_mgr and task.status != Status.APPROVED.value,
                "manual_progress": editable and not items},
        "limits": {"max_file_bytes": MAX_FILE_BYTES, "allowed_extensions": sorted(ALLOWED_TYPES)},
    }


# ---------------------------------------------------------------- progress & requirement

def update(db: Session, actor: User, task: Task, progress_pct: int | None, completion_note: str | None,
           evidence_required: bool | None) -> None:
    row = _row(db, task)
    if evidence_required is not None and evidence_required != row.evidence_required:
        perm.require(perm.is_manager_of_task(db, actor, task), "Only the manager can change the evidence requirement")
        row.evidence_required = evidence_required
        _event(db, task, actor, "evidence_rule", None, "required" if evidence_required else "not required")
    if progress_pct is not None or completion_note is not None:
        perm.require(can_work_on(db, actor, task), "You can't update progress on this task")
        if progress_pct is not None and progress_pct != row.progress_pct:
            if db.scalar(select(func.count(ChecklistItem.id)).where(ChecklistItem.task_id == task.id)):
                raise HTTPException(409, "This task has a checklist, so progress follows the ticked items.")
            _event(db, task, actor, "progress", f"{row.progress_pct}%", f"{progress_pct}%")
            row.progress_pct = progress_pct
        if completion_note is not None:
            row.completion_note = completion_note.strip()
    row.updated_by_id = actor.id
    audit(db, actor.id, "task.completion_update", "task", task.id,
          {"progress_pct": progress_pct, "evidence_required": evidence_required})
    db.commit()


def check_ready_to_submit(db: Session, task: Task) -> None:
    """Called by the submit service: blocks submission while required evidence is missing."""
    c = db.get(TaskCompletion, task.id)
    if c and c.evidence_required and not db.scalar(
            select(func.count(TaskAttachment.id)).where(TaskAttachment.task_id == task.id)):
        raise HTTPException(409, "Add the completion evidence first (for example the certificate file or a link to it). "
                                 "Your manager has made evidence required for this task.")


# ---------------------------------------------------------------- checklist

def add_item(db: Session, actor: User, task: Task, text: str) -> None:
    perm.require(can_work_on(db, actor, task), "You can't edit the checklist of this task")
    n = db.scalar(select(func.count(ChecklistItem.id)).where(ChecklistItem.task_id == task.id)) or 0
    if n >= MAX_CHECKLIST:
        raise HTTPException(409, f"A checklist can have at most {MAX_CHECKLIST} items")
    db.add(ChecklistItem(task_id=task.id, text=text.strip(), position=n, created_by_id=actor.id))
    _event(db, task, actor, "checklist", None, None, f"Added: {text.strip()[:150]}")
    db.commit()


def _item(db: Session, task: Task, item_id: int) -> ChecklistItem:
    item = db.get(ChecklistItem, item_id)
    if not item or item.task_id != task.id:
        raise HTTPException(404, "Checklist item not found")
    return item


def edit_item(db: Session, actor: User, task: Task, item_id: int, done: bool | None, text: str | None) -> None:
    perm.require(can_work_on(db, actor, task), "You can't edit the checklist of this task")
    item = _item(db, task, item_id)
    if text is not None and text.strip() and text.strip() != item.text:
        item.text = text.strip()
    if done is not None and done != item.done:
        item.done, item.done_by_id, item.done_at = done, actor.id if done else None, utcnow() if done else None
        _event(db, task, actor, "checklist", None, None, f"{'Ticked' if done else 'Unticked'}: {item.text[:150]}")
    db.commit()


def delete_item(db: Session, actor: User, task: Task, item_id: int) -> None:
    perm.require(can_work_on(db, actor, task), "You can't edit the checklist of this task")
    item = _item(db, task, item_id)
    _event(db, task, actor, "checklist", None, None, f"Removed: {item.text[:150]}")
    db.delete(item)
    db.commit()


# ---------------------------------------------------------------- evidence

_SAFE_NAME = re.compile(r"[^A-Za-z0-9 ._()\-]+")


def safe_filename(name: str) -> str:
    name = _SAFE_NAME.sub("_", (name or "").replace("\\", "/").split("/")[-1]).strip(" .")
    return (name or "file")[:150]


def _attachment_count(db: Session, task: Task) -> int:
    return db.scalar(select(func.count(TaskAttachment.id)).where(TaskAttachment.task_id == task.id)) or 0


def add_file(db: Session, actor: User, task: Task, filename: str, data: bytes, note: str = "") -> TaskAttachment:
    perm.require(can_work_on(db, actor, task), "You can't add evidence to this task")
    name = safe_filename(filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_TYPES:
        raise HTTPException(415, f"That file type isn't accepted. Use one of: {', '.join(sorted(ALLOWED_TYPES))}")
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, f"The file is too large (limit {MAX_FILE_BYTES // 1_000_000:.1f} MB)")
    ctype, magic = ALLOWED_TYPES[ext]
    if magic and not data.startswith(magic):
        raise HTTPException(415, f"The file content doesn't look like a .{ext} file")
    if magic is None:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(415, "Text files must be UTF-8")
    if _attachment_count(db, task) >= MAX_ATTACHMENTS:
        raise HTTPException(409, f"A task can have at most {MAX_ATTACHMENTS} evidence items")
    att = TaskAttachment(task_id=task.id, uploader_id=actor.id, kind="file", filename=name, content_type=ctype,
                         size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), data=data, note=note.strip()[:300])
    db.add(att)
    _event(db, task, actor, "evidence_added", None, name)
    audit(db, actor.id, "task.evidence_add", "task", task.id, {"filename": name, "bytes": len(data)})
    db.commit()
    return att


def add_link(db: Session, actor: User, task: Task, url: str, note: str = "") -> TaskAttachment:
    perm.require(can_work_on(db, actor, task), "You can't add evidence to this task")
    url = url.strip()
    p = urlparse(url)
    if p.scheme not in {"http", "https"} or not p.netloc:
        raise HTTPException(422, "Enter a full link starting with https://")
    if _attachment_count(db, task) >= MAX_ATTACHMENTS:
        raise HTTPException(409, f"A task can have at most {MAX_ATTACHMENTS} evidence items")
    att = TaskAttachment(task_id=task.id, uploader_id=actor.id, kind="link", filename=p.netloc[:200], url=url[:1000],
                         content_type="text/uri-list", note=note.strip()[:300])
    db.add(att)
    _event(db, task, actor, "evidence_added", None, p.netloc[:200])
    audit(db, actor.id, "task.evidence_add", "task", task.id, {"link_host": p.netloc[:200]})
    db.commit()
    return att


def get_attachment(db: Session, task: Task, att_id: int) -> TaskAttachment:
    att = db.get(TaskAttachment, att_id)
    if not att or att.task_id != task.id:
        raise HTTPException(404, "Evidence not found")
    return att


def delete_attachment(db: Session, actor: User, task: Task, att_id: int) -> None:
    att = get_attachment(db, task, att_id)
    perm.require(can_work_on(db, actor, task) and (att.uploader_id == actor.id or perm.is_manager_of_task(db, actor, task)),
                 "You can't remove this evidence")
    _event(db, task, actor, "evidence_removed", att.filename, None)
    audit(db, actor.id, "task.evidence_remove", "task", task.id, {"filename": att.filename})
    db.delete(att)
    db.commit()
