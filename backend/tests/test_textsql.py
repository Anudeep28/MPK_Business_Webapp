"""Text-to-SQL tests: guardrails, heuristic answers, audit logging, write plans.

Network-free: no LLM key is configured, so the rules engine answers reads and
write plans are produced by the rules parser (or a mocked plan generator).
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB_PATH = Path(tempfile.gettempdir()) / "mpk_test_d.sqlite3"
TEST_DB_URL = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.config import settings  # noqa: E402
from app.errors import ConflictError, SQLGuardrailError, ValidationError  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Call,
    Contact,
    Conversation,
    Locality,
    Match,
    Message,
    Property,
    Requirement,
    ReviewItem,
    SqlQueryLog,
    Task,
)
from app.services import textsql  # noqa: E402
from app.services.textsql import generator, safety, write_planner  # noqa: E402
from app.utils.time import utcnow  # noqa: E402


@pytest.fixture()
def db():
    """Fresh isolated SQLite database for every test."""
    from app.db import get_engine, get_session_factory, reset_engine_cache
    from app.models import Base

    settings.database_url = TEST_DB_URL
    settings.database_readonly_url = ""
    settings.seed_demo_data = False
    settings.environment = "test"
    reset_engine_cache()
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()
        reset_engine_cache()


def _seed(db) -> dict:
    """Small, realistic Pune data set used by the read/write tests."""
    baner = Locality(
        city="Pune",
        name="Baner",
        name_norm="baner",
        aliases=["Baner Road"],
        pincode="411045",
        ppsf_min=11000,
        ppsf_max=17000,
        is_active=True,
    )
    wakad = Locality(
        city="Pune",
        name="Wakad",
        name_norm="wakad",
        aliases=[],
        pincode="411057",
        is_active=True,
    )
    owner = Contact(
        name="MPK Realty",
        phone_e164="+919000000001",
        name_norm="mpk realty",
        roles=["broker"],
    )
    buyer = Contact(
        name="Ramesh Patil",
        phone_e164="+919876543210",
        name_norm="ramesh patil",
        roles=["buyer"],
    )
    db.add_all([baner, wakad, owner, buyer])
    db.flush()

    now = utcnow()
    first = Property(
        code="MPK-P-00001",
        title="3BHK in Baner",
        transaction_type="sale",
        property_type="flat",
        status="active",
        city="Pune",
        locality="Baner",
        locality_norm="baner",
        locality_id=baner.id,
        pincode="411045",
        area_sqft=1000,
        bhk=3,
        price_inr=12_000_000,
        price_per_sqft=12_000,
        source_contact_id=owner.id,
        created_at=now,
    )
    second = Property(
        code="MPK-P-00002",
        title="2BHK in Wakad",
        transaction_type="rent",
        property_type="flat",
        status="active",
        city="Pune",
        locality="Wakad",
        locality_norm="wakad",
        locality_id=wakad.id,
        area_sqft=850,
        bhk=2,
        price_inr=25_000,
        price_per_sqft=30,
        source_contact_id=owner.id,
        created_at=now - timedelta(days=40),
    )
    third = Property(
        code="MPK-P-00003",
        title="4BHK in Baner",
        transaction_type="sale",
        property_type="flat",
        status="active",
        city="Pune",
        locality="Baner",
        locality_norm="baner",
        locality_id=baner.id,
        area_sqft=2000,
        bhk=4,
        price_inr=25_000_000,
        price_per_sqft=12_500,
        source_contact_id=owner.id,
        created_at=now,
    )
    db.add_all([first, second, third])
    db.flush()

    requirement = Requirement(
        contact_id=buyer.id,
        intent="buy",
        status="new",
        budget_min=10_000_000,
        budget_max=15_000_000,
        localities=["Baner"],
        bhk=[3.0],
    )
    db.add(requirement)
    db.flush()
    db.add(Match(property_id=first.id, requirement_id=requirement.id, score=82, status="suggested"))
    db.add(ReviewItem(kind="duplicate_property", severity="medium", status="open", title="Possible duplicate"))
    db.add(ReviewItem(kind="integrity", severity="low", status="resolved", title="Old issue"))
    db.add(
        Call(
            contact_id=buyer.id,
            direction="inbound",
            status="completed",
            started_at=now,
        )
    )
    conversation = Conversation(
        contact_id=buyer.id,
        channel="whatsapp",
        status="open",
        unread_count=2,
        last_message_at=now,
    )
    db.add(conversation)
    db.flush()
    db.add(
        Message(
            conversation_id=conversation.id,
            contact_id=buyer.id,
            direction="inbound",
            kind="text",
            body="Need a 3BHK in Baner",
            received_at=now,
        )
    )
    db.add(Task(title="Call Ramesh back", status="open", due_at=now))
    db.commit()
    return {
        "baner": baner,
        "wakad": wakad,
        "owner": owner,
        "buyer": buyer,
        "p1": first,
        "p2": second,
        "p3": third,
        "requirement": requirement,
    }


# ---------------------------------------------------------------------------
# guardrails
# ---------------------------------------------------------------------------


def test_validator_accepts_valid_aggregate_select():
    sql = (
        "SELECT locality, COUNT(*) AS listings, AVG(price_per_sqft) AS avg_ppsf "
        "FROM properties WHERE deleted_at IS NULL GROUP BY locality ORDER BY listings DESC"
    )
    safe_sql, warnings = safety.validate_read_sql(sql, max_rows=100)
    assert "LIMIT 100" in safe_sql
    assert "GROUP BY" in safe_sql.upper()
    assert warnings == []


def test_validator_adds_limit_when_missing():
    safe_sql, _ = safety.validate_read_sql("SELECT id, code FROM properties")
    assert safe_sql.upper().rstrip().endswith("LIMIT 200")


def test_validator_clamps_explicit_limit():
    safe_sql, warnings = safety.validate_read_sql("SELECT id FROM properties LIMIT 1500", max_rows=200)
    assert "LIMIT 200" in safe_sql
    assert warnings


def test_validator_allows_cte_and_joins():
    sql = (
        "WITH candidates AS (SELECT id, locality, price_inr FROM properties "
        "WHERE deleted_at IS NULL) "
        "SELECT c.locality, COUNT(*) AS n FROM candidates c "
        "JOIN localities l ON l.name_norm = LOWER(c.locality) "
        "GROUP BY c.locality ORDER BY n DESC LIMIT 10"
    )
    safe_sql, _ = safety.validate_read_sql(sql)
    assert safe_sql.upper().startswith("WITH")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM properties",
        "UPDATE properties SET price_inr = 1",
        "INSERT INTO properties (title) VALUES ('x')",
        "DROP TABLE properties",
        "TRUNCATE TABLE properties",
        "SELECT 1; DROP TABLE properties",
        "SELECT pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT set_config('a', 'b', false)",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM sqlite_master",
        "SELECT id FROM audit_log",
        "SELECT id FROM app_settings",
        "SELECT id FROM properties -- sneaky comment",
        "SELECT id FROM properties /* block comment */",
        "SELECT * FROM properties",
        "SELECT nope FROM properties",
        "SELECT p.nope FROM properties p",
        "SELECT id FROM properties LIMIT 100000",
        "SELECT id FROM properties FOR UPDATE",
        "SELECT id INTO stolen FROM properties",
        "SELECT generate_series(1, 100000)",
        "SELECT readfile('/etc/passwd')",
        "PRAGMA table_info(properties)",
        "WITH x AS (DELETE FROM properties RETURNING id) SELECT id FROM x",
        "ATTACH DATABASE 'evil.db' AS evil",
    ],
)
def test_validator_blocks_unsafe_sql(sql):
    with pytest.raises(SQLGuardrailError):
        safety.validate_read_sql(sql)


def test_validator_rejects_empty_and_multi_statement():
    with pytest.raises(SQLGuardrailError):
        safety.validate_read_sql("   ")
    with pytest.raises(SQLGuardrailError):
        safety.validate_read_sql("SELECT id FROM properties; SELECT id FROM contacts")


# ---------------------------------------------------------------------------
# generation helpers
# ---------------------------------------------------------------------------


def test_extract_sql_handles_fences_and_prose():
    text = "Here you go:\n```sql\nSELECT COUNT(*) AS n FROM properties LIMIT 5;\n```\nEXPLANATION: Counts listings."
    sql, explanation = generator.extract_sql(text)
    assert sql == "SELECT COUNT(*) AS n FROM properties LIMIT 5"
    assert explanation == "Counts listings."


def test_write_intent_detection():
    assert generator.looks_like_write_intent("delete all properties") is True
    assert generator.looks_like_write_intent("mark MPK-P-00001 as sold") is True
    assert generator.looks_like_write_intent("add a new property in Baner") is True
    assert generator.looks_like_write_intent("How many active listings are there?") is False
    assert generator.looks_like_write_intent("Which listings were added this month?") is False


def test_heuristic_generator_produces_parseable_sql(db):
    _seed(db)
    generated = generator.generate_sql(db, "Count active listings by locality")
    assert generated is not None
    assert generated.provider == "heuristic"
    assert any("rules engine" in warning for warning in generated.warnings)
    safe_sql, _ = safety.validate_read_sql(generated.sql)
    rows = db.execute(__import__("sqlalchemy").text(safe_sql)).fetchall()
    assert rows


# ---------------------------------------------------------------------------
# ask(): heuristic answers + audit logging
# ---------------------------------------------------------------------------

_HEURISTIC_CASES = [
    ("How many active listings are there?", "listing_count"),
    ("Count active listings by locality", "listings"),
    ("Average price per sqft by locality", "avg_price_per_sqft"),
    ("Which listings were added this month?", "code"),
    ("Top requirements by budget", "budget_max"),
    ("Show matches above 70", "score"),
    ("How many pending reviews are there?", "pending_reviews"),
    ("Calls today", "started_at"),
    ("Which conversations are unanswered?", "unread_count"),
    ("Cheapest 3BHK in Baner", "price_inr"),
    ("Sale vs rent split", "listings"),
    ("Which broker has the most listings?", "listings"),
]


@pytest.mark.parametrize("question,expected_column", _HEURISTIC_CASES)
def test_ask_heuristic_answers(db, question, expected_column):
    _seed(db)
    response = textsql.ask(db, question)
    assert response.blocked_reason is None
    assert response.provider == "heuristic"
    assert response.row_count >= 1
    assert expected_column in {column.name for column in response.columns}
    assert any("rules engine" in warning for warning in response.warnings)
    assert response.log_id is not None
    log = db.get(SqlQueryLog, response.log_id)
    assert log is not None
    assert log.mode == "read"
    assert log.status == "ok"
    assert log.row_count == response.row_count
    assert log.question == question


def test_ask_returns_columns_types_and_json_safe_rows(db):
    _seed(db)
    response = textsql.ask(db, "How many active listings are there?")
    assert response.columns[0].name == "listing_count"
    assert response.columns[0].type == "integer"
    assert response.rows == [{"listing_count": 3}]
    assert response.chart_hint == "number"
    assert response.duration_ms >= 0


def test_ask_blocks_write_intent_and_does_not_change_data(db):
    data = _seed(db)
    before = db.query(Property).count()
    response = textsql.ask(db, "Delete all properties")
    assert response.blocked_reason is not None
    assert "Preview changes" in response.blocked_reason
    assert db.query(Property).count() == before
    log = db.get(SqlQueryLog, response.log_id)
    assert log is not None and log.status == "blocked"
    # a second attempt still refuses and still logs
    textsql.ask(db, "Update price of every listing to 1 lakh")
    assert db.query(SqlQueryLog).filter(SqlQueryLog.status == "blocked").count() >= 2


def test_ask_blocks_unsafe_generated_sql(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr(
        generator,
        "generate_sql",
        lambda _db, _question: generator.GeneratedSQL(
            sql="DELETE FROM properties", provider="test"
        ),
    )
    response = textsql.ask(db, "clean up everything")
    assert response.blocked_reason is not None
    assert "not allowed" in response.blocked_reason
    assert db.query(Property).count() == 3
    log = db.get(SqlQueryLog, response.log_id)
    assert log is not None and log.status == "blocked"


def test_ask_unknown_question_returns_friendly_blocked_answer(db):
    _seed(db)
    response = textsql.ask(db, "What is the meaning of life?")
    assert response.blocked_reason is not None
    assert "could not understand" in response.blocked_reason.lower()
    log = db.get(SqlQueryLog, response.log_id)
    assert log is not None and log.status == "blocked"


def test_ask_history_and_saved_queries(db):
    _seed(db)
    response = textsql.ask(db, "How many active listings are there?")
    page = textsql.history(db, 1, 10)
    assert page.total >= 1
    assert page.items[0].id == response.log_id

    saved = textsql.save_query(
        db,
        name="Active listings",
        question="How many active listings are there?",
        sql_text=response.sql,
        chart=response.chart_hint,
    )
    assert saved.id is not None
    assert textsql.list_saved(db)[0].name == "Active listings"
    textsql.delete_saved(db, saved.id)
    assert textsql.list_saved(db) == []


def test_export_csv_of_logged_query(db):
    _seed(db)
    response = textsql.ask(db, "Count active listings by locality")
    filename, csv_text = textsql.export_csv(db, response.log_id)
    assert filename.endswith(".csv")
    header = csv_text.splitlines()[0]
    assert "locality" in header and "listings" in header
    assert len(csv_text.splitlines()) >= 2


def test_ask_endpoints_via_api(db):
    _seed(db)
    from app.main import app

    with TestClient(app) as client:
        answer = client.post(
            "/api/ask", json={"question": "How many active listings are there?"}
        )
        assert answer.status_code == 200
        payload = answer.json()
        assert payload["row_count"] == 1
        assert payload["blocked_reason"] is None

        schema = client.get("/api/ask/schema")
        assert schema.status_code == 200
        assert {table["name"] for table in schema.json()["tables"]} >= {
            "properties",
            "requirements",
            "messages",
        }
        examples = client.get("/api/ask/examples")
        assert examples.status_code == 200
        assert len(examples.json()) >= 10

        history = client.get("/api/ask/history")
        assert history.status_code == 200
        assert history.json()["total"] >= 1

        exported = client.get(f"/api/ask/export?log_id={payload['log_id']}")
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/csv")
        assert "listing_count" in exported.text.splitlines()[0]

        saved = client.post(
            "/api/ask/saved",
            json={"name": "Listings", "question": "q", "sql_text": payload["sql"]},
        )
        assert saved.status_code == 201
        saved_id = saved.json()["id"]
        assert client.get("/api/ask/saved").json()[0]["id"] == saved_id
        assert client.delete(f"/api/ask/saved/{saved_id}").status_code == 200

        # A write intent is a friendly answer, never a 500.
        blocked = client.post("/api/ask", json={"question": "delete everything"})
        assert blocked.status_code == 200
        assert blocked.json()["blocked_reason"]


# ---------------------------------------------------------------------------
# write plans: preview -> confirm -> apply
# ---------------------------------------------------------------------------


def test_write_preview_update_then_apply(db):
    _seed(db)
    preview = textsql.preview_write(db, "Set price of MPK-P-00001 to 85 lakh")
    assert preview.preview_id > 0
    assert preview.requires_confirmation is True
    assert preview.expires_at is not None
    assert preview.plan and preview.plan[0].op == "update"
    assert preview.plan[0].entity == "property"
    assert preview.plan[0].id is not None
    changes = preview.preview_rows[0]["changes"]
    assert changes["price_inr"] == {"from": 12_000_000, "to": 8_500_000}

    # Nothing is written before confirmation.
    db.expire_all()
    assert db.get(Property, preview.plan[0].id).price_inr == 12_000_000
    log = db.get(SqlQueryLog, preview.preview_id)
    assert log is not None and log.mode == "write_preview" and log.confirmed is False

    result = textsql.apply_write(db, preview.preview_id)
    assert result.ok is True
    assert result.applied == 1
    assert result.results[0]["action"] == "updated"
    db.expire_all()
    property_row = db.query(Property).filter_by(code="MPK-P-00001").one()
    assert property_row.price_inr == 8_500_000
    log = db.get(SqlQueryLog, preview.preview_id)
    assert log is not None and log.confirmed is True and log.status == "ok"
    audit_actions = {entry.action for entry in db.query(AuditLog).all()}
    assert "ask_write_updated" in audit_actions

    # Applying twice is refused.
    with pytest.raises(ConflictError):
        textsql.apply_write(db, preview.preview_id)


def test_write_preview_insert_property_then_apply(db, monkeypatch):
    _seed(db)
    plan = write_planner.GeneratedPlan(
        summary="Add a 3BHK flat in Baner",
        operations=[
            {
                "op": "insert",
                "entity": "property",
                "values": {
                    "title": "3BHK in Baner",
                    "transaction_type": "sale",
                    "property_type": "flat",
                    "locality": "Baner",
                    "bhk": 3,
                    "area_sqft": 1150,
                    "price_inr": 12_500_000,
                },
            }
        ],
        provider="test",
    )
    monkeypatch.setattr(write_planner, "generate_plan", lambda _db, _question: plan)

    preview = textsql.preview_write(db, "Add a 3BHK flat in Baner")
    assert preview.plan[0].op == "insert"
    assert preview.preview_rows[0]["values"]["locality"] == "Baner"
    assert db.query(Property).count() == 3  # still three, nothing written

    result = textsql.apply_write(db, preview.preview_id)
    assert result.ok is True and result.applied == 1
    created = db.query(Property).order_by(Property.id.desc()).first()
    assert created.code == "MPK-P-00004"
    assert created.price_inr == 12_500_000
    assert created.locality == "Baner"
    assert created.price_per_sqft and created.price_per_sqft > 0


def test_write_preview_rejects_invalid_values(db, monkeypatch):
    _seed(db)
    bad_plan = write_planner.GeneratedPlan(
        summary="bad",
        operations=[
            {
                "op": "update",
                "entity": "property",
                "code": "MPK-P-00001",
                "values": {"price_inr": -5},
            }
        ],
        provider="test",
    )
    monkeypatch.setattr(write_planner, "generate_plan", lambda _db, _question: bad_plan)
    with pytest.raises(ValidationError):
        textsql.preview_write(db, "set price to minus five")
    assert db.query(SqlQueryLog).filter(SqlQueryLog.mode == "write_preview").count() == 0


def test_write_preview_rejects_unknown_field_and_mass_operations(db, monkeypatch):
    _seed(db)
    bad_field = write_planner.GeneratedPlan(
        summary="bad",
        operations=[
            {
                "op": "update",
                "entity": "property",
                "code": "MPK-P-00001",
                "values": {"banana": "x"},
            }
        ],
        provider="test",
    )
    monkeypatch.setattr(write_planner, "generate_plan", lambda _db, _question: bad_field)
    with pytest.raises(ValidationError):
        textsql.preview_write(db, "set banana")

    many = write_planner.GeneratedPlan(
        summary="mass update",
        operations=[
            {"op": "update", "entity": "property", "code": "MPK-P-00001", "values": {"status": "sold"}}
        ]
        * 25,
        provider="test",
    )
    monkeypatch.setattr(write_planner, "generate_plan", lambda _db, _question: many)
    with pytest.raises(ValidationError):
        textsql.preview_write(db, "mark all listings sold")


def test_write_refuses_deleted_or_merged_rows(db):
    data = _seed(db)
    data["p1"].deleted_at = utcnow()
    data["p2"].duplicate_of_id = data["p1"].id
    db.commit()
    with pytest.raises(ValidationError):
        textsql.preview_write(db, "Set price of MPK-P-00001 to 90 lakh")
    with pytest.raises(ValidationError):
        textsql.preview_write(db, "Set price of MPK-P-00002 to 90 lakh")


def test_write_preview_requires_ai_or_supported_command(db):
    _seed(db)
    with pytest.raises(ValidationError):
        textsql.preview_write(db, "Please reorganise the portfolio somehow")


def test_expired_write_preview_cannot_be_applied(db):
    _seed(db)
    preview = textsql.preview_write(db, "Set price of MPK-P-00001 to 85 lakh")
    log = db.get(SqlQueryLog, preview.preview_id)
    assert log is not None
    log.created_at = utcnow() - timedelta(minutes=31)
    db.add(log)
    db.commit()

    with pytest.raises(ValidationError):
        textsql.apply_write(db, preview.preview_id)
    db.expire_all()
    log = db.get(SqlQueryLog, preview.preview_id)
    assert log is not None and log.status == "error"
    assert "expired" in (log.error or "").lower()
    # Nothing was applied.
    assert db.query(Property).filter_by(code="MPK-P-00001").one().price_inr == 12_000_000


def test_write_endpoints_via_api(db):
    _seed(db)
    from app.main import app

    with TestClient(app) as client:
        preview = client.post(
            "/api/ask/write-preview", json={"question": "Set price of MPK-P-00001 to 85 lakh"}
        )
        assert preview.status_code == 200
        payload = preview.json()
        assert payload["requires_confirmation"] is True
        preview_id = payload["preview_id"]

        confirm = client.post("/api/ask/write-confirm", json={"preview_id": preview_id})
        assert confirm.status_code == 200
        assert confirm.json()["ok"] is True

        db.expire_all()
        assert db.query(Property).filter_by(code="MPK-P-00001").one().price_inr == 8_500_000

        # invalid preview returns a validation error, not a 500
        bad = client.post(
            "/api/ask/write-preview", json={"question": "Change the weather to sunny"}
        )
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_error"
