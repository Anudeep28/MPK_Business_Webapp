"""Data quality / review queue schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.property import PropertyMini
from app.schemas.task import TaskRead


class ReviewItemRead(ORMModel):
    id: int
    kind: str
    severity: str
    status: str
    title: str
    detail: str | None = None
    entity_type: str | None = None
    entity_id: int | None = None
    payload: dict | None = None
    resolution: dict | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime | None = None
    # Enrichment for the UI
    entity_label: str | None = None
    duplicate_properties: list[PropertyMini] = []


class ReviewResolveRequest(BaseModel):
    action: str = "resolve"  # resolve | dismiss
    note: str | None = None
    resolution: dict | None = None


class ReviewQuery(BaseModel):
    status: str = "open"
    kind: str | None = None
    severity: str | None = None
    page: int = 1
    page_size: int = 25


class DuplicateCandidate(BaseModel):
    property: PropertyMini
    score: float
    reasons: list[str] = []


class DuplicateGroup(BaseModel):
    group_key: str
    score: float
    properties: list[DuplicateCandidate]
    review_item_id: int | None = None


class MergePropertiesRequest(BaseModel):
    master_id: int
    merge_ids: list[int]
    field_choices: dict[str, Any] | None = None
    note: str | None = None


class MergeContactsRequest(BaseModel):
    master_id: int
    merge_ids: list[int]
    note: str | None = None


class MergeResult(BaseModel):
    master_id: int
    merged_ids: list[int]
    merge_record_id: int
    message: str = "Merged"


class IntegrityIssue(BaseModel):
    rule: str
    severity: str
    entity_type: str
    entity_id: int
    label: str
    message: str
    field: str | None = None
    suggested_value: Any | None = None


class QualitySnapshot(BaseModel):
    score: float = 0.0
    completeness: float = 0.0
    validity: float = 0.0
    uniqueness: float = 0.0
    freshness: float = 0.0
    total_properties: int = 0
    total_contacts: int = 0
    total_requirements: int = 0
    duplicates_open: int = 0
    integrity_open: int = 0
    missing_price: int = 0
    missing_area: int = 0
    missing_locality: int = 0
    unverified: int = 0
    last_run_at: datetime | None = None


class QualityOverview(BaseModel):
    snapshot: QualitySnapshot
    issues_by_rule: list[dict] = []
    issues_by_severity: dict[str, int] = {}
    duplicate_groups: list[DuplicateGroup] = []
    recent_issues: list[IntegrityIssue] = []
    trends: list[dict] = []
    open_tasks: list[TaskRead] = []


class QualityScanRequest(BaseModel):
    auto_merge: bool = False
    limit: int = 500


class QualityScanResult(BaseModel):
    run_id: int
    duplicates_found: int
    duplicate_groups: int
    auto_merged: int
    integrity_issues: int
    review_items_created: int
    score: float
    duration_ms: int
    message: str


class DataQualityRunRead(ORMModel):
    id: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    score: float | None = None
    stats: dict | None = None
    findings_count: int = 0
    triggered_by: str = "manual"
