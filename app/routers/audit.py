from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..models import AuditEvent, User
from ..security import current_user

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(user: User = Depends(current_user), db: Session = Depends(get_db),
               ai_only: bool = False, actor_id: int | None = None, limit: int = Query(default=100, le=500)):
    """Managers see events by themselves and their team; employees see their own events."""
    ids = perm.visible_user_ids(db, user)
    if actor_id is not None and actor_id in ids:
        ids = [actor_id]
    stmt = select(AuditEvent).where(AuditEvent.actor_id.in_(ids))
    if ai_only:
        stmt = stmt.where(AuditEvent.ai_related.is_(True))
    rows = db.scalars(stmt.order_by(AuditEvent.id.desc()).limit(limit)).all()
    return {"events": [{"id": e.id, "actor": e.actor.full_name if e.actor else None, "action": e.action,
                        "entity_type": e.entity_type, "entity_id": e.entity_id, "details": e.details,
                        "ai_related": e.ai_related, "created_at": e.created_at.isoformat() + "Z"} for e in rows]}
