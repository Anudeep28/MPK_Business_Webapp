"""Phone calls and WhatsApp calls, their recordings, transcripts and summaries."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, json_type


class Call(Base, TimestampMixin):
    __tablename__ = "calls"
    __table_args__ = (
        Index("ix_calls_started_at", "started_at"),
        Index("ix_calls_contact_status", "contact_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    provider: Mapped[str] = mapped_column(String(30), default="twilio", nullable=False)
    provider_call_id: Mapped[str | None] = mapped_column(String(120), unique=True, index=True)
    direction: Mapped[str] = mapped_column(String(12), default="inbound", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="completed", nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(30), index=True)
    from_number: Mapped[str | None] = mapped_column(String(30))
    to_number: Mapped[str | None] = mapped_column(String(30))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    recording_path: Mapped[str | None] = mapped_column(String(500))
    recording_mime: Mapped[str | None] = mapped_column(String(120))
    transcript: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))
    summary: Mapped[str | None] = mapped_column(Text)
    next_action: Mapped[str | None] = mapped_column(String(300))
    message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    raw: Mapped[dict | None] = mapped_column(json_type())
    confidence: Mapped[float | None] = mapped_column(Float)
