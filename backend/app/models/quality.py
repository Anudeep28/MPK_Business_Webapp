"""Data-engineering artefacts: review queue, quality runs and merge history."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, utcnow, json_type


class ReviewItem(Base, TimestampMixin):
    """A pending human decision (duplicate, integrity problem, low-confidence AI).

    Everything the pipeline is not confident about ends up here instead of being
    silently written, so the business owner always has a clean "to review" list.
    """

    __tablename__ = "review_items"
    __table_args__ = (
        Index("ix_review_items_status_kind", "status", "kind"),
        Index("ix_review_items_entity", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(30))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict | None] = mapped_column(json_type())
    resolution: Mapped[dict | None] = mapped_column(json_type())
    resolved_by: Mapped[str | None] = mapped_column(String(40))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_extraction_id: Mapped[int | None] = mapped_column(
        ForeignKey("extractions.id", ondelete="SET NULL")
    )


class MergeRecord(Base):
    """Immutable record of an automatic or manual duplicate merge."""

    __tablename__ = "merge_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False)
    master_id: Mapped[int] = mapped_column(Integer, nullable=False)
    merged_ids: Mapped[list] = mapped_column(json_type(), default=list, nullable=False)
    score: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(String(400))
    snapshot: Mapped[dict | None] = mapped_column(json_type())
    created_by: Mapped[str] = mapped_column(String(40), default="system", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class DataQualityRun(Base):
    __tablename__ = "data_quality_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[float | None] = mapped_column(Float)
    stats: Mapped[dict | None] = mapped_column(json_type())
    findings_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    triggered_by: Mapped[str] = mapped_column(String(40), default="manual", nullable=False)
