"""Contact and locality schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ContactBase(BaseModel):
    name: str | None = Field(None, max_length=160)
    company: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=200)
    phone_raw: str | None = Field(None, max_length=40)
    roles: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None
    source_channel: str | None = None
    source_ref: str | None = None


class ContactCreate(ContactBase):
    phone_e164: str | None = Field(None, max_length=20)


class ContactUpdate(BaseModel):
    name: str | None = None
    company: str | None = None
    email: str | None = None
    phone_e164: str | None = None
    roles: list[str] | None = None
    languages: list[str] | None = None
    tags: list[str] | None = None
    notes: str | None = None
    status: str | None = None


class ContactRead(ORMModel):
    id: int
    phone_e164: str | None = None
    phone_raw: str | None = None
    whatsapp_id: str | None = None
    name: str | None = None
    company: str | None = None
    email: str | None = None
    roles: list[str] = []
    languages: list[str] = []
    tags: list[str] = []
    notes: str | None = None
    status: str = "active"
    source_channel: str | None = None
    quality_score: float | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ContactListItem(ContactRead):
    property_count: int = 0
    requirement_count: int = 0
    open_conversations: int = 0


class ContactMergeRequest(BaseModel):
    master_id: int
    merge_ids: list[int]
    note: str | None = None


class LocalityRead(ORMModel):
    id: int
    city: str
    name: str
    aliases: list[str] = []
    pincode: str | None = None
    zone: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    ppsf_min: float | None = None
    ppsf_max: float | None = None
    is_active: bool = True


class LocalityCreate(BaseModel):
    name: str
    city: str = "Pune"
    aliases: list[str] = Field(default_factory=list)
    pincode: str | None = None
    zone: str | None = None
    ppsf_min: float | None = None
    ppsf_max: float | None = None


class LocalityUpdate(BaseModel):
    aliases: list[str] | None = None
    pincode: str | None = None
    zone: str | None = None
    ppsf_min: float | None = None
    ppsf_max: float | None = None
    is_active: bool | None = None


class ContactQuery(BaseModel):
    q: str | None = None
    role: str | None = None
    status: str | None = None
    page: int = 1
    page_size: int = 25
