"""Contacts (buyers, sellers, brokers, tenants) and the Pune locality gazetteer."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, json_type


class Contact(Base, TimestampMixin):
    __tablename__ = "contacts"
    __table_args__ = (
        Index("ix_contacts_name_norm", "name_norm"),
        Index("ix_contacts_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone_e164: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)
    phone_raw: Mapped[str | None] = mapped_column(String(40))
    whatsapp_id: Mapped[str | None] = mapped_column(String(60), index=True)
    name: Mapped[str | None] = mapped_column(String(160), index=True)
    name_norm: Mapped[str | None] = mapped_column(String(160))
    company: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200))
    # JSON list of role strings (buyer / seller / broker / tenant ...)
    roles: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    languages: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    tags: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    source_channel: Mapped[str | None] = mapped_column(String(40))
    source_ref: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    merged_into_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )
    dedupe_fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    quality_score: Mapped[float | None] = mapped_column(Float)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Locality(Base, TimestampMixin):
    """Pune (and nearby) locality dictionary with aliases + price benchmarks.

    ``ppsf_min``/``ppsf_max`` are indicative ₹ per built-up sq.ft. bands used by
    the integrity checks and by the buyer-listing matcher.  They are editable
    from Settings so the business owner can tune them with local knowledge.
    """

    __tablename__ = "localities"
    __table_args__ = (Index("ix_localities_city_name", "city", "name_norm"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city: Mapped[str] = mapped_column(String(80), default="Pune", nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    name_norm: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    aliases: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    pincode: Mapped[str | None] = mapped_column(String(10))
    zone: Mapped[str | None] = mapped_column(String(60))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    ppsf_min: Mapped[float | None] = mapped_column(Float)
    ppsf_max: Mapped[float | None] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
