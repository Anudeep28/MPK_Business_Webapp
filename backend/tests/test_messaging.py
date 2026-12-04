"""Unit tests for the messaging adapters, provider registry and TwiML helpers.

Fully offline: no provider credentials are used, no HTTP request is made.  The
session database is a throw-away SQLite file so the tests never touch the demo
database.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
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
# Hermetic tests: never pick up real API keys / tokens from the developer shell.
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
    "MPK_TRANSCRIBE",
):
    os.environ.pop(_env_name, None)

from app.config import settings  # noqa: E402
from app.services.messaging.base import (  # noqa: E402
    InboundAudioEvent,
    InboundTextEvent,
    OutboundResult,
)
from app.services.messaging.registry import (  # noqa: E402
    get_voice_provider,
    get_whatsapp_provider,
    test_provider as check_provider,
)
from app.services.messaging.simulator import SimulatorProvider  # noqa: E402
from app.services.messaging.twilio import (  # noqa: E402
    TwilioProvider,
    compute_twilio_signature,
    parse_inbound_whatsapp,
    verify_twilio_signature,
)
from app.services.messaging.whatsapp_cloud import WhatsappCloudProvider  # noqa: E402
from app.services.settings_store import (  # noqa: E402
    delete_value,
    get_secret,
    set_value,
)
from app.services.voice.twiml import (  # noqa: E402
    build_greeting_twiml,
    greeting_text,
    language_code,
)

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="mpk_b_msg_"))


def prepare_database():
    """Fresh isolated SQLite schema + simulator-mode settings; returns session factory."""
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
        ):
            set_value(session, key, value)
        session.commit()
    return factory


FACTORY = None


@pytest.fixture(scope="module")
def db_factory():
    global FACTORY
    if FACTORY is None:
        FACTORY = prepare_database()
    return FACTORY


@pytest.fixture()
def db(db_factory):
    session = db_factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


# ------------------------------------------------------------------- registry
def test_registry_defaults_to_simulator(db):
    provider = get_whatsapp_provider(db)
    assert provider.name == "simulator"
    assert provider.configured(db) is True

    result = check_provider(db)
    assert set(result) == {"ok", "provider", "message", "latency_ms"}
    assert result["ok"] is True
    assert result["provider"] == "simulator"
    assert "simulat" in result["message"].lower() or "test console" in result["message"].lower()
    assert isinstance(result["latency_ms"], int)
    assert result["latency_ms"] >= 0

    voice = get_voice_provider(db)
    assert voice["name"] == "simulator"
    assert voice["configured"] is False
    assert "simulat" in voice["label"].lower()


def test_registry_prefers_configured_meta_then_twilio(db):
    set_value(db, "whatsapp_provider", "auto")
    set_value(db, "meta_access_token", "meta-token")
    set_value(db, "meta_phone_number_id", "123456")
    db.flush()
    assert get_whatsapp_provider(db).name == "meta"

    # Twilio is only chosen when Meta is not configured.
    delete_value(db, "meta_access_token")
    delete_value(db, "meta_phone_number_id")
    set_value(db, "twilio_account_sid", "AC123")
    set_value(db, "twilio_auth_token", "twilio-token")
    set_value(db, "twilio_whatsapp_from", "+14155238886")
    set_value(db, "voice_provider", "twilio")
    db.flush()
    assert get_whatsapp_provider(db).name == "twilio"
    voice = get_voice_provider(db)
    assert voice["name"] == "twilio"
    assert voice["configured"] is False  # no voice sender number configured

    set_value(db, "twilio_voice_from", "+14155550000")
    set_value(db, "voice_provider", "auto")
    db.flush()
    voice = get_voice_provider(db)
    assert voice["name"] == "twilio"
    assert voice["configured"] is True


def test_registry_explicit_simulator_preference(db):
    set_value(db, "whatsapp_provider", "simulator")
    set_value(db, "meta_access_token", "meta-token")
    set_value(db, "meta_phone_number_id", "123456")
    db.flush()
    assert get_whatsapp_provider(db).name == "simulator"


# ------------------------------------------------------------------ simulator
def test_simulator_never_fails(db):
    provider = SimulatorProvider()
    text = provider.send_text(db, "+919876543210", "Hello from the simulator")
    assert isinstance(text, OutboundResult)
    assert text.ok is True
    assert text.external_id and text.external_id.startswith("sim-out-")
    assert text.error is None

    audio = provider.send_audio(db, "+919876543210", Path("voice.ogg"))
    assert audio.ok is True
    assert audio.external_id and audio.external_id.startswith("sim-out-audio-")

    assert provider.download_media(db, "anything") is None
    assert provider.mark_read(db, "external").ok is True
    assert provider.configured(db) is True


# ------------------------------------------------------------------ Meta parse
META_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "WABA_ID",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"display_phone_number": "919900000000"},
                        "contacts": [
                            {"profile": {"name": "Rahul Broker"}, "wa_id": "919823011223"}
                        ],
                        "messages": [
                            {
                                "from": "919823011223",
                                "id": "wamid.TEXT-1",
                                "timestamp": "1700000000",
                                "type": "text",
                                "text": {"body": "3 BHK flat in Baner 1.25 Cr"},
                            },
                            {
                                "from": "919823011223",
                                "id": "wamid.IMAGE-1",
                                "timestamp": "1700000001",
                                "type": "image",
                                "image": {
                                    "id": "MEDIA-IMG-1",
                                    "mime_type": "image/jpeg",
                                    "caption": "Photos",
                                },
                            },
                            {
                                "from": "919823011223",
                                "id": "wamid.DOC-1",
                                "timestamp": "1700000002",
                                "type": "document",
                                "document": {
                                    "id": "MEDIA-DOC-1",
                                    "mime_type": "application/pdf",
                                    "filename": "brochure.pdf",
                                    "caption": "Layout plan",
                                },
                            },
                            {
                                "from": "919823011223",
                                "id": "wamid.LOC-1",
                                "timestamp": "1700000003",
                                "type": "location",
                                "location": {
                                    "latitude": 18.52,
                                    "longitude": 73.85,
                                    "name": "Baner",
                                    "address": "Baner Road, Pune",
                                },
                            },
                            {
                                "from": "919823011223",
                                "id": "wamid.CONTACT-1",
                                "timestamp": "1700000004",
                                "type": "contacts",
                                "contacts": [
                                    {
                                        "name": {"formatted_name": "Suresh Jadhav"},
                                        "phones": [{"phone": "+919899001122"}],
                                    }
                                ],
                            },
                            {
                                "from": "919823011223",
                                "id": "wamid.AUDIO-1",
                                "timestamp": "1700000005",
                                "type": "audio",
                                "audio": {
                                    "id": "MEDIA-AUD-1",
                                    "mime_type": "audio/ogg; codecs=opus",
                                    "duration": "8",
                                },
                            },
                        ],
                        "statuses": [
                            {
                                "id": "wamid.OUT-1",
                                "status": "delivered",
                                "timestamp": "1700000006",
                                "recipient_id": "919823011223",
                            },
                            {
                                "id": "wamid.OUT-2",
                                "status": "failed",
                                "timestamp": "1700000007",
                                "recipient_id": "919823011223",
                                "errors": [{"code": 131026, "title": "Message undeliverable"}],
                            },
                        ],
                    },
                },
                {
                    "field": "calls",
                    "value": {
                        "messaging_product": "whatsapp",
                        "calls": [
                            {
                                "id": "call-abc",
                                "from": "919823011223",
                                "to": "919900000000",
                                "event": "connect",
                                "timestamp": "1700000008",
                                "direction": "inbound",
                            },
                            {
                                "id": "call-abc",
                                "from": "919823011223",
                                "to": "919900000000",
                                "event": "terminate",
                                "timestamp": "1700000068",
                                "direction": "inbound",
                                "duration": 60,
                            },
                        ],
                    },
                },
            ],
        }
    ],
}


# ------------------------------------------------- real provider wire formats
class _FakeResponse:
    """Minimal httpx.Response stand-in for offline provider tests."""

    def __init__(self, *, status: int = 200, payload: dict | None = None, content: bytes = b"", text: str | None = None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.content = content
        self.text = text if text is not None else json.dumps(self._payload)

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeHTTPClient:
    """Context-manager client that replays scripted responses and records calls."""

    def __init__(self, responses: list[_FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, *args, **kwargs) -> "_FakeHTTPClient":
        return self

    def __enter__(self) -> "_FakeHTTPClient":
        return self

    def __exit__(self, *args) -> bool:
        return False

    def post(self, url: str, **kwargs) -> _FakeResponse:
        self.calls.append(("post", url, kwargs))
        return self.responses.pop(0)

    def get(self, url: str, **kwargs) -> _FakeResponse:
        self.calls.append(("get", url, kwargs))
        return self.responses.pop(0)


def test_meta_send_text_uses_graph_api(db, monkeypatch):
    import app.services.messaging.whatsapp_cloud as cloud_module

    set_value(db, "meta_access_token", "token-123")
    set_value(db, "meta_phone_number_id", "PNID-777")
    db.flush()
    fake = _FakeHTTPClient([_FakeResponse(payload={"messages": [{"id": "wamid.META-OUT-1"}]})])
    monkeypatch.setattr(cloud_module.httpx, "Client", fake)
    provider = WhatsappCloudProvider()
    result = provider.send_text(db, "+91 98765 43210", "Hello from the desk")
    assert result.ok is True
    assert result.external_id == "wamid.META-OUT-1"
    method, url, kwargs = fake.calls[0]
    assert method == "post"
    assert url == "https://graph.facebook.com/v23.0/PNID-777/messages"
    assert kwargs["headers"]["Authorization"] == "Bearer token-123"
    body = kwargs["json"]
    assert body["messaging_product"] == "whatsapp"
    assert body["type"] == "text"
    assert body["to"] == "919876543210"
    assert body["text"]["body"] == "Hello from the desk"


def test_meta_send_text_reports_api_errors(db, monkeypatch):
    import app.services.messaging.whatsapp_cloud as cloud_module

    set_value(db, "meta_access_token", "token-123")
    set_value(db, "meta_phone_number_id", "PNID-777")
    db.flush()
    fake = _FakeHTTPClient([_FakeResponse(status=401, text="invalid token")])
    monkeypatch.setattr(cloud_module.httpx, "Client", fake)
    result = WhatsappCloudProvider().send_text(db, "+919876543210", "hello")
    assert result.ok is False
    assert "401" in (result.error or "")


def test_meta_download_media_two_step(db, monkeypatch):
    import app.services.messaging.whatsapp_cloud as cloud_module

    set_value(db, "meta_access_token", "token-123")
    set_value(db, "meta_phone_number_id", "PNID-777")
    db.flush()
    fake = _FakeHTTPClient(
        [
            _FakeResponse(payload={"url": "https://cdn.example.test/media/1"}),
            _FakeResponse(content=b"BINARY-MEDIA-BYTES"),
        ]
    )
    monkeypatch.setattr(cloud_module.httpx, "Client", fake)
    data = WhatsappCloudProvider().download_media(db, "MEDIA-123")
    assert data == b"BINARY-MEDIA-BYTES"
    assert fake.calls[0][1] == "https://graph.facebook.com/v23.0/MEDIA-123"
    assert fake.calls[1][1] == "https://cdn.example.test/media/1"
    assert fake.calls[1][2]["headers"]["Authorization"] == "Bearer token-123"


def test_meta_provider_without_credentials_never_crashes(db):
    import app.services.messaging.whatsapp_cloud as cloud_module

    delete_value(db, "meta_access_token")
    delete_value(db, "meta_phone_number_id")
    db.flush()
    provider = WhatsappCloudProvider()
    assert provider.configured(db) is False
    assert provider.send_text(db, "+919876543210", "hello").ok is False
    assert provider.download_media(db, "MEDIA-1") is None


def test_twilio_send_text_uses_form_encoded_api(db, monkeypatch):
    import app.services.messaging.twilio as twilio_module

    set_value(db, "twilio_account_sid", "AC-TEST-1")
    set_value(db, "twilio_auth_token", "twilio-token")
    set_value(db, "twilio_whatsapp_from", "+14155238886")
    db.flush()
    fake = _FakeHTTPClient([_FakeResponse(payload={"sid": "SM-TWILIO-1"})])
    monkeypatch.setattr(twilio_module.httpx, "Client", fake)
    result = TwilioProvider().send_text(db, "+919876543210", "Namaste")
    assert result.ok is True
    assert result.external_id == "SM-TWILIO-1"
    method, url, kwargs = fake.calls[0]
    assert method == "post"
    assert url == "https://api.twilio.com/2010-04-01/Accounts/AC-TEST-1/Messages.json"
    assert kwargs["auth"] == ("AC-TEST-1", "twilio-token")
    data = kwargs["data"]
    assert data["From"] == "whatsapp:+14155238886"
    assert data["To"] == "whatsapp:+919876543210"
    assert data["Body"] == "Namaste"


def test_twilio_provider_without_credentials_never_crashes(db):
    delete_value(db, "twilio_account_sid")
    delete_value(db, "twilio_auth_token")
    delete_value(db, "twilio_whatsapp_from")
    db.flush()
    provider = TwilioProvider()
    assert provider.configured(db) is False
    assert provider.send_text(db, "+919876543210", "hello").ok is False
    assert provider.download_media(db, "https://api.twilio.com/x") is None


def test_meta_send_audio_uploads_then_sends_voice_message(db, monkeypatch, tmp_path):
    import app.services.messaging.whatsapp_cloud as cloud_module

    set_value(db, "meta_access_token", "token-123")
    set_value(db, "meta_phone_number_id", "PNID-777")
    db.flush()
    audio_file = tmp_path / "voice-note.ogg"
    audio_file.write_bytes(b"OggS-fake-voice")
    fake = _FakeHTTPClient(
        [
            _FakeResponse(payload={"id": "MEDIA-UPLOAD-1"}),
            _FakeResponse(payload={"messages": [{"id": "wamid.META-AUDIO-1"}]}),
        ]
    )
    monkeypatch.setattr(cloud_module.httpx, "Client", fake)
    result = WhatsappCloudProvider().send_audio(db, "+919876543210", audio_file)
    assert result.ok is True
    assert result.external_id == "wamid.META-AUDIO-1"
    upload_call, send_call = fake.calls
    assert upload_call[1] == "https://graph.facebook.com/v23.0/PNID-777/media"
    assert "file" in upload_call[2]["files"]
    assert send_call[1] == "https://graph.facebook.com/v23.0/PNID-777/messages"
    assert send_call[2]["json"]["type"] == "audio"
    assert send_call[2]["json"]["audio"] == {"id": "MEDIA-UPLOAD-1"}


def test_meta_send_audio_reports_upload_rejection(db, monkeypatch, tmp_path):
    import app.services.messaging.whatsapp_cloud as cloud_module

    set_value(db, "meta_access_token", "token-123")
    set_value(db, "meta_phone_number_id", "PNID-777")
    db.flush()
    audio_file = tmp_path / "voice-note.ogg"
    audio_file.write_bytes(b"OggS-fake-voice")
    fake = _FakeHTTPClient([_FakeResponse(status=400, text="unsupported media type")])
    monkeypatch.setattr(cloud_module.httpx, "Client", fake)
    result = WhatsappCloudProvider().send_audio(db, "+919876543210", audio_file)
    assert result.ok is False
    assert "upload" in (result.error or "").lower()


def test_meta_webhook_parse():
    provider = WhatsappCloudProvider()
    parsed = provider.parse_webhook(META_PAYLOAD)

    assert len(parsed.messages) == 5
    assert len(parsed.audio) == 1
    assert len(parsed.statuses) == 2
    assert len(parsed.calls) == 2
    assert parsed.event_count == 10

    text_event = next(event for event in parsed.messages if event.kind == "text")
    assert text_event.from_number == "919823011223"
    assert text_event.contact_name == "Rahul Broker"
    assert "Baner" in text_event.text
    assert text_event.external_message_id == "wamid.TEXT-1"
    assert text_event.timestamp is not None and text_event.timestamp.year == 2023

    image_event = next(event for event in parsed.messages if event.kind == "image")
    assert image_event.media_ref == "MEDIA-IMG-1"
    assert image_event.text == "Photos"

    document_event = next(event for event in parsed.messages if event.kind == "document")
    assert document_event.media_original_name == "brochure.pdf"

    location_event = next(event for event in parsed.messages if event.kind == "location")
    assert location_event.location["latitude"] == 18.52
    assert "Baner" in location_event.effective_text()

    contact_event = next(event for event in parsed.messages if event.kind == "contacts")
    assert "Suresh Jadhav" in contact_event.text

    audio_event = parsed.audio[0]
    assert isinstance(audio_event, InboundAudioEvent)
    assert audio_event.media_ref == "MEDIA-AUD-1"
    assert audio_event.duration_sec == 8.0

    delivered = next(status for status in parsed.statuses if status.status == "delivered")
    assert delivered.external_message_id == "wamid.OUT-1"
    failed = next(status for status in parsed.statuses if status.status == "failed")
    assert "undeliverable" in (failed.error or "").lower()

    connect = parsed.calls[0]
    assert connect.event == "connect"
    assert connect.call_id == "call-abc"
    terminate = parsed.calls[1]
    assert terminate.event == "terminate"
    assert terminate.duration_sec == 60


def test_meta_webhook_parse_tolerates_unknown_and_inner_payload():
    provider = WhatsappCloudProvider()
    assert provider.parse_webhook({"entry": [{"changes": [{"field": "unknown", "value": {}}]}]}).event_count == 0
    assert provider.parse_webhook({}).event_count == 0
    parsed = provider.parse_webhook(
        {"messages": [{"from": "919800000001", "id": "w1", "type": "text", "text": {"body": "hi"}}]}
    )
    assert len(parsed.messages) == 1


def test_meta_signature_verification(db):
    provider = WhatsappCloudProvider()
    set_value(db, "meta_app_secret", "top-secret")
    db.flush()
    assert get_secret(db, "meta_app_secret") == "top-secret"
    body = b'{"object":"whatsapp_business_account"}'
    digest = hmac.new(b"top-secret", body, hashlib.sha256).hexdigest()
    headers = {"X-Hub-Signature-256": f"sha256={digest}"}
    assert provider.verify_signature(headers, body, db=db) is True
    assert provider.verify_signature(headers, b"tampered", db=db) is False
    assert provider.verify_signature({}, body, db=db) is False

    # No secret configured -> verification is skipped for local demo mode.
    delete_value(db, "meta_app_secret")
    db.flush()
    assert provider.verify_signature({}, body, db=db) is True


# -------------------------------------------------------------------- Twilio
def test_twilio_signature_helpers(db):
    token = "12345"
    url = "https://example.test/api/webhooks/twilio/voice"
    params = {"CallSid": "CA123", "From": "+919876543210", "To": "+919900000000"}
    expected_payload = "".join([url, "CallSid", "CA123", "From", "+919876543210", "To", "+919900000000"])
    expected = base64.b64encode(
        hmac.new(token.encode(), expected_payload.encode(), hashlib.sha1).digest()
    ).decode()
    assert compute_twilio_signature(token, url, params) == expected

    # Without a configured auth token the check is skipped (local demo mode).
    assert verify_twilio_signature(db, url, params, None) is True
    set_value(db, "twilio_auth_token", token)
    db.flush()
    assert verify_twilio_signature(db, url, params, expected) is True
    assert verify_twilio_signature(db, url, params, "wrong-signature") is False
    assert verify_twilio_signature(db, url, params, None) is False


def test_twilio_inbound_whatsapp_parsing():
    text_event = parse_inbound_whatsapp(
        {
            "From": "whatsapp:+919876543210",
            "Body": "2 BHK chahiye Wakad me",
            "MessageSid": "SM123",
            "ProfileName": "Amit Sharma",
            "NumMedia": "0",
        }
    )
    assert isinstance(text_event, InboundTextEvent)
    assert text_event.from_number == "+919876543210"
    assert text_event.contact_name == "Amit Sharma"
    assert text_event.external_message_id == "SM123"
    assert text_event.text == "2 BHK chahiye Wakad me"
    assert text_event.kind == "text"

    audio_event = parse_inbound_whatsapp(
        {
            "From": "whatsapp:+919876543210",
            "Body": "",
            "MessageSid": "SM124",
            "NumMedia": "1",
            "MediaUrl0": "https://api.twilio.com/2010-04-01/Accounts/AC/Media/ME",
            "MediaContentType0": "audio/ogg",
        }
    )
    assert isinstance(audio_event, InboundAudioEvent)
    assert audio_event.media_ref.endswith("/ME")
    assert audio_event.media_mime == "audio/ogg"

    image_event = parse_inbound_whatsapp(
        {
            "From": "whatsapp:+919876543210",
            "MessageSid": "SM125",
            "NumMedia": "1",
            "MediaUrl0": "https://api.twilio.com/x/ME2",
            "MediaContentType0": "image/jpeg",
            "Body": "Photos",
        }
    )
    assert isinstance(image_event, InboundTextEvent)
    assert image_event.kind == "image"
    assert image_event.media_ref is not None
    assert parse_inbound_whatsapp({}) is None


# --------------------------------------------------------------------- TwiML
def test_twiml_greeting_hi_escapes_and_records(db):
    set_value(db, "business_name", "MPK & Sons")
    db.flush()
    twiml = build_greeting_twiml(
        db,
        language="hi",
        action_url="https://example.test/api/webhooks/twilio/voice/recording",
    )
    assert twiml.startswith("<?xml")
    assert "<Response>" in twiml
    assert '<Say language="hi-IN">' in twiml
    assert "MPK &amp; Sons" in twiml
    assert "&amp;" in twiml and "MPK & Sons" not in twiml
    assert "<Record" in twiml
    assert 'maxLength="180"' in twiml
    assert 'playBeep="true"' in twiml
    assert 'action="https://example.test/api/webhooks/twilio/voice/recording"' in twiml

    assert language_code("en") == "en-IN"
    assert language_code("hi") == "hi-IN"
    assert language_code("mr") == "mr-IN"
    assert "MPK & Sons" in greeting_text(db, "en")
    assert greeting_text(db, "mr")  # non-empty


def test_twiml_default_action_url_is_relative(db):
    set_value(db, "business_name", "MPK Realty")
    delete_value(db, "public_base_url")
    db.flush()
    twiml = build_greeting_twiml(db, language="mr")
    assert 'language="mr-IN"' in twiml
    assert 'action="/api/webhooks/twilio/voice/recording"' in twiml
    assert 'maxLength="180"' in twiml
