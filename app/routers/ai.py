from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from ..db import Session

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
    return run_chat(db, user, data.message, data.conversation_id, data.context_task_id)


@router.get("/conversations/{cid}")
def conversation(cid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    msgs = db.find(AIMessage, {"conversation_id": cid, "user_id": user.id}, sort=[("_id", 1)])
    props = db.find(AIProposal, {"conversation_id": cid, "user_id": user.id}, sort=[("_id", 1)])
    return {"messages": [{"role": m.role, "content": m.content, "created_at": m.created_at.isoformat() + "Z"} for m in msgs],
            "proposals": [proposal_out(p) for p in props]}


@router.get("/proposals")
def list_proposals(user: User = Depends(current_user), db: Session = Depends(get_db), status: str = "pending"):
    rows = db.find(AIProposal, {"user_id": user.id, "status": status}, sort=[("_id", -1)], limit=50)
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
