"""End-to-end pipeline tests through the FastAPI TestClient.

These cover the simulator (text, audio, call), the inbox flows (list/detail,
send, reply draft approval) and the calls API.  Everything runs offline against
an isolated SQLite database with the simulator provider; extraction-dependent
assertions are skipped while the extraction module is still landing.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# The DSH workspace sandbox may block writes directly under the AppData\Temp
# root, so the isolated database lives in a writable per-process temp directory
# (override with MPK_TEST_DB_PATH when running outside the sandbox).
TEST_DB_PATH = Path(
    os.environ.get("MPK_TEST_DB_PATH")
    or (Path(tempfile.mkdtemp(prefix="mpk_test_b_")) / "mpk_test_b.sqlite3")
)
os.environ["MPK_DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["MPK_SEED_DEMO_DATA"] = "false"
for _env_name in (
    "MPK_DEEPSEEK_API_KEY",
    "DEEPSEEK_API_KEY",
    "MPK_ELEVENLABS_API_KEY",
    "ELEVENLABS_API_KEY",
    "MPK_META_ACCESS_TOKEN",
    "META_ACCESS_TOKEN",
    "WHATSAPP_ACCESS_TOKEN",
    "MPK_TWILIO_AUTH_TOKEN",
    "TWILIO_AUTH_TOKEN",
    "MPK_LLM_PROVIDER",
    "MPK_STT_PROVIDER",
    "MPK_WHATSAPP_PROVIDER",
):
    os.environ.pop(_env_name, None)

import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.models import Call, Contact, Conversation, Message, Property, ReplyDraft, Requirement  # noqa: E402
from app.schemas.ingest import IngestTextPayload  # noqa: E402
from app.services import pipeline  # noqa: E402
from app.services.settings_store import set_value  # noqa: E402

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="mpk_b_pipeline_"))


def prepare_database():
    from app.db import create_schema, get_session_factory, reset_engine_cache

    reset_engine_cache()
    for suffix in ("", "-wal", "-shm"):
        Path(f"{TEST_DB_PATH}{suffix}").unlink(missing_ok=True)
    settings.database_url = f"sqlite:///{TEST_DB_PATH.as_posix()}"
    settings.seed_demo_data = False
    settings.data_dir = TEST_DATA_DIR
    settings.ensure_dirs()
    reset_engine_cache()
    create_schema()
    factory = get_session_factory()
    with factory() as session:
        for key, value in (
            ("llm_provider", "heuristic"),
            ("stt_provider", "disabled"),
            ("tts_provider", "disabled"),
            ("whatsapp_provider", "simulator"),
            ("voice_provider", "simulator"),
            ("demo_mode", "true"),
            ("business_name", "MPK Realty"),
            ("enable_ai_replies", True),
            ("require_reply_approval", True),
        ):
            set_value(session, key, value)
        session.commit()
    return factory


def _db():
    from app.db import get_session_factory

    return get_session_factory()()


def _extraction_ready() -> bool:
    try:
        from app.services.extraction import apply_extraction, extract_message  # noqa: F401

        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def client():
    prepare_database()
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def _simulate_message(client, *, text: str, phone: str, name: str | None = None) -> dict:
    response = client.post(
        "/api/simulator/message",
        json={"text": text, "from_number": phone, "contact_name": name},
    )
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------ ingestion
def test_simulator_text_ingestion_creates_contact_conversation_message(client):
    body = _simulate_message(
        client,
        text=(
            "Available for sale: 3 BHK flat in Baner, 1450 sqft, 1.85 Cr negotiable. "
            "Site visit possible tomorrow."
        ),
        phone="+919876500011",
        name="Rahul Broker",
    )
    assert body["ok"] is True
    assert isinstance(body["message_id"], int)
    assert isinstance(body["conversation_id"], int)
    assert isinstance(body["contact_id"], int)
    assert isinstance(body["warnings"], list)

    session = _db()
    try:
        contact = session.get(Contact, body["contact_id"])
        assert contact is not None
        assert contact.phone_e164 == "+919876500011"
        assert contact.name == "Rahul Broker"
        conversation = session.get(Conversation, body["conversation_id"])
        assert conversation is not None
        assert conversation.channel == "whatsapp"
        assert conversation.contact_id == contact.id
        assert conversation.unread_count >= 1
        assert conversation.last_message_preview
        message = session.get(Message, body["message_id"])
        assert message is not None
        assert message.direction == "inbound"
        assert message.kind == "text"
        assert message.status == "received"
        assert "Baner" in (message.body or "")
        assert message.external_id
        assert message.provider == "simulator"
    finally:
        session.close()

    # The audit trail records the ingestion.
    from app.models import AuditLog

    session = _db()
    try:
        audit = (
            session.query(AuditLog)
            .filter(AuditLog.entity_type == "message", AuditLog.entity_id == body["message_id"])
            .first()
        )
        assert audit is not None
    finally:
        session.close()


def test_simulator_text_extraction_creates_business_data(client):
    if not _extraction_ready():
        pytest.skip("Extraction module is still landing (agent A)")
    body = _simulate_message(
        client,
        text="मुझे Kothrud में 2 BHK फ्लैट चाहिए, बजट 75 लाख तक, तुरंत possession.",
        phone="+919876500012",
        name="Amit Sharma",
    )
    assert body["ok"] is True
    assert body["property_id"] is not None or body["requirement_id"] is not None
    session = _db()
    try:
        if body["requirement_id"]:
            requirement = session.get(Requirement, body["requirement_id"])
            assert requirement is not None
            assert requirement.source_message_id == body["message_id"]
        if body["property_id"]:
            prop = session.get(Property, body["property_id"])
            assert prop is not None
    finally:
        session.close()


def test_duplicate_pipeline_call_is_idempotent(client):
    """The same provider message id must never create two rows."""
    payload = IngestTextPayload(
        provider="simulator",
        external_message_id="wamid.TEST-IDEMPOTENT-1",
        from_number="+919876500013",
        contact_name="Duplicate Tester",
        text="2 BHK on rent in Wakad, 25k per month.",
        channel="whatsapp",
    )
    session = _db()
    try:
        first = pipeline.handle_inbound_text(session, payload)
        session.commit()
        second = pipeline.handle_inbound_text(session, payload)
        session.commit()
        assert first.message_id == second.message_id
        assert any("duplicate" in warning.lower() for warning in second.warnings)
        count = (
            session.query(Message)
            .filter(Message.external_id == "wamid.TEST-IDEMPOTENT-1")
            .count()
        )
        assert count == 1
    finally:
        session.close()


def test_simulator_audio_upload_with_transcript_hint(client):
    hint = "2 BHK chahiye Kothrud me 60 lakh tak, possession ready"
    response = client.post(
        "/api/simulator/audio",
        data={
            "from_number": "+919876500014",
            "contact_name": "Sneha Patil",
            "transcript_hint": hint,
            "duration_sec": "12",
        },
        files={"file": ("voice-note.ogg", b"OggS-fake-audio-bytes", "audio/ogg")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["transcript"] == hint
    assert isinstance(body["message_id"], int)
    session = _db()
    try:
        message = session.get(Message, body["message_id"])
        assert message is not None
        assert message.kind == "audio"
        assert message.transcript == hint
        assert message.media_path
        assert (settings.media_dir / message.media_path).exists()
        assert message.transcript_language in {"en", "hi", "mr"}
    finally:
        session.close()


def test_empty_audio_without_stt_does_not_fail(client):
    response = client.post(
        "/api/simulator/audio",
        data={"from_number": "+919876500015", "contact_name": "No STT"},
        files={"file": ("empty.ogg", b"OggS-fake", "audio/ogg")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["transcript"] is None
    assert body["warnings"]
    assert any("transcri" in warning.lower() for warning in body["warnings"])


# --------------------------------------------------------------------- inbox
def test_outbound_message_and_conversation_detail(client):
    ingested = _simulate_message(
        client,
        text="Do you have a 4 BHK villa in Koregaon Park?",
        phone="+919876500016",
        name="Villa Buyer",
    )
    conversation_id = ingested["conversation_id"]
    response = client.post(
        f"/api/inbox/conversations/{conversation_id}/messages",
        json={"body": "Yes, we have a 4 BHK villa. Sharing details shortly."},
    )
    assert response.status_code == 200, response.text
    message = response.json()
    assert message["direction"] == "outbound"
    assert message["status"] == "sent"
    assert message["external_id"].startswith("sim-out-")
    assert message["provider"] == "simulator"

    listing = client.get("/api/inbox/conversations")
    assert listing.status_code == 200, listing.text
    page = listing.json()
    assert page["total"] >= 1
    item = next(row for row in page["items"] if row["id"] == conversation_id)
    assert item["contact_phone"] == "+919876500016"
    assert item["message_count"] >= 2
    assert item["last_message_preview"]

    detail = client.get(f"/api/inbox/conversations/{conversation_id}")
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["contact"]["phone_e164"] == "+919876500016"
    assert len(payload["messages"]) >= 2
    assert any(row["direction"] == "outbound" for row in payload["messages"])


def test_reply_draft_generate_edit_approve_simulator(client):
    ingested = _simulate_message(
        client,
        text="Please share 2 BHK rental options in Viman Nagar under 30k.",
        phone="+919876500017",
        name="Rental Seeker",
    )
    message_id = ingested["message_id"]
    generated = client.post(f"/api/inbox/messages/{message_id}/reply")
    assert generated.status_code == 200, generated.text
    draft = generated.json()
    assert draft["status"] == "draft"
    assert draft["body"]
    assert draft["in_reply_to_message_id"] == message_id

    updated = client.patch(
        f"/api/inbox/drafts/{draft['id']}",
        json={"body": "Thank you! We have 2 BHK options in Viman Nagar from 28k."},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["body"].startswith("Thank you!")

    approved = client.post(f"/api/inbox/drafts/{draft['id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    sent = approved.json()
    assert sent["direction"] == "outbound"
    assert sent["status"] == "sent"
    assert sent["external_id"].startswith("sim-out-")

    session = _db()
    try:
        row = session.get(ReplyDraft, draft["id"])
        assert row is not None
        assert row.status == "sent"
        assert row.sent_message_id == sent["id"]
        outbound = session.get(Message, sent["id"])
        assert outbound is not None
        assert outbound.conversation_id == ingested["conversation_id"]
    finally:
        session.close()

    sent_drafts = client.get("/api/inbox/drafts", params={"status": "sent"})
    assert sent_drafts.status_code == 200
    listed_draft = next((row for row in sent_drafts.json() if row["id"] == draft["id"]), None)
    assert listed_draft is not None
    # The Drafts drawer needs to show who a draft is for, not just "Conversation #3".
    assert listed_draft["conversation_contact_name"] == "Rental Seeker"
    assert listed_draft["conversation_contact_phone"] == "+919876500017"


def test_get_single_message(client):
    ingested = _simulate_message(
        client,
        text="Need a 1 BHK on rent in Kharadi, 18k budget.",
        phone="+919876500019",
        name="Single Message Tester",
    )
    response = client.get(f"/api/inbox/messages/{ingested['message_id']}")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["id"] == ingested["message_id"]
    assert payload["conversation_id"] == ingested["conversation_id"]
    assert "extraction" in payload
    assert client.get("/api/inbox/messages/999999").status_code == 404


def test_inbox_read_stats_and_filters(client):
    ingested = _simulate_message(
        client,
        text="Looking for a plot in Wagholi around 45 lakh.",
        phone="+919876500018",
        name="Plot Buyer",
    )
    stats = client.get("/api/inbox/stats")
    assert stats.status_code == 200, stats.text
    payload = stats.json()
    assert set(payload) == {
        "open_conversations",
        "unread_messages",
        "awaiting_approval",
        "messages_today",
        "ai_processed_today",
    }
    assert payload["open_conversations"] >= 1
    assert payload["unread_messages"] >= 1

    filtered = client.get("/api/inbox/conversations", params={"q": "Plot Buyer"})
    assert filtered.status_code == 200
    assert filtered.json()["total"] >= 1

    read = client.post(f"/api/inbox/conversations/{ingested['conversation_id']}/read")
    assert read.status_code == 200 and read.json()["ok"] is True
    session = _db()
    try:
        conversation = session.get(Conversation, ingested["conversation_id"])
        assert conversation is not None and conversation.unread_count == 0
    finally:
        session.close()

    patched = client.patch(
        f"/api/inbox/conversations/{ingested['conversation_id']}",
        json={"owner_note": "Priority buyer", "status": "open"},
    )
    assert patched.status_code == 200
    assert patched.json()["owner_note"] == "Priority buyer"


# --------------------------------------------------------------------- calls
def test_calls_create_list_patch_summarize(client):
    created = client.post(
        "/api/calls",
        json={
            "from_number": "+919876500021",
            "contact_name": "Caller One",
            "provider": "simulator",
            "outcome": "connected",
            "duration_sec": 120,
            "transcript": (
                "Customer wants a 2 BHK flat in Wakad, budget 65 lakh, "
                "possession within three months."
            ),
        },
    )
    assert created.status_code == 200, created.text
    call = created.json()
    assert isinstance(call["id"], int)
    assert call["provider"] == "simulator"
    assert call["status"] == "completed"
    assert call["contact_phone"] == "+919876500021"
    assert call["summary"]  # heuristic summary when no LLM key is configured

    listing = client.get("/api/calls")
    assert listing.status_code == 200, listing.text
    page = listing.json()
    assert page["total"] >= 1
    assert any(row["id"] == call["id"] for row in page["items"])

    detail = client.get(f"/api/calls/{call['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == call["id"]

    patched = client.patch(
        f"/api/calls/{call['id']}",
        json={"outcome": "follow_up", "next_action": "Call back tomorrow morning"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["outcome"] == "follow_up"
    assert patched.json()["next_action"].startswith("Call back")

    summarized = client.post(
        f"/api/calls/{call['id']}/summarize",
        json={"transcript": "Buyer wants 3 BHK in Baner, budget 2 crore."},
    )
    assert summarized.status_code == 200, summarized.text
    assert summarized.json()["summary"]

    stats = client.get("/api/calls/stats")
    assert stats.status_code == 200
    assert stats.json()["total"] >= 1
    assert stats.json()["voice_provider"]["name"] in {"simulator", "twilio", "disabled"}


def test_calls_initiate_requires_twilio(client):
    response = client.post("/api/calls/initiate", json={"to_number": "+919876500022"})
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "integration_not_configured"
    assert "twilio" in error["message"].lower() or "test console" in error["message"].lower()


# ----------------------------------------------------------------- simulator
def test_settings_whatsapp_provider_test_integration(client):
    """The Settings screen's provider test must work with the messaging registry."""
    response = client.post("/api/settings/test", json={"kind": "whatsapp"})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    assert payload["provider"] == "simulator"
    assert "simulat" in payload["message"].lower() or "test console" in payload["message"].lower()


def test_simulator_samples_are_realistic_and_multilingual(client):
    response = client.get("/api/simulator/samples")
    assert response.status_code == 200
    samples = response.json()
    assert 6 <= len(samples) <= 10
    languages = {sample["language"] for sample in samples}
    assert {"en", "hi", "mr"}.issubset(languages)
    for sample in samples:
        assert sample["text"].strip()
        assert sample["from_number"].startswith("+91")
        assert sample["label"]
        assert sample["title"] == sample["label"]
    assert any(sample["id"].startswith("sale-") for sample in samples)
    assert any(sample["id"].startswith("requirement-") for sample in samples)
    assert any(sample["id"].startswith("land-") for sample in samples)


def test_simulator_reset_requires_demo_mode(client):
    session = _db()
    try:
        set_value(session, "demo_mode", False)
        session.commit()
    finally:
        session.close()
    blocked = client.post("/api/simulator/reset")
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["error"]["code"] == "forbidden"
    session = _db()
    try:
        set_value(session, "demo_mode", True)
        session.commit()
    finally:
        session.close()


def test_simulator_reset_clears_only_simulator_data(client):
    _simulate_message(
        client,
        text="Reset me: 1 BHK in Pimpri for rent.",
        phone="+919876500031",
        name="Reset Tester",
    )
    session = _db()
    try:
        before = session.query(Message).filter(Message.provider == "simulator").count()
        assert before > 0
    finally:
        session.close()

    response = client.post("/api/simulator/reset")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    assert "reset" in payload["message"].lower()

    session = _db()
    try:
        assert session.query(Message).filter(Message.provider == "simulator").count() == 0
        assert session.query(Call).filter(Call.provider == "simulator").count() == 0
        # Everything in this isolated database came from the simulator, so the
        # derived demo data (properties/requirements/contacts) must be gone too.
        assert session.query(Property).count() == 0
        assert session.query(Requirement).count() == 0
        assert session.query(Contact).count() == 0
    finally:
        session.close()


# --------------------------------------------------- personal-chat gating
def test_personal_chat_is_stored_without_business_record_or_draft(client):
    body = _simulate_message(
        client,
        text="Hi Praveen, how are you? Long time no see. Let's have dinner tonight at 8.",
        phone="+919876500191",
        name="Old Friend",
    )
    assert body["ok"] is True
    assert body["property_id"] is None
    assert body["requirement_id"] is None
    assert body["reply_draft_id"] is None
    # The conversation/message is still stored for history.
    detail = client.get(f"/api/inbox/conversations/{body['conversation_id']}")
    assert detail.status_code == 200
    assert detail.json()["messages"]


def test_contact_tagged_personal_skips_extraction_and_draft(client):
    created = client.post(
        "/api/contacts",
        json={
            "name": "Personal Friend",
            "phone_raw": "+919876500192",
            "roles": ["other"],
            "tags": ["personal"],
        },
    )
    assert created.status_code == 201, created.text
    body = _simulate_message(
        client,
        text="2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh",
        phone="+919876500192",
        name="Personal Friend",
    )
    assert body["ok"] is True
    assert body["property_id"] is None
    assert body["reply_draft_id"] is None
    assert any("personal" in warning.lower() for warning in body["warnings"])
    detail = client.get(f"/api/inbox/conversations/{body['conversation_id']}")
    assert detail.status_code == 200
    assert detail.json()["messages"]


def test_business_keyword_prefilter_skips_obvious_chat(client):
    from app.services.settings_store import set_value

    session = _db()
    try:
        set_value(session, "business_keyword_prefilter", True)
        session.commit()
    finally:
        session.close()
    try:
        casual = _simulate_message(
            client,
            text="Hey, are you free this weekend? Let's catch up over coffee.",
            phone="+919876500193",
            name="Weekend Friend",
        )
        assert casual["ok"] is True
        assert casual["property_id"] is None
        assert casual["reply_draft_id"] is None
        assert any("prefilter" in warning.lower() for warning in casual["warnings"])

        business = _simulate_message(
            client,
            text="Plot 2 guntha in Hinjawadi, 45 lakh, survey number 12/3, clear title.",
            phone="+919876500194",
            name="Land Broker",
        )
        assert business["extracted"] is not None
        assert business["property_id"] is not None
    finally:
        session = _db()
        try:
            set_value(session, "business_keyword_prefilter", False)
            session.commit()
        finally:
            session.close()
