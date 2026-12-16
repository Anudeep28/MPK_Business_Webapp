"""Tests for the deterministic demo-data seeder (``app.services.seed_data``).

The suite is fully offline: it uses a throw-away SQLite file, seeds the Pune
locality gazetteer first (as bootstrap does) and then exercises the demo data
set plus the second-run guard.  The optional ``init_db`` test verifies that the
real application bootstrap lands in demo mode on a brand new database.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# --- environment must be set before anything imports ``app.config`` ----------
os.environ["MPK_SEED_DEMO_DATA"] = "false"


def _pick_db_path() -> Path:
    """First writable location for the isolated test database."""
    candidates: list[Path] = []
    override = os.environ.get("MPK_TEST_SEED_DB")
    if override:
        candidates.append(Path(override))
    candidates.append(Path(tempfile.gettempdir()) / "mpk_test_seed.sqlite3")
    candidates.append(Path(__file__).resolve().parent / ".tmp" / "mpk_test_seed.sqlite3")
    for candidate in candidates:
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            probe = candidate.parent / f".mpk-write-probe-{os.getpid()}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    raise RuntimeError("No writable directory for the isolated test SQLite database")


_DB_PATH = _pick_db_path()
os.environ.setdefault("MPK_DATABASE_URL", f"sqlite:///{_DB_PATH.as_posix()}")

import pytest  # noqa: E402
from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.models import (  # noqa: E402
    Base,
    Call,
    Contact,
    Conversation,
    DataQualityRun,
    Extraction,
    Match,
    Message,
    Property,
    ReplyDraft,
    Requirement,
    ReviewItem,
    Task,
)
from app.services import bootstrap, seed_data, settings_store  # noqa: E402


def _remove_db(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            try:
                candidate.unlink()
            except OSError:  # pragma: no cover - Windows file lock
                pass


@pytest.fixture(scope="module")
def seeded() -> dict:
    """Create an empty schema, seed localities + demo data once for the module."""
    _remove_db(_DB_PATH)
    engine = create_engine(
        f"sqlite:///{_DB_PATH.as_posix()}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        localities = bootstrap.seed_localities(session)
        session.commit()
        assert localities > 0, "the locality gazetteer must load before demo data"
        empty_before = seed_data.database_is_empty(session)
        assert empty_before is True
        counts = seed_data.seed_demo_data(session)
        session.commit()
    payload = {
        "engine": engine,
        "factory": factory,
        "counts": counts,
        "empty_before": empty_before,
    }
    yield payload
    engine.dispose()
    _remove_db(_DB_PATH)


@pytest.fixture()
def session(seeded: dict):
    factory: sessionmaker[Session] = seeded["factory"]
    with factory() as db:
        yield db
        db.rollback()


def _count(db: Session, model) -> int:
    return int(db.scalar(select(func.count(model.id))) or 0)


# ---------------------------------------------------------------------------
# Dataset shape
# ---------------------------------------------------------------------------


def test_counts_match_the_database(seeded: dict, session: Session) -> None:
    counts = seeded["counts"]
    expected_models = {
        "contacts": Contact,
        "properties": Property,
        "requirements": Requirement,
        "conversations": Conversation,
        "messages": Message,
        "calls": Call,
        "tasks": Task,
        "matches": Match,
        "extractions": Extraction,
        "reply_drafts": ReplyDraft,
        "review_items": ReviewItem,
        "data_quality_runs": DataQualityRun,
    }
    assert counts, "seed_demo_data must return a non-empty count dictionary"
    for key, model in expected_models.items():
        assert counts[key] > 0, key
        assert counts[key] == _count(session, model), key

    assert counts["contacts"] == 18
    assert counts["properties"] == 45
    assert counts["requirements"] == 24
    assert counts["conversations"] == 10
    assert 38 <= counts["messages"] <= 48
    assert counts["calls"] == 6
    assert counts["tasks"] == 4
    assert counts["matches"] == 4
    assert counts["extractions"] == 8
    assert counts["reply_drafts"] == 4
    assert counts["review_items"] >= 15
    assert counts["duplicate_review_items"] >= 5
    assert counts["integrity_review_items"] >= 5
    assert counts["extraction_review_items"] == 2


def test_database_is_not_empty_after_seeding(seeded: dict, session: Session) -> None:
    assert seeded["empty_before"] is True
    assert seed_data.database_is_empty(session) is False


# ---------------------------------------------------------------------------
# Property data quality
# ---------------------------------------------------------------------------


def test_property_prices_and_areas_are_positive(session: Session) -> None:
    properties = session.execute(select(Property)).scalars().all()
    assert len(properties) == 45
    missing_price = missing_area = missing_locality = 0
    for prop in properties:
        assert prop.price_inr is None or prop.price_inr > 0, prop.id
        assert prop.area_sqft is None or prop.area_sqft > 0, prop.id
        assert prop.deposit_inr is None or prop.deposit_inr >= 0, prop.id
        assert prop.maintenance_inr is None or prop.maintenance_inr >= 0, prop.id
        assert prop.price_per_sqft is None or prop.price_per_sqft > 0, prop.id
        if prop.price_inr is None:
            missing_price += 1
        if prop.area_sqft is None:
            missing_area += 1
        if prop.locality is None:
            missing_locality += 1
        else:
            # Every listed locality must resolve against the gazetteer.
            assert prop.locality_id is not None, prop.id
    # Deliberate integrity scenarios keep the review queue populated.
    assert missing_price == 1
    assert missing_area == 1
    assert missing_locality == 1


def test_property_mix_matches_the_brief(session: Session) -> None:
    properties = session.execute(select(Property)).scalars().all()
    by_type: dict[str, int] = {}
    for prop in properties:
        by_type[prop.property_type] = by_type.get(prop.property_type, 0) + 1
    flat_count = by_type.get("flat", 0)
    land_like = sum(by_type.get(name, 0) for name in ("plot", "land", "agricultural_land"))
    commercial = sum(by_type.get(name, 0) for name in ("shop", "office", "showroom", "warehouse"))
    large = sum(by_type.get(name, 0) for name in ("rowhouse", "villa", "bungalow"))
    assert 25 <= flat_count <= 30
    assert 6 <= land_like <= 8
    assert 6 <= commercial <= 8
    assert 3 <= large <= 5
    assert flat_count + land_like + commercial + large == len(properties)
    # Both sale and rent inventory exist, with Indian integer rupee prices.
    transactions = {prop.transaction_type for prop in properties}
    assert transactions == {"sale", "rent"}
    assert all(isinstance(prop.price_inr, int) for prop in properties if prop.price_inr)


# ---------------------------------------------------------------------------
# Review queue
# ---------------------------------------------------------------------------


def test_duplicate_review_items_exist(session: Session) -> None:
    items = (
        session.execute(select(ReviewItem).where(ReviewItem.kind == "duplicate_property"))
        .scalars()
        .all()
    )
    assert len(items) == 4
    for item in items:
        payload = item.payload or {}
        candidates = payload.get("candidates") or []
        assert len(candidates) >= 2, item.id
        property_ids = [int(candidate["property_id"]) for candidate in candidates]
        assert payload.get("master_id") in property_ids
        assert all(session.get(Property, property_id) is not None for property_id in property_ids)
        # Consistency: every member of a duplicate group shares one fingerprint.
        fingerprints = {
            session.get(Property, property_id).dedupe_fingerprint for property_id in property_ids
        }
        assert len(fingerprints) == 1, (item.id, fingerprints)
        assert None not in fingerprints
        assert item.severity in {"low", "medium", "high"}
        assert item.status == "open"

    contact_items = (
        session.execute(select(ReviewItem).where(ReviewItem.kind == "duplicate_contact"))
        .scalars()
        .all()
    )
    assert len(contact_items) == 1
    names = {
        session.get(Contact, contact_id).name
        for contact_id in (contact_items[0].payload or {}).get("candidate_ids", [])
    }
    assert len(names) >= 2


def test_integrity_review_items_exist(session: Session) -> None:
    items = (
        session.execute(select(ReviewItem).where(ReviewItem.kind == "integrity"))
        .scalars()
        .all()
    )
    assert len(items) >= 5
    rules = {(item.payload or {}).get("rule") for item in items}
    expected_rules = {
        "missing_price",
        "missing_area",
        "missing_locality",
        "pincode_mismatch",
        "price_out_of_locality_band",
        "rera_format",
        "bhk_area_incoherence",
        "rent_vs_sale_confusion",
        "land_fields",
    }
    assert expected_rules <= rules, expected_rules - rules
    for item in items:
        assert item.severity in {"low", "medium", "high"}
        assert (item.payload or {}).get("rule"), item.id
        if item.entity_type == "property":
            assert session.get(Property, item.entity_id) is not None


def test_low_confidence_extractions_have_review_items(session: Session) -> None:
    extractions = session.execute(select(Extraction)).scalars().all()
    needs_review = [row for row in extractions if row.status == "needs_review"]
    assert len(needs_review) == 2
    assert all(row.message_id for row in needs_review)
    assert all(0.0 < float(row.confidence or 0) < 0.6 for row in needs_review)
    items = (
        session.execute(select(ReviewItem).where(ReviewItem.kind == "extraction"))
        .scalars()
        .all()
    )
    assert len(items) == 2
    linked = {int(item.source_extraction_id) for item in items if item.source_extraction_id}
    assert linked == {row.id for row in needs_review}
    applied = [row for row in extractions if row.status == "applied"]
    assert len(applied) == 6
    for row in applied:
        assert row.applied_property_id or row.applied_requirement_id
        parsed = row.parsed or {}
        assert "confidence" in parsed and "intent" in parsed


# ---------------------------------------------------------------------------
# Requirements, conversations, calls, tasks
# ---------------------------------------------------------------------------


def test_requirements_have_valid_intents_and_contacts(session: Session) -> None:
    requirements = session.execute(select(Requirement)).scalars().all()
    assert len(requirements) == 24
    assert {row.intent for row in requirements} == {"buy", "rent"}
    assert len([row for row in requirements if row.intent == "buy"]) == 14
    assert len([row for row in requirements if row.intent == "rent"]) == 10
    for row in requirements:
        assert row.contact_id is not None
        assert session.get(Contact, row.contact_id) is not None
        assert row.property_types
        assert row.localities
        if row.budget_min is not None and row.budget_max is not None:
            assert row.budget_min <= row.budget_max, row.id
        if row.intent == "rent":
            assert 10_000 <= int(row.budget_max or 0) <= 150_000, row.id
        else:
            assert 2_500_000 <= int(row.budget_max or 0) <= 60_000_000, row.id
        if row.source_message_id is not None:
            assert session.get(Message, row.source_message_id) is not None


def test_conversations_and_messages_are_rich(session: Session) -> None:
    conversations = session.execute(select(Conversation)).scalars().all()
    messages = session.execute(select(Message)).scalars().all()
    assert len(conversations) == 10
    assert 38 <= len(messages) <= 48
    assert len({row.external_id for row in messages}) == len(messages)
    assert all(row.external_id and row.external_id.startswith("demo-wamid-") for row in messages)
    inbound = [row for row in messages if row.direction == "inbound"]
    assert inbound and all(row.intent for row in inbound)
    assert {row.language for row in inbound} & {"en", "hi", "mr"}
    audio = [row for row in messages if row.kind == "audio"]
    assert len(audio) == 2
    assert all(row.transcript and row.transcript_language for row in audio)
    assert {row.transcript_provider for row in audio} == {"elevenlabs", "simulator"}
    media = [row for row in messages if row.kind in {"image", "document"}]
    assert len(media) == 1
    assert all(row.received_at is not None for row in messages)
    stamps = sorted(row.received_at for row in messages if row.received_at)
    assert (stamps[-1] - stamps[0]).days <= 11

    drafts = session.execute(select(ReplyDraft)).scalars().all()
    assert len(drafts) == 4
    pending = [row for row in drafts if row.status == "draft"]
    assert len(pending) == 3
    assert {row.language for row in pending} == {"en", "hi", "mr"}
    sent = [row for row in drafts if row.status == "sent"]
    assert len(sent) == 1 and sent[0].sent_message_id
    assert session.get(Message, sent[0].sent_message_id) is not None


def test_calls_and_tasks_are_linked(session: Session) -> None:
    calls = session.execute(select(Call)).scalars().all()
    assert len(calls) == 6
    assert {row.direction for row in calls} == {"inbound", "outbound"}
    assert any(row.outcome == "follow_up" for row in calls)
    assert any(row.status == "no_answer" for row in calls)
    assert len({row.provider_call_id for row in calls}) == len(calls)
    for call in calls:
        assert call.contact_id and session.get(Contact, call.contact_id) is not None
        assert call.conversation_id and session.get(Conversation, call.conversation_id) is not None
        assert call.provider == "simulator"
        if call.duration_sec is not None and call.duration_sec > 0:
            assert 25 <= call.duration_sec <= 320, call.id
        assert call.summary
        assert call.next_action
    transcripts = [row for row in calls if row.transcript]
    assert len(transcripts) >= 2
    assert {row.language for row in transcripts} & {"hi", "mr"}

    tasks = session.execute(select(Task)).scalars().all()
    assert len(tasks) == 4
    assert len([row for row in tasks if row.status == "open"]) == 3
    assert len([row for row in tasks if row.status == "done"]) == 1
    assert all(row.contact_id and session.get(Contact, row.contact_id) for row in tasks)
    assert any(row.property_id for row in tasks if row.status == "open")


# ---------------------------------------------------------------------------
# Matches, quality run, settings
# ---------------------------------------------------------------------------


def test_matches_reference_valid_and_plausible_pairs(session: Session) -> None:
    matches = session.execute(select(Match)).scalars().all()
    assert len(matches) == 4
    for match in matches:
        prop = session.get(Property, match.property_id)
        requirement = session.get(Requirement, match.requirement_id)
        assert prop is not None and requirement is not None
        # Same intent only: "buy" requirements match sale listings, "rent" matches rent.
        expected_transaction = "sale" if requirement.intent == "buy" else "rent"
        assert prop.transaction_type == expected_transaction, match.id
        assert 0 <= float(match.score) <= 100
        assert match.status in {"suggested", "shared"}
        assert match.reasons
        for reason in match.reasons:
            assert {"label", "detail", "impact"} <= set(reason), reason
        if requirement.budget_max and prop.price_inr:
            assert prop.price_inr <= requirement.budget_max * 1.25, match.id


def test_quality_run_and_demo_settings(session: Session) -> None:
    runs = session.execute(select(DataQualityRun)).scalars().all()
    assert len(runs) == 1
    run = runs[0]
    assert run.triggered_by == "seed"
    assert run.score is not None and 72 <= float(run.score) <= 86
    assert run.stats and run.stats.get("properties") == 45
    assert run.findings_count > 0
    assert run.finished_at is not None

    assert settings_store.get_bool(session, "demo_mode", False) is True
    assert settings_store.get_str(session, "business_name") == "MPK Realty"
    assert settings_store.get_str(session, "business_city") == "Pune"
    assert settings_store.get_str(session, "owner_name") == "Praveen Kulkarni"
    assert settings_store.get_str(session, "owner_phone") == "+919822011223"
    assert settings_store.get_str(session, "business_tagline").startswith("Property consultants")


# ---------------------------------------------------------------------------
# Idempotency and application bootstrap
# ---------------------------------------------------------------------------


def test_seed_is_idempotent(seeded: dict, session: Session) -> None:
    counts = seeded["counts"]
    before = {
        model.__name__: _count(session, model)
        for model in (Contact, Property, Requirement, Conversation, Message, ReviewItem, Match)
    }
    second = seed_data.seed_demo_data(session)
    after = {
        model.__name__: _count(session, model)
        for model in (Contact, Property, Requirement, Conversation, Message, ReviewItem, Match)
    }
    assert second == counts
    assert before == after
    assert seed_data.database_is_empty(session) is False


def test_init_db_bootstraps_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """``init_db()`` on an empty database must seed demo data and set demo_mode."""
    from app.config import settings as app_settings
    from app.db import init_db, reset_engine_cache, session_scope

    init_db_path = _DB_PATH.with_name("mpk_test_seed_initdb.sqlite3")
    _remove_db(init_db_path)
    monkeypatch.setattr(app_settings, "database_url", f"sqlite:///{init_db_path.as_posix()}")
    monkeypatch.setattr(app_settings, "seed_demo_data", True)
    reset_engine_cache()
    try:
        init_db()
        with session_scope() as session:
            assert settings_store.get_bool(session, "demo_mode", False) is True
            assert _count(session, Property) == 45
            assert _count(session, Contact) == 18
            assert _count(session, ReviewItem) >= 15
            assert seed_data.database_is_empty(session) is False
    finally:
        reset_engine_cache()
        _remove_db(init_db_path)
