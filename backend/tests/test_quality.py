"""Quality, scan, review-queue, dashboard and quality/matches API tests."""

from __future__ import annotations

import os

import pytest

TEST_DB_URL = os.environ.get("MPK_TEST_DB_URL", "sqlite:///:memory:")
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.models import (  # noqa: E402
    AiUsage,
    AuditLog,
    Call,
    Contact,
    Conversation,
    DataQualityRun,
    Extraction,
    Locality,
    Match,
    Message,
    Property,
    Requirement,
    ReviewItem,
    Task,
)
from app.schemas.quality import QualityOverview, QualitySnapshot  # noqa: E402
from app.services import integrity, matching, quality  # noqa: E402
from app.utils.text import normalize_locality_key  # noqa: E402
from app.utils.time import utcnow  # noqa: E402


def _prepare_database():
    from app.config import settings
    from app.db import get_engine, get_session_factory, reset_engine_cache
    from app.models import Base

    settings.database_url = TEST_DB_URL
    settings.seed_demo_data = False
    reset_engine_cache()
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return get_session_factory()


@pytest.fixture()
def db():
    factory = _prepare_database()
    session = factory()
    try:
        yield session
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def _locality(db, name="Kothrud", *, pincode="411038", ppsf=(12000, 16000)):
    row = Locality(
        city="Pune",
        name=name,
        name_norm=normalize_locality_key(name),
        pincode=pincode,
        ppsf_min=ppsf[0],
        ppsf_max=ppsf[1],
    )
    db.add(row)
    db.flush()
    return row


def _contact(db, phone="+919800000301", *, name="Asha Kulkarni"):
    contact = Contact(
        phone_e164=phone,
        name=name,
        name_norm=name.lower(),
        roles=["buyer"],
        first_seen_at=utcnow(),
        last_seen_at=utcnow(),
    )
    db.add(contact)
    db.flush()
    return contact


def _property(db, **overrides):
    data = {
        "title": "2 BHK flat in Kothrud",
        "transaction_type": "sale",
        "property_type": "flat",
        "status": "active",
        "city": "Pune",
        "locality": "Kothrud",
        "locality_norm": "kothrud",
        "pincode": "411038",
        "area_sqft": 950.0,
        "bhk": 2.0,
        "price_inr": 8_500_000,
        "price_per_sqft": round(8_500_000 / 950, 2),
        "amenities": [],
        "photos": [],
        "last_seen_at": utcnow(),
    }
    data.update(overrides)
    prop = Property(**data)
    db.add(prop)
    db.flush()
    return prop


def _requirement(db, **overrides):
    data = {
        "intent": "buy",
        "status": "new",
        "property_types": ["flat"],
        "localities": ["Kothrud"],
        "pincodes": ["411038"],
        "budget_min": 6_000_000,
        "budget_max": 9_000_000,
        "area_min_sqft": 800.0,
        "area_max_sqft": 1_100.0,
        "bhk": [2.0, 3.0],
    }
    data.update(overrides)
    req = Requirement(**data)
    db.add(req)
    db.flush()
    return req


def _review(db, *, kind="integrity", entity_type="property", entity_id, severity="medium",
            title="Issue", payload=None, status="open"):
    item = ReviewItem(
        kind=kind,
        severity=severity,
        status=status,
        title=title,
        detail="Fixture issue detail",
        entity_type=entity_type,
        entity_id=entity_id,
        payload=payload or {"rule": "missing_price", "field": "price_inr"},
    )
    db.add(item)
    db.flush()
    return item


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------


def test_snapshot_computes_scores_from_real_data(db):
    _locality(db)
    contact = _contact(db)
    complete = _property(db, source_contact_id=contact.id)
    missing_price = _property(
        db, price_inr=None, price_per_sqft=None, source_contact_id=contact.id
    )
    missing_area = _property(db, area_sqft=None, price_per_sqft=None, source_contact_id=contact.id)
    _property(db, deleted_at=utcnow(), status="inactive")  # excluded from totals
    merged_contact = Contact(phone_e164="+919800000302", name="Merged", merged_into_id=contact.id)
    db.add(merged_contact)
    requirement = _requirement(db, contact_id=contact.id)
    _review(db, entity_id=missing_price.id, entity_type="property", payload={"rule": "missing_price"})
    _review(
        db,
        kind="duplicate_property",
        entity_id=missing_area.id,
        payload={"property_ids": [missing_price.id, missing_area.id]},
    )
    run = DataQualityRun(started_at=utcnow(), finished_at=utcnow(), score=70.0, stats={})
    db.add(run)
    db.commit()

    snap = quality.snapshot(db)
    assert isinstance(snap, QualitySnapshot)
    assert snap.total_properties == 3
    assert snap.total_contacts == 1
    assert snap.total_requirements == 1
    assert snap.missing_price == 1
    assert snap.missing_area == 1
    assert snap.integrity_open == 1
    assert snap.duplicates_open == 1
    assert snap.unverified == 3
    assert snap.last_run_at is not None
    for value in (snap.score, snap.completeness, snap.validity, snap.uniqueness, snap.freshness):
        assert 0.0 <= value <= 100.0
    expected = round(
        0.35 * snap.completeness + 0.25 * snap.validity + 0.20 * snap.uniqueness + 0.20 * snap.freshness,
        1,
    )
    assert snap.score == expected
    assert snap.validity < 100.0


def test_empty_database_snapshot_is_clean(db):
    snap = quality.snapshot(db)
    assert snap.total_properties == 0
    assert snap.total_contacts == 0
    assert snap.score == 100.0
    overview = quality.overview(db)
    assert isinstance(overview, QualityOverview)
    assert len(overview.trends) == 14
    assert overview.duplicate_groups == []
    dash = quality.build_dashboard(db)
    assert {kpi.key for kpi in dash.kpis} == {
        "active_listings",
        "new_requirements",
        "matches",
        "open_reviews",
        "messages_today",
        "ai_processed_today",
        "quality_score",
    }
    assert len(dash.messages_7d) == 7
    assert len(dash.listings_7d) == 7


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


def test_overview_breaks_down_issues_and_duplicates(db):
    _locality(db)
    contact = _contact(db)
    prop_a = _property(db, source_contact_id=contact.id, survey_number="5/5")
    prop_b = _property(
        db,
        source_contact_id=contact.id,
        survey_number="5/5",
        title="2 BHK flat in Kothrud",
        price_inr=8_500_000,
    )
    broken = _property(db, price_inr=None, price_per_sqft=None, source_contact_id=contact.id)
    findings = integrity.check_property(db, broken)
    integrity.record_findings(db, "property", broken.id, findings, actor="system")
    task = Task(title="Call the broker", status="open", priority="high")
    db.add(task)
    db.commit()

    overview = quality.overview(db)
    assert isinstance(overview, QualityOverview)
    assert overview.issues_by_rule
    assert any(entry["rule"] == "missing_price" for entry in overview.issues_by_rule)
    assert overview.issues_by_severity.get("high", 0) >= 1
    assert overview.recent_issues
    assert overview.recent_issues[0].entity_type == "property"
    assert overview.recent_issues[0].label  # entity label enriched
    assert len(overview.trends) == 14
    assert all({"date", "listings", "issues"} <= set(point) for point in overview.trends)
    assert [task.title for task in overview.open_tasks] == ["Call the broker"]

    assert overview.duplicate_groups
    group = overview.duplicate_groups[0]
    member_ids = {candidate.property.id for candidate in group.properties}
    assert {prop_a.id, prop_b.id} <= member_ids
    assert group.score >= 0.75
    assert group.group_key.startswith("props:")


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------


def _seed_exact_duplicates(db):
    _locality(db)
    contact = _contact(db)
    first = _property(db, source_contact_id=contact.id, survey_number="77/7")
    second = _property(db, source_contact_id=contact.id, survey_number="77/7")
    broken = _property(db, price_inr=None, price_per_sqft=None, area_sqft=None, source_contact_id=None)
    db.commit()
    return first, second, broken


def test_run_scan_creates_run_and_review_items(db):
    first, second, broken = _seed_exact_duplicates(db)
    result = quality.run_scan(db, auto_merge=False, limit=200)
    db.commit()

    assert result.run_id > 0
    assert result.duplicates_found >= 1
    assert result.duplicate_groups >= 1
    assert result.auto_merged == 0
    assert result.integrity_issues >= 2
    assert result.review_items_created >= 2
    assert 0.0 <= result.score <= 100.0
    assert result.duration_ms >= 0
    assert "Scan complete" in result.message

    run = db.get(DataQualityRun, result.run_id)
    assert run is not None and run.finished_at is not None
    assert run.stats["properties_scanned"] == 3
    assert run.stats["thresholds"]["auto_merge_enabled"] is False
    assert run.stats["integrity_findings"] == result.integrity_issues

    duplicate_items = (
        db.query(ReviewItem)
        .filter(ReviewItem.kind == "duplicate_property", ReviewItem.status == "open")
        .all()
    )
    assert duplicate_items
    item = duplicate_items[0]
    assert item.entity_type == "property"
    assert item.severity in {"medium", "high"}
    assert set(item.payload["property_ids"]) >= {first.id, second.id}
    assert item.payload["candidates"]

    groups = quality.duplicate_groups(db)
    assert groups
    assert groups[0].review_item_id == item.id
    assert groups[0].properties[0].property.id


def test_run_scan_is_idempotent_for_open_review_items(db):
    _seed_exact_duplicates(db)
    quality.run_scan(db, limit=200)
    db.commit()
    open_before = db.query(ReviewItem).filter(ReviewItem.status == "open").count()

    second = quality.run_scan(db, limit=200)
    db.commit()
    open_after = db.query(ReviewItem).filter(ReviewItem.status == "open").count()
    assert open_after == open_before
    assert second.review_items_created == 0
    assert db.query(DataQualityRun).count() == 2


def test_run_scan_auto_merge_threshold_setting(db):
    from app.services import settings_store

    _locality(db)
    # No shared source contact: score is exactly 0.92 (survey/price/area/title/pincode).
    _property(db, survey_number="2/2")
    _property(db, survey_number="2/2")
    db.commit()
    settings_store.set_value(db, "dedupe_auto_merge_threshold", 0.99)
    db.flush()
    strict = quality.run_scan(db, auto_merge=True, limit=100)
    db.commit()
    assert strict.auto_merged == 0
    assert strict.duplicate_groups == 1
    assert db.query(ReviewItem).filter(ReviewItem.kind == "duplicate_property").count() == 1

    settings_store.set_value(db, "dedupe_auto_merge_threshold", 0.9)
    db.flush()
    lenient = quality.run_scan(db, auto_merge=True, limit=100)
    db.commit()
    assert lenient.auto_merged == 1
    merged = db.query(Property).filter(Property.duplicate_of_id.isnot(None)).count()
    assert merged == 1


def test_run_scan_auto_merge(db):
    first, second, _broken = _seed_exact_duplicates(db)
    result = quality.run_scan(db, auto_merge=True, limit=200)
    db.commit()
    assert result.auto_merged >= 1

    db.refresh(first)
    db.refresh(second)
    merged = [prop for prop in (first, second) if prop.duplicate_of_id is not None]
    assert merged
    assert merged[0].deleted_at is not None
    assert merged[0].status == "duplicate"
    run = db.get(DataQualityRun, result.run_id)
    assert run.stats["auto_merged"] >= 1


# ---------------------------------------------------------------------------
# Review resolution
# ---------------------------------------------------------------------------


def test_resolve_review_can_merge_duplicates(db):
    _locality(db)
    contact = _contact(db)
    master = _property(db, source_contact_id=contact.id, survey_number="9/9")
    duplicate = _property(db, source_contact_id=contact.id, survey_number="9/9")
    item = _review(
        db,
        kind="duplicate_property",
        entity_type="property",
        entity_id=master.id,
        severity="high",
        title="Possible duplicate",
        payload={"property_ids": [master.id, duplicate.id], "master_id": master.id},
    )
    db.commit()

    resolved = quality.resolve_review(
        db,
        item.id,
        action="resolve",
        note="same flat, same broker",
        resolution={"merge_master_id": master.id, "merge_ids": [duplicate.id]},
    )
    db.commit()
    assert resolved.status == "resolved"
    assert resolved.resolution["merge_record_id"] > 0
    db.refresh(duplicate)
    assert duplicate.duplicate_of_id == master.id
    assert db.query(AuditLog).filter(AuditLog.entity_type == "review_item").count() >= 1

    second_item = _review(db, entity_id=master.id, title="Another")
    db.commit()
    dismissed = quality.resolve_review(db, second_item.id, action="dismiss", note="ignored")
    db.commit()
    assert dismissed.status == "dismissed"

    with pytest.raises(Exception):
        quality.resolve_review(db, item.id, action="explode")
    with pytest.raises(Exception):
        quality.resolve_review(db, 999_999, action="resolve")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


def test_build_dashboard_has_all_sections(db):
    _locality(db)
    buyer = _contact(db)
    conversation = Conversation(contact_id=buyer.id, channel="whatsapp", status="open")
    db.add(conversation)
    db.flush()
    db.add_all(
        [
            Message(
                conversation_id=conversation.id,
                contact_id=buyer.id,
                direction="inbound",
                kind="text",
                body="Need a 2 BHK in Kothrud",
            ),
            Message(
                conversation_id=conversation.id,
                contact_id=buyer.id,
                direction="outbound",
                kind="text",
                body="Sharing options",
            ),
            Call(
                contact_id=buyer.id,
                provider="twilio",
                direction="inbound",
                status="completed",
                started_at=utcnow(),
                duration_sec=45,
            ),
            Extraction(kind="property", status="applied", provider="heuristic", confidence=0.8),
            AiUsage(provider="deepseek", purpose="extraction", ok=True),
            Task(title="Follow up with buyer", status="open"),
        ]
    )
    prop = _property(db, source_contact_id=buyer.id)
    requirement = _requirement(db, contact_id=buyer.id)
    _review(db, entity_id=prop.id)
    db.commit()
    matching.match_requirement(db, requirement, limit=5)
    quality.run_scan(db, limit=100)
    db.commit()

    dashboard = quality.build_dashboard(db)
    kpi_keys = {kpi.key for kpi in dashboard.kpis}
    assert {
        "active_listings",
        "new_requirements",
        "matches",
        "open_reviews",
        "messages_today",
        "ai_processed_today",
        "quality_score",
    } <= kpi_keys
    assert dashboard.properties_by_status
    assert dashboard.properties_by_locality
    assert {point.name for point in dashboard.requirements_by_intent} == {"buy"}
    assert len(dashboard.messages_7d) == 7
    assert len(dashboard.listings_7d) == 7
    assert any(item.kind == "message" for item in dashboard.recent_activity)
    assert dashboard.pending_actions
    assert all(action.href for action in dashboard.pending_actions)
    assert dashboard.quality is not None
    assert 0.0 <= dashboard.quality.score <= 100.0
    assert len(dashboard.top_matches) <= 5
    assert dashboard.top_matches
    assert dashboard.top_matches[0]["property_label"]
    assert dashboard.top_matches[0]["requirement_label"]
    assert dashboard.generated_at is not None


# ---------------------------------------------------------------------------
# HTTP API (quality + matches routers)
# ---------------------------------------------------------------------------


def _load_router(filename: str):
    """Load a router module by path (keeps the suite independent of app.api)."""
    import importlib.util
    import sys
    from pathlib import Path

    api_dir = Path(__file__).resolve().parents[1] / "app" / "api"
    module_name = f"mpk_test_api_{filename}"
    if module_name in sys.modules:
        return sys.modules[module_name].router
    spec = importlib.util.spec_from_file_location(module_name, api_dir / f"{filename}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module.router


def _build_app():
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from app.errors import AppError

    app = FastAPI()

    @app.exception_handler(AppError)
    async def _app_error_handler(_request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {"code": exc.code, "message": exc.message, "details": exc.details}
            },
        )

    app.include_router(_load_router("quality"), prefix="/api")
    app.include_router(_load_router("matches"), prefix="/api")
    return app


def _seed_api_dataset(session):
    _locality(session)
    contact = _contact(session)
    first = _property(session, source_contact_id=contact.id, survey_number="33/3")
    second = _property(session, source_contact_id=contact.id, survey_number="33/3")
    _property(
        session,
        title="3 BHK Kothrud",
        bhk=3.0,
        area_sqft=None,
        price_inr=None,
        price_per_sqft=None,
        source_contact_id=None,
    )
    requirement = _requirement(session, contact_id=contact.id)
    session.flush()
    matching.match_requirement(session, requirement, limit=5)
    quality.run_scan(session, limit=200)
    session.commit()
    return {"first": first.id, "second": second.id, "requirement": requirement.id}


@pytest.fixture()
def api():
    from fastapi.testclient import TestClient

    factory = _prepare_database()
    session = factory()
    ids = _seed_api_dataset(session)
    session.close()
    client = TestClient(_build_app())
    try:
        yield client, factory, ids
    finally:
        client.close()


def test_api_quality_overview(api):
    client, _factory, _ids = api
    response = client.get("/api/quality/overview")
    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {
        "snapshot",
        "issues_by_rule",
        "issues_by_severity",
        "duplicate_groups",
        "recent_issues",
        "trends",
        "open_tasks",
    }
    assert 0 <= body["snapshot"]["score"] <= 100
    assert len(body["trends"]) == 14


def test_api_quality_reviews_and_resolve(api):
    client, factory, _ids = api
    response = client.get("/api/quality/reviews", params={"status": "open", "page_size": 50})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 1
    items = body["items"]
    assert all(item["entity_label"] for item in items)

    duplicate_item = next(item for item in items if item["kind"] == "duplicate_property")
    assert duplicate_item["duplicate_properties"]
    assert duplicate_item["duplicate_properties"][0]["id"]

    integrity_item = next(item for item in items if item["kind"] == "integrity")
    resolved = client.post(
        f"/api/quality/reviews/{integrity_item['id']}/resolve",
        json={"action": "resolve", "note": "checked"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"

    session = factory()
    try:
        item = session.get(ReviewItem, integrity_item["id"])
        assert item.status == "resolved"
    finally:
        session.close()

    missing = client.post("/api/quality/reviews/999999/resolve", json={"action": "resolve"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_api_quality_review_resolve_with_merge(api):
    client, factory, ids = api
    response = client.get("/api/quality/reviews", params={"kind": "duplicate_property"})
    item = response.json()["items"][0]
    master_id = item["entity_id"]
    merge_ids = [pid for pid in item["payload"]["property_ids"] if pid != master_id]
    assert merge_ids

    resolved = client.post(
        f"/api/quality/reviews/{item['id']}/resolve",
        json={
            "action": "resolve",
            "note": "same property",
            "resolution": {"merge_master_id": master_id, "merge_ids": merge_ids},
        },
    )
    assert resolved.status_code == 200
    body = resolved.json()
    assert body["status"] == "resolved"
    assert body["resolution"]["merge_record_id"] > 0

    session = factory()
    try:
        merged = session.get(Property, merge_ids[0])
        assert merged.duplicate_of_id == master_id
    finally:
        session.close()


def test_api_quality_scan_runs_and_duplicates(api):
    client, _factory, ids = api
    scan = client.post("/api/quality/scan", json={"auto_merge": False, "limit": 100})
    assert scan.status_code == 200
    body = scan.json()
    assert body["run_id"] > 0
    assert body["duplicate_groups"] >= 1
    assert body["auto_merged"] == 0
    assert "message" in body

    runs = client.get("/api/quality/runs", params={"page_size": 10})
    assert runs.status_code == 200
    assert runs.json()["total"] >= 1
    assert runs.json()["items"][0]["triggered_by"] == "manual"

    duplicates = client.get("/api/quality/duplicates", params={"limit": 20})
    assert duplicates.status_code == 200
    groups = duplicates.json()
    assert groups
    assert groups[0]["group_key"].startswith("props:")
    assert {candidate["property"]["id"] for candidate in groups[0]["properties"]} >= {
        ids["first"],
        ids["second"],
    }


def test_api_matches_list_patch_and_share(api):
    client, factory, _ids = api
    listed = client.get("/api/matches", params={"page_size": 50})
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] >= 1
    match = body["items"][0]
    assert match["property"] is not None
    assert match["requirement"] is not None
    assert match["property"]["id"] and match["requirement"]["id"]

    no_high = client.get("/api/matches", params={"min_score": 99})
    assert no_high.status_code == 200
    assert no_high.json()["total"] == 0

    patched = client.patch(f"/api/matches/{match['id']}", json={"status": "shared", "owner_note": "sent"})
    assert patched.status_code == 200
    assert patched.json()["status"] == "shared"
    assert patched.json()["shared_at"]
    assert patched.json()["owner_note"] == "sent"

    invalid = client.patch(f"/api/matches/{match['id']}", json={"status": "bogus"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"

    shared = client.post(
        f"/api/matches/{match['id']}/share",
        json={"create_reply_draft": True, "note": "share on whatsapp"},
    )
    assert shared.status_code == 200
    assert shared.json()["status"] == "shared"
    assert "Reply draft requested" in shared.json()["owner_note"]

    session = factory()
    try:
        row = session.get(Match, match["id"])
        assert row.status == "shared"
        assert row.shared_at is not None
    finally:
        session.close()
