"""Test Console (simulator) API — the no-API-key way to exercise the pipeline.

Everything here is local-only: messages/calls are ingested through the real
pipeline and the active provider normally resolves to ``simulator``, so nothing
is sent externally.  The reset endpoint is deliberately guarded by the
``demo_mode`` setting so it can never wipe real business data.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import delete, func, or_, select

from app.api.media import save_bytes, save_upload
from app.config import settings
from app.deps import DbSession
from app.errors import ForbiddenError, ValidationError
from app.models.call import Call
from app.models.contact import Contact
from app.models.conversation import Conversation, Message, ReplyDraft
from app.models.enums import Channels
from app.models.extraction import Extraction
from app.models.property import Property
from app.models.quality import ReviewItem
from app.models.requirement import Requirement
from app.schemas.common import OkResponse
from app.schemas.ingest import (
    IngestAudioPayload,
    IngestCallPayload,
    IngestResponse,
    IngestTextPayload,
    SimulatorCallRequest,
    SimulatorTextRequest,
)
from app.services import media_library, pipeline
from app.services.audit import record_audit
from app.services.settings_store import get_bool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/simulator", tags=["Test console"])


def require_simulator() -> None:
    if not settings.allow_simulator:
        raise ForbiddenError(
            "The Test Console is disabled (MPK_ALLOW_SIMULATOR=false). "
            "Enable it to simulate messages and calls."
        )


#: Realistic Pune WhatsApp messages for one-click demos (en / hi / mr).
_SAMPLES_RAW: list[dict[str, Any]] = [
    {
        "id": "sale-baner-3bhk",
        "label": "Property offer - 3 BHK Baner",
        "language": "en",
        "from_number": "+919823011223",
        "contact_name": "Ramesh Patil",
        "channel": "whatsapp",
        "text": (
            "Available for sale: 3 BHK flat in Baner, 1450 sqft, 7th floor, "
            "1.85 Cr negotiable, RERA registered. Photo and site visit possible tomorrow."
        ),
    },
    {
        "id": "requirement-kothrud-hi",
        "label": "Requirement - 2 BHK Kothrud (Hindi)",
        "language": "hi",
        "from_number": "+919876543210",
        "contact_name": "Amit Sharma",
        "channel": "whatsapp",
        "text": (
            "मुझे Kothrud में 2 BHK फ्लैट खरीदना है, बजट 75 लाख तक, "
            "immediate possession चाहिए। धन्यवाद।"
        ),
    },
    {
        "id": "requirement-hinjawadi-mr",
        "label": "Requirement - 2 BHK Hinjawadi rent (Marathi)",
        "language": "mr",
        "from_number": "+919765432101",
        "contact_name": "Sneha Deshmukh",
        "channel": "whatsapp",
        "text": (
            "मला Hinjawadi मध्ये 2 BHK भाड्याने हवे आहे, भाडे 25 हजार पर्यंत, "
            "पुढील महिन्यापासून. फर्निश्ड असल्यास चांगले."
        ),
    },
    {
        "id": "rent-viman-nagar",
        "label": "Rent offer - 2 BHK Viman Nagar",
        "language": "en",
        "from_number": "+919812345678",
        "contact_name": "Farhan Shaikh",
        "channel": "whatsapp",
        "text": (
            "2 BHK semi-furnished flat on rent in Viman Nagar, 1100 sqft, "
            "32,000 per month, deposit 1.5 lakh, available now. Brokerage 1 month."
        ),
    },
    {
        "id": "land-saswad",
        "label": "Land offer - agricultural land Saswad",
        "language": "en",
        "from_number": "+919899001122",
        "contact_name": "Suresh Jadhav",
        "channel": "whatsapp",
        "text": (
            "5 acre agricultural land for sale near Saswad, road touch, "
            "85 lakh per acre, survey number 123/2, clear title. Broker: Suresh Jadhav."
        ),
    },
    {
        "id": "plot-wagholi-mr",
        "label": "Land offer - plot Wagholi (Marathi)",
        "language": "mr",
        "from_number": "+919822334455",
        "contact_name": "Ganesh Kale",
        "channel": "whatsapp",
        "text": (
            "Wagholi येथे 3 गुंठे प्लॉट विक्रीसाठी आहे, 45 लाख, क्लिअर टायटल. "
            "NA मंजुरी आहे. संपर्क करा."
        ),
    },
    {
        "id": "rent-pimpri-hi",
        "label": "Requirement - 1 BHK Pimpri rent (Hindi)",
        "language": "hi",
        "from_number": "+919833445566",
        "contact_name": "Priya Verma",
        "channel": "whatsapp",
        "text": "मुझे Pimpri में 1 BHK किराये पर चाहिए, 15 हजार तक, फर्निश्ड होना चाहिए।",
    },
    {
        "id": "villa-koregaon-park",
        "label": "Broker offer - 4 BHK villa Koregaon Park",
        "language": "en",
        "from_number": "+919988776655",
        "contact_name": "Deepak Broker",
        "channel": "whatsapp",
        "text": (
            "Broker here. I have a 4 BHK villa in Koregaon Park, 3800 sqft, "
            "8.5 Cr fully furnished, private pool. Serious buyers only, photos on WhatsApp."
        ),
    },
]


#: Public sample shape: ``title`` is what the Test Console chips render.
SAMPLES: list[dict[str, Any]] = [
    {**sample, "title": sample["label"]} for sample in _SAMPLES_RAW
]


@router.get("/samples")
def simulator_samples() -> list[dict[str, Any]]:
    """Ready-to-send Pune WhatsApp messages covering the main intents."""
    return SAMPLES


@router.post("/message", response_model=IngestResponse)
def simulate_message(payload: SimulatorTextRequest, db: DbSession) -> IngestResponse:
    """Feed a text message through the full inbound pipeline."""
    ingest = IngestTextPayload(
        provider=payload.provider or "simulator",
        external_message_id=f"sim-in-{uuid.uuid4().hex[:16]}",
        from_number=payload.from_number,
        contact_name=payload.contact_name,
        text=payload.text,
        timestamp=payload.timestamp,
        channel=payload.channel or Channels.WHATSAPP,
    )
    response = pipeline.handle_inbound_text(db, ingest)
    # Commit before returning so an immediate follow-up (e.g. the user opens the
    # Inbox, or sends a photo next) sees this contact/message/contact.
    db.commit()
    return response


@router.post("/audio", response_model=None)
def simulate_audio(
    db: DbSession,
    file: UploadFile = File(...),
    from_number: str = Form("+919876543210"),
    contact_name: str | None = Form(None),
    transcript_hint: str | None = Form(None),
    duration_sec: float | None = Form(None),
) -> dict[str, Any]:
    """Upload a voice note; the transcript hint stands in for real STT.

    ``IngestResponse`` has no transcript field, so the pipeline result is
    returned as a JSON object extended with ``transcript`` / ``transcript_language``
    / ``media_path`` (documented API extension; the shared schema is not edited).
    """
    mime = (file.content_type or "audio/ogg").lower()
    if not mime.startswith("audio") and mime not in {"application/octet-stream"}:
        raise ValidationError("Please upload an audio file (ogg, mp3, m4a or wav)")
    path, stored_mime, _size = save_upload(file, subdir="inbound")
    ingest = IngestAudioPayload(
        provider="simulator",
        external_message_id=f"sim-in-audio-{uuid.uuid4().hex[:16]}",
        from_number=from_number,
        contact_name=contact_name,
        media_path=path,
        mime_type=stored_mime,
        duration_sec=duration_sec,
        transcript_override=(transcript_hint or "").strip() or None,
        channel=Channels.WHATSAPP,
    )
    response = pipeline.handle_inbound_audio(db, ingest)
    data = response.model_dump(mode="json")
    message = db.get(Message, response.message_id) if response.message_id else None
    data["transcript"] = message.transcript if message is not None else None
    data["transcript_language"] = message.transcript_language if message is not None else None
    data["media_path"] = message.media_path if message is not None else path
    db.commit()
    return data


@router.post("/photo", response_model=None)
def simulate_photo(
    db: DbSession,
    file: UploadFile = File(...),
    from_number: str = Form("+919876543210"),
    contact_name: str | None = Form(None),
    caption: str | None = Form(None),
) -> dict[str, Any]:
    """Upload a photo like a WhatsApp image message (caption optional).

    A caption that describes a property runs through the normal extraction
    pipeline; the photo is then saved to the property automatically.  With no
    caption the photo waits in the Inbox and can be saved to a property from
    the gallery's "Add from Inbox" picker or the message's "Save to property".
    """
    limit = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if not data:
        raise ValidationError("The photo is empty.")
    if len(data) > limit:
        raise ValidationError(f"File is larger than {settings.max_upload_mb} MB.")
    mime, kind, ext = media_library.sniff_media(data)
    if kind != "photo":
        raise ValidationError("Please upload a JPG, PNG, WebP or GIF photo.")
    path, size = save_bytes(
        data, filename=f"sim-photo{ext}", subdir="inbound"
    )
    payload = IngestTextPayload(
        provider="simulator",
        external_message_id=f"sim-in-photo-{uuid.uuid4().hex[:16]}",
        from_number=(from_number or "").strip() or "+919876543210",
        contact_name=(contact_name or "").strip() or None,
        text=(caption or "").strip(),
        channel=Channels.WHATSAPP,
    )
    response = pipeline.handle_inbound_text(db, payload)
    message = db.get(Message, response.message_id) if response.message_id else None
    if message is not None:
        message.kind = "image"
        message.media_path = path
        message.media_mime = mime
        message.media_size = size
        message.media_original_name = file.filename or f"photo{ext}"
        conversation = db.get(Conversation, message.conversation_id)
        if conversation is not None and not (message.body or "").strip():
            conversation.last_message_preview = "Photo"
        db.flush()
        try:
            media_library.auto_attach_inbound_media(db, message)
        except Exception:  # pragma: no cover - best-effort linking
            logger.warning("Auto-attaching simulated photo failed", exc_info=True)
    result = response.model_dump(mode="json")
    result["media_path"] = path
    result["media_url"] = f"/media/{path}"
    result["media_kind"] = "image"
    if message is not None:
        result["property_attachments"] = [
            item.model_dump(mode="json")
            for item in media_library.attachments_map(db, [message.id]).get(message.id, [])
        ]
    db.commit()
    return result


@router.post("/call", response_model=IngestResponse)
def simulate_call(payload: SimulatorCallRequest, db: DbSession) -> IngestResponse:
    """Feed a (transcribed) call through the call pipeline."""
    ingest = IngestCallPayload(
        provider="simulator",
        external_call_id=f"sim-call-{uuid.uuid4().hex[:16]}",
        from_number=payload.from_number,
        contact_name=payload.contact_name,
        direction=payload.direction,
        transcript=payload.transcript,
        duration_sec=payload.duration_sec,
        language=payload.language,
        outcome=payload.outcome,
    )
    response = pipeline.handle_inbound_call(db, ingest)
    db.commit()
    return response


# ------------------------------------------------------------------- demo reset
def _ids(db, column, conditions: list) -> list[int]:
    """Select integer ids for an OR-combined condition list ('' when empty)."""
    if not conditions:
        return []
    rows = db.execute(select(column).where(or_(*conditions))).scalars().all()
    return [int(row) for row in rows]


def _delete_ids(db, model, ids: list[int]) -> int:
    if not ids:
        return 0
    statement = delete(model).where(model.id.in_(ids)).execution_options(
        synchronize_session=False
    )
    return int(db.execute(statement).rowcount or 0)


def _delete_or(db, model, conditions: list) -> int:
    if not conditions:
        return 0
    statement = delete(model).where(or_(*conditions)).execution_options(
        synchronize_session=False
    )
    return int(db.execute(statement).rowcount or 0)


def _contact_reference_count(db, contact_id: int) -> int:
    checks = (
        select(func.count(Message.id)).where(Message.contact_id == contact_id),
        select(func.count(Call.id)).where(Call.contact_id == contact_id),
        select(func.count(Conversation.id)).where(Conversation.contact_id == contact_id),
        select(func.count(Property.id)).where(Property.source_contact_id == contact_id),
        select(func.count(Requirement.id)).where(Requirement.contact_id == contact_id),
        select(func.count(Requirement.id)).where(Requirement.source_contact_id == contact_id),
    )
    return sum(int(db.execute(check).scalar_one() or 0) for check in checks)


@router.post("/reset", response_model=OkResponse)
def reset_demo_data(db: DbSession) -> OkResponse:
    """Remove data created through the simulator provider (guarded by demo_mode).

    Only rows created by the simulator provider are touched: real Meta/Twilio
    messages, calls, properties and requirements are never deleted.  Contacts
    that are left with no references at all are removed too.
    """
    if not get_bool(db, "demo_mode", settings.seed_demo_data):
        raise ForbiddenError(
            "Demo reset is only available when demo_mode is enabled. "
            "Turn it on in Settings before resetting the demo data."
        )

    message_ids = _ids(db, Message.id, [Message.provider == "simulator"])
    call_ids = _ids(db, Call.id, [Call.provider == "simulator"])
    conversation_ids = {
        int(row)
        for row in db.execute(
            select(Message.conversation_id).where(Message.provider == "simulator")
        ).scalars().all()
    }
    conversation_ids.update(
        int(row)
        for row in db.execute(
            select(Call.conversation_id).where(
                Call.provider == "simulator", Call.conversation_id.is_not(None)
            )
        ).scalars().all()
    )
    extraction_conditions: list = []
    if message_ids:
        extraction_conditions.append(Extraction.message_id.in_(message_ids))
    if call_ids:
        extraction_conditions.append(Extraction.call_id.in_(call_ids))
    extraction_ids = _ids(db, Extraction.id, extraction_conditions)
    # Rows created by applying a simulator extraction (messages *and* simulated
    # calls) are demo data even when their source_channel is "voice"/"whatsapp".
    applied_property_ids = select(Extraction.applied_property_id).where(
        Extraction.id.in_(extraction_ids), Extraction.applied_property_id.is_not(None)
    )
    applied_requirement_ids = select(Extraction.applied_requirement_id).where(
        Extraction.id.in_(extraction_ids), Extraction.applied_requirement_id.is_not(None)
    )
    property_conditions: list = [Property.source_channel == "simulator"]
    if message_ids:
        property_conditions.append(Property.source_message_id.in_(message_ids))
    if extraction_ids:
        property_conditions.append(Property.id.in_(applied_property_ids))
    property_ids = _ids(db, Property.id, property_conditions)
    requirement_conditions: list = [Requirement.source_channel == "simulator"]
    if message_ids:
        requirement_conditions.append(Requirement.source_message_id.in_(message_ids))
    if extraction_ids:
        requirement_conditions.append(Requirement.id.in_(applied_requirement_ids))
    requirement_ids = _ids(db, Requirement.id, requirement_conditions)
    touched_contact_ids = {
        int(row)
        for row in db.execute(
            select(Message.contact_id).where(
                Message.provider == "simulator", Message.contact_id.is_not(None)
            )
        ).scalars().all()
    }
    touched_contact_ids.update(
        int(row)
        for row in db.execute(
            select(Call.contact_id).where(
                Call.provider == "simulator", Call.contact_id.is_not(None)
            )
        ).scalars().all()
    )

    counts: dict[str, int] = {
        "messages": len(message_ids),
        "calls": len(call_ids),
        "properties": len(property_ids),
        "requirements": len(requirement_ids),
        "drafts": 0,
        "conversations": 0,
        "contacts": 0,
    }

    draft_conditions: list = []
    if message_ids:
        draft_conditions.append(ReplyDraft.in_reply_to_message_id.in_(message_ids))
    if conversation_ids:
        draft_conditions.append(ReplyDraft.conversation_id.in_(conversation_ids))
    counts["drafts"] = _delete_or(db, ReplyDraft, draft_conditions)

    review_conditions: list = []
    if extraction_ids:
        review_conditions.append(ReviewItem.source_extraction_id.in_(extraction_ids))
    if message_ids:
        review_conditions.append(
            (ReviewItem.entity_type == "message") & ReviewItem.entity_id.in_(message_ids)
        )
    if property_ids:
        review_conditions.append(
            (ReviewItem.entity_type == "property") & ReviewItem.entity_id.in_(property_ids)
        )
    if requirement_ids:
        review_conditions.append(
            (ReviewItem.entity_type == "requirement")
            & ReviewItem.entity_id.in_(requirement_ids)
        )
    if call_ids:
        review_conditions.append(
            (ReviewItem.entity_type == "call") & ReviewItem.entity_id.in_(call_ids)
        )
    _delete_or(db, ReviewItem, review_conditions)

    _delete_ids(db, Extraction, extraction_ids)
    _delete_ids(db, Message, message_ids)
    _delete_ids(db, Call, call_ids)

    for conversation_id in conversation_ids:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            continue
        remaining_messages = int(
            db.execute(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation_id
                )
            ).scalar_one()
            or 0
        )
        remaining_calls = int(
            db.execute(
                select(func.count(Call.id)).where(Call.conversation_id == conversation_id)
            ).scalar_one()
            or 0
        )
        if not remaining_messages and not remaining_calls:
            db.delete(conversation)
            counts["conversations"] += 1
    media_library.cleanup_property_media_for_reset(
        db, property_ids=property_ids, message_ids=message_ids
    )
    _delete_ids(db, Property, property_ids)
    _delete_ids(db, Requirement, requirement_ids)
    # Flush so the conversation/entity deletions above are visible to the
    # reference checks below (otherwise orphan contacts survive the reset).
    db.flush()

    for contact_id in touched_contact_ids:
        if _contact_reference_count(db, contact_id) == 0:
            contact = db.get(Contact, contact_id)
            if contact is not None:
                db.delete(contact)
                counts["contacts"] += 1

    db.flush()
    try:
        record_audit(
            db,
            entity_type="demo_data",
            entity_id=None,
            action="reset",
            actor="owner",
            after=counts,
        )
    except Exception:  # pragma: no cover
        logger.warning("Could not audit demo reset", exc_info=True)
    summary = ", ".join(f"{value} {name}" for name, value in counts.items())
    return OkResponse(ok=True, message=f"Demo data reset: {summary} removed")
