"""Dashboard schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import NamedCount, TimeSeriesPoint
from app.schemas.quality import QualitySnapshot


class Kpi(BaseModel):
    key: str
    label: str
    value: float | int
    suffix: str | None = None
    delta_pct: float | None = None
    hint: str | None = None
    tone: str = "default"  # default | positive | warning | danger


class ActivityItem(BaseModel):
    kind: str
    title: str
    subtitle: str | None = None
    timestamp: datetime | None = None
    ref_type: str | None = None
    ref_id: int | None = None
    badge: str | None = None


class ActionItem(BaseModel):
    key: str
    title: str
    detail: str | None = None
    count: int = 0
    href: str | None = None
    tone: str = "default"


class DashboardSummary(BaseModel):
    kpis: list[Kpi] = []
    properties_by_status: list[NamedCount] = []
    properties_by_locality: list[NamedCount] = []
    requirements_by_intent: list[NamedCount] = []
    source_mix: list[NamedCount] = []
    messages_7d: list[TimeSeriesPoint] = []
    listings_7d: list[TimeSeriesPoint] = []
    recent_activity: list[ActivityItem] = []
    pending_actions: list[ActionItem] = []
    quality: QualitySnapshot | None = None
    top_matches: list[dict] = []
    generated_at: datetime | None = None
