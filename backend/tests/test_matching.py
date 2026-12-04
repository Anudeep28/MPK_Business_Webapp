"""Matching tests: explainable scoring, hard constraints, persistence, refresh."""

from __future__ import annotations

import os

import pytest

TEST_DB_URL = os.environ.get("MPK_TEST_DB_URL", "sqlite:///:memory:")
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.models import Contact, Locality, Match, Property, Requirement  # noqa: E402
from app.services import matching  # noqa: E402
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


def _contact(db, phone="+919800000201", *, name="Asha Kulkarni", roles=("buyer",)):
    contact = Contact(
        phone_e164=phone,
        name=name,
        name_norm=name.lower(),
        roles=list(roles),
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
        "bathrooms": 2,
        "floor_no": 3,
        "total_floors": 8,
        "furnishing": "semi_furnished",
        "parking": "1 covered",
        "availability": "ready",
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
        "pincodes": [],
        "budget_min": 6_000_000,
        "budget_max": 9_000_000,
        "area_min_sqft": 800.0,
        "area_max_sqft": 1_100.0,
        "bhk": [2.0, 3.0],
        "furnishing": "semi_furnished",
        "urgency": "one_to_three_months",
    }
    data.update(overrides)
    req = Requirement(**data)
    db.add(req)
    db.flush()
    return req


def _assert_reason_shape(reasons):
    assert reasons, "matching must always return human reasons"
    for reason in reasons:
        assert set(reason) >= {"label", "detail", "impact"}
        assert isinstance(reason["label"], str) and reason["label"]
        assert isinstance(reason["detail"], str)
        assert reason["impact"] in {"blocker", "negative", "neutral", "positive"}


# ---------------------------------------------------------------------------
# score_pair
# ---------------------------------------------------------------------------


def test_high_quality_match_scores_well_with_reasons(db):
    _locality(db)
    prop = _property(db)
    req = _requirement(db)
    score, reasons = matching.score_pair(db, prop, req)
    assert 90.0 <= score <= 100.0
    _assert_reason_shape(reasons)
    labels = {reason["label"] for reason in reasons}
    assert "Within budget" in labels
    assert "Locality match" in labels
    assert "BHK match" in labels
    assert "Area match" in labels
    assert any(reason["impact"] == "positive" for reason in reasons)


def test_intent_type_budget_and_locality_are_hard_constraints(db):
    _locality(db)
    prop = _property(db)

    rent_req = _requirement(db, intent="rent", budget_min=20_000, budget_max=40_000)
    score, reasons = matching.score_pair(db, prop, rent_req)
    assert score == 0.0
    assert reasons[0]["impact"] == "blocker"

    shop_req = _requirement(db, property_types=["shop"])
    assert matching.score_pair(db, prop, shop_req)[0] == 0.0

    cheap_req = _requirement(db, budget_min=3_000_000, budget_max=6_000_000)
    score, reasons = matching.score_pair(db, prop, cheap_req)
    assert score == 0.0
    assert any("Over budget" in reason["label"] for reason in reasons)

    elsewhere = _requirement(db, localities=["Baner"], pincodes=[])
    assert matching.score_pair(db, prop, elsewhere)[0] == 0.0

    it_mismatch = _requirement(db, intent="rent", localities=[], pincodes=[])
    assert matching.score_pair(db, prop, it_mismatch)[0] == 0.0


def test_slightly_over_budget_gets_heavy_penalty(db):
    _locality(db)
    prop = _property(db)  # 85 L
    req = _requirement(db, budget_min=5_000_000, budget_max=7_500_000)  # 113% of max
    score, reasons = matching.score_pair(db, prop, req)
    assert 0 < score <= matching.HEAVY_PENALTY_SCORE_CAP
    _assert_reason_shape(reasons)
    over = next(reason for reason in reasons if reason["label"] == "Over budget")
    assert over["impact"] == "negative"


def test_within_ten_percent_over_budget_still_scores(db):
    _locality(db)
    prop = _property(db)  # 85 L
    req = _requirement(db, budget_min=6_000_000, budget_max=8_000_000)  # 106%
    score, reasons = matching.score_pair(db, prop, req)
    assert 0 < score < 90
    assert any("Slightly over budget" in reason["label"] for reason in reasons)


def test_pincode_can_rescue_a_different_locality(db):
    _locality(db)
    prop = _property(db)  # Kothrud, 411038
    req = _requirement(db, localities=["Baner"], pincodes=["411038"])
    score, reasons = matching.score_pair(db, prop, req)
    assert score > 0
    labels = {reason["label"] for reason in reasons}
    assert "Pincode match instead" in labels


def test_pincode_only_requirement(db):
    _locality(db)
    prop = _property(db)
    req = _requirement(db, localities=[], pincodes=["411038"])
    score, reasons = matching.score_pair(db, prop, req)
    assert score > 0
    assert "Pincode match" in {reason["label"] for reason in reasons}


def test_locality_compare_is_canonical(db):
    _locality(db)
    prop = _property(db, locality="Kothrud", locality_norm="kothrud")
    req = _requirement(db, localities=["  KOTHRUD "])
    score, _reasons = matching.score_pair(db, prop, req)
    assert score > 0


def test_no_locality_preference_is_neutral_not_blocked(db):
    _locality(db)
    prop = _property(db)
    req = _requirement(db, localities=[], pincodes=[])
    score, reasons = matching.score_pair(db, prop, req)
    assert score > 0
    assert "No locality preference" in {reason["label"] for reason in reasons}


def test_missing_price_is_neutral(db):
    _locality(db)
    prop = _property(db, price_inr=None, price_per_sqft=None)
    req = _requirement(db)
    score, reasons = matching.score_pair(db, prop, req)
    assert score > 0
    assert "Price unknown" in {reason["label"] for reason in reasons}


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def test_match_requirement_is_idempotent(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(db)
    req = _requirement(db, contact_id=contact.id)

    first = matching.match_requirement(db, req, limit=5)
    db.commit()
    assert len(first) == 1
    match = first[0]
    assert match.property_id == prop.id
    assert match.requirement_id == req.id
    assert match.status == "suggested"
    assert 90 <= match.score <= 100
    _assert_reason_shape(match.reasons)
    db.refresh(req)
    assert req.status == "matching"
    assert req.last_matched_at is not None

    second = matching.match_requirement(db, req, limit=5)
    db.commit()
    assert [item.id for item in second] == [match.id]
    assert db.query(Match).filter(Match.requirement_id == req.id).count() == 1


def test_match_requirement_filters_by_min_score_and_limit(db):
    _locality(db)
    req = _requirement(db)
    _property(db)
    _property(db, title="Another 2 BHK Kothrud", floor_no=1, price_inr=8_100_000)
    db.commit()

    assert matching.match_requirement(db, req, limit=5, min_score=99.0) == []
    assert db.query(Match).filter(Match.requirement_id == req.id).count() == 0

    matches = matching.match_requirement(db, req, limit=1, min_score=55.0)
    assert len(matches) == 1
    assert db.query(Match).filter(Match.requirement_id == req.id).count() == 1


def test_match_property_finds_requirements_and_reuses_rows(db):
    _locality(db)
    prop = _property(db)
    req = _requirement(db)
    req_two = _requirement(db, budget_min=5_000_000, budget_max=9_000_000, bhk=[2.0])
    db.commit()

    matches = matching.match_property(db, prop, limit=5)
    db.commit()
    requirement_ids = {match.requirement_id for match in matches}
    assert {req.id, req_two.id} <= requirement_ids
    assert db.query(Match).filter(Match.property_id == prop.id).count() == 2

    again = matching.match_property(db, prop, limit=5)
    db.commit()
    assert {match.id for match in again} == {match.id for match in matches}
    assert db.query(Match).filter(Match.property_id == prop.id).count() == 2


def test_refresh_matches_counts_created_then_updates(db):
    _locality(db)
    _property(db)
    req = _requirement(db)
    db.commit()

    first = matching.refresh_matches(db, limit=50)
    db.commit()
    assert first["requirements"] == 1
    assert first["created"] == 1
    assert first["matches"] == 1
    db.refresh(req)
    assert req.status == "matching"

    second = matching.refresh_matches(db, limit=50)
    db.commit()
    assert second["requirements"] == 1
    assert second["created"] == 0
    assert db.query(Match).count() == 1


def test_match_to_read_serialises_for_ui(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(db)
    req = _requirement(db, contact_id=contact.id)
    db.commit()

    match = matching.match_requirement(db, req, limit=1)[0]
    db.commit()
    read = matching.match_to_read(db, match)
    assert read.property is not None
    assert read.property.id == prop.id
    assert read.property.locality == "Kothrud"
    assert read.requirement is not None
    assert read.requirement.id == req.id
    assert read.requirement.contact_name == contact.name
    assert read.requirement.match_count == 1
    assert read.requirement.best_match_score == match.score
    assert read.reasons == match.reasons


def test_closed_or_merged_listings_are_not_matched(db):
    _locality(db)
    merged_master = _property(db, price_inr=5_000_000, status="inactive")
    merged = _property(db, duplicate_of_id=merged_master.id)
    deleted = _property(db, deleted_at=utcnow(), status="inactive")
    _property(db)  # only this one is eligible
    req = _requirement(db, budget_min=1_000_000, budget_max=20_000_000)
    db.commit()

    matches = matching.match_requirement(db, req, limit=10)
    matched_property_ids = {match.property_id for match in matches}
    assert merged.id not in matched_property_ids
    assert deleted.id not in matched_property_ids
    assert len(matched_property_ids) == 1
    assert matching.match_property(db, merged) == []
    assert matching.match_property(db, deleted) == []
