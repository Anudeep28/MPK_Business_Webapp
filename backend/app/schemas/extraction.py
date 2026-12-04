"""AI extraction schemas (the JSON contract the LLM must return)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.enums import (
    PROPERTY_TYPE_VALUES,
    TRANSACTION_VALUES,
    Furnishing,
    OwnershipType,
    RequirementIntent,
    Urgency,
)
from app.schemas.common import ORMModel


def _clean_enum(value: Any, allowed: tuple[str, ...], default: str | None) -> str | None:
    if value is None:
        return default
    text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "apartment": "flat",
        "flat_apartment": "flat",
        "house": "bungalow",
        "row_house": "rowhouse",
        "residential_plot": "plot",
        "plot_land": "land",
        "agri_land": "agricultural_land",
        "commercial_land": "land",
        "shop_showroom": "showroom",
        "shed": "industrial_shed",
        "godown": "warehouse",
        "buy": "buy",
        "purchase": "buy",
        "rental": "rent",
        "semi_furnished": "semi_furnished",
        "semifurnished": "semi_furnished",
        "semi-furnished": "semi_furnished",
        "un_furnished": "unfurnished",
    }
    text = aliases.get(text, text)
    return text if text in allowed else default


class ExtractedProperty(BaseModel):
    """Structured property information extracted from one message/call."""

    title: str | None = None
    transaction_type: str | None = None
    property_type: str | None = None
    city: str | None = None
    locality: str | None = None
    pincode: str | None = None
    address: str | None = None
    landmark: str | None = None
    area_value: float | None = None
    area_unit: str | None = None
    area_sqft: float | None = None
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
    rera_id: str | None = None
    survey_number: str | None = None
    cts_number: str | None = None
    khata_number: str | None = None
    land_use: str | None = None
    amenities: list[str] = Field(default_factory=list)
    photo_captions: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("transaction_type")
    @classmethod
    def _txn(cls, value: Any) -> str | None:
        return _clean_enum(value, TRANSACTION_VALUES, None)

    @field_validator("property_type")
    @classmethod
    def _ptype(cls, value: Any) -> str | None:
        return _clean_enum(value, PROPERTY_TYPE_VALUES, None)

    @field_validator("furnishing")
    @classmethod
    def _furn(cls, value: Any) -> str | None:
        return _clean_enum(
            value,
            (Furnishing.UNFURNISHED, Furnishing.SEMI_FURNISHED, Furnishing.FURNISHED),
            None,
        )

    @field_validator("ownership_type")
    @classmethod
    def _owner(cls, value: Any) -> str | None:
        return _clean_enum(
            value,
            (
                OwnershipType.FREEHOLD,
                OwnershipType.LEASEHOLD,
                OwnershipType.SOCIETY,
                OwnershipType.POWER_OF_ATTORNEY,
            ),
            None,
        )


class ExtractedRequirement(BaseModel):
    """What a buyer/tenant is looking for."""

    intent: str | None = None
    property_types: list[str] = Field(default_factory=list)
    localities: list[str] = Field(default_factory=list)
    pincodes: list[str] = Field(default_factory=list)
    budget_min_inr: int | None = None
    budget_max_inr: int | None = None
    area_min_sqft: float | None = None
    area_max_sqft: float | None = None
    bhk: list[float] = Field(default_factory=list)
    furnishing: str | None = None
    floor_preference: str | None = None
    parking_required: bool | None = None
    loan_required: bool | None = None
    urgency: str | None = None
    purpose: str | None = None
    possession_by: date | None = None
    notes: str | None = None

    @field_validator("intent")
    @classmethod
    def _intent(cls, value: Any) -> str | None:
        return _clean_enum(value, (RequirementIntent.BUY, RequirementIntent.RENT), None)

    @field_validator("property_types")
    @classmethod
    def _types(cls, value: list[str]) -> list[str]:
        out = []
        for item in value or []:
            cleaned = _clean_enum(item, PROPERTY_TYPE_VALUES, None)
            if cleaned and cleaned not in out:
                out.append(cleaned)
        return out

    @field_validator("urgency")
    @classmethod
    def _urgency(cls, value: Any) -> str | None:
        return _clean_enum(
            value,
            (
                Urgency.IMMEDIATE,
                Urgency.ONE_TO_THREE_MONTHS,
                Urgency.THREE_TO_SIX_MONTHS,
                Urgency.FLEXIBLE,
            ),
            None,
        )


class ExtractionPayload(BaseModel):
    """Top level structured output of the extractor."""

    intent: str = "general"  # property_offer | requirement | enquiry | general | spam
    language: str | None = None
    summary: str | None = None
    confidence: float = 0.0
    property: ExtractedProperty | None = None
    requirement: ExtractedRequirement | None = None
    contact_name: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reply_suggestion: str | None = None


class ExtractionRead(ORMModel):
    id: int
    message_id: int | None = None
    call_id: int | None = None
    contact_id: int | None = None
    kind: str
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    parsed: dict | None = None
    confidence: float | None = None
    status: str
    error: str | None = None
    applied_property_id: int | None = None
    applied_requirement_id: int | None = None
    created_at: datetime | None = None


class ExtractionRequest(BaseModel):
    force: bool = False
    language: str | None = None


class ExtractionResult(BaseModel):
    """What the ingest pipeline returns to callers (simulator / webhook)."""

    ok: bool = True
    message_id: int | None = None
    conversation_id: int | None = None
    contact_id: int | None = None
    extracted: ExtractionPayload | None = None
    property_id: int | None = None
    requirement_id: int | None = None
    review_item_ids: list[int] = Field(default_factory=list)
    match_ids: list[int] = Field(default_factory=list)
    reply_draft_id: int | None = None
    duplicates: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    language: str | None = None
    provider: str | None = None
