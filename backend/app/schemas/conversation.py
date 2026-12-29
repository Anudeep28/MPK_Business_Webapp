"""Conversation, message and reply-draft schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.extraction import ExtractionRead


class MessagePropertyAttachment(BaseModel):
    """A property gallery item whose photo/document came from this message."""

    media_id: int
    property_id: int
    property_code: str | None = None
    property_title: str | None = None
    kind: str = "photo"
    is_cover: bool = False


class MessageRead(ORMModel):
    id: int
    conversation_id: int
    contact_id: int | None = None
    external_id: str | None = None
    provider: str | None = None
    direction: str
    kind: str
    status: str
    body: str | None = None
    transcript: str | None = None
    transcript_language: str | None = None
    transcript_provider: str | None = None
    media_path: str | None = None
    media_mime: str | None = None
    media_duration_sec: float | None = None
    media_original_name: str | None = None
    location: dict | None = None
    language: str | None = None
    intent: str | None = None
    error: str | None = None
    received_at: datetime | None = None
    created_at: datetime | None = None
    extraction: ExtractionRead | None = None
    reply_draft: "ReplyDraftRead | None" = None
    property_attachments: list[MessagePropertyAttachment] = []


class MessageCreate(BaseModel):
    body: str = Field(min_length=1)
    kind: str = "text"
    send_now: bool = True


class ConversationRead(ORMModel):
    id: int
    contact_id: int
    channel: str
    subject: str | None = None
    status: str = "open"
    unread_count: int = 0
    last_message_at: datetime | None = None
    last_message_preview: str | None = None
    language: str | None = None
    owner_note: str | None = None
    created_at: datetime | None = None


class ConversationListItem(ConversationRead):
    contact_name: str | None = None
    contact_phone: str | None = None
    contact_roles: list[str] = []
    last_intent: str | None = None
    pending_reply: bool = False
    message_count: int = 0


class ConversationDetail(ConversationRead):
    contact: dict | None = None
    messages: list[MessageRead] = []
    draft: "ReplyDraftRead | None" = None
    linked_properties: list[dict] = []
    linked_requirements: list[dict] = []


class ConversationUpdate(BaseModel):
    status: str | None = None
    owner_note: str | None = None
    subject: str | None = None


class ReplyDraftRead(ORMModel):
    id: int
    conversation_id: int
    contact_id: int | None = None
    in_reply_to_message_id: int | None = None
    body: str
    language: str | None = None
    provider: str | None = None
    model: str | None = None
    status: str = "draft"
    sent_message_id: int | None = None
    error: str | None = None
    created_at: datetime | None = None
    # Enriched by GET /inbox/drafts so the Drafts drawer can show who a draft is for.
    conversation_contact_name: str | None = None
    conversation_contact_phone: str | None = None


class ReplyDraftCreate(BaseModel):
    conversation_id: int
    body: str | None = None
    language: str | None = None
    in_reply_to_message_id: int | None = None
    tone: str = "professional"


class ReplyDraftUpdate(BaseModel):
    body: str | None = None
    language: str | None = None


class ReplyApproveRequest(BaseModel):
    body: str | None = None
    send_audio: bool = False


class InboxStats(BaseModel):
    open_conversations: int = 0
    unread_messages: int = 0
    awaiting_approval: int = 0
    messages_today: int = 0
    ai_processed_today: int = 0


class ReplyDraftList(BaseModel):
    items: list[ReplyDraftRead] = []


MessageRead.model_rebuild()
ConversationDetail.model_rebuild()
