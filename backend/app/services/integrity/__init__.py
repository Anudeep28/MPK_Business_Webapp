"""Integrity validation + the review-queue bridge (data-engineering module).

Public interface (docs/BUILD_CONTRACT.md §4.7):

* :class:`Finding` - one validation problem.
* :func:`check_property`, :func:`check_requirement`, :func:`check_contact` - rules.
* :func:`record_findings` - persist findings as deduplicated ``ReviewItem`` rows.
* :func:`resolve_review_item` / :func:`reopen_review_item` - queue lifecycle helpers.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import NotFoundError, ValidationError
from app.models import ReviewItem
from app.services.audit import record_audit
from app.services.integrity.rules import (
    RULE_LABELS,
    Finding,
    check_contact,
    check_property,
    check_requirement,
)
from app.utils.jsonable import to_jsonable
from app.utils.time import utcnow

__all__ = [
    "Finding",
    "RULE_LABELS",
    "check_contact",
    "check_property",
    "check_requirement",
    "record_findings",
    "reopen_review_item",
    "resolve_review_item",
]


def _open_integrity_items(db: Session, entity_type: str, entity_id: int) -> list[ReviewItem]:
    return list(
        db.execute(
            select(ReviewItem).where(
                ReviewItem.kind == "integrity",
                ReviewItem.status == "open",
                ReviewItem.entity_type == entity_type,
                ReviewItem.entity_id == entity_id,
            )
        )
        .scalars()
        .all()
    )


def record_findings(
    db: Session,
    entity_type: str,
    entity_id: int,
    findings: list[Finding],
    *,
    actor: str = "system",
) -> list[ReviewItem]:
    """Create review items for findings, skipping rules already open on the entity.

    Deduplicating on ``(kind, entity_type, entity_id, rule)`` keeps repeated scans
    from flooding the review queue with the same problem.
    """
    if not findings:
        return []
    existing = _open_integrity_items(db, entity_type, entity_id)
    known_rules = {
        str((item.payload or {}).get("rule") or "")
        for item in existing
    }
    created: list[ReviewItem] = []
    for finding in findings:
        rule = finding.rule or "unknown"
        if rule in known_rules:
            continue
        known_rules.add(rule)
        item = ReviewItem(
            kind="integrity",
            severity=(
                finding.severity
                if finding.severity in {"low", "medium", "high"}
                else "medium"
            ),
            status="open",
            title=RULE_LABELS.get(rule, rule.replace("_", " ").capitalize())[:240],
            detail=finding.message,
            entity_type=entity_type,
            entity_id=entity_id,
            payload={
                "rule": rule,
                "field": finding.field,
                "suggested_value": to_jsonable(finding.suggested_value),
                "actor": actor,
            },
        )
        db.add(item)
        created.append(item)
    if created:
        db.flush()
    return created


def resolve_review_item(
    db: Session,
    item_id: int,
    *,
    action: str = "resolve",
    note: str | None = None,
    resolution: dict[str, Any] | None = None,
    actor: str = "owner",
) -> ReviewItem:
    """Mark a review item resolved/dismissed and write an audit entry."""
    if action not in {"resolve", "dismiss"}:
        raise ValidationError("action must be 'resolve' or 'dismiss'")
    item = db.get(ReviewItem, item_id)
    if item is None:
        raise NotFoundError(f"Review item {item_id} not found")
    before = {"status": item.status, "resolution": item.resolution}
    item.status = "resolved" if action == "resolve" else "dismissed"
    combined = dict(item.resolution or {})
    if resolution:
        combined.update(to_jsonable(resolution))
    if note:
        combined["note"] = note
    item.resolution = combined or None
    item.resolved_by = actor
    item.resolved_at = utcnow()
    db.flush()
    record_audit(
        db,
        entity_type="review_item",
        entity_id=item.id,
        action=action,
        before=before,
        after={"status": item.status, "resolution": item.resolution},
        actor=actor,
        note=note,
    )
    db.flush()
    return item


def reopen_review_item(db: Session, item_id: int, *, actor: str = "owner") -> ReviewItem:
    """Put a resolved/dismissed item back into the open queue."""
    item = db.get(ReviewItem, item_id)
    if item is None:
        raise NotFoundError(f"Review item {item_id} not found")
    before = {"status": item.status, "resolution": item.resolution}
    item.status = "open"
    item.resolved_by = None
    item.resolved_at = None
    db.flush()
    record_audit(
        db,
        entity_type="review_item",
        entity_id=item.id,
        action="reopen",
        before=before,
        after={"status": item.status},
        actor=actor,
    )
    db.flush()
    return item
