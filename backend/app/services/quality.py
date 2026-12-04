"""Data quality: snapshots, review queue operations, scans and the dashboard.

Everything here is computed from real rows (no fake metrics):

* :func:`snapshot` - completeness / validity / uniqueness / freshness → 0-100.
* :func:`overview` - snapshot + duplicate groups + issue breakdowns + 14-day trend.
* :func:`run_scan` - dedupe + integrity sweep recorded as a ``DataQualityRun``.
* :func:`resolve_review` - close/dismiss a review item (optionally merging).
* :func:`build_dashboard` - the KPI/chart/activity aggregate behind the home screen.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import NotFoundError, ValidationError
from app.models import (
    AiUsage,
    Call,
    Contact,
    DataQualityRun,
    Extraction,
    Match,
    Message,
    Property,
    Requirement,
    ReviewItem,
    Task,
)
from app.schemas.common import NamedCount, TimeSeriesPoint
from app.schemas.dashboard import ActionItem, ActivityItem, DashboardSummary, Kpi
from app.schemas.quality import (
    DuplicateCandidate,
    DuplicateGroup,
    IntegrityIssue,
    QualityOverview,
    QualityScanResult,
    QualitySnapshot,
)
from app.schemas.task import TaskRead
from app.services import dedupe, integrity, matching, settings_store
from app.utils.time import day_bounds, start_of_today_utc, to_local, utcnow

logger = logging.getLogger(__name__)

SEVERITY_WEIGHT = {"high": 1.0, "medium": 0.6, "low": 0.3}
DUPLICATE_KINDS = ("duplicate_property", "duplicate_contact")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return round(max(low, min(high, float(value))), 1)


def _pct(part: float, total: float) -> float:
    if total <= 0:
        return 100.0
    return round(part / total * 100, 1)


def _count(db: Session, stmt) -> int:
    return int(db.execute(stmt).scalar_one() or 0)


def _select_all(db: Session, stmt) -> list[Any]:
    return list(db.execute(stmt).scalars().all())


def entity_label(db: Session, entity_type: str | None, entity_id: int | None) -> str:
    """Short human label for an entity (review queue / recent issues)."""
    if not entity_type or entity_id is None:
        return "—"
    if entity_type == "property":
        prop = db.get(Property, entity_id)
        if prop is None:
            return f"Property #{entity_id} (missing)"
        return " · ".join(
            part
            for part in (prop.code or f"#{prop.id}", prop.title, prop.locality)
            if part
        )
    if entity_type == "contact":
        contact = db.get(Contact, entity_id)
        if contact is None:
            return f"Contact #{entity_id} (missing)"
        return contact.name or contact.phone_e164 or f"Contact #{contact.id}"
    if entity_type == "requirement":
        req = db.get(Requirement, entity_id)
        if req is None:
            return f"Requirement #{entity_id} (missing)"
        localities = ", ".join(str(item) for item in (req.localities or [])) or "anywhere"
        return f"{req.intent} · {localities}"
    return f"{entity_type.replace('_', ' ').capitalize()} #{entity_id}"


def _review_rule(item: ReviewItem) -> str:
    return str((item.payload or {}).get("rule") or "")


def _payload_property_ids(item: ReviewItem) -> set[int]:
    """Property ids referenced by a duplicate review payload (defensive parsing)."""
    payload = item.payload or {}
    ids: set[int] = set()
    if item.entity_id is not None:
        ids.add(item.entity_id)
    for candidate in payload.get("candidates") or []:
        value = candidate.get("property_id") if isinstance(candidate, dict) else candidate
        try:
            if value is not None:
                ids.add(int(value))
        except (TypeError, ValueError):
            continue
    for value in payload.get("property_ids") or []:
        try:
            ids.add(int(value))
        except (TypeError, ValueError):
            continue
    return ids


def _open_integrity_items(db: Session) -> list[ReviewItem]:
    return _select_all(
        db,
        select(ReviewItem)
        .where(ReviewItem.kind == "integrity", ReviewItem.status == "open")
        .order_by(ReviewItem.created_at.desc()),
    )


def _open_duplicate_items(db: Session) -> list[ReviewItem]:
    return _select_all(
        db,
        select(ReviewItem)
        .where(ReviewItem.kind.in_(DUPLICATE_KINDS), ReviewItem.status == "open")
        .order_by(ReviewItem.created_at.desc()),
    )


def _latest_run(db: Session) -> DataQualityRun | None:
    return db.execute(
        select(DataQualityRun).order_by(DataQualityRun.started_at.desc()).limit(1)
    ).scalar_one_or_none()


def _property_mini(prop: Property):
    return matching.property_mini(prop)


# ---------------------------------------------------------------------------
# Quality snapshot
# ---------------------------------------------------------------------------


def _property_completeness(prop: Property) -> float:
    required = ["price_inr", "area_sqft", "locality", "pincode"]
    if (prop.property_type or "").lower() == "flat":
        required.append("bhk")
    filled = sum(1 for field in required if not _empty(getattr(prop, field, None)))
    return filled / len(required)


def _requirement_completeness(req: Requirement) -> float:
    required = [
        "intent",
        "property_types",
        "budget_max",
        "contact_id",
    ]
    location_filled = not _empty(req.localities) or not _empty(req.pincodes)
    filled = sum(1 for field in required if not _empty(getattr(req, field, None)))
    filled += 1 if location_filled else 0
    return filled / (len(required) + 1)


def _contact_completeness(contact: Contact) -> float:
    required = ["name", "phone_e164", "roles"]
    filled = sum(1 for field in required if not _empty(getattr(contact, field, None)))
    return filled / len(required)


def _freshness_ratio(rows: list[Any], stale_days: int) -> float:
    if not rows:
        return 1.0
    now = utcnow()
    fresh = 0
    for row in rows:
        stamp = _as_aware(getattr(row, "last_seen_at", None) or getattr(row, "created_at", None))
        if stamp is not None and (now - stamp).days <= stale_days:
            fresh += 1
    return fresh / len(rows)


def snapshot(db: Session) -> QualitySnapshot:
    """Compute the quality snapshot from live data."""
    properties = _select_all(
        db, select(Property).where(Property.deleted_at.is_(None))
    )
    contacts = _select_all(
        db,
        select(Contact).where(Contact.deleted_at.is_(None), Contact.merged_into_id.is_(None)),
    )
    requirements = _select_all(
        db, select(Requirement).where(Requirement.deleted_at.is_(None))
    )
    total_records = len(properties) + len(contacts) + len(requirements)

    # completeness: weighted average of per-record completeness
    completeness_num = (
        sum(_property_completeness(p) for p in properties)
        + sum(_requirement_completeness(r) for r in requirements)
        + sum(_contact_completeness(c) for c in contacts)
    )
    completeness = _clamp(_pct(completeness_num, total_records))

    integrity_items = _open_integrity_items(db)
    severity_counts = {severity: 0 for severity in SEVERITY_WEIGHT}
    penalty = 0.0
    for item in integrity_items:
        severity_counts[item.severity] = severity_counts.get(item.severity, 0) + 1
        penalty += SEVERITY_WEIGHT.get(item.severity, 0.5)
    validity = _clamp(100.0 * (1 - min(1.0, penalty / max(1, total_records))))

    duplicate_items = _open_duplicate_items(db)
    duplicate_penalty = min(1.0, len(duplicate_items) / max(1, len(properties) + len(contacts)))
    uniqueness = _clamp(100.0 * (1 - duplicate_penalty))

    stale_days = max(7, settings_store.get_int(db, "auto_archive_stale_days", 90))
    freshness_num = (
        len(properties) * _freshness_ratio(properties, stale_days)
        + len(requirements) * _freshness_ratio(requirements, stale_days)
        + len(contacts) * _freshness_ratio(contacts, stale_days)
    )
    freshness = _clamp(_pct(freshness_num, total_records))

    overall = _clamp(
        0.35 * completeness + 0.25 * validity + 0.20 * uniqueness + 0.20 * freshness
    )
    latest = _latest_run(db)
    return QualitySnapshot(
        score=overall,
        completeness=completeness,
        validity=validity,
        uniqueness=uniqueness,
        freshness=freshness,
        total_properties=len(properties),
        total_contacts=len(contacts),
        total_requirements=len(requirements),
        duplicates_open=len(duplicate_items),
        integrity_open=len(integrity_items),
        missing_price=sum(1 for p in properties if p.price_inr is None),
        missing_area=sum(1 for p in properties if p.area_sqft is None),
        missing_locality=sum(
            1 for p in properties if _empty(p.locality) and _empty(p.locality_norm)
        ),
        unverified=sum(1 for p in properties if not p.verified),
        last_run_at=(latest.finished_at or latest.started_at) if latest else None,
    )


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, value: int) -> int:
        self.parent.setdefault(value, value)
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        root_left, root_right = self.find(left), self.find(right)
        if root_left != root_right:
            self.parent[root_right] = root_left

    def components(self) -> list[list[int]]:
        groups: dict[int, list[int]] = defaultdict(list)
        for value in self.parent:
            groups[self.find(value)].append(value)
        return [sorted(members) for members in groups.values() if len(members) > 1]


def _duplicate_groups_from_edges(
    db: Session, edges: dict[tuple[int, int], dict[str, Any]]
) -> list[list[int]]:
    union = _UnionFind()
    for left, right in edges:
        union.union(left, right)
    return union.components()


def duplicate_groups(
    db: Session, *, limit: int = 200, threshold: float | None = None
) -> list[DuplicateGroup]:
    """Group likely duplicates for the overview/duplicates screens (read-only)."""
    try:
        cap = max(1, min(int(limit or 200), 500))
    except (TypeError, ValueError):
        cap = 200
    review_threshold = (
        settings_store.get_float(db, "dedupe_review_threshold", 0.75)
        if threshold is None
        else threshold
    )
    properties = _select_all(
        db,
        select(Property)
        .where(Property.deleted_at.is_(None), Property.duplicate_of_id.is_(None))
        .order_by(Property.id)
        .limit(cap),
    )
    edges: dict[tuple[int, int], dict[str, Any]] = {}
    for prop in properties:
        try:
            candidates = dedupe.find_property_duplicates(
                db, prop, threshold=review_threshold, limit=5
            )
        except Exception:  # pragma: no cover - defensive: a dedupe bug must not break the screen
            logger.warning("Duplicate lookup failed for property %s", prop.id, exc_info=True)
            continue
        for candidate, score, reasons in candidates:
            key = (min(prop.id, candidate.id), max(prop.id, candidate.id))
            if key not in edges or score > edges[key]["score"]:
                edges[key] = {"score": score, "reasons": reasons, "property_id": prop.id}

    groups: list[DuplicateGroup] = []
    open_items = _open_duplicate_items(db)
    for members in _duplicate_groups_from_edges(db, edges):
        member_set = set(members)
        member_props = [prop for prop in properties if prop.id in member_set]
        if len(member_props) < 2:
            continue
        best: dict[int, dict[str, Any]] = {}
        for (left, right), edge in edges.items():
            if left in member_set and right in member_set:
                for member in (left, right):
                    if member not in best or edge["score"] > best[member]["score"]:
                        best[member] = edge
        candidates: list[DuplicateCandidate] = []
        for prop in member_props:
            edge = best.get(prop.id)
            candidates.append(
                DuplicateCandidate(
                    property=_property_mini(prop),
                    score=round(float(edge["score"]), 3) if edge else 0.0,
                    reasons=list(edge["reasons"]) if edge else [],
                )
            )
        candidates.sort(key=lambda item: (-item.score, item.property.id))
        review_item_id = next(
            (
                item.id
                for item in open_items
                if item.kind == "duplicate_property" and member_set & _payload_property_ids(item)
            ),
            None,
        )
        groups.append(
            DuplicateGroup(
                group_key=f"props:{members[0]}",
                score=candidates[0].score if candidates else 0.0,
                properties=candidates,
                review_item_id=review_item_id,
            )
        )
    groups.sort(key=lambda group: group.score, reverse=True)
    return groups


def _trend(db: Session, days: int = 14) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for offset in range(days - 1, -1, -1):
        start, end = day_bounds(offset)
        listings = _count(
            db,
            select(func.count(Property.id)).where(
                Property.created_at >= start, Property.created_at < end
            ),
        )
        issues = _count(
            db,
            select(func.count(ReviewItem.id)).where(
                ReviewItem.created_at >= start, ReviewItem.created_at < end
            ),
        )
        local_day = to_local(start)
        label = local_day.date().isoformat() if local_day else start.date().isoformat()
        points.append(
            {
                "date": label,
                "label": local_day.strftime("%d %b") if local_day else label,
                "listings": listings,
                "issues": issues,
            }
        )
    return points


def overview(db: Session) -> QualityOverview:
    """Full quality dashboard: snapshot, issues, duplicates, trend, open tasks."""
    snap = snapshot(db)
    integrity_items = _open_integrity_items(db)

    rule_counts: dict[str, dict[str, Any]] = {}
    severity_counts = {severity: 0 for severity in SEVERITY_WEIGHT}
    for item in integrity_items:
        rule = _review_rule(item) or "unknown"
        entry = rule_counts.setdefault(
            rule,
            {
                "rule": rule,
                "label": integrity.RULE_LABELS.get(rule, rule.replace("_", " ").capitalize()),
                "count": 0,
                "severity": item.severity,
            },
        )
        entry["count"] += 1
        # report the worst severity seen for that rule
        if SEVERITY_WEIGHT.get(item.severity, 0) > SEVERITY_WEIGHT.get(entry["severity"], 0):
            entry["severity"] = item.severity
        severity_counts[item.severity] = severity_counts.get(item.severity, 0) + 1
    issues_by_rule = sorted(
        rule_counts.values(), key=lambda entry: (-entry["count"], entry["rule"])
    )

    recent_issues: list[IntegrityIssue] = []
    for item in integrity_items[:10]:
        payload = item.payload or {}
        recent_issues.append(
            IntegrityIssue(
                rule=_review_rule(item) or "unknown",
                severity=item.severity,
                entity_type=item.entity_type or "unknown",
                entity_id=item.entity_id or 0,
                label=entity_label(db, item.entity_type, item.entity_id),
                message=item.detail or item.title,
                field=payload.get("field"),
                suggested_value=payload.get("suggested_value"),
            )
        )

    open_tasks = [
        TaskRead.model_validate(task)
        for task in _select_all(
            db,
            select(Task)
            .where(Task.status == "open")
            .order_by(Task.created_at.desc())
            .limit(5),
        )
    ]
    return QualityOverview(
        snapshot=snap,
        issues_by_rule=issues_by_rule,
        issues_by_severity=severity_counts,
        duplicate_groups=duplicate_groups(db),
        recent_issues=recent_issues,
        trends=_trend(db),
        open_tasks=open_tasks,
    )


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------


def run_scan(
    db: Session,
    *,
    auto_merge: bool = False,
    limit: int = 500,
    triggered_by: str = "manual",
) -> QualityScanResult:
    """Run dedupe + integrity across the database and record a quality run."""
    started_perf = time.perf_counter()
    try:
        cap = max(1, min(int(limit or 500), 5000))
    except (TypeError, ValueError):
        cap = 500
    review_threshold = settings_store.get_float(db, "dedupe_review_threshold", 0.75)
    auto_threshold = settings_store.get_float(db, "dedupe_auto_merge_threshold", 0.92)
    trigger = (triggered_by or "manual")[:40]

    run = DataQualityRun(started_at=utcnow(), triggered_by=trigger, stats={})
    db.add(run)
    db.flush()

    properties = _select_all(
        db,
        select(Property)
        .where(Property.deleted_at.is_(None))
        .order_by(Property.id)
        .limit(cap),
    )

    edges: dict[tuple[int, int], dict[str, Any]] = {}
    auto_merged = 0
    merged_groups = 0
    duplicate_pairs = 0
    auto_merge_errors = 0

    for prop in properties:
        if prop.deleted_at is not None or prop.duplicate_of_id is not None:
            continue
        try:
            candidates = dedupe.find_property_duplicates(
                db, prop, threshold=review_threshold, limit=5
            )
        except Exception:  # pragma: no cover - keep the scan alive on one bad row
            logger.warning("Duplicate lookup failed for property %s", prop.id, exc_info=True)
            continue
        if not candidates:
            continue
        if auto_merge and candidates[0][1] >= auto_threshold:
            best_property, best_score, _best_reasons = candidates[0]
            try:
                master = dedupe.choose_property_master([prop, best_property])
                merge_ids = [best_property.id] if master.id == prop.id else [prop.id]
                dedupe.merge_properties(
                    db,
                    master.id,
                    merge_ids,
                    actor="system",
                    score=best_score,
                    reason="Auto-merge during quality scan",
                )
                auto_merged += len(merge_ids)
                merged_groups += 1
                duplicate_pairs += len(candidates)
                continue
            except Exception:
                auto_merge_errors += 1
                logger.warning(
                    "Auto-merge failed for property %s -> %s",
                    prop.id,
                    best_property.id,
                    exc_info=True,
                )
        for candidate, score, reasons in candidates:
            key = (min(prop.id, candidate.id), max(prop.id, candidate.id))
            if key not in edges or score > edges[key]["score"]:
                edges[key] = {
                    "score": score,
                    "reasons": reasons,
                    "property_id": prop.id,
                    "candidate_id": candidate.id,
                }
            duplicate_pairs += 1

    duplicate_groups_found = 0
    review_items_created = 0
    open_items = _open_duplicate_items(db)
    for members in _duplicate_groups_from_edges(db, edges):
        duplicate_groups_found += 1
        member_set = set(members)
        already_reviewed = any(
            item.kind == "duplicate_property" and member_set & _payload_property_ids(item)
            for item in open_items
        )
        if already_reviewed:
            continue
        member_props = [prop for prop in properties if prop.id in member_set]
        if len(member_props) < 2:
            continue
        master = dedupe.choose_property_master(member_props)
        member_edges = [
            edge
            for (left, right), edge in edges.items()
            if left in member_set and right in member_set
        ]
        if not member_edges:
            continue
        best_score = max(edge["score"] for edge in member_edges)
        best_edge = max(member_edges, key=lambda edge: edge["score"])
        severity = "high" if best_score >= 0.9 else "medium"
        detail = (
            f"{len(member_set)} listings look like the same property "
            f"(best score {best_score:.0%}). "
            f"Best evidence: {', '.join(best_edge['reasons'][:3]) or 'similar fields'}."
        )
        item = ReviewItem(
            kind="duplicate_property",
            severity=severity,
            status="open",
            title=(
                f"Possible duplicate: {len(member_set)} listings in "
                f"{master.locality or master.city or 'Pune'}"
            )[:240],
            detail=detail,
            entity_type="property",
            entity_id=master.id,
            payload={
                "master_id": master.id,
                "property_ids": sorted(member_set),
                "max_score": best_score,
                "candidates": [
                    {
                        "property_id": prop.id,
                        "score": round(
                            max(
                                (
                                    edge["score"]
                                    for (left, right), edge in edges.items()
                                    if prop.id in (left, right)
                                    and left in member_set
                                    and right in member_set
                                ),
                                default=0.0,
                            ),
                            3,
                        ),
                    }
                    for prop in member_props
                ],
            },
        )
        db.add(item)
        open_items.append(item)
        review_items_created += 1
    if review_items_created:
        db.flush()

    # --- integrity sweep --------------------------------------------------
    integrity_issues = 0
    property_rows = _select_all(
        db, select(Property).where(Property.deleted_at.is_(None)).order_by(Property.id).limit(cap)
    )
    for prop in property_rows:
        try:
            findings = integrity.check_property(db, prop)
        except Exception:  # pragma: no cover
            logger.warning("Integrity check failed for property %s", prop.id, exc_info=True)
            continue
        integrity_issues += len(findings)
        review_items_created += len(
            integrity.record_findings(db, "property", prop.id, findings)
        )
    requirement_rows = _select_all(
        db,
        select(Requirement)
        .where(Requirement.deleted_at.is_(None))
        .order_by(Requirement.id)
        .limit(cap),
    )
    for req in requirement_rows:
        try:
            findings = integrity.check_requirement(db, req)
        except Exception:  # pragma: no cover
            logger.warning("Integrity check failed for requirement %s", req.id, exc_info=True)
            continue
        integrity_issues += len(findings)
        review_items_created += len(
            integrity.record_findings(db, "requirement", req.id, findings)
        )
    contact_rows = _select_all(
        db,
        select(Contact)
        .where(Contact.deleted_at.is_(None), Contact.merged_into_id.is_(None))
        .order_by(Contact.id)
        .limit(cap),
    )
    for contact in contact_rows:
        try:
            findings = integrity.check_contact(db, contact)
        except Exception:  # pragma: no cover
            logger.warning("Integrity check failed for contact %s", contact.id, exc_info=True)
            continue
        integrity_issues += len(findings)
        review_items_created += len(
            integrity.record_findings(db, "contact", contact.id, findings)
        )
    db.flush()

    snap = snapshot(db)
    duration_ms = int((time.perf_counter() - started_perf) * 1000)
    run.finished_at = utcnow()
    run.score = snap.score
    run.findings_count = integrity_issues + duplicate_pairs
    run.stats = {
        "properties_scanned": len(property_rows),
        "requirements_checked": len(requirement_rows),
        "contacts_checked": len(contact_rows),
        "duplicate_pairs": duplicate_pairs,
        "duplicate_groups": duplicate_groups_found + merged_groups,
        "auto_merged": auto_merged,
        "auto_merge_errors": auto_merge_errors,
        "integrity_findings": integrity_issues,
        "review_items_created": review_items_created,
        "duration_ms": duration_ms,
        "thresholds": {
            "review": review_threshold,
            "auto_merge": auto_threshold,
            "auto_merge_enabled": bool(auto_merge),
        },
    }
    db.flush()

    return QualityScanResult(
        run_id=run.id,
        duplicates_found=duplicate_pairs,
        duplicate_groups=duplicate_groups_found + merged_groups,
        auto_merged=auto_merged,
        integrity_issues=integrity_issues,
        review_items_created=review_items_created,
        score=snap.score,
        duration_ms=duration_ms,
        message=(
            f"Scan complete: {duplicate_groups_found + merged_groups} duplicate group(s), "
            f"{integrity_issues} integrity issue(s), {review_items_created} new review item(s)."
        ),
    )


# ---------------------------------------------------------------------------
# Review queue resolution
# ---------------------------------------------------------------------------


def resolve_review(
    db: Session,
    item_id: int,
    *,
    action: str = "resolve",
    note: str | None = None,
    resolution: dict | None = None,
) -> ReviewItem:
    """Resolve/dismiss a review item; optionally merge the suggested duplicates."""
    item = db.get(ReviewItem, item_id)
    if item is None:
        raise NotFoundError(f"Review item {item_id} not found")
    if action not in {"resolve", "dismiss"}:
        raise ValidationError("action must be 'resolve' or 'dismiss'")

    resolution = dict(resolution or {})
    master_id = resolution.get("merge_master_id") or resolution.get("master_id")
    merge_ids = resolution.get("merge_ids")
    if action == "resolve" and master_id is not None and merge_ids:
        try:
            master_id_int = int(master_id)
            merge_ids_int = [int(value) for value in merge_ids]
        except (TypeError, ValueError) as exc:
            raise ValidationError("merge_master_id/merge_ids must be integers") from exc
        if item.kind == "duplicate_contact":
            record = dedupe.merge_contacts(
                db, master_id_int, merge_ids_int, actor="owner"
            )
        else:
            record = dedupe.merge_properties(
                db,
                master_id_int,
                merge_ids_int,
                actor="owner",
                reason=note or f"Resolved review item #{item.id}",
            )
        resolution.update(
            {
                "merged_into_id": record.master_id,
                "merged_ids": record.merged_ids,
                "merge_record_id": record.id,
            }
        )
    return integrity.resolve_review_item(
        db, item_id, action=action, note=note, resolution=resolution, actor="owner"
    )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


def _messages_chart(db: Session, days: int = 7) -> list[TimeSeriesPoint]:
    points: list[TimeSeriesPoint] = []
    for offset in range(days - 1, -1, -1):
        start, end = day_bounds(offset)
        count = _count(
            db,
            select(func.count(Message.id)).where(
                Message.created_at >= start, Message.created_at < end
            ),
        )
        local_day = to_local(start)
        points.append(
            TimeSeriesPoint(
                label=local_day.strftime("%d %b") if local_day else start.date().isoformat(),
                value=count,
            )
        )
    return points


def _listings_chart(db: Session, days: int = 7) -> list[TimeSeriesPoint]:
    points: list[TimeSeriesPoint] = []
    for offset in range(days - 1, -1, -1):
        start, end = day_bounds(offset)
        count = _count(
            db,
            select(func.count(Property.id)).where(
                Property.created_at >= start, Property.created_at < end
            ),
        )
        local_day = to_local(start)
        points.append(
            TimeSeriesPoint(
                label=local_day.strftime("%d %b") if local_day else start.date().isoformat(),
                value=count,
            )
        )
    return points


def _named_counts(db: Session, stmt, *, limit: int | None = None) -> list[NamedCount]:
    if limit:
        stmt = stmt.limit(limit)
    return [
        NamedCount(name=str(name or "Unknown"), count=int(count))
        for name, count in db.execute(stmt).all()
    ]


def _recent_activity(db: Session) -> list[ActivityItem]:
    items: list[ActivityItem] = []

    messages = _select_all(
        db, select(Message).order_by(Message.created_at.desc()).limit(5)
    )
    contact_ids = {message.contact_id for message in messages if message.contact_id}
    contacts = {
        contact.id: contact
        for contact in _select_all(db, select(Contact).where(Contact.id.in_(contact_ids)))
    } if contact_ids else {}
    for message in messages:
        contact = contacts.get(message.contact_id or 0)
        body = message.body or message.transcript or f"[{message.kind} message]"
        items.append(
            ActivityItem(
                kind="message",
                title=body[:140],
                subtitle=" · ".join(
                    part
                    for part in (
                        message.direction,
                        (contact.name or contact.phone_e164) if contact else None,
                        message.status,
                    )
                    if part
                ),
                timestamp=_as_aware(message.created_at),
                ref_type="message",
                ref_id=message.id,
                badge=message.kind,
            )
        )

    calls = _select_all(db, select(Call).order_by(Call.created_at.desc()).limit(5))
    call_contacts = {
        contact.id: contact
        for contact in _select_all(
            db,
            select(Contact).where(
                Contact.id.in_({call.contact_id for call in calls if call.contact_id})
            ),
        )
    } if any(call.contact_id for call in calls) else {}
    for call in calls:
        contact = call_contacts.get(call.contact_id or 0)
        items.append(
            ActivityItem(
                kind="call",
                title=(call.summary or f"{call.direction} call")[:140],
                subtitle=" · ".join(
                    part
                    for part in (
                        call.status,
                        call.outcome,
                        (contact.name or contact.phone_e164) if contact else None,
                    )
                    if part
                ),
                timestamp=_as_aware(call.started_at or call.created_at),
                ref_type="call",
                ref_id=call.id,
                badge=call.outcome,
            )
        )

    extractions = _select_all(
        db, select(Extraction).order_by(Extraction.created_at.desc()).limit(5)
    )
    for extraction in extractions:
        items.append(
            ActivityItem(
                kind="extraction",
                title=f"AI extracted a {extraction.kind.replace('_', ' ')}",
                subtitle=" · ".join(
                    part
                    for part in (
                        extraction.provider,
                        extraction.model,
                        (
                            f"confidence {extraction.confidence:.0%}"
                            if extraction.confidence
                            else None
                        ),
                        extraction.status,
                    )
                    if part
                ),
                timestamp=_as_aware(extraction.created_at),
                ref_type="extraction",
                ref_id=extraction.id,
                badge=extraction.status,
            )
        )

    reviews = _select_all(
        db, select(ReviewItem).order_by(ReviewItem.created_at.desc()).limit(5)
    )
    for review in reviews:
        items.append(
            ActivityItem(
                kind="review",
                title=review.title,
                subtitle=f"{review.kind.replace('_', ' ')} · {review.severity}",
                timestamp=_as_aware(review.created_at),
                ref_type="review_item",
                ref_id=review.id,
                badge=review.severity,
            )
        )

    items.sort(
        key=lambda item: item.timestamp
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return items[:10]


def build_dashboard(db: Session) -> DashboardSummary:
    """Aggregate the home-screen payload from real data."""
    snap = snapshot(db)

    active_listings = _count(
        db,
        select(func.count(Property.id)).where(
            Property.deleted_at.is_(None), Property.status == "active"
        ),
    )
    new_requirements = _count(
        db,
        select(func.count(Requirement.id)).where(
            Requirement.deleted_at.is_(None), Requirement.status == "new"
        ),
    )
    open_matches = _count(
        db,
        select(func.count(Match.id)).where(Match.status == "suggested"),
    )
    open_reviews = _count(
        db, select(func.count(ReviewItem.id)).where(ReviewItem.status == "open")
    )
    messages_today = _count(
        db,
        select(func.count(Message.id)).where(Message.created_at >= start_of_today_utc()),
    )
    yesterday_start, yesterday_end = day_bounds(1)
    messages_yesterday = _count(
        db,
        select(func.count(Message.id)).where(
            Message.created_at >= yesterday_start, Message.created_at < yesterday_end
        ),
    )
    ai_processed_today = _count(
        db,
        select(func.count(AiUsage.id)).where(AiUsage.created_at >= start_of_today_utc()),
    )
    message_delta = (
        round((messages_today - messages_yesterday) / messages_yesterday * 100, 1)
        if messages_yesterday
        else None
    )

    kpis = [
        Kpi(
            key="active_listings",
            label="Active listings",
            value=active_listings,
            hint="Live properties in the catalogue",
            tone="positive" if active_listings else "warning",
        ),
        Kpi(
            key="new_requirements",
            label="New requirements",
            value=new_requirements,
            hint="Buyer/tenant requirements waiting for a match",
            tone="warning" if new_requirements else "default",
        ),
        Kpi(
            key="matches",
            label="Match suggestions",
            value=open_matches,
            hint="Suggested matches not yet shared",
            tone="positive" if open_matches else "default",
        ),
        Kpi(
            key="open_reviews",
            label="Open reviews",
            value=open_reviews,
            hint="Data issues and duplicates awaiting a decision",
            tone="danger" if open_reviews else "positive",
        ),
        Kpi(
            key="messages_today",
            label="Messages today",
            value=messages_today,
            delta_pct=message_delta,
            hint="Inbound + outbound WhatsApp messages",
        ),
        Kpi(
            key="ai_processed_today",
            label="AI processed today",
            value=ai_processed_today,
            hint="Messages/calls analysed by the AI layer",
        ),
        Kpi(
            key="quality_score",
            label="Data quality",
            value=snap.score,
            suffix="/100",
            hint=(
                f"Completeness {snap.completeness:.0f} · validity {snap.validity:.0f} · "
                f"uniqueness {snap.uniqueness:.0f} · freshness {snap.freshness:.0f}"
            ),
            tone="positive" if snap.score >= 80 else ("warning" if snap.score >= 55 else "danger"),
        ),
    ]

    properties_by_status = _named_counts(
        db,
        select(Property.status, func.count(Property.id))
        .where(Property.deleted_at.is_(None))
        .group_by(Property.status)
        .order_by(func.count(Property.id).desc()),
    )
    properties_by_locality = _named_counts(
        db,
        select(Property.locality, func.count(Property.id))
        .where(Property.deleted_at.is_(None))
        .group_by(Property.locality)
        .order_by(func.count(Property.id).desc()),
        limit=8,
    )
    requirements_by_intent = _named_counts(
        db,
        select(Requirement.intent, func.count(Requirement.id))
        .where(Requirement.deleted_at.is_(None))
        .group_by(Requirement.intent)
        .order_by(func.count(Requirement.id).desc()),
    )
    source_mix = _named_counts(
        db,
        select(Property.source_channel, func.count(Property.id))
        .where(Property.deleted_at.is_(None))
        .group_by(Property.source_channel)
        .order_by(func.count(Property.id).desc()),
        limit=6,
    )

    top_matches: list[dict[str, Any]] = []
    for match in _select_all(
        db, select(Match).order_by(Match.score.desc()).limit(5)
    ):
        prop = db.get(Property, match.property_id)
        req = db.get(Requirement, match.requirement_id)
        contact = db.get(Contact, req.contact_id) if req and req.contact_id else None
        top_matches.append(
            {
                "match_id": match.id,
                "score": match.score,
                "status": match.status,
                "property_id": match.property_id,
                "property_label": (
                    f"{prop.code or f'#{prop.id}'} · {prop.title or prop.locality or 'Listing'}"
                    if prop
                    else f"Property #{match.property_id}"
                ),
                "property_locality": prop.locality if prop else None,
                "property_price_inr": prop.price_inr if prop else None,
                "requirement_id": match.requirement_id,
                "requirement_label": (
                    f"{req.intent} · "
                    f"{', '.join(str(x) for x in (req.localities or [])) or 'anywhere'} · "
                    f"{', '.join(str(x) for x in (req.bhk or [])) or 'any'} BHK"
                    if req
                    else f"Requirement #{match.requirement_id}"
                ),
                "contact_name": (contact.name or contact.phone_e164) if contact else None,
            }
        )

    pending_actions: list[ActionItem] = []
    if open_reviews:
        pending_actions.append(
            ActionItem(
                key="reviews",
                title="Resolve data review items",
                detail="Duplicates and integrity issues waiting for your decision",
                count=open_reviews,
                href="/quality",
                tone="warning",
            )
        )
    if snap.duplicates_open:
        pending_actions.append(
            ActionItem(
                key="duplicates",
                title="Merge duplicate listings",
                detail="Same property captured from multiple brokers",
                count=snap.duplicates_open,
                href="/quality?tab=duplicates",
                tone="warning",
            )
        )
    if snap.missing_price or snap.missing_area:
        pending_actions.append(
            ActionItem(
                key="incomplete_listings",
                title="Complete listing details",
                detail="Listings missing price or area cannot be matched reliably",
                count=snap.missing_price + snap.missing_area,
                href="/properties?incomplete=true",
                tone="warning",
            )
        )
    if snap.unverified:
        pending_actions.append(
            ActionItem(
                key="unverified",
                title="Verify listings",
                detail="Prospect confirmed these listings over a call",
                count=snap.unverified,
                href="/properties?verified=false",
            )
        )
    if new_requirements:
        pending_actions.append(
            ActionItem(
                key="requirements",
                title="Find matches for new requirements",
                detail="Fresh buyer requirements without a match run yet",
                count=new_requirements,
                href="/requirements?status=new",
            )
        )
    open_tasks = _count(
        db, select(func.count(Task.id)).where(Task.status == "open")
    )
    if open_tasks:
        pending_actions.append(
            ActionItem(
                key="tasks",
                title="Follow-ups due",
                detail="Call-backs and visits you scheduled",
                count=open_tasks,
                href="/tasks",
                tone="warning",
            )
        )

    return DashboardSummary(
        kpis=kpis,
        properties_by_status=properties_by_status,
        properties_by_locality=properties_by_locality,
        requirements_by_intent=requirements_by_intent,
        source_mix=source_mix,
        messages_7d=_messages_chart(db),
        listings_7d=_listings_chart(db),
        recent_activity=_recent_activity(db),
        pending_actions=pending_actions,
        quality=snap,
        top_matches=top_matches,
        generated_at=utcnow(),
    )
