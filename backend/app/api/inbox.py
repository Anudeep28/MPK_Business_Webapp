"""Inbox API: conversations, messages, extraction, transcription, reply drafts.

Owns every ``/api/inbox`` endpoint except the shared media upload helper.  All
reads join the contact so the React inbox never needs a second request, and all
writes go through the messaging provider + audit trail like the ingestion
pipeline does.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, File, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.media import public_url, save_upload
from app.deps import DbSession, Paging
from app.errors import (
    ConflictError,
    ExternalServiceError,
    IntegrationNotConfigured,
    NotFoundError,
    ValidationError,
)
from app.models.contact import Contact
from app.models.conversation import Conversation, Message, ReplyDraft
from app.models.enums import Directions, MessageKinds, MessageStatus, ReplyStatus
from app.models.extraction import Extraction
from app.models.property import Property
from app.models.requirement import Requirement
from app.schemas.common import OkResponse, Page
from app.schemas.conversation import (
    ConversationDetail,
    ConversationListItem,
    ConversationRead,
    ConversationUpdate,
    InboxStats,
    MessageCreate,
    MessageRead,
    ReplyApproveRequest,
    ReplyDraftRead,
    ReplyDraftUpdate,
)
from app.schemas.extraction import ExtractionRead, ExtractionRequest, ExtractionResult
from app.schemas.ingest import MediaUploadResponse, TranscribeRequest, TranscribeResponse
from app.services import pipeline
from app.services.audit import record_audit
from app.services.messaging.base import optional_import
from app.services.messaging.registry import get_whatsapp_provider
from app.services.settings_store import get_bool
from app.services.voice.recordings import detect_language, transcribe_file
from app.utils.crud import paginate
from app.utils.jsonable import to_jsonable
from app.utils.text import truncate
from app.utils.time import start_of_today_utc, utcnow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/inbox", tags=["Inbox"])


# --------------------------------------------------------------------- helpers
def _get_conversation(db: Session, conversation_id: int) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError(f"Conversation {conversation_id} not found")
    return conversation


def _get_message(db: Session, message_id: int) -> Message:
    message = db.get(Message, message_id)
    if message is None:
        raise NotFoundError(f"Message {message_id} not found")
    return message


def _get_draft(db: Session, draft_id: int) -> ReplyDraft:
    draft = db.get(ReplyDraft, draft_id)
    if draft is None:
        raise NotFoundError(f"Reply draft {draft_id} not found")
    return draft


def _audit(db: Session, *, entity_type: str, entity_id: int | None, action: str, after: dict) -> None:
    try:
        record_audit(
            db,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor="owner",
            after=after,
        )
    except Exception:  # pragma: no cover - audit must never break a write
        logger.warning("Could not write %s audit entry", action, exc_info=True)


def _contact_dict(contact: Contact | None) -> dict | None:
    if contact is None:
        return None
    return to_jsonable(
        {
            "id": contact.id,
            "name": contact.name,
            "phone_e164": contact.phone_e164,
            "phone_raw": contact.phone_raw,
            "whatsapp_id": contact.whatsapp_id,
            "company": contact.company,
            "email": contact.email,
            "roles": contact.roles or [],
            "languages": contact.languages or [],
            "tags": contact.tags or [],
            "notes": contact.notes,
            "status": contact.status,
            "source_channel": contact.source_channel,
            "quality_score": contact.quality_score,
            "first_seen_at": contact.first_seen_at,
            "last_seen_at": contact.last_seen_at,
            "created_at": contact.created_at,
            "updated_at": contact.updated_at,
        }
    )


def _message_read(
    message: Message,
    extraction: Extraction | None = None,
    draft: ReplyDraft | None = None,
    attachments: list | None = None,
) -> MessageRead:
    read = MessageRead.model_validate(message)
    if extraction is not None:
        read.extraction = ExtractionRead.model_validate(extraction)
    if draft is not None:
        read.reply_draft = ReplyDraftRead.model_validate(draft)
    read.property_attachments = list(attachments or [])
    return read


def _message_read_single(db: Session, message: Message) -> MessageRead:
    extraction = db.execute(
        select(Extraction)
        .where(Extraction.message_id == message.id)
        .order_by(Extraction.created_at.desc())
    ).scalars().first()
    draft = db.execute(
        select(ReplyDraft)
        .where(ReplyDraft.in_reply_to_message_id == message.id)
        .order_by(ReplyDraft.created_at.desc())
    ).scalars().first()
    from app.services import media_library

    attachments = media_library.attachments_map(db, [message.id]).get(message.id, [])
    return _message_read(message, extraction, draft, attachments)


def _draft_read(draft: ReplyDraft) -> ReplyDraftRead:
    return ReplyDraftRead.model_validate(draft)


def _extraction_map(db: Session, message_ids: list[int]) -> dict[int, Extraction]:
    if not message_ids:
        return {}
    rows = db.execute(
        select(Extraction)
        .where(Extraction.message_id.in_(message_ids))
        .order_by(Extraction.created_at.desc())
    ).scalars().all()
    out: dict[int, Extraction] = {}
    for row in rows:
        if row.message_id is not None:
            out.setdefault(row.message_id, row)
    return out


def _draft_map(db: Session, message_ids: list[int]) -> dict[int, ReplyDraft]:
    if not message_ids:
        return {}
    rows = db.execute(
        select(ReplyDraft)
        .where(ReplyDraft.in_reply_to_message_id.in_(message_ids))
        .order_by(ReplyDraft.created_at.desc())
    ).scalars().all()
    out: dict[int, ReplyDraft] = {}
    for row in rows:
        if row.in_reply_to_message_id is not None:
            out.setdefault(row.in_reply_to_message_id, row)
    return out


def _touch_outbox(conversation: Conversation, text: str) -> None:
    conversation.last_message_at = utcnow()
    conversation.last_message_preview = truncate(text, 280)


def _conversation_items(db: Session, conversations: list[Conversation]) -> list[ConversationListItem]:
    if not conversations:
        return []
    ids = [conversation.id for conversation in conversations]
    contact_ids = [conversation.contact_id for conversation in conversations]
    contacts = {
        contact.id: contact
        for contact in db.execute(
            select(Contact).where(Contact.id.in_(contact_ids))
        ).scalars().all()
    }
    message_counts = dict(
        db.execute(
            select(Message.conversation_id, func.count(Message.id))
            .where(Message.conversation_id.in_(ids))
            .group_by(Message.conversation_id)
        ).all()
    )
    pending_drafts = set(
        db.execute(
            select(ReplyDraft.conversation_id).where(
                ReplyDraft.conversation_id.in_(ids),
                ReplyDraft.status == ReplyStatus.DRAFT,
            )
        ).scalars().all()
    )
    intents: dict[int, str] = {}
    for conversation_id, intent in db.execute(
        select(Message.conversation_id, Message.intent)
        .where(Message.conversation_id.in_(ids), Message.intent.is_not(None))
        .order_by(Message.created_at.desc(), Message.id.desc())
    ).all():
        intents.setdefault(conversation_id, intent)
    items: list[ConversationListItem] = []
    for conversation in conversations:
        contact = contacts.get(conversation.contact_id)
        item = ConversationListItem.model_validate(conversation)
        item.contact_name = contact.name if contact else None
        item.contact_phone = (contact.phone_e164 or contact.phone_raw) if contact else None
        item.contact_roles = list(contact.roles or []) if contact else []
        item.last_intent = intents.get(conversation.id)
        item.pending_reply = conversation.id in pending_drafts
        item.message_count = int(message_counts.get(conversation.id, 0) or 0)
        items.append(item)
    return items


# --------------------------------------------------------------------- stats
@router.get("/stats", response_model=InboxStats)
def inbox_stats(db: DbSession) -> InboxStats:
    since = start_of_today_utc()
    unread = db.execute(
        select(func.coalesce(func.sum(Conversation.unread_count), 0))
    ).scalar_one()
    return InboxStats(
        open_conversations=int(
            db.execute(
                select(func.count(Conversation.id)).where(Conversation.status == "open")
            ).scalar_one()
            or 0
        ),
        unread_messages=int(unread or 0),
        awaiting_approval=int(
            db.execute(
                select(func.count(ReplyDraft.id)).where(ReplyDraft.status == ReplyStatus.DRAFT)
            ).scalar_one()
            or 0
        ),
        messages_today=int(
            db.execute(
                select(func.count(Message.id)).where(Message.created_at >= since)
            ).scalar_one()
            or 0
        ),
        ai_processed_today=int(
            db.execute(
                select(func.count(Extraction.id)).where(Extraction.created_at >= since)
            ).scalar_one()
            or 0
        ),
    )


# ------------------------------------------------------------- conversations
@router.get("/conversations", response_model=Page[ConversationListItem])
def list_conversations(
    db: DbSession,
    paging: Paging,
    status: str | None = Query(None, description="open | archived"),
    q: str | None = Query(None, description="Search contact name/phone or last message"),
    unread_only: bool = Query(False),
) -> Page[ConversationListItem]:
    stmt = (
        select(Conversation)
        .join(Contact, Conversation.contact_id == Contact.id)
        .order_by(Conversation.last_message_at.desc(), Conversation.id.desc())
    )
    if status:
        stmt = stmt.where(Conversation.status == status)
    if unread_only:
        stmt = stmt.where(Conversation.unread_count > 0)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Contact.name.ilike(like),
                Contact.phone_e164.ilike(like),
                Contact.phone_raw.ilike(like),
                Conversation.last_message_preview.ilike(like),
            )
        )
    conversations, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[ConversationListItem](
        items=_conversation_items(db, list(conversations)),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, db: DbSession) -> ConversationDetail:
    conversation = _get_conversation(db, conversation_id)
    contact = db.get(Contact, conversation.contact_id)
    messages = list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).scalars().all()
    )
    message_ids = [message.id for message in messages]
    extractions = _extraction_map(db, message_ids)
    drafts = _draft_map(db, message_ids)
    from app.services import media_library

    attachments = media_library.attachments_map(db, message_ids)
    message_reads = [
        _message_read(
            message,
            extractions.get(message.id),
            drafts.get(message.id),
            attachments.get(message.id, []),
        )
        for message in messages
    ]
    pending_draft = db.execute(
        select(ReplyDraft)
        .where(
            ReplyDraft.conversation_id == conversation.id,
            ReplyDraft.status.in_((ReplyStatus.DRAFT, ReplyStatus.APPROVED)),
        )
        .order_by(ReplyDraft.created_at.desc())
    ).scalars().first()

    detail = ConversationDetail.model_validate(conversation)
    detail.contact = _contact_dict(contact)
    detail.messages = message_reads
    detail.draft = _draft_read(pending_draft) if pending_draft else None
    detail.linked_properties = _linked_properties(db, contact, message_ids)
    detail.linked_requirements = _linked_requirements(db, contact, message_ids)
    return detail


def _linked_properties(
    db: Session, contact: Contact | None, message_ids: list[int]
) -> list[dict]:
    if contact is None and not message_ids:
        return []
    conditions = []
    if contact is not None:
        conditions.append(Property.source_contact_id == contact.id)
    if message_ids:
        conditions.append(Property.source_message_id.in_(message_ids))
    rows = db.execute(
        select(Property)
        .where(or_(*conditions))
        .order_by(Property.created_at.desc())
        .limit(10)
    ).scalars().all()
    return [
        to_jsonable(
            {
                "id": row.id,
                "code": row.code,
                "title": row.title,
                "transaction_type": row.transaction_type,
                "property_type": row.property_type,
                "locality": row.locality,
                "price_inr": row.price_inr,
                "status": row.status,
            }
        )
        for row in rows
    ]


def _linked_requirements(
    db: Session, contact: Contact | None, message_ids: list[int]
) -> list[dict]:
    if contact is None and not message_ids:
        return []
    conditions = []
    if contact is not None:
        conditions.append(Requirement.source_contact_id == contact.id)
        conditions.append(Requirement.contact_id == contact.id)
    if message_ids:
        conditions.append(Requirement.source_message_id.in_(message_ids))
    rows = db.execute(
        select(Requirement)
        .where(or_(*conditions))
        .order_by(Requirement.created_at.desc())
        .limit(10)
    ).scalars().all()
    return [
        to_jsonable(
            {
                "id": row.id,
                "intent": row.intent,
                "property_types": row.property_types or [],
                "localities": row.localities or [],
                "budget_min_inr": row.budget_min,
                "budget_max_inr": row.budget_max,
                "bhk": row.bhk or [],
                "status": row.status,
            }
        )
        for row in rows
    ]


@router.patch("/conversations/{conversation_id}", response_model=ConversationRead)
def update_conversation(
    conversation_id: int, payload: ConversationUpdate, db: DbSession
) -> ConversationRead:
    conversation = _get_conversation(db, conversation_id)
    if payload.status is not None:
        if payload.status not in {"open", "archived"}:
            raise ValidationError("status must be 'open' or 'archived'")
        conversation.status = payload.status
        conversation.archived_at = utcnow() if payload.status == "archived" else None
    if payload.owner_note is not None:
        conversation.owner_note = payload.owner_note
    if payload.subject is not None:
        conversation.subject = payload.subject
    db.flush()
    _audit(
        db,
        entity_type="conversation",
        entity_id=conversation.id,
        action="update",
        after={
            "status": conversation.status,
            "owner_note": conversation.owner_note,
            "subject": conversation.subject,
        },
    )
    return ConversationRead.model_validate(conversation)


@router.post("/conversations/{conversation_id}/read", response_model=OkResponse)
def mark_conversation_read(conversation_id: int, db: DbSession) -> OkResponse:
    conversation = _get_conversation(db, conversation_id)
    conversation.unread_count = 0
    db.flush()
    return OkResponse(message="Conversation marked as read")


# ------------------------------------------------------------------ messages
@router.get("/messages/{message_id}", response_model=MessageRead)
def get_message(message_id: int, db: DbSession) -> MessageRead:
    """Single message with its extraction and reply draft (used by the Inbox UI)."""
    return _message_read_single(db, _get_message(db, message_id))


@router.post("/conversations/{conversation_id}/messages", response_model=MessageRead)
def send_message(
    conversation_id: int, payload: MessageCreate, db: DbSession
) -> MessageRead:
    """Send an outbound text from the inbox (simulator succeeds offline)."""
    conversation = _get_conversation(db, conversation_id)
    contact = db.get(Contact, conversation.contact_id)
    if contact is None or not contact.phone_e164:
        raise ValidationError("The contact has no phone number; cannot send a message")
    body = (payload.body or "").strip()
    if not body:
        raise ValidationError("Message body cannot be empty")
    kind = payload.kind or MessageKinds.TEXT

    if not payload.send_now:
        message = Message(
            conversation_id=conversation.id,
            contact_id=contact.id,
            direction=Directions.OUTBOUND,
            kind=kind,
            status=MessageStatus.QUEUED,
            body=body,
            received_at=utcnow(),
        )
        db.add(message)
        db.flush()
        _audit(
            db,
            entity_type="message",
            entity_id=message.id,
            action="queue_outbound",
            after={"conversation_id": conversation.id, "body": truncate(body, 200)},
        )
        return _message_read(message)

    provider = get_whatsapp_provider(db)
    result = provider.send_text(db, contact.phone_e164, body)
    message = Message(
        conversation_id=conversation.id,
        contact_id=contact.id,
        external_id=result.external_id,
        provider=provider.name,
        direction=Directions.OUTBOUND,
        kind=kind,
        status=MessageStatus.SENT if result.ok else MessageStatus.FAILED,
        body=body,
        error=None if result.ok else truncate(result.error or "Send failed", 400),
        received_at=utcnow(),
    )
    db.add(message)
    db.flush()
    if result.ok:
        _touch_outbox(conversation, body)
    _audit(
        db,
        entity_type="message",
        entity_id=message.id,
        action="send_outbound",
        after={
            "conversation_id": conversation.id,
            "provider": provider.name,
            "status": message.status,
            "external_id": message.external_id,
        },
    )
    return _message_read(message)


@router.post("/messages/{message_id}/extract", response_model=ExtractionResult)
def extract_message(
    message_id: int,
    db: DbSession,
    payload: ExtractionRequest | None = None,
) -> ExtractionResult:
    """Re-run extraction on a stored message and apply the result."""
    message = _get_message(db, message_id)
    text = (message.transcript or "") if message.kind == MessageKinds.AUDIO else (message.body or "")
    if not text.strip():
        raise ValidationError("This message has no text or transcript to extract")
    contact = db.get(Contact, message.contact_id) if message.contact_id else None
    if contact is None:
        raise ValidationError("This message is not linked to a contact")
    language = (payload.language if payload else None) or message.language
    module = optional_import("app.services.extraction")
    if module is None or not hasattr(module, "extract_message"):
        return ExtractionResult(
            ok=False,
            message_id=message.id,
            conversation_id=message.conversation_id,
            contact_id=contact.id,
            warnings=["The extraction module is not available yet"],
            language=language,
        )
    try:
        outcome = module.extract_message(
            db, text=text, contact_name=contact.name, language=language
        )
    except Exception as exc:  # pragma: no cover - extractor bugs
        logger.exception("Manual extraction failed")
        return ExtractionResult(
            ok=False,
            message_id=message.id,
            conversation_id=message.conversation_id,
            contact_id=contact.id,
            warnings=[f"Extraction failed: {exc}"],
            language=language,
        )
    extracted = getattr(outcome, "payload", None)
    if extracted is not None:
        message.intent = extracted.intent or message.intent
        if extracted.language:
            message.language = extracted.language or message.language
    warnings: list[str] = []
    if getattr(outcome, "error", None):
        warnings.append(str(outcome.error))
    property_id = requirement_id = None
    review_item_ids: list[int] = []
    duplicates: list[dict] = []
    apply = getattr(module, "apply_extraction", None)
    if apply is None:
        warnings.append("The extraction apply step is not available yet")
    else:
        try:
            applied = apply(db, outcome=outcome, contact=contact, message=message, call=None)
            property_id = getattr(applied, "property_id", None)
            requirement_id = getattr(applied, "requirement_id", None)
            review_item_ids = [
                int(item) for item in (getattr(applied, "review_item_ids", None) or [])
            ]
            duplicates = [
                item
                for item in (getattr(applied, "duplicates", None) or [])
                if isinstance(item, dict)
            ]
            warnings.extend(str(item) for item in (getattr(applied, "warnings", None) or []))
        except Exception as exc:  # pragma: no cover - apply integration state
            logger.exception("Manual apply failed")
            warnings.append(f"Applying extraction failed: {exc}")
    db.flush()
    return ExtractionResult(
        ok=True,
        message_id=message.id,
        conversation_id=message.conversation_id,
        contact_id=contact.id,
        extracted=extracted,
        property_id=property_id,
        requirement_id=requirement_id,
        review_item_ids=review_item_ids,
        duplicates=duplicates,
        warnings=warnings,
        language=message.language or language,
        provider=getattr(outcome, "provider", None),
    )


@router.post("/messages/{message_id}/transcribe", response_model=TranscribeResponse)
def transcribe_message(
    message_id: int,
    db: DbSession,
    payload: TranscribeRequest | None = None,
) -> TranscribeResponse:
    """Transcribe a voice note (or store a pasted transcript hint)."""
    message = _get_message(db, message_id)
    hint = (payload.transcript_hint or "").strip() if payload else ""
    language = payload.language if payload else None
    if hint:
        message.transcript = hint
        message.transcript_language = detect_language(hint)
        message.transcript_provider = "manual"
        message.language = message.language or message.transcript_language
        db.flush()
        return TranscribeResponse(
            ok=True,
            transcript=hint,
            language=message.transcript_language,
            provider="manual",
        )
    if not message.media_path:
        raise ValidationError("This message has no audio file to transcribe")
    result = transcribe_file(db, message.media_path, language=language or message.language)
    if result.ok and result.transcript:
        message.transcript = result.transcript
        message.transcript_language = result.language
        message.transcript_provider = result.provider
        message.language = message.language or result.language
        conversation = db.get(Conversation, message.conversation_id)
        if conversation is not None and not conversation.language:
            conversation.language = result.language
        db.flush()
    return result


@router.post("/messages/{message_id}/reply", response_model=ReplyDraftRead)
def generate_reply(message_id: int, db: DbSession) -> ReplyDraftRead:
    """Draft an AI reply for an inbound message (returned for owner approval)."""
    message = _get_message(db, message_id)
    if message.direction != Directions.INBOUND:
        raise ValidationError("Replies can only be drafted for inbound messages")
    if not get_bool(db, "enable_ai_replies", True):
        raise ValidationError("AI replies are disabled in Settings")
    existing = db.execute(
        select(ReplyDraft)
        .where(
            ReplyDraft.in_reply_to_message_id == message.id,
            ReplyDraft.status == ReplyStatus.DRAFT,
        )
        .order_by(ReplyDraft.created_at.desc())
    ).scalars().first()
    if existing is not None:
        return _draft_read(existing)
    draft = pipeline.generate_reply_draft(db, message)
    if draft is None:
        raise ValidationError("Could not generate a reply draft for this message")
    _audit(
        db,
        entity_type="reply_draft",
        entity_id=draft.id,
        action="generate",
        after={"message_id": message.id, "provider": draft.provider},
    )
    return _draft_read(draft)


# -------------------------------------------------------------------- drafts
@router.get("/drafts", response_model=list[ReplyDraftRead])
def list_drafts(
    db: DbSession,
    status: str | None = Query(ReplyStatus.DRAFT, description="draft | approved | sent | discarded"),
    conversation_id: int | None = Query(None),
    limit: int = Query(100, ge=1, le=200),
) -> list[ReplyDraftRead]:
    stmt = select(ReplyDraft).order_by(ReplyDraft.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(ReplyDraft.status == status)
    if conversation_id is not None:
        stmt = stmt.where(ReplyDraft.conversation_id == conversation_id)
    rows = db.execute(stmt).scalars().all()
    reads = [_draft_read(draft) for draft in rows]
    if rows:
        # Resolve the customer behind each draft so the Drafts drawer can show a
        # name instead of "Conversation #3".
        conversation_ids = {draft.conversation_id for draft in rows}
        conversation_contacts = {
            int(row[0]): row[1]
            for row in db.execute(
                select(Conversation.id, Conversation.contact_id).where(
                    Conversation.id.in_(conversation_ids)
                )
            ).all()
        }
        contact_ids = {cid for cid in conversation_contacts.values() if cid}
        contacts = (
            {
                contact.id: contact
                for contact in db.execute(
                    select(Contact).where(Contact.id.in_(contact_ids))
                ).scalars().all()
            }
            if contact_ids
            else {}
        )
        for read in reads:
            contact = contacts.get(conversation_contacts.get(read.conversation_id) or 0)
            if contact is not None:
                read.conversation_contact_name = contact.name or contact.phone_e164 or contact.phone_raw
                read.conversation_contact_phone = contact.phone_e164 or contact.phone_raw
    return reads


@router.patch("/drafts/{draft_id}", response_model=ReplyDraftRead)
def update_draft(draft_id: int, payload: ReplyDraftUpdate, db: DbSession) -> ReplyDraftRead:
    draft = _get_draft(db, draft_id)
    if draft.status == ReplyStatus.SENT:
        raise ConflictError("This draft has already been sent")
    if payload.body is not None:
        body = payload.body.strip()
        if not body:
            raise ValidationError("Draft body cannot be empty")
        draft.body = body
    if payload.language is not None:
        draft.language = payload.language
    db.flush()
    _audit(
        db,
        entity_type="reply_draft",
        entity_id=draft.id,
        action="update",
        after={"body": truncate(draft.body, 200), "language": draft.language},
    )
    return _draft_read(draft)


def _send_audio_reply(db: Session, provider: Any, to_number: str, body: str, language: str | None):
    """Synthesise speech then hand the file to the provider; returns OutboundResult."""
    from app.api.media import save_bytes

    registry = optional_import("app.services.ai.registry")
    tts = None
    if registry is not None and hasattr(registry, "get_tts"):
        try:
            tts = registry.get_tts(db)
        except Exception:  # pragma: no cover - provider configuration failure
            logger.warning("TTS provider unavailable", exc_info=True)
    if tts is None:
        raise IntegrationNotConfigured(
            "Text-to-speech is not configured. Add an ElevenLabs key in Settings or send text."
        )
    try:
        audio = tts.synthesize(body, language=(language or "en")[:2])
        if not getattr(audio, "data", None):
            raise RuntimeError("the speech provider returned no audio")
        suffix = ".mp3" if "mpeg" in (getattr(audio, "mime", "") or "") else ".ogg"
        relative, _size = save_bytes(audio.data, filename=f"reply{suffix}", subdir="outbox")
        from app.config import settings

        return provider.send_audio(db, to_number, settings.media_dir / relative)
    except (ValidationError, IntegrationNotConfigured):
        raise
    except Exception as exc:  # pragma: no cover - provider/network failure
        logger.warning("Audio reply failed: %s", exc)
        raise ExternalServiceError(f"Could not synthesise the reply: {exc}") from exc


@router.post("/drafts/{draft_id}/approve", response_model=MessageRead)
def approve_draft(
    draft_id: int,
    db: DbSession,
    payload: ReplyApproveRequest | None = None,
) -> MessageRead:
    """Approve a draft and send it through the active provider."""
    draft = _get_draft(db, draft_id)
    if draft.status == ReplyStatus.SENT and draft.sent_message_id:
        sent = db.get(Message, draft.sent_message_id)
        if sent is not None:
            return _message_read_single(db, sent)
    if draft.status == ReplyStatus.DISCARDED:
        raise ConflictError("This draft was discarded")
    body = ((payload.body if payload and payload.body else None) or draft.body or "").strip()
    if not body:
        raise ValidationError("Draft body is empty")
    conversation = _get_conversation(db, draft.conversation_id)
    contact = db.get(Contact, conversation.contact_id)
    if contact is None or not contact.phone_e164:
        raise ValidationError("The contact has no phone number; cannot send the reply")
    provider = get_whatsapp_provider(db)
    send_audio = bool(payload and payload.send_audio)
    if send_audio:
        result = _send_audio_reply(db, provider, contact.phone_e164, body, draft.language)
        kind = MessageKinds.AUDIO
    else:
        result = provider.send_text(db, contact.phone_e164, body)
        kind = MessageKinds.TEXT
    message = Message(
        conversation_id=conversation.id,
        contact_id=contact.id,
        external_id=result.external_id,
        provider=provider.name,
        direction=Directions.OUTBOUND,
        kind=kind,
        status=MessageStatus.SENT if result.ok else MessageStatus.FAILED,
        body=None if (send_audio and result.ok) else body,
        error=None if result.ok else truncate(result.error or "Send failed", 400),
        received_at=utcnow(),
    )
    db.add(message)
    db.flush()
    draft.body = body
    draft.status = ReplyStatus.SENT if result.ok else ReplyStatus.APPROVED
    draft.sent_message_id = message.id if result.ok else None
    draft.error = None if result.ok else truncate(result.error or "Send failed", 400)
    if result.ok:
        _touch_outbox(conversation, body)
    _audit(
        db,
        entity_type="reply_draft",
        entity_id=draft.id,
        action="approve_and_send" if result.ok else "approve_send_failed",
        after={
            "message_id": message.id,
            "provider": provider.name,
            "status": message.status,
            "error": draft.error,
        },
    )
    db.flush()
    return _message_read_single(db, message)


@router.post("/drafts/{draft_id}/discard", response_model=OkResponse)
def discard_draft(draft_id: int, db: DbSession) -> OkResponse:
    draft = _get_draft(db, draft_id)
    if draft.status == ReplyStatus.SENT:
        raise ConflictError("This draft has already been sent and cannot be discarded")
    draft.status = ReplyStatus.DISCARDED
    db.flush()
    _audit(
        db,
        entity_type="reply_draft",
        entity_id=draft.id,
        action="discard",
        after={"status": draft.status},
    )
    return OkResponse(message="Draft discarded")


# -------------------------------------------------------------------- upload
@router.post("/upload", response_model=MediaUploadResponse)
def upload_media(file: UploadFile = File(...)) -> MediaUploadResponse:
    """Contract path ``POST /api/inbox/upload`` (alias of the shared media upload)."""
    path, mime, size = save_upload(file)
    return MediaUploadResponse(ok=True, path=path, url=public_url(path), mime_type=mime, size=size)
