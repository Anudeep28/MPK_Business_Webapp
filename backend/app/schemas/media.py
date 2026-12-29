"""Schemas for inbound (Inbox) media waiting to be saved to a property."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class InboxMediaRead(BaseModel):
    """An inbound photo/document that is not attached to any property yet."""

    message_id: int
    conversation_id: int
    contact_id: int | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    provider: str | None = None
    kind: str = "image"
    media_url: str
    media_original_name: str | None = None
    media_mime: str | None = None
    caption: str | None = None
    received_at: datetime | None = None
