"""Integrity rule tests: property/requirement/contact findings and review items."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

TEST_DB_URL = os.environ.get("MPK_TEST_DB_URL", "sqlite:///:memory:")
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.models import AuditLog, Contact, Locality, Property, Requirement, ReviewItem  # noqa: E402
from app.services import integrity  # noqa: E402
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


def _contact(db, phone="+919800000101", *, name="Ramesh Patil", roles=("seller",)):
    contact = Contact(
        phone_e164=phone,
        name=name,
        name_norm=name.lower() if name else None,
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
        "address": "Lane 4, Kothrud",
        "area_sqft": 950.0,
        "bhk": 2.0,
        "floor_no": 2,
        "total_floors": 5,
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
        "bhk": [2.0],
    }
    data.update(overrides)
    req = Requirement(**data)
    db.add(req)
    db.flush()
    return req


def _rules(findings) -> set[str]:
    return {finding.rule for finding in findings}


def _by_rule(findings, rule: str):
    return next(finding for finding in findings if finding.rule == rule)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


def test_clean_property_has_no_findings(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(db, source_contact_id=contact.id)
    assert integrity.check_property(db, prop) == []


def test_missing_price_and_area(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(
        db, price_inr=None, price_per_sqft=None, area_sqft=None, source_contact_id=contact.id
    )
    findings = integrity.check_property(db, prop)
    price_finding = _by_rule(findings, "missing_price")
    assert price_finding.severity == "high"
    assert price_finding.field == "price_inr"
    assert "missing_area" in _rules(findings)


def test_non_positive_values(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(db, area_sqft=0.0, source_contact_id=contact.id)
    finding = _by_rule(integrity.check_property(db, prop), "non_positive_value")
    assert finding.severity == "high"
    assert "area_sqft" in (finding.field or "")


def test_price_outside_locality_band(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(
        db,
        price_inr=20_000_000,
        price_per_sqft=round(20_000_000 / 950, 2),
        source_contact_id=contact.id,
    )
    finding = _by_rule(integrity.check_property(db, prop), "price_out_of_locality_band")
    assert finding.severity == "medium"
    assert finding.suggested_value is not None
    assert "Kothrud" in finding.message


def test_pincode_mismatch_with_locality(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(db, pincode="411001", source_contact_id=contact.id)
    finding = _by_rule(integrity.check_property(db, prop), "pincode_mismatch")
    assert finding.suggested_value == "411038"


def test_rent_vs_sale_confusion(db):
    _locality(db)
    contact = _contact(db)
    sale = _property(db, price_inr=30_000, price_per_sqft=None, source_contact_id=contact.id)
    assert _by_rule(integrity.check_property(db, sale), "rent_vs_sale_confusion").severity == "high"
    rent = _property(
        db,
        transaction_type="rent",
        price_inr=60_000_000,
        price_per_sqft=None,
        source_contact_id=contact.id,
    )
    assert "rent_vs_sale_confusion" in _rules(integrity.check_property(db, rent))


def test_impossible_floor_and_bhk_area_incoherence(db):
    _locality(db)
    contact = _contact(db)
    floor_prop = _property(db, floor_no=7, total_floors=5, source_contact_id=contact.id)
    assert _by_rule(integrity.check_property(db, floor_prop), "impossible_floor").severity == "medium"

    tiny = _property(
        db,
        bhk=3.0,
        area_sqft=400.0,
        price_inr=4_000_000,
        price_per_sqft=10_000.0,
        source_contact_id=contact.id,
    )
    assert "bhk_area_incoherence" in _rules(integrity.check_property(db, tiny))
    huge = _property(
        db,
        bhk=1.0,
        area_sqft=2_500.0,
        price_inr=10_000_000,
        price_per_sqft=4_000.0,
        source_contact_id=contact.id,
    )
    assert "bhk_area_incoherence" in _rules(integrity.check_property(db, huge))


def test_land_and_agricultural_rules(db):
    _locality(db)
    contact = _contact(db)
    plot = _property(
        db,
        property_type="plot",
        bhk=None,
        survey_number=None,
        cts_number=None,
        land_use=None,
        source_contact_id=contact.id,
    )
    assert "land_fields" in _rules(integrity.check_property(db, plot))

    agri = _property(
        db,
        property_type="agricultural_land",
        bhk=None,
        survey_number="12/1",
        land_use="agricultural",
        area_input_unit="sqft",
        area_sqft=43_560.0,
        price_inr=50_000_000,
        price_per_sqft=round(50_000_000 / 43_560, 2),
        source_contact_id=contact.id,
    )
    assert "agricultural_area_unit" in _rules(integrity.check_property(db, agri))


def test_rera_format_and_missing_source_contact(db):
    _locality(db)
    prop = _property(db, rera_id="ABC123", source_contact_id=None)
    rules = _rules(integrity.check_property(db, prop))
    assert "rera_format" in rules
    assert "missing_source_contact" in rules
    assert _by_rule(integrity.check_property(db, prop), "rera_format").severity == "low"

    # Lenient: a plausible MahaRERA number is accepted.
    contact = _contact(db)
    valid = _property(db, rera_id="P52100012345", source_contact_id=contact.id)
    assert "rera_format" not in _rules(integrity.check_property(db, valid))


def test_suspicious_duplicate_pointers(db):
    _locality(db)
    contact = _contact(db)
    # A pointer to a deleted master is suspicious but still a valid FK.
    master = _property(db, source_contact_id=contact.id)
    master.deleted_at = utcnow()
    db.flush()
    broken = _property(db, duplicate_of_id=master.id, source_contact_id=contact.id)
    finding = _by_rule(integrity.check_property(db, broken), "suspicious_duplicate_pointer")
    assert finding.severity == "medium"

    self_pointer = _property(db, source_contact_id=contact.id)
    self_pointer.duplicate_of_id = self_pointer.id
    db.flush()
    finding = _by_rule(integrity.check_property(db, self_pointer), "suspicious_duplicate_pointer")
    assert finding.severity == "high"


# ---------------------------------------------------------------------------
# Requirements
# ---------------------------------------------------------------------------


def test_requirement_rules(db):
    inversion = _requirement(db, budget_min=9_000_000, budget_max=5_000_000)
    assert _by_rule(integrity.check_requirement(db, inversion), "budget_inversion").severity == "high"

    zero = _requirement(db, budget_min=None, budget_max=0)
    assert "zero_budget" in _rules(integrity.check_requirement(db, zero))

    no_location = _requirement(db, localities=[], pincodes=[])
    assert "missing_location" in _rules(integrity.check_requirement(db, no_location))

    no_intent = _requirement(db, intent="")
    assert "missing_intent" in _rules(integrity.check_requirement(db, no_intent))

    past = _requirement(db, possession_by=date.today() - timedelta(days=30))
    assert "possession_in_past" in _rules(integrity.check_requirement(db, past))

    area = _requirement(db, area_min_sqft=1500, area_max_sqft=900)
    assert "area_inversion" in _rules(integrity.check_requirement(db, area))

    rent = _requirement(db, intent="rent", budget_min=10_000, budget_max=6_000_000)
    finding = _by_rule(integrity.check_requirement(db, rent), "implausible_budget")
    assert finding.severity == "high"

    bad_bhk = _requirement(db, bhk=[0])
    assert "invalid_bhk" in _rules(integrity.check_requirement(db, bad_bhk))

    no_contact = _requirement(db)
    assert "missing_contact" in _rules(integrity.check_requirement(db, no_contact))


def test_clean_requirement_has_no_findings(db):
    contact = _contact(db)
    req = _requirement(db, contact_id=contact.id)
    assert integrity.check_requirement(db, req) == []


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------


def test_contact_rules(db):
    bad_phone = Contact(name="Bad Phone", phone_e164="+91123", roles=["buyer"])
    db.add(bad_phone)
    db.flush()
    findings = integrity.check_contact(db, bad_phone)
    assert _by_rule(findings, "invalid_phone").severity == "medium"

    nameless = Contact(phone_e164="+919800000111", name=None, roles=["buyer"])
    db.add(nameless)
    db.flush()
    assert "missing_name" in _rules(integrity.check_contact(db, nameless))

    phoneless = Contact(name="No Phone")
    db.add(phoneless)
    db.flush()
    assert "missing_phone" in _rules(integrity.check_contact(db, phoneless))


def test_duplicate_phone_detection(db):
    first = Contact(phone_raw="+91 98000 00222", name="One")
    second = Contact(phone_raw="9800000222", name="Two")
    db.add_all([first, second])
    db.flush()
    findings = integrity.check_contact(db, first)
    finding = _by_rule(findings, "duplicate_phone")
    assert finding.suggested_value == second.id


def test_clean_contact_has_no_findings(db):
    contact = _contact(db, phone="+919800000121", name="Clean Contact")
    assert integrity.check_contact(db, contact) == []


# ---------------------------------------------------------------------------
# Review item bridge
# ---------------------------------------------------------------------------


def test_record_findings_deduplicates_and_resolves(db):
    _locality(db)
    contact = _contact(db)
    prop = _property(
        db,
        price_inr=None,
        price_per_sqft=None,
        area_sqft=None,
        source_contact_id=contact.id,
    )
    findings = integrity.check_property(db, prop)
    assert findings

    created = integrity.record_findings(db, "property", prop.id, findings, actor="system")
    assert len(created) == len(findings)
    assert all(item.kind == "integrity" and item.status == "open" for item in created)
    rules = {item.payload["rule"] for item in created}
    assert {"missing_price", "missing_area"} <= rules
    missing = next(item for item in created if item.payload["rule"] == "missing_price")
    assert missing.title == "Missing price"
    assert missing.payload["field"] == "price_inr"

    again = integrity.record_findings(db, "property", prop.id, findings, actor="system")
    assert again == []
    assert db.query(ReviewItem).filter(ReviewItem.kind == "integrity").count() == len(created)

    resolved = integrity.resolve_review_item(db, missing.id, action="resolve", note="checked")
    assert resolved.status == "resolved"
    assert resolved.resolved_by == "owner"
    assert resolved.resolution["note"] == "checked"
    assert db.query(AuditLog).filter(AuditLog.entity_type == "review_item").count() >= 1

    reopened = integrity.reopen_review_item(db, missing.id)
    assert reopened.status == "open"
    assert reopened.resolved_at is None

    dismissed = integrity.resolve_review_item(db, created[0].id, action="dismiss")
    assert dismissed.status == "dismissed"
    with pytest.raises(Exception):
        integrity.resolve_review_item(db, 999_999, action="resolve")
