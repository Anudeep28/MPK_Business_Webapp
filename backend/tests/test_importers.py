"""Importer tests: messy CSV headers, dedupe, row errors and WhatsApp exports.

No network: the WhatsApp importer's pipeline extraction uses the deterministic
heuristic extractor (no LLM key is configured in the test environment).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB_PATH = Path(tempfile.gettempdir()) / "mpk_test_d.sqlite3"
TEST_DB_URL = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.config import settings  # noqa: E402
from app.errors import ValidationError  # noqa: E402
from app.models import (  # noqa: E402
    Contact,
    Conversation,
    ImportBatch,
    Locality,
    Message,
    Property,
    Requirement,
)
from app.services import importers  # noqa: E402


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
    session.add_all(
        [
            Locality(city="Pune", name="Baner", name_norm="baner", aliases=["Baner Road"], pincode="411045", is_active=True),
            Locality(city="Pune", name="Wakad", name_norm="wakad", aliases=[], pincode="411057", is_active=True),
            Locality(city="Pune", name="Kothrud", name_norm="kothrud", aliases=[], pincode="411038", is_active=True),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        reset_engine_cache()


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# kinds / templates
# ---------------------------------------------------------------------------


def test_kinds_and_templates():
    kinds = {item.kind: item for item in importers.kinds()}
    assert {"properties", "contacts", "requirements", "whatsapp_export"} <= set(kinds)
    assert kinds["properties"].template_columns
    assert "phone" in kinds["contacts"].template_columns

    template = importers.template_csv("contacts")
    lines = template.strip().splitlines()
    assert lines[0].startswith("name,phone")
    assert len(lines) >= 2  # header + example row

    with pytest.raises(ValidationError):
        importers.template_csv("whatsapp_export")
    with pytest.raises(ValidationError):
        importers.template_columns("nonsense")


# ---------------------------------------------------------------------------
# CSV imports
# ---------------------------------------------------------------------------


CONTACTS_CSV = """Name,Mobile Number,E Mail,Role,Company
Ramesh Patil,+91 98765 43210,ramesh@example.com,buyer,Patil Properties
Suresh Sharma,98220 11223,suresh@example.com,"seller,investor",
Broken Email,98333 44556,not-an-email,buyer,
"""


def test_import_contacts_messy_headers_creates_and_dedupes(db):
    summary = importers.import_csv(db, "contacts", CONTACTS_CSV, filename="contacts.csv")
    assert summary.status == "completed"
    assert summary.created_rows == 2
    assert summary.error_rows == 1
    assert summary.errors and "email" in summary.errors[0]["error"].lower()
    assert summary.batch_id > 0

    contacts = db.query(Contact).order_by(Contact.id).all()
    assert len(contacts) == 2
    ramesh = contacts[0]
    assert ramesh.name == "Ramesh Patil"
    assert ramesh.phone_e164 == "+919876543210"
    assert ramesh.roles == ["buyer"]
    assert ramesh.email == "ramesh@example.com"
    assert contacts[1].roles == ["seller", "investor"]

    # Re-importing the same sheet enriches instead of duplicating.
    again = importers.import_csv(db, "contacts", CONTACTS_CSV, filename="contacts.csv")
    assert again.created_rows == 0
    assert again.updated_rows == 2
    assert db.query(Contact).count() == 2


PROPERTIES_CSV = """Project Title,Expected Price,Carpet Area,BHK,Location,Type,Transaction,Owner Name,Mobile
3BHK in Baner,1.2 Cr,1150,3,Baner,Flat,Sale,Ramesh Patil,9876543210
2BHK in Wakad,85 lakh,850 sqft,2,Wakad,Flat,rent,Suresh Sharma,9822011223
Broken price,abc,900,2,Kothrud,Flat,Sale,, 
"""


def test_import_properties_messy_headers_and_dedupe(db):
    summary = importers.import_csv(db, "properties", PROPERTIES_CSV, filename="properties.csv")
    assert summary.created_rows == 2
    assert summary.error_rows == 1
    assert "price" in summary.errors[0]["error"].lower()

    properties = db.query(Property).order_by(Property.id).all()
    assert len(properties) == 2
    baner, wakad = properties
    assert baner.locality == "Baner"
    assert baner.locality_norm == "baner"
    assert baner.transaction_type == "sale"
    assert baner.property_type == "flat"
    assert baner.price_inr == 12_000_000
    assert baner.area_sqft == 1150
    assert baner.bhk == 3
    assert baner.source_contact_id is not None
    assert baner.code and baner.code.startswith("MPK-P-")
    assert wakad.transaction_type == "rent"
    assert wakad.price_inr == 8_500_000

    # Same sheet again: detected as duplicates and updated, not inserted twice.
    again = importers.import_csv(db, "properties", PROPERTIES_CSV, filename="properties.csv")
    assert again.created_rows == 0
    assert again.updated_rows == 2
    assert db.query(Property).count() == 2


REQUIREMENTS_CSV = """Buyer Name,Phone,Requirement Type,Property Type,Preferred Locality,Budget Max,Max Area,BHK,Notes
Ramesh Patil,9876543210,Buy,Flat,Baner,1.5 cr,1300,"3,3.5",ready possession
"""


def test_import_requirements_with_contact_and_dedupe(db):
    summary = importers.import_csv(db, "requirements", REQUIREMENTS_CSV, filename="req.csv")
    assert summary.created_rows == 1
    assert summary.error_rows == 0

    requirement = db.query(Requirement).one()
    assert requirement.intent == "buy"
    assert requirement.budget_max == 15_000_000
    assert requirement.localities == ["Baner"]
    assert requirement.bhk == [3.0, 3.5]
    assert requirement.area_max_sqft == 1300
    assert requirement.contact_id is not None

    again = importers.import_csv(db, "requirements", REQUIREMENTS_CSV, filename="req.csv")
    assert again.created_rows == 0
    assert again.updated_rows == 1
    assert db.query(Requirement).count() == 1


def test_import_requirement_bad_budget_is_row_error(db):
    csv_text = """Name,Phone,Intent,Locality,Budget Max
Ramesh Patil,9876543210,buy,Baner,not-money
"""
    summary = importers.import_csv(db, "requirements", csv_text)
    assert summary.created_rows == 0
    assert summary.error_rows == 1
    assert db.query(Requirement).count() == 0


def test_import_rejects_empty_or_unrecognised_files(db):
    with pytest.raises(ValidationError):
        importers.import_csv(db, "contacts", "")
    with pytest.raises(ValidationError):
        importers.import_csv(db, "contacts", "col1,col2\na,b\n")
    with pytest.raises(ValidationError):
        importers.import_csv(db, "unknown", "name\nx\n")


def test_import_history_is_recorded(db):
    importers.import_csv(db, "contacts", CONTACTS_CSV, filename="contacts.csv")
    importers.import_csv(db, "contacts", CONTACTS_CSV, filename="contacts.csv")
    batches = db.query(ImportBatch).order_by(ImportBatch.id).all()
    assert len(batches) == 2
    assert batches[0].status == "completed"
    assert batches[0].kind == "contacts"
    assert batches[0].total_rows == 3
    assert isinstance(batches[0].errors, list)


# ---------------------------------------------------------------------------
# WhatsApp export parsing
# ---------------------------------------------------------------------------


WHATSAPP_TEXT = """12/11/26, 10:30 - Ramesh Patil: 3BHK in Baner 1.2 cr
12/11/26, 10:32 - MPK Realty: Noted, sharing options
[12/11/2026, 10:35:00 AM] Ramesh Patil: 1200 sqft, ready possession
and car parking
[12/11/2026, 22:40:15] MPK Realty: Will call tomorrow
१२/११/२६, १०:४५ - रमेश पाटील: नमस्कार
Messages and calls are end-to-end encrypted. No one outside of this chat can read them.
"""


def test_parse_whatsapp_export_formats():
    entries = importers.parse_whatsapp_export(WHATSAPP_TEXT)
    assert len(entries) == 5
    senders = [entry["sender"] for entry in entries]
    assert senders[0] == "Ramesh Patil"
    assert senders[1] == "MPK Realty"
    assert senders[3] == "MPK Realty"
    assert senders[4] == "रमेश पाटील"

    # 10:30 IST -> 05:00 UTC
    first = entries[0]["timestamp"]
    assert first.tzinfo is not None
    assert first.hour == 5 and first.minute == 0
    # 12h AM/PM parsing
    third = entries[2]["timestamp"]
    assert third.hour == 5 and third.minute == 5
    # 24h parsing
    fourth = entries[3]["timestamp"]
    assert fourth.hour == 17 and fourth.minute == 10
    # Devanagari digits
    fifth = entries[4]["timestamp"]
    assert fifth.hour == 5 and fifth.minute == 15
    # Multi-line continuation is joined into the previous message.
    assert "car parking" in entries[2]["text"]


def test_import_whatsapp_export_creates_contacts_conversation_messages(db):
    summary = importers.import_whatsapp_export(
        db, WHATSAPP_TEXT, filename="chat.txt", self_name="MPK Realty"
    )
    assert summary.kind == "whatsapp_export"
    assert summary.status == "completed"
    assert summary.created_rows == 5

    contacts = db.query(Contact).all()
    # One contact per sender name; the Devanagari spelling is a separate sender name.
    assert {contact.name for contact in contacts} == {"Ramesh Patil", "रमेश पाटील"}
    primary_contact = next(contact for contact in contacts if contact.name == "Ramesh Patil")

    conversations = db.query(Conversation).all()
    assert len(conversations) == 1
    conversation = conversations[0]
    assert conversation.contact_id == primary_contact.id
    assert conversation.unread_count == 3

    messages = db.query(Message).order_by(Message.id).all()
    assert len(messages) == 5
    assert [message.direction for message in messages] == [
        "inbound",
        "outbound",
        "inbound",
        "outbound",
        "inbound",
    ]
    assert messages[0].provider == "import"
    assert messages[0].external_id
    # All messages belong to the one conversation; each sender maps to their contact.
    assert {message.conversation_id for message in messages} == {conversation.id}
    assert messages[0].contact_id == primary_contact.id
    assert messages[4].contact_id != primary_contact.id
    assert messages[0].received_at is not None


def test_whatsapp_reimport_is_idempotent(db):
    first = importers.import_whatsapp_export(
        db, WHATSAPP_TEXT, filename="chat.txt", self_name="MPK Realty"
    )
    assert first.created_rows == 5
    second = importers.import_whatsapp_export(
        db, WHATSAPP_TEXT, filename="chat.txt", self_name="MPK Realty"
    )
    assert second.created_rows == 0
    assert second.skipped_rows == 5
    assert db.query(Message).count() == 5
    assert db.query(Conversation).count() == 1


def test_whatsapp_import_message_cap(db):
    lines = []
    for index in range(320):
        lines.append(f"12/11/26, 10:{index % 60:02d} - Ramesh Patil: message {index}")
    text = "\n".join(lines)
    summary = importers.import_whatsapp_export(
        db, text, filename="big-chat.txt", self_name="MPK Realty"
    )
    assert summary.total_rows == importers.MAX_WHATSAPP_MESSAGES
    assert summary.created_rows == importers.MAX_WHATSAPP_MESSAGES
    assert summary.skipped_rows >= 20


def test_whatsapp_import_rejects_garbage(db):
    with pytest.raises(ValidationError):
        importers.import_whatsapp_export(db, "this is not a chat export", filename="x.txt")


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------


def test_import_endpoints_via_api(client, db):
    kinds = client.get("/api/imports/kinds")
    assert kinds.status_code == 200
    assert {item["kind"] for item in kinds.json()} >= {"properties", "contacts", "requirements"}

    template = client.get("/api/imports/template/contacts")
    assert template.status_code == 200
    assert template.headers["content-type"].startswith("text/csv")
    assert template.text.splitlines()[0].startswith("name,phone")

    csv_response = client.post(
        "/api/imports/csv?kind=contacts",
        files={"file": ("contacts.csv", CONTACTS_CSV.encode("utf-8"), "text/csv")},
    )
    assert csv_response.status_code == 200
    payload = csv_response.json()
    assert payload["kind"] == "contacts"
    assert payload["created_rows"] == 2
    assert payload["error_rows"] == 1

    history = client.get("/api/imports/history")
    assert history.status_code == 200
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["id"] == payload["batch_id"]

    whatsapp = client.post(
        "/api/imports/whatsapp-export",
        files={"file": ("chat.txt", WHATSAPP_TEXT.encode("utf-8"), "text/plain")},
        data={"self_name": "MPK Realty"},
    )
    assert whatsapp.status_code == 200
    assert whatsapp.json()["kind"] == "whatsapp_export"
    assert whatsapp.json()["created_rows"] == 5

    bad_kind = client.post(
        "/api/imports/csv?kind=nonsense",
        files={"file": ("x.csv", b"name\nx\n", "text/csv")},
    )
    assert bad_kind.status_code == 422
