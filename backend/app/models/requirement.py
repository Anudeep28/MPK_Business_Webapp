"""Buyer / tenant requirements and property-requirement matches."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, json_type


class Requirement(Base, TimestampMixin):
    """What a buyer or tenant is looking for."""

    __tablename__ = "requirements"
    __table_args__ = (
        Index("ix_requirements_intent_status", "intent", "status"),
        Index("ix_requirements_budget", "budget_min", "budget_max"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    intent: Mapped[str] = mapped_column(String(12), default="buy", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="new", nullable=False, index=True)

    property_types: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    localities: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    pincodes: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)

    budget_min: Mapped[int | None] = mapped_column(BigInteger)
    budget_max: Mapped[int | None] = mapped_column(BigInteger)
    area_min_sqft: Mapped[float | None] = mapped_column(Float)
    area_max_sqft: Mapped[float | None] = mapped_column(Float)
    bhk: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    furnishing: Mapped[str | None] = mapped_column(String(20))
    floor_preference: Mapped[str | None] = mapped_column(String(60))
    facing_preference: Mapped[str | None] = mapped_column(String(30))
    parking_required: Mapped[bool | None] = mapped_column(Boolean)
    loan_required: Mapped[bool | None] = mapped_column(Boolean)
    possession_by: Mapped[date | None] = mapped_column(Date)

    urgency: Mapped[str | None] = mapped_column(String(30))
    purpose: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))

    confidence: Mapped[float | None] = mapped_column(Float)
    quality_score: Mapped[float | None] = mapped_column(Float)
    source_channel: Mapped[str | None] = mapped_column(String(40))
    source_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), index=True
    )
    source_contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    dedupe_fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    last_matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    converted_property_id: Mapped[int | None] = mapped_column(
        ForeignKey("properties.id", ondelete="SET NULL")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Match(Base, TimestampMixin):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("property_id", "requirement_id", name="uq_matches_pair"),
        Index("ix_matches_requirement_score", "requirement_id", "score"),
        Index("ix_matches_property_score", "property_id", "score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id", ondelete="CASCADE"), nullable=False, index=True
    )
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    reasons: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="suggested", nullable=False)
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    owner_note: Mapped[str | None] = mapped_column(String(400))
