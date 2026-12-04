"""Conversations, messages and AI-drafted replies."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, json_type


class Conversation(Base, TimestampMixin):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("channel", "external_thread_id", name="uq_conversations_thread"),
        Index("ix_conversations_last_message", "last_message_at"),
        Index("ix_conversations_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(30), default="whatsapp", nullable=False)
    external_thread_id: Mapped[str | None] = mapped_column(String(160))
    subject: Mapped[str | None] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    unread_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_message_preview: Mapped[str | None] = mapped_column(String(280))
    language: Mapped[str | None] = mapped_column(String(8))
    owner_note: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base, TimestampMixin):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
        Index("ix_messages_external", "external_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(160), unique=True)
    provider: Mapped[str | None] = mapped_column(String(40))
    direction: Mapped[str] = mapped_column(String(12), default="inbound", nullable=False)
    kind: Mapped[str] = mapped_column(String(20), default="text", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="received", nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    transcript_language: Mapped[str | None] = mapped_column(String(8))
    transcript_provider: Mapped[str | None] = mapped_column(String(40))
    media_path: Mapped[str | None] = mapped_column(String(500))
    media_mime: Mapped[str | None] = mapped_column(String(120))
    media_size: Mapped[int | None] = mapped_column(Integer)
    media_duration_sec: Mapped[float | None] = mapped_column()
    media_original_name: Mapped[str | None] = mapped_column(String(260))
    location: Mapped[dict | None] = mapped_column(json_type())
    language: Mapped[str | None] = mapped_column(String(8))
    intent: Mapped[str | None] = mapped_column(String(40), index=True)
    reply_to_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    error: Mapped[str | None] = mapped_column(String(400))
    raw: Mapped[dict | None] = mapped_column(json_type())
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class ReplyDraft(Base, TimestampMixin):
    __tablename__ = "reply_drafts"
    __table_args__ = (Index("ix_reply_drafts_status", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    in_reply_to_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), index=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(8))
    provider: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    sent_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    error: Mapped[str | None] = mapped_column(String(400))
