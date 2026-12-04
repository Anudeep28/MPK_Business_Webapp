"""Calls API: phone/WhatsApp call log, transcripts, summaries and outbound calls."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.deps import DbSession, Paging
from app.errors import (
    ExternalServiceError,
    IntegrationNotConfigured,
    NotFoundError,
    ValidationError,
)
from app.models.call import Call
from app.models.contact import Contact
from app.models.enums import CALL_OUTCOME_VALUES, Directions
from app.schemas.call import (
    CallCreate,
    CallRead,
    CallSummaryRequest,
    CallUpdate,
)
from app.schemas.common import Page
from app.schemas.ingest import IngestCallPayload, TranscribeRequest, TranscribeResponse
from app.services import pipeline
from app.services.audit import record_audit
from app.services.messaging.registry import get_voice_provider
from app.services.settings_store import get_str
from app.services.voice.recordings import detect_language, summarize_call, transcribe_call
from app.utils.crud import paginate
from app.utils.jsonable import to_jsonable
from app.utils.text import truncate
from app.utils.time import start_of_today_utc, utcnow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/calls", tags=["Calls"])


# --------------------------------------------------------------------- helpers
def _get_call(db: Session, call_id: int) -> Call:
    call = db.get(Call, call_id)
    if call is None:
        raise NotFoundError(f"Call {call_id} not found")
    return call


def _audit(db: Session, *, call: Call, action: str, after: dict) -> None:
    try:
        record_audit(
            db,
            entity_type="call",
            entity_id=call.id,
            action=action,
            actor="owner",
            after=after,
        )
    except Exception:  # pragma: no cover - audit must never break a write
        logger.warning("Could not write %s audit entry", action, exc_info=True)


def _call_read(db: Session, call: Call) -> CallRead:
    read = CallRead.model_validate(call)
    contact = db.get(Contact, call.contact_id) if call.contact_id else None
    if contact is not None:
        read.contact_name = contact.name
        read.contact_phone = contact.phone_e164 or contact.phone_raw
    return read


def _calls_read(db: Session, calls: list[Call]) -> list[CallRead]:
    if not calls:
        return []
    contact_ids = [call.contact_id for call in calls if call.contact_id]
    contacts = {
        contact.id: contact
        for contact in db.execute(
            select(Contact).where(Contact.id.in_(contact_ids))
        ).scalars().all()
    } if contact_ids else {}
    reads = []
    for call in calls:
        read = CallRead.model_validate(call)
        contact = contacts.get(call.contact_id) if call.contact_id else None
        if contact is not None:
            read.contact_name = contact.name
            read.contact_phone = contact.phone_e164 or contact.phone_raw
        reads.append(read)
    return reads


# ------------------------------------------------------------------------ list
@router.get("", response_model=Page[CallRead])
def list_calls(
    db: DbSession,
    paging: Paging,
    q: str | None = Query(None, description="Search contact, numbers, transcript or summary"),
    direction: str | None = Query(None, description="inbound | outbound"),
    outcome: str | None = Query(None),
    status: str | None = Query(None),
    contact_id: int | None = Query(None),
) -> Page[CallRead]:
    stmt = (
        select(Call)
        .outerjoin(Contact, Call.contact_id == Contact.id)
        .order_by(func.coalesce(Call.started_at, Call.created_at).desc(), Call.id.desc())
    )
    if direction:
        stmt = stmt.where(Call.direction == direction)
    if outcome:
        stmt = stmt.where(Call.outcome == outcome)
    if status:
        stmt = stmt.where(Call.status == status)
    if contact_id is not None:
        stmt = stmt.where(Call.contact_id == contact_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Contact.name.ilike(like),
                Contact.phone_e164.ilike(like),
                Call.from_number.ilike(like),
                Call.to_number.ilike(like),
                Call.transcript.ilike(like),
                Call.summary.ilike(like),
            )
        )
    calls, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[CallRead](
        items=_calls_read(db, list(calls)),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.get("/stats")
def call_stats(db: DbSession) -> dict[str, Any]:
    """Small KPI block for the Calls screen."""
    since = start_of_today_utc()
    total = int(db.execute(select(func.count(Call.id))).scalar_one() or 0)
    today = int(
        db.execute(
            select(func.count(Call.id)).where(
                func.coalesce(Call.started_at, Call.created_at) >= since
            )
        ).scalar_one()
        or 0
    )
    by_direction = {
        str(direction): int(count)
        for direction, count in db.execute(
            select(Call.direction, func.count(Call.id)).group_by(Call.direction)
        ).all()
    }
    by_outcome = {
        str(outcome): int(count)
        for outcome, count in db.execute(
            select(Call.outcome, func.count(Call.id))
            .where(Call.outcome.is_not(None))
            .group_by(Call.outcome)
        ).all()
    }
    answered = int(
        db.execute(
            select(func.count(Call.id)).where(Call.status == "completed")
        ).scalar_one()
        or 0
    )
    average_duration = db.execute(
        select(func.avg(Call.duration_sec)).where(Call.duration_sec.is_not(None))
    ).scalar_one()
    with_recording = int(
        db.execute(
            select(func.count(Call.id)).where(Call.recording_path.is_not(None))
        ).scalar_one()
        or 0
    )
    return {
        "total": total,
        "today": today,
        "answered": answered,
        "with_recording": with_recording,
        "average_duration_sec": round(float(average_duration), 1) if average_duration else 0.0,
        "by_direction": by_direction,
        "by_outcome": by_outcome,
        "voice_provider": get_voice_provider(db),
    }


# ---------------------------------------------------------------------- create
@router.post("", response_model=CallRead)
def create_call(payload: CallCreate, db: DbSession) -> CallRead:
    """Log a manual / simulated call.  Uses the same pipeline as real calls."""
    contact = db.get(Contact, payload.contact_id) if payload.contact_id else None
    from_number = (payload.from_number or "").strip()
    if not from_number and contact is not None:
        from_number = contact.phone_e164 or ""
    if not from_number:
        if payload.to_number and contact is None:
            # An outbound manual log only knows the counterparty number.
            from_number = payload.to_number
        else:
            raise ValidationError("from_number (or a contact_id with a phone) is required")
    ingest = IngestCallPayload(
        provider=payload.provider or "simulator",
        from_number=from_number,
        contact_name=payload.contact_name,
        direction=payload.direction or Directions.INBOUND,
        transcript=payload.transcript,
        recording_path=payload.recording_path,
        duration_sec=payload.duration_sec,
        language=payload.language,
        outcome=payload.outcome or "connected",
        started_at=payload.started_at,
    )
    response = pipeline.handle_inbound_call(db, ingest)
    if response.call_id is None:
        raise ExternalServiceError("The call could not be recorded")
    call = _get_call(db, response.call_id)
    if payload.to_number:
        call.to_number = payload.to_number
    if payload.summary:
        call.summary = payload.summary
    if payload.status:
        call.status = payload.status
    if payload.contact_id and contact is not None:
        call.contact_id = contact.id
    db.flush()
    _audit(
        db,
        call=call,
        action="create_manual",
        after={
            "provider": call.provider,
            "direction": call.direction,
            "outcome": call.outcome,
            "duration_sec": call.duration_sec,
        },
    )
    return _call_read(db, call)


@router.post("/initiate", response_model=CallRead)
def initiate_call(payload: CallCreate, db: DbSession) -> CallRead:
    """Place a real outbound call through Twilio (refuses when not configured)."""
    voice = get_voice_provider(db)
    if voice.get("name") != "twilio" or not voice.get("configured"):
        raise IntegrationNotConfigured(
            "Twilio Voice is not configured, so outbound calls cannot be placed. "
            "Add your Twilio Account SID, Auth Token and voice number in Settings, or "
            "log the call from the Test Console instead."
        )
    public_base = get_str(db, "public_base_url").strip().rstrip("/")
    if not public_base:
        raise IntegrationNotConfigured(
            "Set public_base_url in Settings so Twilio can fetch the voice TwiML webhook, "
            "then try again."
        )
    to_number = (payload.to_number or "").strip()
    contact = db.get(Contact, payload.contact_id) if payload.contact_id else None
    if not to_number and contact is not None:
        to_number = contact.phone_e164 or ""
    if not to_number:
        raise ValidationError("to_number (or a contact_id with a phone) is required")

    from app.services.messaging.twilio import TwilioProvider

    provider = TwilioProvider()
    result = provider.initiate_call(
        db,
        to_number=to_number,
        twiml_url=f"{public_base}/api/webhooks/twilio/voice",
        from_number=(payload.from_number or "").strip() or None,
    )
    if not result.ok:
        raise ExternalServiceError(result.error or "Twilio could not start the call")
    if contact is None:
        contact, _created = pipeline.ensure_contact(
            db, phone=to_number, name=payload.contact_name, channel="voice"
        )
    call = Call(
        contact_id=contact.id,
        provider="twilio",
        provider_call_id=result.external_id,
        direction=Directions.OUTBOUND,
        status="ringing",
        from_number=get_str(db, "twilio_voice_from").strip() or payload.from_number,
        to_number=to_number,
        started_at=utcnow(),
    )
    db.add(call)
    db.flush()
    _audit(
        db,
        call=call,
        action="initiate_outbound",
        after={"to_number": to_number, "provider_call_id": call.provider_call_id},
    )
    return _call_read(db, call)


# -------------------------------------------------------------------- detail
@router.get("/{call_id}", response_model=CallRead)
def get_call(call_id: int, db: DbSession) -> CallRead:
    return _call_read(db, _get_call(db, call_id))


@router.patch("/{call_id}", response_model=CallRead)
def update_call(call_id: int, payload: CallUpdate, db: DbSession) -> CallRead:
    call = _get_call(db, call_id)
    if payload.outcome is not None and payload.outcome not in CALL_OUTCOME_VALUES:
        raise ValidationError(f"Unknown outcome '{payload.outcome}'")
    changed: dict[str, Any] = {}
    if payload.contact_id is not None:
        if db.get(Contact, payload.contact_id) is None:
            raise NotFoundError(f"Contact {payload.contact_id} not found")
        call.contact_id = payload.contact_id
        changed["contact_id"] = payload.contact_id
    for field in ("outcome", "summary", "next_action", "transcript"):
        value = getattr(payload, field)
        if value is not None:
            setattr(call, field, value)
            changed[field] = truncate(value, 300)
    if payload.language is not None:
        call.language = payload.language
        changed["language"] = payload.language
    if call.transcript and not call.language:
        call.language = detect_language(call.transcript)
    db.flush()
    _audit(db, call=call, action="update", after=to_jsonable(changed))
    return _call_read(db, call)


@router.post("/{call_id}/summarize", response_model=CallRead)
def summarize(call_id: int, db: DbSession, payload: CallSummaryRequest | None = None) -> CallRead:
    call = _get_call(db, call_id)
    transcript = (payload.transcript if payload and payload.transcript else call.transcript) or ""
    if not transcript.strip():
        raise ValidationError("This call has no transcript to summarise")
    result = summarize_call(db, call, transcript=transcript)
    if not result.get("ok"):
        raise ValidationError(str(result.get("error") or "Could not summarise the call"))
    if not call.language:
        call.language = detect_language(transcript)
    db.flush()
    _audit(
        db,
        call=call,
        action="summarize",
        after={"provider": result.get("provider"), "summary": truncate(call.summary, 300)},
    )
    return _call_read(db, call)


@router.post("/{call_id}/transcribe", response_model=TranscribeResponse)
def transcribe(
    call_id: int, db: DbSession, payload: TranscribeRequest | None = None
) -> TranscribeResponse:
    call = _get_call(db, call_id)
    if not call.recording_path:
        raise ValidationError("This call has no recording to transcribe")
    result = transcribe_call(db, call, language=payload.language if payload else None)
    if result.ok:
        _audit(
            db,
            call=call,
            action="transcribe",
            after={
                "provider": result.provider,
                "language": result.language,
                "chars": len(result.transcript or ""),
            },
        )
    db.flush()
    return result
