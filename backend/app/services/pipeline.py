"""Inbound message / call orchestration.

This is the single place where a WhatsApp message, a voice note or a phone call
becomes clean business data:

    contact -> conversation -> message/call -> (STT) -> extraction -> apply
    -> reply draft (optional) -> conversation counters -> audit -> response

Every stage is individually guarded: one failing stage records a warning /
``message.error`` and the pipeline still returns a useful :class:`IngestResponse`.
Webhooks and the simulator therefore never 500 because of one bad message, and
optional modules owned by other agents (NLP, extraction, replies, catalog) are
imported lazily so the app boots while those are still landing.
"""

from __future__ import annotations

import logging
import mimetypes
import re
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.call import Call
from app.models.contact import Contact, Locality
from app.models.conversation import Conversation, Message, ReplyDraft
from app.models.enums import (
    Channels,
    Directions,
    MessageKinds,
    MessageStatus,
    ReplyStatus,
)
from app.models.extraction import Extraction
from app.models.property import Property
from app.models.requirement import Requirement
from app.schemas.extraction import ExtractionPayload
from app.schemas.ingest import (
    IngestAudioPayload,
    IngestCallPayload,
    IngestResponse,
    IngestTextPayload,
)
from app.services.audit import record_audit
from app.services.messaging.base import optional_import
from app.services.settings_store import business_name, get_bool, get_float, get_json
from app.services.voice import recordings as voice_recordings
from app.services.voice.recordings import detect_language, transcribe_call, transcribe_file
from app.utils.jsonable import to_jsonable
from app.utils.text import truncate
from app.utils.time import utcnow

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------- helpers
def _normalize_phone(raw: str | None) -> str | None:
    """E.164 phone via ``services.nlp`` with a local fallback."""
    if not raw:
        return None
    nlp = optional_import("app.services.nlp")
    if nlp is not None and hasattr(nlp, "normalize_phone"):
        try:
            return nlp.normalize_phone(raw)
        except Exception:  # pragma: no cover - defensive
            logger.debug("nlp.normalize_phone failed", exc_info=True)
    return _fallback_normalize_phone(raw)


def _fallback_normalize_phone(raw: str) -> str | None:
    text = str(raw).strip()
    digits = re.sub(r"[^\d]", "", text)
    if not digits:
        return None
    if text.startswith("+"):
        return f"+{digits}"
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    return f"+{digits}" if len(digits) > 10 else f"+91{digits}"


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    nlp = optional_import("app.services.nlp")
    if nlp is not None and hasattr(nlp, "clean_message_text"):
        try:
            return str(nlp.clean_message_text(raw) or "").strip()
        except Exception:  # pragma: no cover - defensive
            logger.debug("nlp.clean_message_text failed", exc_info=True)
    return " ".join(str(raw).split())


def _external_id(provider: str | None, direction: str) -> str:
    return f"{provider or 'local'}-{direction[:3]}-{uuid.uuid4().hex[:20]}"


def _mark_error(message: Message | None, text: str) -> None:
    if message is not None:
        message.error = truncate(text, 400)


# --------------------------------------------------------------- contact thread
def ensure_contact(
    db: Session,
    *,
    phone: str | None,
    name: str | None = None,
    channel: str | None = None,
    whatsapp_id: str | None = None,
) -> tuple[Contact, bool]:
    """Find or create the contact (catalog when available, safe fallback otherwise)."""
    catalog = optional_import("app.services.catalog")
    if catalog is not None and hasattr(catalog, "upsert_contact"):
        try:
            contact, created = catalog.upsert_contact(
                db, phone=phone, name=name, channel=channel, whatsapp_id=whatsapp_id
            )
            now = utcnow()
            if phone and not contact.phone_e164:
                contact.phone_e164 = phone
            if not contact.phone_raw and phone:
                contact.phone_raw = phone
            contact.last_seen_at = now
            if contact.first_seen_at is None:
                contact.first_seen_at = now
            db.flush()
            return contact, bool(created)
        except Exception:  # pragma: no cover - catalog module is the normal path
            logger.warning("catalog.upsert_contact failed; using built-in fallback", exc_info=True)
    return _fallback_upsert_contact(
        db, phone=phone, name=name, channel=channel, whatsapp_id=whatsapp_id
    )


def _fallback_upsert_contact(
    db: Session,
    *,
    phone: str | None,
    name: str | None,
    channel: str | None,
    whatsapp_id: str | None,
) -> tuple[Contact, bool]:
    now = utcnow()
    contact: Contact | None = None
    if phone:
        contact = db.execute(
            select(Contact).where(Contact.phone_e164 == phone)
        ).scalar_one_or_none()
    created = False
    if contact is None:
        contact = Contact(
            phone_e164=phone,
            phone_raw=phone,
            name=name,
            whatsapp_id=whatsapp_id,
            roles=[],
            languages=[],
            tags=[],
            source_channel=channel,
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(contact)
        created = True
    else:
        if name and not contact.name:
            contact.name = name
        if channel and not contact.source_channel:
            contact.source_channel = channel
        if whatsapp_id and not contact.whatsapp_id:
            contact.whatsapp_id = whatsapp_id
        contact.last_seen_at = now
        if contact.first_seen_at is None:
            contact.first_seen_at = now
    db.flush()
    return contact, created


def ensure_conversation(
    db: Session,
    contact: Contact,
    channel: str,
    *,
    phone: str | None = None,
) -> Conversation:
    """Find or create the conversation for ``(channel, contact, thread)``."""
    thread = phone or f"contact:{contact.id}"
    conversation = db.execute(
        select(Conversation).where(
            Conversation.channel == channel,
            Conversation.external_thread_id == thread,
        )
    ).scalar_one_or_none()
    if conversation is None:
        conversation = Conversation(
            contact_id=contact.id,
            channel=channel,
            external_thread_id=thread,
            status="open",
            unread_count=0,
        )
        db.add(conversation)
        db.flush()
    elif conversation.contact_id != contact.id:
        conversation.contact_id = contact.id
        db.flush()
    return conversation


def _touch_conversation(
    conversation: Conversation,
    *,
    direction: str,
    text: str | None,
    language: str | None,
    when: Any = None,
) -> None:
    conversation.last_message_at = when or utcnow()
    conversation.last_message_preview = truncate(text or "[message]", 280)
    if direction == Directions.INBOUND:
        conversation.unread_count = (conversation.unread_count or 0) + 1
    if language and not conversation.language:
        conversation.language = language


def _record_message_audit(db: Session, message: Message, stage: "_ExtractionStage") -> None:
    try:
        record_audit(
            db,
            entity_type="message",
            entity_id=message.id,
            action="ingest_inbound",
            actor="system",
            after={
                "provider": message.provider,
                "kind": message.kind,
                "conversation_id": message.conversation_id,
                "contact_id": message.contact_id,
                "intent": message.intent,
                "language": message.language,
                "extraction_provider": stage.provider,
                "property_id": stage.property_id,
                "requirement_id": stage.requirement_id,
                "review_items": len(stage.review_item_ids),
            },
            note=truncate(message.body or message.transcript or "", 200) or None,
        )
    except Exception:  # pragma: no cover - audit must never break ingestion
        logger.warning("Could not write ingest audit entry", exc_info=True)


# ----------------------------------------------------------------- extraction
@dataclass
class _ExtractionStage:
    payload: ExtractionPayload | None = None
    provider: str | None = None
    property_id: int | None = None
    requirement_id: int | None = None
    review_item_ids: list[int] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)


_BUSINESS_REPLY_RE = re.compile(
    r"\b(flat|apartment|bhk|plot|land|guntha|acre|sq\.?\s*ft|sqft|shop|office|villa|"
    r"bungalow|rowhouse|rent|rental|sale|resale|lease|buy|purchase|price|budget|"
    r"lakh|lac|cr|crore|deposit|possession|rera|survey|cts|parking|furnished|"
    r"semi[-\s]?furnished|property|listing|site\s*visit)\b",
    re.IGNORECASE,
)
_PRICE_OR_AREA_RE = re.compile(
    r"(?:₹|rs\.?)\s*\d"
    r"|\b\d+(?:\.\d+)?\s*(?:cr|crore|lakh|lac|l\b|k\b|bhk|guntha|acre|sq\.?\s*ft|sqft)\b",
    re.IGNORECASE,
)


def _mentioned_locality(db: Session, text: str) -> bool:
    """Cheap gazetteer check (cached per session) used by the keyword prefilter."""
    names = db.info.get("prefilter_locality_names")
    if names is None:
        names = tuple(
            name
            for name in db.execute(select(Locality.name_norm)).scalars().all()
            if name
        )
        db.info["prefilter_locality_names"] = names
    lowered = text.lower()
    return any(name in lowered for name in names)


def _looks_like_business_message(db: Session, text: str) -> bool:
    if not text:
        return False
    if _BUSINESS_REPLY_RE.search(text) or _PRICE_OR_AREA_RE.search(text):
        return True
    return _mentioned_locality(db, text)


def _contact_has_business_history(db: Session, contact: Contact | None) -> bool:
    """Existing seller/buyer relationships always bypass the prefilter."""
    if contact is None:
        return False
    properties = db.execute(
        select(func.count(Property.id)).where(
            Property.source_contact_id == contact.id, Property.deleted_at.is_(None)
        )
    ).scalar_one()
    requirements = db.execute(
        select(func.count(Requirement.id)).where(
            Requirement.contact_id == contact.id, Requirement.deleted_at.is_(None)
        )
    ).scalar_one()
    return bool(properties or requirements)


def _prefilter_skips_extraction(db: Session, contact: Contact | None, text: str) -> bool:
    """Opt-in cost/privacy gate for obvious non-business chat."""
    if not get_bool(db, "business_keyword_prefilter", False):
        return False
    if _contact_has_business_history(db, contact):
        return False
    return not _looks_like_business_message(db, text)


def _ignored_contact_tags(db: Session) -> set[str]:
    values = get_json(db, "ignored_contact_tags", ["personal", "ignore", "friend", "family"])
    if not isinstance(values, list):
        return set()
    return {str(value).strip().lower() for value in values if str(value).strip()}


def is_ignored_contact(db: Session, contact: Contact | None) -> bool:
    """True when the owner marked this contact as personal/ignored.

    Such messages are still stored for history, but they never reach the AI
    extractor and never get automatic reply drafts.
    """
    if contact is None:
        return False
    tags = {str(tag).strip().lower() for tag in (contact.tags or [])}
    return bool(tags & _ignored_contact_tags(db))


def _draft_reply_allowed(
    db: Session, contact: Contact | None, stage: "_ExtractionStage", message: Message | None
) -> bool:
    """Only business conversations receive an automatic reply draft.

    General/personal chat is stored but never drafted.  Enquiries must also have
    a confident extraction and a property-related keyword, so that a friend's
    "are you free tomorrow?" is not turned into a business reply.
    """
    if contact is None or is_ignored_contact(db, contact):
        return False
    payload = stage.payload
    if payload is None:
        return False
    intent = str(payload.intent or "").strip().lower()
    allowed = get_json(
        db, "draft_reply_intents", ["property_offer", "requirement", "enquiry"]
    )
    if not isinstance(allowed, list):
        allowed = ["property_offer", "requirement", "enquiry"]
    allowed_set = {str(value).strip().lower() for value in allowed if str(value).strip()}
    if intent not in allowed_set:
        return False
    if stage.property_id or stage.requirement_id:
        return True
    if intent in {"property_offer", "requirement"}:
        return True
    text = ""
    if message is not None:
        text = message.body or message.transcript or ""
    threshold = get_float(db, "draft_reply_min_confidence", 0.6)
    return bool(payload.confidence >= threshold and _BUSINESS_REPLY_RE.search(text))


def _extract_and_apply(
    db: Session,
    *,
    text: str,
    contact: Contact | None,
    message: Message | None = None,
    call: Call | None = None,
    language: str | None = None,
    warnings: list[str],
) -> _ExtractionStage:
    """Run extraction then apply; both steps individually guarded."""
    stage = _ExtractionStage()
    clean = (text or "").strip()
    if not clean:
        warnings.append("No text available for extraction")
        return stage
    if not get_bool(db, "ai_extraction_enabled", True):
        warnings.append("AI extraction is disabled in Settings")
        return stage
    if is_ignored_contact(db, contact):
        warnings.append("Contact is marked personal; message stored without extraction")
        if message is not None:
            message.intent = "personal"
        return stage
    if _prefilter_skips_extraction(db, contact, clean):
        warnings.append(
            "Business keyword prefilter: no property keywords found; stored as general chat"
        )
        if message is not None:
            message.intent = "general"
        return stage
    module = optional_import("app.services.extraction")
    if module is None or not hasattr(module, "extract_message"):
        warnings.append(
            "Extraction module is not available yet; the message was stored without extraction"
        )
        return stage
    try:
        outcome = module.extract_message(
            db,
            text=clean,
            contact_name=contact.name if contact is not None else None,
            language=language,
        )
    except Exception as exc:  # pragma: no cover - extractor bugs must not 500 the webhook
        logger.exception("Extraction failed")
        _mark_error(message, f"Extraction failed: {exc}")
        warnings.append(f"Extraction failed: {exc}")
        return stage
    if outcome is None:
        warnings.append("The extractor returned no result")
        return stage
    payload = getattr(outcome, "payload", None)
    if isinstance(payload, dict):
        try:
            payload = ExtractionPayload.model_validate(payload)
        except Exception:
            payload = None
    stage.payload = payload
    stage.provider = getattr(outcome, "provider", None)
    outcome_error = getattr(outcome, "error", None)
    if outcome_error:
        warnings.append(f"Extraction warning: {outcome_error}")
    if payload is not None:
        if message is not None:
            message.intent = payload.intent or message.intent
            if payload.language:
                message.language = payload.language or message.language
        if call is not None and payload.language:
            call.language = payload.language or call.language
    if contact is None:
        warnings.append("No contact is linked; extraction was not applied")
        return stage
    apply = getattr(module, "apply_extraction", None)
    if apply is None:
        warnings.append("Extraction apply step is not available yet")
        return stage
    try:
        applied = apply(db, outcome=outcome, contact=contact, message=message, call=call)
    except Exception as exc:  # pragma: no cover - extraction/apply integration state
        logger.exception("Applying extraction failed")
        _mark_error(message, f"Applying extraction failed: {exc}")
        warnings.append(f"Applying extraction failed: {exc}")
        return stage
    stage.property_id = getattr(applied, "property_id", None)
    stage.requirement_id = getattr(applied, "requirement_id", None)
    stage.review_item_ids = [int(i) for i in (getattr(applied, "review_item_ids", None) or [])]
    stage.duplicates = [
        item for item in (getattr(applied, "duplicates", None) or []) if isinstance(item, dict)
    ]
    for warning in getattr(applied, "warnings", None) or []:
        warnings.append(str(warning))
    if stage.property_id and message is not None and message.direction == Directions.INBOUND:
        # The seller/broker often sends photos and details as separate messages.
        # If this extraction created/updated a property, save recent inbound
        # photos from the same conversation to its gallery (when enabled).
        try:
            from app.services import media_library

            prop = db.get(Property, stage.property_id)
            if prop is not None:
                linked = media_library.auto_attach_for_property(db, prop, message)
                if linked:
                    warnings.append(
                        f"Saved {len(linked)} inbound attachment(s) from this conversation to the property"
                    )
        except Exception:  # pragma: no cover - auto-linking must not break ingestion
            logger.warning("Auto-attaching inbound media failed", exc_info=True)
    return stage


# ---------------------------------------------------------------- reply drafting
def _latest_extraction_payload(db: Session, message: Message) -> ExtractionPayload | None:
    row = db.execute(
        select(Extraction)
        .where(Extraction.message_id == message.id)
        .order_by(Extraction.created_at.desc())
    ).scalars().first()
    if row is None or not row.parsed:
        return None
    try:
        return ExtractionPayload.model_validate(row.parsed)
    except Exception:
        return None


def _unwrap_draft(result: Any) -> tuple[str | None, str | None, str | None]:
    if result is None:
        return None, None, None
    if isinstance(result, str):
        return result.strip() or None, "ai", None
    if isinstance(result, dict):
        body = str(result.get("body") or "").strip() or None
        return body, result.get("provider"), result.get("model")
    body = getattr(result, "body", None)
    return (
        str(body).strip() if body else None,
        getattr(result, "provider", None),
        getattr(result, "model", None),
    )


def _fallback_reply(db: Session, message: Message, payload: ExtractionPayload | None) -> str:
    """Deterministic, polite reply used when the replies module is unavailable."""
    if payload is not None and payload.reply_suggestion:
        suggestion = payload.reply_suggestion.strip()
        if len(suggestion) > 3:
            return suggestion
    contact = db.get(Contact, message.contact_id) if message.contact_id else None
    name = (contact.name or "").strip() if contact is not None else ""
    greeting = f" {name}" if name else ""
    business = business_name(db)
    language = (message.language or "en").lower()
    if language.startswith("hi"):
        return (
            f"नमस्ते{greeting}, आपके संदेश के लिए धन्यवाद। हमारी टीम जल्द ही आपसे संपर्क करेगी। "
            f"— {business}"
        )
    if language.startswith("mr"):
        return (
            f"नमस्कार{greeting}, तुमच्या संदेशाबद्दल धन्यवाद. आमची टीम लवकरच तुमच्याशी संपर्क साधेल. "
            f"— {business}"
        )
    return (
        f"Thank you for your message{greeting}. Our team will get back to you shortly with "
        f"the details. — {business}"
    )


def generate_reply_draft(
    db: Session,
    message: Message,
    *,
    extraction_payload: ExtractionPayload | None = None,
) -> ReplyDraft | None:
    """Create (and flush) a reply draft for an inbound message.

    Uses ``services.replies`` when available and falls back to a deterministic
    template so the approval workflow works even without an AI key.  Drafts are
    never sent automatically — the owner approves them from the Inbox.
    """
    if not get_bool(db, "enable_ai_replies", True):
        return None
    payload = (
        extraction_payload if extraction_payload is not None
        else _latest_extraction_payload(db, message)
    )
    body: str | None = None
    provider: str | None = None
    model: str | None = None
    replies = optional_import("app.services.replies")
    if replies is not None and hasattr(replies, "draft_for_message"):
        try:
            result = replies.draft_for_message(
                db, message=message, extraction_payload=payload
            )
        except Exception:  # pragma: no cover - replies module integration state
            logger.warning("replies.draft_for_message failed; using template", exc_info=True)
            result = None
        if isinstance(result, ReplyDraft):
            # ``services.replies`` persists the row itself; reuse it (no duplicate).
            if not result.id:
                db.add(result)
                db.flush()
            return result
        body, provider, model = _unwrap_draft(result)
    if not body:
        body = _fallback_reply(db, message, payload)
        provider = provider or "heuristic"
    if not body:
        return None
    draft = ReplyDraft(
        conversation_id=message.conversation_id,
        contact_id=message.contact_id,
        in_reply_to_message_id=message.id,
        body=body,
        language=message.language,
        provider=provider,
        model=model,
        status=ReplyStatus.DRAFT,
    )
    db.add(draft)
    db.flush()
    return draft


# ------------------------------------------------------------------ responses
def _response(
    *,
    message: Message | None = None,
    call: Call | None = None,
    stage: _ExtractionStage | None = None,
    contact_id: int | None = None,
    conversation_id: int | None = None,
    language: str | None = None,
    provider: str | None = None,
    warnings: list[str] | None = None,
    reply_draft_id: int | None = None,
) -> IngestResponse:
    stage = stage or _ExtractionStage()
    return IngestResponse(
        ok=True,
        message_id=message.id if message is not None else None,
        conversation_id=(
            conversation_id if conversation_id is not None
            else (message.conversation_id if message is not None else None)
        ),
        contact_id=(
            contact_id if contact_id is not None
            else (message.contact_id if message is not None else None)
        ),
        extracted=stage.payload,
        property_id=stage.property_id,
        requirement_id=stage.requirement_id,
        review_item_ids=stage.review_item_ids,
        review_items=len(stage.review_item_ids),
        match_ids=[],
        reply_draft_id=reply_draft_id,
        duplicates=stage.duplicates,
        warnings=list(warnings or []),
        language=language,
        provider=stage.provider or provider,
        call_id=call.id if call is not None else None,
    )


def _find_message(db: Session, external_id: str | None) -> Message | None:
    if not external_id:
        return None
    return db.execute(
        select(Message).where(Message.external_id == external_id)
    ).scalar_one_or_none()


def _find_call(db: Session, provider_call_id: str | None) -> Call | None:
    if not provider_call_id:
        return None
    return db.execute(
        select(Call).where(Call.provider_call_id == provider_call_id)
    ).scalar_one_or_none()


def _duplicate_message_response(db: Session, message: Message, provider: str) -> IngestResponse:
    extraction = db.execute(
        select(Extraction)
        .where(Extraction.message_id == message.id)
        .order_by(Extraction.created_at.desc())
    ).scalars().first()
    payload = None
    property_id = None
    requirement_id = None
    extraction_provider = None
    if extraction is not None:
        extraction_provider = extraction.provider
        property_id = extraction.applied_property_id
        requirement_id = extraction.applied_requirement_id
        if extraction.parsed:
            try:
                payload = ExtractionPayload.model_validate(extraction.parsed)
            except Exception:
                payload = None
    draft_id = db.execute(
        select(ReplyDraft.id).where(ReplyDraft.in_reply_to_message_id == message.id)
    ).scalar_one_or_none()
    return IngestResponse(
        ok=True,
        message_id=message.id,
        conversation_id=message.conversation_id,
        contact_id=message.contact_id,
        extracted=payload,
        property_id=property_id,
        requirement_id=requirement_id,
        review_item_ids=[],
        reply_draft_id=draft_id,
        warnings=["Duplicate message ignored (idempotent ingest)"],
        language=message.language,
        provider=extraction_provider or provider,
    )


# ---------------------------------------------------------------- text ingress
def _create_message(
    db: Session,
    *,
    conversation: Conversation,
    contact: Contact,
    payload: IngestTextPayload | IngestAudioPayload,
    kind: str,
    body: str | None = None,
    transcript: str | None = None,
    media_path: str | None = None,
    media_mime: str | None = None,
    media_size: int | None = None,
    media_duration_sec: float | None = None,
    media_original_name: str | None = None,
    location: dict | None = None,
    language: str | None = None,
    provider: str | None = None,
    raw: dict | None = None,
) -> Message:
    message = Message(
        conversation_id=conversation.id,
        contact_id=contact.id,
        external_id=payload.external_message_id or _external_id(provider, Directions.INBOUND),
        provider=provider,
        direction=Directions.INBOUND,
        kind=kind,
        status=MessageStatus.RECEIVED,
        body=body,
        transcript=transcript,
        transcript_language=language,
        media_path=media_path,
        media_mime=media_mime,
        media_size=media_size,
        media_duration_sec=media_duration_sec,
        media_original_name=media_original_name,
        location=location,
        language=language,
        raw=raw,
        received_at=payload.timestamp or utcnow(),
    )
    db.add(message)
    db.flush()
    return message


def handle_inbound_text(db: Session, payload: IngestTextPayload) -> IngestResponse:
    """Ingest one text message from any provider (webhook or simulator)."""
    provider = payload.provider or "simulator"
    existing = _find_message(db, payload.external_message_id)
    if existing is not None:
        return _duplicate_message_response(db, existing, provider)

    warnings: list[str] = []
    phone = _normalize_phone(payload.from_number)
    contact, _created = ensure_contact(
        db, phone=phone, name=payload.contact_name, channel=payload.channel
    )
    channel = payload.channel or Channels.WHATSAPP
    conversation = ensure_conversation(db, contact, channel, phone=phone)
    text = _clean_text(payload.text)
    language = detect_language(text)
    message = _create_message(
        db,
        conversation=conversation,
        contact=contact,
        payload=payload,
        kind=MessageKinds.TEXT,
        body=text or None,
        language=language,
        provider=provider,
        raw={
            "provider": provider,
            "channel": channel,
            "contact_name": payload.contact_name,
            "payload": to_jsonable(payload.model_dump(mode="json")),
        },
    )
    stage = _extract_and_apply(
        db, text=text, contact=contact, message=message, language=language, warnings=warnings
    )
    draft = (
        generate_reply_draft(db, message, extraction_payload=stage.payload)
        if _draft_reply_allowed(db, contact, stage, message)
        else None
    )
    _touch_conversation(
        conversation,
        direction=Directions.INBOUND,
        text=text or message.body,
        language=language,
        when=message.received_at,
    )
    _record_message_audit(db, message, stage)
    db.flush()
    return _response(
        message=message,
        stage=stage,
        warnings=warnings,
        language=language,
        provider=provider,
        reply_draft_id=draft.id if draft is not None else None,
    )


# --------------------------------------------------------------- audio ingress
def handle_inbound_audio(db: Session, payload: IngestAudioPayload) -> IngestResponse:
    """Ingest a voice note: store media, transcribe (when possible), then extract."""
    provider = payload.provider or "simulator"
    existing = _find_message(db, payload.external_message_id)
    if existing is not None:
        return _duplicate_message_response(db, existing, provider)

    warnings: list[str] = []
    phone = _normalize_phone(payload.from_number)
    contact, _created = ensure_contact(
        db, phone=phone, name=payload.contact_name, channel=payload.channel
    )
    channel = payload.channel or Channels.WHATSAPP
    conversation = ensure_conversation(db, contact, channel, phone=phone)
    message = _create_message(
        db,
        conversation=conversation,
        contact=contact,
        payload=payload,
        kind=MessageKinds.AUDIO,
        media_path=payload.media_path,
        media_mime=payload.mime_type,
        media_duration_sec=payload.duration_sec,
        provider=provider,
        raw={
            "provider": provider,
            "channel": channel,
            "contact_name": payload.contact_name,
            "payload": to_jsonable(payload.model_dump(mode="json")),
        },
    )

    transcript = (payload.transcript_override or "").strip() or None
    stt_provider: str | None = None
    language: str | None = None
    if transcript:
        language = detect_language(transcript)
    elif payload.media_path:
        result = transcribe_file(db, payload.media_path)
        if result.ok and result.transcript:
            transcript = result.transcript
            stt_provider = result.provider
            language = result.language or detect_language(transcript)
        else:
            warnings.append(result.error or "Audio could not be transcribed")
    if not transcript:
        warnings.append(
            "The voice note is stored without a transcript. Configure speech-to-text "
            "or add a transcript manually."
        )
    message.transcript = transcript
    message.transcript_provider = stt_provider
    message.transcript_language = language
    if language:
        message.language = language
    db.flush()

    stage = _extract_and_apply(
        db,
        text=transcript or "",
        contact=contact,
        message=message,
        language=language,
        warnings=warnings,
    )
    draft = (
        generate_reply_draft(db, message, extraction_payload=stage.payload)
        if transcript and _draft_reply_allowed(db, contact, stage, message)
        else None
    )
    _touch_conversation(
        conversation,
        direction=Directions.INBOUND,
        text=transcript or "[voice message]",
        language=language,
        when=message.received_at,
    )
    _record_message_audit(db, message, stage)
    db.flush()
    return _response(
        message=message,
        stage=stage,
        warnings=warnings,
        language=language,
        provider=provider,
        reply_draft_id=draft.id if draft is not None else None,
    )


# ---------------------------------------------------------------- call ingress
def _summarize(db: Session, call: Call, transcript: str | None, warnings: list[str]) -> None:
    if not transcript:
        return
    try:
        result = voice_recordings.summarize_call(db, call, transcript=transcript)
        if not result.get("ok") and result.get("error"):
            warnings.append(str(result["error"]))
    except Exception as exc:  # pragma: no cover - LLM path
        logger.warning("Call summarisation failed: %s", exc)
        warnings.append(f"Call summarisation failed: {exc}")


def handle_inbound_call(db: Session, payload: IngestCallPayload) -> IngestResponse:
    """Ingest a (simulated or manual) call with transcript and/or recording."""
    provider = payload.provider or "simulator"
    existing = _find_call(db, payload.external_call_id)
    if existing is not None:
        return IngestResponse(
            ok=True,
            call_id=existing.id,
            contact_id=existing.contact_id,
            conversation_id=existing.conversation_id,
            warnings=["Duplicate call ignored (idempotent ingest)"],
            language=existing.language,
            provider=existing.provider,
        )

    warnings: list[str] = []
    phone = _normalize_phone(payload.from_number)
    contact, _created = ensure_contact(
        db, phone=phone, name=payload.contact_name, channel=Channels.VOICE
    )
    conversation = ensure_conversation(db, contact, Channels.VOICE, phone=phone)
    transcript = (payload.transcript or "").strip() or None
    language = payload.language or detect_language(transcript)
    started_at = payload.started_at or utcnow()
    duration = payload.duration_sec
    ended_at = started_at + timedelta(seconds=duration) if duration else None

    call = Call(
        contact_id=contact.id,
        conversation_id=conversation.id,
        provider=provider,
        provider_call_id=payload.external_call_id or _external_id(provider, "call"),
        direction=payload.direction or Directions.INBOUND,
        status="completed",
        outcome=payload.outcome,
        from_number=phone or payload.from_number,
        started_at=started_at,
        ended_at=ended_at,
        duration_sec=duration,
        recording_path=payload.recording_path,
        transcript=transcript,
        language=language,
        raw=to_jsonable(payload.model_dump(mode="json")),
    )
    db.add(call)
    db.flush()

    stage = _extract_and_apply(
        db,
        text=transcript or "",
        contact=contact,
        call=call,
        language=language,
        warnings=warnings,
    )
    _summarize(db, call, transcript, warnings)
    try:
        record_audit(
            db,
            entity_type="call",
            entity_id=call.id,
            action="ingest_call",
            actor="system",
            after={
                "provider": provider,
                "direction": call.direction,
                "outcome": call.outcome,
                "duration_sec": call.duration_sec,
                "contact_id": contact.id,
                "language": call.language,
                "has_transcript": bool(transcript),
            },
        )
    except Exception:  # pragma: no cover
        logger.warning("Could not write call audit entry", exc_info=True)
    db.flush()
    return _response(
        call=call,
        stage=stage,
        contact_id=contact.id,
        conversation_id=conversation.id,
        language=call.language,
        provider=provider,
        warnings=warnings,
    )


def handle_call_recording(db: Session, call: Call, recording_path: str) -> IngestResponse:
    """Attach a downloaded recording to a call, transcribe it and extract data."""
    warnings: list[str] = []
    call.recording_path = recording_path
    if not call.recording_mime:
        call.recording_mime = mimetypes.guess_type(recording_path)[0] or "audio/mpeg"
    db.flush()

    transcript = (call.transcript or "").strip() or None
    if not transcript:
        result = transcribe_call(db, call)
        if result.ok and result.transcript:
            transcript = result.transcript
        else:
            warnings.append(result.error or "Recording could not be transcribed")
    if transcript:
        language = call.language or detect_language(transcript)
        call.language = language
        contact = db.get(Contact, call.contact_id) if call.contact_id else None
        stage = _extract_and_apply(
            db,
            text=transcript,
            contact=contact,
            call=call,
            language=language,
            warnings=warnings,
        )
        _summarize(db, call, transcript, warnings)
    else:
        stage = _ExtractionStage()
        warnings.append("Recording stored without a transcript; extract manually later.")
    try:
        record_audit(
            db,
            entity_type="call",
            entity_id=call.id,
            action="recording_processed",
            actor="system",
            after={
                "recording_path": call.recording_path,
                "transcribed": bool(transcript),
                "language": call.language,
                "property_id": stage.property_id,
                "requirement_id": stage.requirement_id,
            },
        )
    except Exception:  # pragma: no cover
        logger.warning("Could not write recording audit entry", exc_info=True)
    db.flush()
    return _response(
        call=call,
        stage=stage,
        contact_id=call.contact_id,
        conversation_id=call.conversation_id,
        language=call.language,
        provider=call.provider,
        warnings=warnings,
    )


#: Public alias: webhook handlers need the same E.164 normalisation as the pipeline.
normalize_phone = _normalize_phone


__all__ = [
    "ensure_contact",
    "ensure_conversation",
    "generate_reply_draft",
    "handle_call_recording",
    "handle_inbound_audio",
    "handle_inbound_call",
    "handle_inbound_text",
    "normalize_phone",
]
