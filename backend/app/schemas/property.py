"""Property schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ORMModel

TransactionType = Literal["sale", "rent"]
PropertyType = Literal[
    "flat",
    "rowhouse",
    "villa",
    "bungalow",
    "plot",
    "land",
    "agricultural_land",
    "shop",
    "office",
    "showroom",
    "warehouse",
    "industrial_shed",
    "pg",
    "other",
]
PropertyStatus = Literal[
    "draft",
    "active",
    "under_review",
    "on_hold",
    "sold",
    "rented",
    "expired",
    "duplicate",
    "inactive",
]


class PropertyBase(BaseModel):
    title: str | None = Field(None, max_length=240)
    description: str | None = None
    transaction_type: TransactionType = "sale"
    property_type: PropertyType = "flat"
    status: PropertyStatus = "active"

    city: str = "Pune"
    locality: str | None = None
    pincode: str | None = Field(None, max_length=10)
    address: str | None = None
    landmark: str | None = None
    latitude: float | None = None
    longitude: float | None = None

    area_sqft: float | None = Field(None, ge=0)
    area_input_value: float | None = Field(None, ge=0)
    area_input_unit: str | None = None
    carpet_area_sqft: float | None = Field(None, ge=0)
    plot_area_sqft: float | None = Field(None, ge=0)

    bhk: float | None = Field(None, ge=0, le=20)
    bathrooms: int | None = Field(None, ge=0, le=30)
    balconies: int | None = Field(None, ge=0, le=20)
    floor_no: int | None = None
    total_floors: int | None = None
    floor_text: str | None = None
    age_years: int | None = Field(None, ge=0, le=150)
    furnishing: str | None = None
    parking: str | None = None
    facing: str | None = None
    ownership_type: str | None = None
    availability: str | None = None
    possession_date: date | None = None

    price_inr: int | None = Field(None, ge=0)
    price_negotiable: bool | None = None
    deposit_inr: int | None = Field(None, ge=0)
    maintenance_inr: int | None = Field(None, ge=0)
    brokerage: str | None = None
    price_notes: str | None = None

    rera_id: str | None = None
    survey_number: str | None = None
    cts_number: str | None = None
    khata_number: str | None = None
    land_use: str | None = None
    title_clear: bool | None = None
    legal_notes: str | None = None

    amenities: list[str] = Field(default_factory=list)
    photos: list[dict] = Field(default_factory=list)
    notes: str | None = None
    source_channel: str | None = None
    source_label: str | None = None
    verified: bool = False
    verification_notes: str | None = None


class PropertyCreate(PropertyBase):
    source_contact_id: int | None = None


class PropertyUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    transaction_type: TransactionType | None = None
    property_type: PropertyType | None = None
    status: PropertyStatus | None = None
    city: str | None = None
    locality: str | None = None
    pincode: str | None = None
    address: str | None = None
    landmark: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    area_sqft: float | None = None
    area_input_value: float | None = None
    area_input_unit: str | None = None
    carpet_area_sqft: float | None = None
    plot_area_sqft: float | None = None
    bhk: float | None = None
    bathrooms: int | None = None
    balconies: int | None = None
    floor_no: int | None = None
    total_floors: int | None = None
    floor_text: str | None = None
    age_years: int | None = None
    furnishing: str | None = None
    parking: str | None = None
    facing: str | None = None
    ownership_type: str | None = None
    availability: str | None = None
    possession_date: date | None = None
    price_inr: int | None = None
    price_negotiable: bool | None = None
    deposit_inr: int | None = None
    maintenance_inr: int | None = None
    brokerage: str | None = None
    price_notes: str | None = None
    rera_id: str | None = None
    survey_number: str | None = None
    cts_number: str | None = None
    khata_number: str | None = None
    land_use: str | None = None
    title_clear: bool | None = None
    legal_notes: str | None = None
    amenities: list[str] | None = None
    photos: list[dict] | None = None
    notes: str | None = None
    source_label: str | None = None
    source_contact_id: int | None = None
    verified: bool | None = None
    verification_notes: str | None = None
    status_note: str | None = None


class PropertyMediaRead(ORMModel):
    id: int
    property_id: int
    kind: str
    path: str
    mime_type: str | None = None
    caption: str | None = None
    url: str | None = None
    original_name: str | None = None
    size_bytes: int | None = None
    source: str = "manual"
    source_message_id: int | None = None
    source_contact_id: int | None = None
    source_contact_name: str | None = None
    conversation_id: int | None = None
    auto_attached: bool = False
    is_cover: bool = False
    sort_order: int = 0
    created_at: datetime | None = None


class PropertyMediaUpdate(BaseModel):
    """Partial update for one gallery item (caption and/or cover flag)."""

    caption: str | None = Field(default=None, max_length=300)
    is_cover: bool | None = None


class AttachMessageMediaRequest(BaseModel):
    """Attach the media of one or more inbound messages to a property."""

    message_ids: list[int] = Field(min_length=1, max_length=50)


class MediaUploadError(BaseModel):
    filename: str | None = None
    message: str


class PropertyMediaBulkResult(BaseModel):
    added: list[PropertyMediaRead] = []
    duplicates: list[PropertyMediaRead] = []
    errors: list[MediaUploadError] = []


class PropertyRead(PropertyBase, ORMModel):
    id: int
    code: str | None = None
    locality_norm: str | None = None
    locality_id: int | None = None
    price_per_sqft: float | None = None
    confidence: float | None = None
    quality_score: float | None = None
    duplicate_of_id: int | None = None
    source_contact_id: int | None = None
    source_message_id: int | None = None
    last_seen_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PropertyDetail(PropertyRead):
    media: list[PropertyMediaRead] = []
    source_contact_name: str | None = None
    duplicate_candidates: list["PropertyMini"] = []
    issues: list[str] = []


class PropertyMini(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str | None = None
    title: str | None = None
    transaction_type: str | None = None
    property_type: str | None = None
    locality: str | None = None
    price_inr: int | None = None
    area_sqft: float | None = None
    bhk: float | None = None
    status: str | None = None


class PropertyListItem(PropertyRead):
    source_contact_name: str | None = None
    photo_count: int = 0
    cover_photo_url: str | None = None
    match_count: int = 0


class PropertyQuery(BaseModel):
    q: str | None = None
    transaction_type: str | None = None
    property_type: str | None = None
    status: str | None = None
    locality: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    min_area: float | None = None
    max_area: float | None = None
    bhk: float | None = None
    source_contact_id: int | None = None
    verified: bool | None = None
    page: int = 1
    page_size: int = 25
    sort: str = "-created_at"


PropertyDetail.model_rebuild()
