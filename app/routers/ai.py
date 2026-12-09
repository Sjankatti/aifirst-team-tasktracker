from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import proposals
from ..ai.agent import proposal_out, run_chat
from ..config import settings
from ..db import get_db
from ..models import AIMessage, AIProposal, User
from ..schemas import ChatIn
from ..security import current_user

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status")
def status(user: User = Depends(current_user)):
    return {"provider": settings.llm_provider if settings.llm_enabled else "builtin",
            "model": settings.llm_model or None, "llm_enabled": settings.llm_enabled}


@router.post("/chat")
def chat(data: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return run_chat(db, user, data.message, data.conversation_id, data.context_task_id, data.mode)


@router.get("/conversations/{cid}")
def conversation(cid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    msgs = db.scalars(select(AIMessage).where(AIMessage.conversation_id == cid, AIMessage.user_id == user.id)
                      .order_by(AIMessage.id)).all()
    props = db.scalars(select(AIProposal).where(AIProposal.conversation_id == cid, AIProposal.user_id == user.id)).all()
    return {"messages": [{"role": m.role, "content": m.content, "created_at": m.created_at.isoformat() + "Z"} for m in msgs],
            "proposals": [proposal_out(p) for p in props]}


@router.get("/proposals")
def list_proposals(user: User = Depends(current_user), db: Session = Depends(get_db), status: str = "pending"):
    rows = db.scalars(select(AIProposal).where(AIProposal.user_id == user.id, AIProposal.status == status)
                      .order_by(AIProposal.id.desc()).limit(50)).all()
    return {"proposals": [proposal_out(p) for p in rows]}


def _own(db: Session, user: User, pid: int) -> AIProposal:
    p = db.get(AIProposal, pid)
    if not p or p.user_id != user.id:
        raise HTTPException(404, "Proposal not found")
    return p


@router.post("/proposals/{pid}/confirm")
def confirm(pid: int, payload: dict | None = Body(default=None, embed=True),
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _own(db, user, pid)
    result = proposals.execute(db, user, p, payload)
    return {"proposal": proposal_out(db.get(AIProposal, pid)), "result": result}


@router.post("/proposals/{pid}/discard")
def discard(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _own(db, user, pid)
    proposals.discard(db, user, p)
    return {"proposal": proposal_out(p)}
