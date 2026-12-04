"""Call schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class CallRead(ORMModel):
    id: int
    contact_id: int | None = None
    conversation_id: int | None = None
    provider: str
    provider_call_id: str | None = None
    direction: str
    status: str
    outcome: str | None = None
    from_number: str | None = None
    to_number: str | None = None
    started_at: datetime | None = None
    answered_at: datetime | None = None
    ended_at: datetime | None = None
    duration_sec: int | None = None
    recording_path: str | None = None
    transcript: str | None = None
    language: str | None = None
    summary: str | None = None
    next_action: str | None = None
    confidence: float | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    created_at: datetime | None = None


class CallCreate(BaseModel):
    """Manual call log (also used by the Test Console)."""

    from_number: str | None = None
    to_number: str | None = None
    direction: str = "inbound"
    provider: str = "simulator"
    outcome: str = "connected"
    status: str = "completed"
    started_at: datetime | None = None
    duration_sec: int | None = Field(None, ge=0)
    transcript: str | None = None
    language: str | None = None
    summary: str | None = None
    recording_path: str | None = None
    contact_name: str | None = None
    contact_id: int | None = None


class CallUpdate(BaseModel):
    outcome: str | None = None
    summary: str | None = None
    next_action: str | None = None
    transcript: str | None = None
    language: str | None = None
    contact_id: int | None = None


class CallQuery(BaseModel):
    q: str | None = None
    direction: str | None = None
    outcome: str | None = None
    page: int = 1
    page_size: int = 25


class CallSummaryRequest(BaseModel):
    transcript: str | None = None
