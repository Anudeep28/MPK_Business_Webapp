"""Ingestion / simulator schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.extraction import ExtractionResult


class SimulatorTextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    from_number: str = "+919876543210"
    contact_name: str | None = None
    channel: str = "whatsapp"
    timestamp: datetime | None = None
    provider: str = "simulator"


class SimulatorCallRequest(BaseModel):
    from_number: str = "+919876543210"
    contact_name: str | None = None
    direction: str = "inbound"
    transcript: str | None = None
    duration_sec: int = 95
    language: str | None = None
    outcome: str = "connected"


class SimulatorAudioRequest(BaseModel):
    from_number: str = "+919876543210"
    contact_name: str | None = None
    transcript_hint: str | None = None
    duration_sec: float | None = None


class IngestTextPayload(BaseModel):
    provider: str = "simulator"
    external_message_id: str | None = None
    from_number: str
    contact_name: str | None = None
    text: str
    timestamp: datetime | None = None
    channel: str = "whatsapp"


class IngestAudioPayload(BaseModel):
    provider: str = "simulator"
    external_message_id: str | None = None
    from_number: str
    contact_name: str | None = None
    media_path: str
    mime_type: str | None = None
    duration_sec: float | None = None
    transcript_override: str | None = None
    timestamp: datetime | None = None
    channel: str = "whatsapp"


class IngestCallPayload(BaseModel):
    provider: str = "simulator"
    external_call_id: str | None = None
    from_number: str
    contact_name: str | None = None
    direction: str = "inbound"
    transcript: str | None = None
    recording_path: str | None = None
    duration_sec: int | None = None
    language: str | None = None
    outcome: str = "connected"
    started_at: datetime | None = None


class IngestResponse(ExtractionResult):
    call_id: int | None = None
    review_items: int = 0


class TranscribeRequest(BaseModel):
    language: str | None = None
    transcript_hint: str | None = None


class TranscribeResponse(BaseModel):
    ok: bool
    transcript: str | None = None
    language: str | None = None
    provider: str | None = None
    duration_ms: int | None = None
    error: str | None = None


class WebhookAck(BaseModel):
    ok: bool = True
    received: int = 0
    processed: int = 0
    errors: list[str] = []


class MediaUploadResponse(BaseModel):
    ok: bool
    path: str
    url: str
    mime_type: str | None = None
    size: int = 0
