"""Property listings (flats, plots, land, commercial) and their media."""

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
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, json_type


class Property(Base, TimestampMixin):
    __tablename__ = "properties"
    __table_args__ = (
        Index("ix_properties_txn_status", "transaction_type", "status"),
        Index("ix_properties_locality_type", "locality_norm", "property_type"),
        Index("ix_properties_price", "price_inr"),
        Index("ix_properties_active", "status", "deleted_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Human friendly public reference, e.g. MPK-P-0042 (assigned after insert).
    code: Mapped[str | None] = mapped_column(String(24), unique=True, index=True)

    title: Mapped[str | None] = mapped_column(String(240))
    description: Mapped[str | None] = mapped_column(Text)
    transaction_type: Mapped[str] = mapped_column(String(12), default="sale", nullable=False)
    property_type: Mapped[str] = mapped_column(String(30), default="flat", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)

    # --- location -----------------------------------------------------
    city: Mapped[str] = mapped_column(String(80), default="Pune", nullable=False)
    locality: Mapped[str | None] = mapped_column(String(120), index=True)
    locality_norm: Mapped[str | None] = mapped_column(String(120), index=True)
    locality_id: Mapped[int | None] = mapped_column(
        ForeignKey("localities.id", ondelete="SET NULL"), index=True
    )
    pincode: Mapped[str | None] = mapped_column(String(10), index=True)
    address: Mapped[str | None] = mapped_column(String(400))
    landmark: Mapped[str | None] = mapped_column(String(200))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)

    # --- size ---------------------------------------------------------
    # Canonical area is always stored in square feet; the original input is kept
    # so the owner can see exactly what the broker said (e.g. "2.5 guntha").
    area_sqft: Mapped[float | None] = mapped_column(Float)
    area_input_value: Mapped[float | None] = mapped_column(Float)
    area_input_unit: Mapped[str | None] = mapped_column(String(20))
    carpet_area_sqft: Mapped[float | None] = mapped_column(Float)
    plot_area_sqft: Mapped[float | None] = mapped_column(Float)

    # --- configuration -----------------------------------------------
    bhk: Mapped[float | None] = mapped_column(Float)
    bathrooms: Mapped[int | None] = mapped_column(Integer)
    balconies: Mapped[int | None] = mapped_column(Integer)
    floor_no: Mapped[int | None] = mapped_column(Integer)
    total_floors: Mapped[int | None] = mapped_column(Integer)
    floor_text: Mapped[str | None] = mapped_column(String(60))
    age_years: Mapped[int | None] = mapped_column(Integer)
    furnishing: Mapped[str | None] = mapped_column(String(20))
    parking: Mapped[str | None] = mapped_column(String(60))
    facing: Mapped[str | None] = mapped_column(String(30))
    ownership_type: Mapped[str | None] = mapped_column(String(30))
    availability: Mapped[str | None] = mapped_column(String(24))
    possession_date: Mapped[date | None] = mapped_column(Date)

    # --- commercial ---------------------------------------------------
    price_inr: Mapped[int | None] = mapped_column(BigInteger, index=True)
    price_negotiable: Mapped[bool | None] = mapped_column(Boolean)
    price_per_sqft: Mapped[float | None] = mapped_column(Float)
    deposit_inr: Mapped[int | None] = mapped_column(BigInteger)
    maintenance_inr: Mapped[int | None] = mapped_column(BigInteger)
    brokerage: Mapped[str | None] = mapped_column(String(120))
    price_notes: Mapped[str | None] = mapped_column(String(300))

    # --- legal / land -------------------------------------------------
    rera_id: Mapped[str | None] = mapped_column(String(60), index=True)
    survey_number: Mapped[str | None] = mapped_column(String(60), index=True)
    cts_number: Mapped[str | None] = mapped_column(String(60))
    khata_number: Mapped[str | None] = mapped_column(String(60))
    land_use: Mapped[str | None] = mapped_column(String(80))
    title_clear: Mapped[bool | None] = mapped_column(Boolean)
    legal_notes: Mapped[str | None] = mapped_column(Text)

    # --- content ------------------------------------------------------
    amenities: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    photos: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)

    # --- provenance ---------------------------------------------------
    source_channel: Mapped[str | None] = mapped_column(String(40))
    source_contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    source_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), index=True
    )
    source_label: Mapped[str | None] = mapped_column(String(200))

    # --- data engineering --------------------------------------------
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_notes: Mapped[str | None] = mapped_column(String(400))
    confidence: Mapped[float | None] = mapped_column(Float)
    quality_score: Mapped[float | None] = mapped_column(Float)
    duplicate_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("properties.id", ondelete="SET NULL"), index=True
    )
    dedupe_fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PropertyMedia(Base, TimestampMixin):
    __tablename__ = "property_media"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    property_id: Mapped[int] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), default="photo", nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    original_name: Mapped[str | None] = mapped_column(String(260))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    caption: Mapped[str | None] = mapped_column(String(300))
    # Gallery management / provenance ------------------------------------
    #: "manual" (owner upload), "meta" (WhatsApp Cloud API), "simulator", "twilio", "import".
    source: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)
    #: The inbound message this photo/document came from, when not a manual upload.
    source_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), index=True
    )
    source_contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    is_cover: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: SHA-256 of the file bytes; used to stop the same photo being saved twice.
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    auto_attached: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
