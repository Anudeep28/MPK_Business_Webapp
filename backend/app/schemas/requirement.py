"""Requirement and match schemas."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.property import PropertyMini


class RequirementBase(BaseModel):
    intent: str = "buy"
    property_types: list[str] = Field(default_factory=list)
    localities: list[str] = Field(default_factory=list)
    pincodes: list[str] = Field(default_factory=list)
    budget_min: int | None = Field(None, ge=0)
    budget_max: int | None = Field(None, ge=0)
    area_min_sqft: float | None = Field(None, ge=0)
    area_max_sqft: float | None = Field(None, ge=0)
    bhk: list[float] = Field(default_factory=list)
    furnishing: str | None = None
    floor_preference: str | None = None
    facing_preference: str | None = None
    parking_required: bool | None = None
    loan_required: bool | None = None
    possession_by: date | None = None
    urgency: str | None = None
    purpose: str | None = None
    notes: str | None = None
    language: str | None = None


class RequirementCreate(RequirementBase):
    contact_id: int | None = None
    source_channel: str | None = None
    status: str = "new"


class RequirementUpdate(BaseModel):
    intent: str | None = None
    status: str | None = None
    property_types: list[str] | None = None
    localities: list[str] | None = None
    pincodes: list[str] | None = None
    budget_min: int | None = None
    budget_max: int | None = None
    area_min_sqft: float | None = None
    area_max_sqft: float | None = None
    bhk: list[float] | None = None
    furnishing: str | None = None
    floor_preference: str | None = None
    facing_preference: str | None = None
    parking_required: bool | None = None
    loan_required: bool | None = None
    possession_by: date | None = None
    urgency: str | None = None
    purpose: str | None = None
    notes: str | None = None
    contact_id: int | None = None


class RequirementRead(RequirementBase, ORMModel):
    id: int
    contact_id: int | None = None
    status: str = "new"
    confidence: float | None = None
    quality_score: float | None = None
    source_channel: str | None = None
    source_message_id: int | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    match_count: int = 0
    best_match_score: float | None = None
    last_matched_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MatchRead(ORMModel):
    id: int
    property_id: int
    requirement_id: int
    score: float
    reasons: list[dict] = []
    status: str = "suggested"
    shared_at: datetime | None = None
    owner_note: str | None = None
    created_at: datetime | None = None
    property: PropertyMini | None = None
    requirement: RequirementRead | None = None


class MatchUpdate(BaseModel):
    status: str | None = None
    owner_note: str | None = None


class MatchQuery(BaseModel):
    status: str | None = None
    min_score: float | None = None
    page: int = 1
    page_size: int = 25
