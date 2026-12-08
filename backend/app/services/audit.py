"""Audit-Log: sicherheitsrelevante und fachliche Aktionen protokollieren."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from ..models import AuditLog, User


def audit(
    db: Session,
    action: str,
    *,
    user: User | None = None,
    company_id: uuid.UUID | None = None,
    entity_type: str = "",
    entity_id: str | uuid.UUID = "",
    details: dict | None = None,
    ip: str = "",
) -> None:
    db.add(
        AuditLog(
            company_id=company_id if company_id is not None else (user.company_id if user else None),
            user_id=user.id if user else None,
            user_email=user.email if user else "",
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id else "",
            details=details or {},
            ip=ip,
        )
    )
