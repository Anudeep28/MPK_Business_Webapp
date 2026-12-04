"""Audit trail helper: every meaningful data change is recorded."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.ops import AuditLog
from app.utils.jsonable import to_jsonable


def record_audit(
    session: Session,
    *,
    entity_type: str,
    entity_id: int | None,
    action: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    actor: str = "owner",
    note: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
        before=to_jsonable(before) if before is not None else None,
        after=to_jsonable(after) if after is not None else None,
        note=note,
    )
    session.add(entry)
    return entry


def assign_property_code(session: Session, property_id: int) -> str:
    """Human friendly reference assigned once the row has an id."""
    return f"MPK-P-{property_id:05d}"
