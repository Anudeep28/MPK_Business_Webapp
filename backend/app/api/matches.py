"""Match endpoints: list with filters, PATCH status/note, share.

Matches are produced by ``app.services.matching``; this router only reads and
updates their workflow state.  It never sends WhatsApp messages: sharing marks
the match and, when a reply draft is requested, records that instruction in the
owner note for the Inbox to pick up.
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.deps import DbSession, Paging
from app.errors import NotFoundError, ValidationError
from app.models import Match, Requirement
from app.models.enums import MATCH_STATUS_VALUES
from app.schemas.common import Page
from app.schemas.requirement import MatchRead, MatchUpdate
from app.services import matching, settings_store
from app.services.audit import record_audit
from app.utils.crud import paginate
from app.utils.jsonable import model_to_dict
from app.utils.time import utcnow

router = APIRouter(prefix="/matches", tags=["Matches"])


class MatchShareRequest(BaseModel):
    """Optional body for ``POST /matches/{id}/share``."""

    note: str | None = Field(None, max_length=400)
    create_reply_draft: bool = False
    channel: str | None = Field(None, max_length=20)


def _get_match(db: DbSession, match_id: int) -> Match:
    match = db.get(Match, match_id)
    if match is None:
        raise NotFoundError(f"Match {match_id} not found")
    return match


def _read(db: DbSession, match: Match) -> MatchRead:
    return matching.match_to_read(db, match)


@router.get("", response_model=Page[MatchRead])
def list_matches(
    db: DbSession,
    paging: Paging,
    status: str | None = Query(None, description="suggested|shared|interested|rejected|visited"),
    min_score: float | None = Query(None, ge=0, le=100),
    property_id: int | None = Query(None),
    requirement_id: int | None = Query(None),
    contact_id: int | None = Query(None),
):
    """List stored matches, highest score first."""
    stmt = select(Match)
    if status:
        normalised = status.strip().lower()
        if normalised not in MATCH_STATUS_VALUES:
            raise ValidationError(f"Unknown match status: {status}")
        stmt = stmt.where(Match.status == normalised)
    effective_min = (
        settings_store.get_float(db, "match_min_score", 55.0)
        if min_score is None
        else float(min_score)
    )
    if effective_min > 0:
        stmt = stmt.where(Match.score >= effective_min)
    if property_id is not None:
        stmt = stmt.where(Match.property_id == property_id)
    if requirement_id is not None:
        stmt = stmt.where(Match.requirement_id == requirement_id)
    if contact_id is not None:
        stmt = stmt.join(Requirement, Match.requirement_id == Requirement.id).where(
            Requirement.contact_id == contact_id
        )
    stmt = stmt.order_by(Match.score.desc(), Match.id.desc())
    rows, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[MatchRead](
        items=[_read(db, match) for match in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.patch("/{match_id}", response_model=MatchRead)
def update_match(match_id: int, payload: MatchUpdate, db: DbSession) -> MatchRead:
    """Update the workflow status / owner note of a match."""
    match = _get_match(db, match_id)
    before = model_to_dict(match)
    data = payload.model_dump(exclude_unset=True)
    if "status" in data and data["status"] is not None:
        status = str(data["status"]).strip().lower()
        if status not in MATCH_STATUS_VALUES:
            raise ValidationError(
                f"Unknown match status: {data['status']}. "
                f"Allowed: {', '.join(MATCH_STATUS_VALUES)}"
            )
        match.status = status
        if status == "shared" and match.shared_at is None:
            match.shared_at = utcnow()
    if "owner_note" in data:
        match.owner_note = data["owner_note"]
    match.updated_at = utcnow()
    db.flush()
    record_audit(
        db,
        entity_type="match",
        entity_id=match.id,
        action="update",
        before=before,
        after=model_to_dict(match),
        actor="owner",
    )
    return _read(db, match)


@router.post("/{match_id}/share", response_model=MatchRead)
def share_match(
    match_id: int,
    db: DbSession,
    payload: MatchShareRequest | None = None,
) -> MatchRead:
    """Mark a match as shared. Does not send any message by itself.

    When ``create_reply_draft`` is requested the share note records that a reply
    draft still has to be created in the Inbox (the messaging module owns sending).
    """
    match = _get_match(db, match_id)
    payload = payload or MatchShareRequest()
    before = model_to_dict(match)
    match.status = "shared"
    match.shared_at = utcnow()
    match.updated_at = utcnow()
    note_parts: list[str] = []
    if payload.note:
        note_parts.append(payload.note.strip())
    if payload.create_reply_draft:
        channel = (payload.channel or "whatsapp").strip()
        note_parts.append(
            f"Reply draft requested via {channel}; create and send it from the Inbox "
            "(this endpoint does not send messages)."
        )
    if note_parts:
        combined = " | ".join(note_parts)
        match.owner_note = (
            combined[:400] if not match.owner_note else f"{match.owner_note} | {combined}"[:400]
        )
    db.flush()
    record_audit(
        db,
        entity_type="match",
        entity_id=match.id,
        action="share",
        before=before,
        after=model_to_dict(match),
        actor="owner",
        note=payload.note,
    )
    return _read(db, match)
