"""Änderungsverlauf (wer, wann, was) für Legende und später Messprotokoll.

Autosave erzeugt viele kleine Speichervorgänge. Aufeinanderfolgende Änderungen desselben Nutzers an
derselben Zeile innerhalb von ``MERGE_WINDOW`` werden zu einem Eintrag zusammengefasst (der ursprüngliche
alte Wert bleibt erhalten, der neue Wert wird fortgeschrieben).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ChangeLog, User

MERGE_WINDOW = timedelta(minutes=5)


def _plain(v):
    if hasattr(v, "value"):
        return v.value
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def log_change(
    db: Session,
    *,
    company_id: uuid.UUID,
    distribution_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID | str | None,
    action: str,
    user: User | None,
    label: str = "",
    changes: dict | None = None,
) -> None:
    changes = {k: [_plain(a), _plain(b)] for k, (a, b) in (changes or {}).items()}
    eid = str(entity_id or "")
    if action == "update":
        if not changes:
            return
        last = db.scalar(
            select(ChangeLog)
            .where(ChangeLog.distribution_id == distribution_id)
            .order_by(ChangeLog.id.desc())
            .limit(1)
        )
        now = datetime.now(timezone.utc)
        if (
            last is not None
            and last.action == "update"
            and last.entity_type == entity_type
            and last.entity_id == eid
            and last.user_id == (user.id if user else None)
            and last.created_at is not None
            and now - last.created_at < MERGE_WINDOW
        ):
            merged = dict(last.changes or {})
            for k, (old, new) in changes.items():
                merged[k] = [merged[k][0] if k in merged else old, new]
            # Felder, die wieder auf den Ausgangswert zurückgesetzt wurden, entfallen
            merged = {k: v for k, v in merged.items() if v[0] != v[1]}
            last.changes = merged
            last.entity_label = label or last.entity_label
            last.created_at = now
            if not merged:
                db.delete(last)
            return
    db.add(
        ChangeLog(
            company_id=company_id,
            distribution_id=distribution_id,
            entity_type=entity_type,
            entity_id=eid,
            entity_label=label[:200],
            action=action,
            changes=changes,
            user_id=user.id if user else None,
            user_email=user.email if user else "",
        )
    )
