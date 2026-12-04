"""Dedupe tests: fingerprints, blocking/scoring, merges, contact merging.

Runs fully offline against an isolated SQLite file (see ``_prepare_database``).
Fixtures are created directly through the ORM so the tests exercise the data
engineering modules, not the HTTP layer.
"""

from __future__ import annotations

import os

import pytest

TEST_DB_URL = os.environ.get("MPK_TEST_DB_URL", "sqlite:///:memory:")
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.errors import ValidationError  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Call,
    Contact,
    Conversation,
    Locality,
    Match,
    Property,
    Requirement,
    ReviewItem,
    Task,
)
from app.services import dedupe  # noqa: E402
from app.utils.text import normalize_locality_key, normalize_name  # noqa: E402
from app.utils.time import utcnow  # noqa: E402


def _prepare_database():
    """Fresh schema on the isolated SQLite database, with a reset engine cache."""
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


def _locality(db, name="Kothrud", *, pincode="411038", ppsf=(12000, 16000), aliases=()):
    row = Locality(
        city="Pune",
        name=name,
        name_norm=normalize_locality_key(name),
        aliases=list(aliases),
        pincode=pincode,
        ppsf_min=ppsf[0],
        ppsf_max=ppsf[1],
    )
    db.add(row)
    db.flush()
    return row


def _contact(db, phone, *, name=None, roles=("seller",), company=None):
    contact = Contact(
        phone_e164=phone,
        phone_raw=phone,
        name=name,
        name_norm=normalize_name(name) if name else None,
        company=company,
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


# ---------------------------------------------------------------------------
# Fingerprints
# ---------------------------------------------------------------------------


def test_fingerprint_is_stable_and_normalises_references(db):
    first = _property(db, survey_number="123/4", rera_id="P52100012345")
    second = _property(
        db,
        survey_number="123-4",
        rera_id="p52100012345",
        title="Different broker wording",
        address="Somewhere else",
    )
    first_fp = dedupe.fingerprint_property(first)
    assert first_fp == dedupe.fingerprint_property(second)
    assert len(first_fp) == 64
    assert int(first_fp, 16) >= 0  # valid SHA-256 hex

    other = _property(db, locality="Baner", locality_norm="baner", pincode="411045")
    assert dedupe.fingerprint_property(other) != first_fp

    # Area is bucketed in 50 sq.ft. steps and price in 5 lakh steps.
    nearby = _property(db, area_sqft=960.0, price_inr=8_600_000)
    assert dedupe.fingerprint_property(nearby) == dedupe.fingerprint_property(
        _property(db, area_sqft=950.0, price_inr=8_500_000)
    )
    assert dedupe.fingerprint_property(nearby) != dedupe.fingerprint_property(
        _property(db, area_sqft=1_100.0, price_inr=8_500_000)
    )


def test_fingerprint_buckets_for_rent_use_smaller_price_step(db):
    rent = _property(db, transaction_type="rent", price_inr=35_000)
    other_rent = _property(db, transaction_type="rent", price_inr=36_000)
    assert dedupe.fingerprint_property(rent) == dedupe.fingerprint_property(other_rent)
    assert dedupe.price_bucket(6_000_000, "sale") == "12"
    assert dedupe.price_bucket(6_000_000, "rent") == "1200"


# ---------------------------------------------------------------------------
# Property duplicate detection
# ---------------------------------------------------------------------------


def test_find_property_duplicates_yes_and_no(db):
    _locality(db)
    seller_one = _contact(db, "+919800000001", name="Ramesh Patil")
    seller_two = _contact(db, "+919800000002", name="Suresh Joshi")

    original = _property(
        db,
        title="2 BHK flat in Kothrud",
        survey_number="123/4",
        rera_id="P52100012345",
        source_contact_id=seller_one.id,
    )
    duplicate = _property(
        db,
        title="2 BHK apartment for sale Kothrud",
        price_inr=8_600_000,
        price_per_sqft=round(8_600_000 / 950, 2),
        survey_number="123/4",
        rera_id="P52100012345",
        source_contact_id=seller_two.id,
    )
    distinct = _property(
        db,
        title="3 BHK spacious flat Kothrud",
        bhk=3.0,
        area_sqft=1250.0,
        price_inr=13_500_000,
        price_per_sqft=round(13_500_000 / 1250, 2),
        survey_number="999/1",
        source_contact_id=seller_one.id,
    )
    rent_listing = _property(
        db,
        transaction_type="rent",
        price_inr=35_000,
        price_per_sqft=None,
        survey_number="123/4",
    )
    deleted = _property(db, survey_number="123/4", deleted_at=utcnow(), status="inactive")
    merged = _property(db, survey_number="123/4", duplicate_of_id=original.id)

    results = dedupe.find_property_duplicates(db, original)
    ids = [item[0].id for item in results]
    assert duplicate.id in ids
    assert distinct.id not in ids
    assert rent_listing.id not in ids  # different transaction type is never compared
    assert deleted.id not in ids
    assert merged.id not in ids
    assert original.id not in ids

    best_property, best_score, reasons = results[0]
    assert best_property.id == duplicate.id
    assert 0.75 <= best_score <= 1.0
    assert any("survey" in reason.lower() for reason in reasons)
    assert dedupe.find_property_duplicates(db, original, threshold=0.99) == []


def test_different_locality_same_pincode_is_penalised_but_explainable(db):
    _locality(db, "Kothrud", pincode="411038")
    _locality(db, "Karve Nagar", pincode="411038")
    original = _property(db, locality="Kothrud", locality_norm="kothrud", survey_number="77/1")
    renamed = _property(
        db,
        locality="Karve Nagar",
        locality_norm="karve nagar",
        survey_number="77/1",
        title="2 BHK flat in Kothrud",
    )
    results = dedupe.find_property_duplicates(db, original)
    by_id = {item[0].id: item for item in results}
    assert renamed.id in by_id
    _candidate, score, reasons = by_id[renamed.id]
    assert any("Different locality" in reason for reason in reasons)
    assert score <= 1.0


def test_threshold_setting_is_used(db):
    from app.services import settings_store

    _locality(db)
    original = _property(db, survey_number="55/2")
    _property(
        db,
        title="2 BHK apartment Kothrud",
        price_inr=8_600_000,
        survey_number="55/2",
    )
    settings_store.set_value(db, "dedupe_review_threshold", 0.99)
    db.flush()
    assert dedupe.find_property_duplicates(db, original) == []
    settings_store.set_value(db, "dedupe_review_threshold", 0.75)
    db.flush()
    assert dedupe.find_property_duplicates(db, original)


def test_score_pair_explains_identical_listings(db):
    _locality(db)
    contact = _contact(db, "+919800000003")
    one = _property(db, source_contact_id=contact.id)
    other = _property(db, source_contact_id=contact.id)
    score, reasons = dedupe.score_property_pair(one, other)
    assert score == 1.0
    joined = " | ".join(reasons)
    assert "fingerprint" in joined.lower() or "survey" in joined.lower()
    assert "Same source contact" in joined
    assert "Same pincode" in joined


# ---------------------------------------------------------------------------
# Property merge
# ---------------------------------------------------------------------------


def test_merge_properties_fills_fields_moves_relations_and_audits(db):
    _locality(db)
    contact = _contact(db, "+919800000010", name="Owner")
    master = _property(
        db,
        title="2 BHK flat in Kothrud",
        address=None,
        survey_number="321/1",
        photos=[{"url": "/media/a.jpg"}],
        amenities=["Parking"],
    )
    duplicate = _property(
        db,
        title="Broker duplicate",
        price_inr=8_600_000,
        address="Lane 9, Kothrud",
        rera_id="P52100099999",
        survey_number="321/1",
        photos=[{"url": "/media/b.jpg"}],
        amenities=["Lift"],
        source_contact_id=contact.id,
    )

    requirement = Requirement(intent="buy", status="new", localities=["Kothrud"], bhk=[2.0])
    db.add(requirement)
    db.flush()
    duplicate_match = Match(property_id=duplicate.id, requirement_id=requirement.id, score=80.0)
    db.add(duplicate_match)
    task = Task(title="Visit duplicate flat", property_id=duplicate.id)
    db.add(task)
    integrity_review = ReviewItem(
        kind="integrity",
        severity="low",
        status="open",
        title="Missing source contact",
        entity_type="property",
        entity_id=duplicate.id,
        payload={"rule": "missing_source_contact"},
    )
    duplicate_review = ReviewItem(
        kind="duplicate_property",
        severity="high",
        status="open",
        title="Possible duplicate",
        entity_type="property",
        entity_id=duplicate.id,
        payload={"property_ids": [master.id, duplicate.id]},
    )
    db.add_all([integrity_review, duplicate_review])
    db.commit()

    record = dedupe.merge_properties(
        db, master.id, [duplicate.id], actor="owner", score=0.93, reason="same survey"
    )
    db.commit()

    assert record.entity_type == "property"
    assert record.master_id == master.id
    assert record.merged_ids == [duplicate.id]
    assert record.score == 0.93
    assert record.snapshot["master_before"]["title"] == "2 BHK flat in Kothrud"

    db.refresh(master)
    db.refresh(duplicate)
    assert master.address == "Lane 9, Kothrud"  # filled from duplicate
    assert master.rera_id == "P52100099999"
    assert master.source_contact_id == contact.id
    assert {photo["url"] for photo in master.photos} == {"/media/a.jpg", "/media/b.jpg"}
    assert set(master.amenities) == {"Parking", "Lift"}

    assert duplicate.status == "duplicate"
    assert duplicate.duplicate_of_id == master.id
    assert duplicate.deleted_at is not None

    # Relations moved to the master.
    assert db.query(Match).filter(Match.property_id == duplicate.id).count() == 0
    moved_match = db.query(Match).filter(Match.property_id == master.id).one()
    assert moved_match.requirement_id == requirement.id
    assert db.query(Task).filter(Task.property_id == master.id).count() == 1
    db.refresh(integrity_review)
    assert integrity_review.entity_id == master.id
    db.refresh(duplicate_review)
    assert duplicate_review.status == "resolved"
    assert duplicate_review.resolution["merge_record_id"] == record.id

    actions = {row.action for row in db.query(AuditLog).all()}
    assert "merge" in actions


def test_merge_properties_respects_field_choices(db):
    _locality(db)
    master = _property(db, title="Original title", rera_id=None)
    duplicate = _property(
        db,
        title="Broker title",
        rera_id="P52100078787",
        price_inr=8_700_000,
        survey_number="8/8",
    )
    db.commit()
    dedupe.merge_properties(
        db,
        master.id,
        [duplicate.id],
        field_choices={"title": "Owner chosen title", "rera_id": duplicate.id},
        actor="owner",
    )
    db.commit()
    db.refresh(master)
    assert master.title == "Owner chosen title"
    assert master.rera_id == "P52100078787"  # copied from the duplicate row
    assert master.price_inr == 8_500_000  # numeric field is not treated as a row id


def test_merge_properties_keeps_the_better_match_for_a_requirement(db):
    _locality(db)
    contact = _contact(db, "+919800000015", name="Owner")
    master = _property(db, source_contact_id=contact.id)
    duplicate = _property(db, source_contact_id=contact.id, price_inr=8_600_000, survey_number="6/6")
    requirement = Requirement(intent="buy", status="new", localities=["Kothrud"], bhk=[2.0])
    db.add(requirement)
    db.flush()
    db.add_all(
        [
            Match(property_id=master.id, requirement_id=requirement.id, score=60.0),
            Match(property_id=duplicate.id, requirement_id=requirement.id, score=91.0),
        ]
    )
    db.commit()

    dedupe.merge_properties(db, master.id, [duplicate.id], actor="owner")
    db.commit()

    rows = db.query(Match).filter(Match.requirement_id == requirement.id).all()
    assert len(rows) == 1
    assert rows[0].property_id == master.id
    assert rows[0].score == 91.0


def test_merge_refuses_transaction_and_city_mismatches(db):
    _locality(db)
    master = _property(db)
    rent = _property(db, transaction_type="rent", price_inr=35_000)
    other_city = _property(db, city="Mumbai", pincode="400001")
    db.commit()
    with pytest.raises(ValidationError):
        dedupe.merge_properties(db, master.id, [rent.id])
    with pytest.raises(ValidationError):
        dedupe.merge_properties(db, master.id, [other_city.id])
    db.rollback()
    assert db.get(Property, master.id).duplicate_of_id is None


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------


def test_contact_phone_is_a_definite_duplicate(db):
    raw_one = Contact(phone_raw="+91 98000 00021", name="Rakesh", name_norm="rakesh")
    raw_two = Contact(phone_raw="9800000021", name="Rakesh Kumar", name_norm="rakesh kumar")
    db.add_all([raw_one, raw_two])
    db.flush()
    results = dedupe.find_contact_duplicates(db, raw_one)
    assert len(results) == 1
    candidate, score, reasons = results[0]
    assert candidate.id == raw_two.id
    assert score == 1.0
    assert "phone" in " ".join(reasons).lower()


def test_contact_name_and_company_candidate(db):
    one = _contact(db, "+919800000031", name="Suresh Patil", roles=("broker",), company="MPK Realty")
    two = _contact(db, "+919800000032", name="Suresh Patil", roles=("broker",), company="MPK Realty")
    stranger = _contact(db, "+919800000033", name="Anita Deshmukh", roles=("buyer",))
    db.flush()
    results = dedupe.find_contact_duplicates(db, one, threshold=0.85)
    ids = [item[0].id for item in results]
    assert two.id in ids
    assert stranger.id not in ids


def test_merge_contacts_moves_conversations_and_marks_duplicate(db):
    master = Contact(name="Ravi", phone_e164=None, roles=["buyer"], first_seen_at=utcnow())
    duplicate = _contact(db, "+919800000041", name="Ravi Kumar", roles=("broker",), company="MPK")
    db.add(master)
    db.flush()
    conversation = Conversation(contact_id=duplicate.id, channel="whatsapp", external_thread_id="t-1")
    call = Call(contact_id=duplicate.id, provider="twilio", provider_call_id="call-1")
    requirement = Requirement(intent="rent", contact_id=duplicate.id, status="new")
    db.add_all([conversation, call, requirement])
    db.commit()

    record = dedupe.merge_contacts(db, master.id, [duplicate.id], actor="owner")
    db.commit()

    assert record.entity_type == "contact"
    assert record.merged_ids == [duplicate.id]
    db.refresh(duplicate)
    assert duplicate.status == "merged"
    assert duplicate.merged_into_id == master.id
    assert duplicate.deleted_at is not None
    db.refresh(master)
    assert master.phone_e164 == "+919800000041"
    assert set(master.roles) >= {"buyer", "broker"}
    assert db.get(Conversation, conversation.id).contact_id == master.id
    assert db.get(Call, call.id).contact_id == master.id
    assert db.get(Requirement, requirement.id).contact_id == master.id
    assert db.query(AuditLog).filter(AuditLog.action == "merge").count() >= 2


def test_merged_and_deleted_contacts_are_excluded(db):
    contact = _contact(db, "+919800000051", name="Ramesh")
    merged = _contact(db, "+919800000052", name="Ramesh")
    merged.status = "merged"
    merged.merged_into_id = contact.id
    deleted = _contact(db, "+919800000053", name="Ramesh")
    deleted.deleted_at = utcnow()
    db.flush()
    results = dedupe.find_contact_duplicates(db, contact)
    ids = [item[0].id for item in results]
    assert merged.id not in ids
    assert deleted.id not in ids


def test_merge_requires_valid_ids(db):
    _locality(db)
    master = _property(db)
    db.commit()
    with pytest.raises(ValidationError):
        dedupe.merge_properties(db, master.id, [])
    with pytest.raises(ValidationError):
        dedupe.merge_properties(db, master.id, [master.id])
    db.rollback()


def test_locality_key_and_date_helpers_available(db):
    # Light guard that the module's small helpers stay importable/typed.
    assert dedupe.area_bucket(999) == "20"
    assert dedupe.normalize_identifier("CTS / 12-3 ") == "cts123"
    assert dedupe.proximity_band(100, 0.1) == (90.0, 110.0)
