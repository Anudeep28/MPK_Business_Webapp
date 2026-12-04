"""Data-quality endpoints: overview, review queue, scan runs and duplicates."""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import DbSession, Paging
from app.models import DataQualityRun, Property, ReviewItem
from app.schemas.common import Page
from app.schemas.property import PropertyMini
from app.schemas.quality import (
    DataQualityRunRead,
    DuplicateGroup,
    QualityOverview,
    QualityScanRequest,
    QualityScanResult,
    ReviewItemRead,
    ReviewResolveRequest,
)
from app.services import matching, quality
from app.utils.crud import paginate

router = APIRouter(prefix="/quality", tags=["Data quality"])


def _duplicate_property_minis(db: DbSession, item: ReviewItem) -> list[PropertyMini]:
    """Load the PropertyMini rows a duplicate review item refers to."""
    if item.kind != "duplicate_property":
        return []
    payload = item.payload or {}
    ids: list[int] = []
    for candidate in payload.get("candidates") or []:
        property_id = candidate.get("property_id") if isinstance(candidate, dict) else None
        if property_id is not None:
            ids.append(int(property_id))
    for property_id in payload.get("property_ids") or []:
        ids.append(int(property_id))
    if item.entity_id is not None:
        ids.insert(0, int(item.entity_id))
    ordered: list[int] = []
    for property_id in ids:
        if property_id not in ordered:
            ordered.append(property_id)
    if not ordered:
        return []
    rows = db.execute(select(Property).where(Property.id.in_(ordered))).scalars().all()
    by_id = {prop.id: prop for prop in rows}
    return [
        matching.property_mini(by_id[property_id])
        for property_id in ordered
        if property_id in by_id
    ]


def _review_read(db: DbSession, item: ReviewItem) -> ReviewItemRead:
    read = ReviewItemRead.model_validate(item)
    read.entity_label = quality.entity_label(db, item.entity_type, item.entity_id)
    read.duplicate_properties = _duplicate_property_minis(db, item)
    return read


@router.get("/overview", response_model=QualityOverview)
def quality_overview(db: DbSession) -> QualityOverview:
    """Snapshot + issue breakdown + duplicate groups + 14-day trend + open tasks."""
    return quality.overview(db)


@router.get("/reviews", response_model=Page[ReviewItemRead])
def list_reviews(
    db: DbSession,
    paging: Paging,
    status: str | None = Query("open", description="open|resolved|dismissed|all"),
    kind: str | None = Query(None),
    severity: str | None = Query(None),
    entity_type: str | None = Query(None),
    entity_id: int | None = Query(None),
):
    """Paginated review queue with entity labels and duplicate details."""
    stmt = select(ReviewItem)
    if status and status.strip().lower() not in {"all", "*"}:
        stmt = stmt.where(ReviewItem.status == status.strip().lower())
    if kind:
        stmt = stmt.where(ReviewItem.kind == kind.strip().lower())
    if severity:
        stmt = stmt.where(ReviewItem.severity == severity.strip().lower())
    if entity_type:
        stmt = stmt.where(ReviewItem.entity_type == entity_type.strip().lower())
    if entity_id is not None:
        stmt = stmt.where(ReviewItem.entity_id == entity_id)
    stmt = stmt.order_by(ReviewItem.created_at.desc(), ReviewItem.id.desc())
    rows, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[ReviewItemRead](
        items=[_review_read(db, item) for item in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.post("/reviews/{review_id}/resolve", response_model=ReviewItemRead)
def resolve_review(review_id: int, payload: ReviewResolveRequest, db: DbSession) -> ReviewItemRead:
    """Resolve or dismiss a review item.

    Passing ``resolution={"merge_master_id": id, "merge_ids": [..]}`` also performs
    the duplicate merge before closing the item.
    """
    item = quality.resolve_review(
        db,
        review_id,
        action=payload.action or "resolve",
        note=payload.note,
        resolution=payload.resolution,
    )
    return _review_read(db, item)


@router.post("/scan", response_model=QualityScanResult)
def run_quality_scan(
    db: DbSession,
    payload: QualityScanRequest | None = None,
) -> QualityScanResult:
    """Run a dedupe + integrity scan and record a ``DataQualityRun``."""
    payload = payload or QualityScanRequest()
    return quality.run_scan(
        db,
        auto_merge=payload.auto_merge,
        limit=payload.limit,
        triggered_by="manual",
    )


@router.get("/runs", response_model=Page[DataQualityRunRead])
def list_runs(db: DbSession, paging: Paging, triggered_by: str | None = Query(None)):
    """History of quality scans."""
    stmt = select(DataQualityRun)
    if triggered_by:
        stmt = stmt.where(DataQualityRun.triggered_by == triggered_by)
    stmt = stmt.order_by(DataQualityRun.started_at.desc(), DataQualityRun.id.desc())
    rows, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[DataQualityRunRead](
        items=[DataQualityRunRead.model_validate(run) for run in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.get("/duplicates", response_model=list[DuplicateGroup])
def list_duplicates(
    db: DbSession,
    limit: int = Query(50, ge=1, le=500),
    threshold: float | None = Query(None, ge=0.0, le=1.0),
) -> list[DuplicateGroup]:
    """Live duplicate groups (computed on read; does not create review items)."""
    return quality.duplicate_groups(db, limit=limit, threshold=threshold)
