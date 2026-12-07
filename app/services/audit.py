from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models import AuditEvent


def audit(db: Session, actor_id: int | None, action: str, entity_type: str | None = None,
          entity_id: int | None = None, details: dict[str, Any] | None = None,
          ai_related: bool = False, ip: str | None = None) -> AuditEvent:
    ev = AuditEvent(actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id,
                    details=details or {}, ai_related=ai_related, ip=ip)
    db.add(ev)
    return ev
