"""Executes an AI proposal *after* the user explicitly confirms it.

The payload is re-validated and the change goes through the normal task services, which
enforce permissions again using the confirming user's identity.
"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import AIProposal, Status, User, utcnow
from ..schemas import AssignIn, CommentIn, StatusChange, TaskCreate, TaskUpdate
from ..services import tasks as svc
from ..services.audit import audit
from ..services.notify import notify
from . import tools as T

EDITABLE = {"create_task": T.ProposeCreateArgs, "send_notification": T.ProposeNotifyArgs,
            "add_comment": T.ProposeCommentArgs}


def _err(msg: str):
    raise HTTPException(422, msg)


def execute(db: Session, user: User, p: AIProposal, edited_payload: dict | None = None) -> dict:
    if p.user_id != user.id:
        raise HTTPException(404, "Proposal not found")
    if p.status != "pending":
        raise HTTPException(409, f"This proposal is already {p.status}")
    payload = dict(p.payload)
    if edited_payload:
        if p.kind not in EDITABLE:
            _err("This kind of proposal cannot be edited; discard it and ask again.")
        try:
            merged = {**{k: v for k, v in payload.items() if k != "mode"}, **edited_payload}
            payload = EDITABLE[p.kind].model_validate(merged).model_dump(mode="json", exclude={"rationale"} if p.kind == "create_task" else set())
            if "mode" in p.payload:
                payload["mode"] = p.payload["mode"]
        except ValidationError as exc:
            _err("; ".join(e["msg"] for e in exc.errors()[:5]))
    try:
        result = _dispatch(db, user, p.kind, payload)
    except HTTPException as exc:
        db.rollback()
        p = db.get(AIProposal, p.id)
        p.status, p.decided_at, p.result = "failed", utcnow(), {"error": str(exc.detail)}
        audit(db, user.id, "ai.proposal.failed", "ai_proposal", p.id, {"kind": p.kind, "error": str(exc.detail)}, ai_related=True)
        db.commit()
        raise
    p.status, p.decided_at, p.result = "confirmed", utcnow(), result
    if edited_payload:
        p.payload = payload
    audit(db, user.id, "ai.proposal.confirmed", "ai_proposal", p.id,
          {"kind": p.kind, "edited": bool(edited_payload), "result": result}, ai_related=True)
    db.commit()
    return result


def discard(db: Session, user: User, p: AIProposal) -> None:
    if p.user_id != user.id:
        raise HTTPException(404, "Proposal not found")
    if p.status != "pending":
        raise HTTPException(409, f"This proposal is already {p.status}")
    p.status, p.decided_at = "discarded", utcnow()
    audit(db, user.id, "ai.proposal.discarded", "ai_proposal", p.id, {"kind": p.kind}, ai_related=True)
    db.commit()


def _dispatch(db: Session, user: User, kind: str, pl: dict) -> dict:
    try:
        if kind == "create_task":
            data = TaskCreate.model_validate({k: v for k, v in pl.items() if k in TaskCreate.model_fields})
            t = svc.create_task(db, user, data, via_ai=True)
            return {"task_id": t.id}
        if kind == "create_subtasks":
            parent = perm.get_visible_task(db, user, pl["parent_id"])
            ids = []
            for s in pl["subtasks"]:
                data = TaskCreate(title=s["title"], estimated_hours=s.get("estimated_hours"), due_date=s.get("due_date"),
                                  parent_id=parent.id, category=parent.category, priority=parent.priority,
                                  assignee_id=parent.assignee_id if user.is_manager else None,
                                  mode="self" if not user.is_manager and parent.assignee_id == user.id else "auto")
                ids.append(svc.create_task(db, user, data, via_ai=True).id)
            return {"task_ids": ids}
        if kind == "update_task":
            t = perm.get_visible_task(db, user, pl["task_id"])
            if pl.get("changes"):
                svc.update_task(db, user, t, TaskUpdate.model_validate(pl["changes"]), via_ai=True)
            if pl.get("new_status"):
                svc.change_status(db, user, t, StatusChange(status=Status(pl["new_status"]), note=pl.get("status_note", "")), via_ai=True)
            return {"task_id": t.id}
        if kind == "assign_task":
            t = perm.get_visible_task(db, user, pl["task_id"])
            svc.assign(db, user, t, AssignIn(assignee_id=pl["assignee_id"], note=pl.get("note", "")), via_ai=True)
            return {"task_id": t.id}
        if kind == "add_comment":
            t = perm.get_visible_task(db, user, pl["task_id"])
            c = svc.add_comment(db, user, t, CommentIn(body=pl["body"], kind=pl.get("kind", "progress")), via_ai=True)
            return {"task_id": t.id, "comment_id": c.id}
        if kind == "send_notification":
            allowed = set(perm.visible_user_ids(db, user)) | ({user.manager_id} if user.manager_id else set())
            perm.require(pl["recipient_id"] in allowed, "You cannot message that person")
            if pl.get("task_id"):
                perm.get_visible_task(db, user, pl["task_id"])
            recipient = db.get(User, pl["recipient_id"])
            n = notify(db, recipient, "message", pl["subject"], f"From {user.full_name}: {pl['message']}",
                       f"msg:{user.id}:{recipient.id}:{utcnow().isoformat()}", pl.get("task_id"))
            db.commit()
            return {"notification_id": n.id if n else None, "recipient": recipient.full_name}
    except ValidationError as exc:
        _err("; ".join(e["msg"] for e in exc.errors()[:5]))
    _err(f"Unknown proposal kind {kind}")
