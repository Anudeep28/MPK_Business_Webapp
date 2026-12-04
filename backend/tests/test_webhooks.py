"""Webhook tests: Meta WhatsApp (messages/status/calls) and Twilio (voice,
recording, status, inbound WhatsApp).

All provider traffic is mocked or local; signatures are exercised with a secret
configured in the isolated test database, and the "no secret = local demo mode"
behaviour is covered too.
"""

from __future__ import annotations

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

from app.config import settings  # noqa: E402
from app.models import Call, Contact, Message, WebhookEvent  # noqa: E402
from app.services.settings_store import (  # noqa: E402
    delete_value,
    get_secret,
    set_value,
)

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="mpk_b_webhooks_"))
META_SECRET = "webhook-test-secret"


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
            ("meta_verify_token", "verify-me"),
            ("meta_app_secret", META_SECRET),
        ):
            set_value(session, key, value)
        session.commit()
    return factory


def _db():
    from app.db import get_session_factory

    return get_session_factory()()


@pytest.fixture(scope="module")
def client():
    prepare_database()
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------------------------- helpers
def _meta_signature(raw: bytes) -> str:
    session = _db()
    try:
        secret = get_secret(session, "meta_app_secret")
    finally:
        session.close()
    digest = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _post_meta(client, payload: dict, *, path: str = "/api/webhooks/whatsapp", signature: str | None = None):
    raw = json.dumps(payload).encode("utf-8")
    headers = {
        "content-type": "application/json",
        "x-hub-signature-256": signature if signature is not None else _meta_signature(raw),
    }
    return client.post(path, content=raw, headers=headers)


def _meta_message_payload(
    *, message_id: str, from_number: str, body: str, name: str = "Webhook Tester", msg_type: str = "text"
) -> dict:
    message: dict = {
        "from": from_number,
        "id": message_id,
        "timestamp": "1700000100",
        "type": msg_type,
    }
    if msg_type == "text":
        message["text"] = {"body": body}
    elif msg_type == "audio":
        message["audio"] = {"id": "MEDIA-WH-AUDIO", "mime_type": "audio/ogg; codecs=opus", "duration": "5"}
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "contacts": [{"profile": {"name": name}, "wa_id": from_number}],
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def _meta_call_payload(*, call_id: str, event: str, duration: int | None = None) -> dict:
    call: dict = {
        "id": call_id,
        "from": "919876500201",
        "to": "919900000000",
        "event": event,
        "timestamp": "1700000200",
        "direction": "inbound",
    }
    if duration is not None:
        call["duration"] = duration
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA",
                "changes": [
                    {"field": "calls", "value": {"messaging_product": "whatsapp", "calls": [call]}}
                ],
            }
        ],
    }


def _simulate_and_send_outbound(client, phone: str, name: str) -> str:
    """Ingest a simulator message then send a real outbound row; returns its external id."""
    ingested = client.post(
        "/api/simulator/message",
        json={"text": "Need a 2 BHK in Baner", "from_number": phone, "contact_name": name},
    )
    assert ingested.status_code == 200, ingested.text
    conversation_id = ingested.json()["conversation_id"]
    sent = client.post(
        f"/api/inbox/conversations/{conversation_id}/messages",
        json={"body": "Sharing options shortly."},
    )
    assert sent.status_code == 200, sent.text
    external_id = sent.json()["external_id"]
    assert external_id
    return external_id


# ----------------------------------------------------------------- Meta tests
def test_whatsapp_verification_handshake(client):
    response = client.get(
        "/api/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-me",
            "hub.challenge": "challenge-12345",
        },
    )
    assert response.status_code == 200
    assert response.text == "challenge-12345"
    assert response.headers["content-type"].startswith("text/plain")

    wrong = client.get(
        "/api/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "x"},
    )
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "forbidden"


def test_whatsapp_text_webhook_idempotent(client):
    payload = _meta_message_payload(
        message_id="wamid.WH-TEXT-1",
        from_number="919876500101",
        body="3 BHK flat available in Baner, 1.85 Cr, site visit possible.",
        name="Webhook Rahul",
    )
    first = _post_meta(client, payload)
    assert first.status_code == 200, first.text
    ack = first.json()
    assert ack["ok"] is True
    assert ack["received"] == 1
    assert ack["processed"] == 1

    duplicate = _post_meta(client, payload)
    assert duplicate.status_code == 200
    duplicate_ack = duplicate.json()
    assert duplicate_ack["processed"] == 0
    assert duplicate_ack["errors"] == []

    session = _db()
    try:
        messages = session.query(Message).filter(Message.external_id == "wamid.WH-TEXT-1").all()
        assert len(messages) == 1
        assert messages[0].provider == "meta"
        assert messages[0].direction == "inbound"
        contact = session.get(Contact, messages[0].contact_id)
        assert contact is not None
        assert contact.phone_e164 == "+919876500101"
        assert contact.name == "Webhook Rahul"
        event = (
            session.query(WebhookEvent)
            .filter(WebhookEvent.event_key == "meta:message:wamid.WH-TEXT-1")
            .one()
        )
        assert event.status == "processed"
        assert event.processed_at is not None
    finally:
        session.close()


def test_whatsapp_webhook_rejects_bad_signature(client):
    payload = _meta_message_payload(
        message_id="wamid.WH-BADSIG-1", from_number="919876500102", body="hello"
    )
    response = _post_meta(client, payload, signature="sha256=deadbeef")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_whatsapp_webhook_skips_signature_without_secret(client):
    session = _db()
    try:
        delete_value(session, "meta_app_secret")
        session.commit()
    finally:
        session.close()
    try:
        payload = _meta_message_payload(
            message_id="wamid.WH-NOSECRET-1", from_number="919876500103", body="no secret mode"
        )
        raw = json.dumps(payload).encode()
        response = client.post(
            "/api/webhooks/whatsapp",
            content=raw,
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["processed"] == 1
    finally:
        session = _db()
        try:
            set_value(session, "meta_app_secret", META_SECRET)
            session.commit()
        finally:
            session.close()


def test_whatsapp_status_webhook_updates_outbound_message(client):
    external_id = _simulate_and_send_outbound(client, "+919876500104", "Status Tester")
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "statuses": [
                                {
                                    "id": external_id,
                                    "status": "read",
                                    "timestamp": "1700000300",
                                    "recipient_id": "919876500104",
                                }
                            ]
                        },
                    }
                ],
            }
        ],
    }
    first = _post_meta(client, payload)
    assert first.status_code == 200, first.text
    assert first.json()["processed"] == 1
    duplicate = _post_meta(client, payload)
    assert duplicate.json()["processed"] == 0

    session = _db()
    try:
        message = session.query(Message).filter(Message.external_id == external_id).one()
        assert message.status == "read"
    finally:
        session.close()


def test_whatsapp_audio_webhook_stores_media(client, monkeypatch):
    from app.services.messaging.whatsapp_cloud import WhatsappCloudProvider

    monkeypatch.setattr(
        WhatsappCloudProvider,
        "download_media",
        lambda self, db, ref: b"OggS-fake-voice-note-bytes",
    )
    payload = _meta_message_payload(
        message_id="wamid.WH-AUDIO-1",
        from_number="919876500105",
        body="",
        msg_type="audio",
    )
    response = _post_meta(client, payload)
    assert response.status_code == 200, response.text
    assert response.json()["processed"] == 1

    session = _db()
    try:
        message = (
            session.query(Message).filter(Message.external_id == "wamid.WH-AUDIO-1").one()
        )
        assert message.kind == "audio"
        assert message.media_path
        assert (settings.media_dir / message.media_path).exists()
        assert message.transcript is None  # no STT configured -> warning, not failure
    finally:
        session.close()


def test_whatsapp_calling_events_create_and_complete_call(client):
    connect = _post_meta(
        client,
        _meta_call_payload(call_id="meta-call-1", event="connect"),
        path="/api/webhooks/whatsapp/calls",
    )
    assert connect.status_code == 200, connect.text
    assert connect.json()["processed"] == 1

    terminate = _post_meta(
        client,
        _meta_call_payload(call_id="meta-call-1", event="terminate", duration=45),
        path="/api/webhooks/whatsapp/calls",
    )
    assert terminate.status_code == 200, terminate.text
    assert terminate.json()["processed"] == 1

    session = _db()
    try:
        call = session.query(Call).filter(Call.provider_call_id == "meta-call-1").one()
        assert call.provider == "meta"
        assert call.status == "completed"
        assert call.duration_sec == 45
        assert call.contact_id is not None
    finally:
        session.close()


# ------------------------------------------------------------------ Twilio
VOICE_FORM = {
    "CallSid": "CA-TWILIO-VOICE-1",
    "From": "+919876500111",
    "To": "+919900000000",
    "Direction": "inbound",
    "CallStatus": "ringing",
}


def test_twilio_voice_returns_greeting_and_recording_twiml(client):
    response = client.post("/api/webhooks/twilio/voice", data=VOICE_FORM)
    assert response.status_code == 200, response.text
    assert "application/xml" in response.headers["content-type"]
    body = response.text
    assert body.startswith("<?xml")
    assert "<Response>" in body
    assert "<Say" in body and "language=" in body
    assert "en-IN" in body
    assert "<Record" in body
    assert 'maxLength="180"' in body
    assert 'playBeep="true"' in body
    assert "/api/webhooks/twilio/voice/recording" in body

    session = _db()
    try:
        call = session.query(Call).filter(Call.provider_call_id == "CA-TWILIO-VOICE-1").one()
        assert call.provider == "twilio"
        assert call.direction == "inbound"
        contact = session.get(Contact, call.contact_id)
        assert contact is not None and contact.phone_e164 == "+919876500111"
    finally:
        session.close()


def test_twilio_voice_signature_enforced_when_token_set(client):
    from app.services.messaging.twilio import compute_twilio_signature

    token = "twilio-test-token"
    session = _db()
    try:
        set_value(session, "twilio_auth_token", token)
        session.commit()
    finally:
        session.close()
    try:
        unsigned = client.post("/api/webhooks/twilio/voice", data=VOICE_FORM)
        assert unsigned.status_code == 401

        url = "http://testserver/api/webhooks/twilio/voice"
        signature = compute_twilio_signature(token, url, VOICE_FORM)
        signed = client.post(
            "/api/webhooks/twilio/voice",
            data=VOICE_FORM,
            headers={"x-twilio-signature": signature},
        )
        assert signed.status_code == 200, signed.text
    finally:
        session = _db()
        try:
            delete_value(session, "twilio_auth_token")
            session.commit()
        finally:
            session.close()


def test_twilio_status_callback_updates_message(client):
    external_id = _simulate_and_send_outbound(client, "+919876500112", "Twilio Status")
    response = client.post(
        "/api/webhooks/twilio/status",
        data={"MessageSid": external_id, "MessageStatus": "delivered"},
    )
    assert response.status_code == 200, response.text
    ack = response.json()
    assert ack["processed"] == 1
    session = _db()
    try:
        message = session.query(Message).filter(Message.external_id == external_id).one()
        assert message.status == "delivered"
    finally:
        session.close()


def test_twilio_inbound_whatsapp_form(client):
    form = {
        "From": "whatsapp:+919876500113",
        "Body": "2 BHK chahiye Wakad me, budget 65 lakh",
        "MessageSid": "SM-TWILIO-IN-1",
        "ProfileName": "Amit Sharma",
        "NumMedia": "0",
    }
    first = client.post("/api/webhooks/twilio/whatsapp", data=form)
    assert first.status_code == 200, first.text
    ack = first.json()
    assert ack["processed"] == 1
    second = client.post("/api/webhooks/twilio/whatsapp", data=form)
    assert second.status_code == 200
    assert second.json()["processed"] == 0

    session = _db()
    try:
        message = (
            session.query(Message).filter(Message.external_id == "SM-TWILIO-IN-1").one()
        )
        assert message.provider == "twilio"
        assert message.direction == "inbound"
        contact = session.get(Contact, message.contact_id)
        assert contact is not None and contact.phone_e164 == "+919876500113"
        assert message.transcript is None
    finally:
        session.close()


def test_twilio_recording_callback_graceful_without_credentials(client):
    response = client.post(
        "/api/webhooks/twilio/voice/recording",
        data={
            "RecordingSid": "RE-TWILIO-FAIL-1",
            "CallSid": "CA-TWILIO-REC-FAIL-1",
            "RecordingUrl": "https://api.twilio.com/fake/recording",
            "RecordingDuration": "12",
            "RecordingFormat": "mp3",
            "RecordingStatus": "completed",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is False
    assert "credential" in payload["message"].lower() or "could not" in payload["message"].lower()
    session = _db()
    try:
        call = session.query(Call).filter(Call.provider_call_id == "CA-TWILIO-REC-FAIL-1").one()
        assert call.recording_path is None
    finally:
        session.close()


def test_twilio_recording_callback_saves_and_transcribes(client, monkeypatch):
    from app.services.messaging.twilio import TwilioProvider

    monkeypatch.setattr(
        TwilioProvider,
        "download_media",
        lambda self, db, ref: b"ID3-fake-mp3-audio",
    )
    response = client.post(
        "/api/webhooks/twilio/voice/recording",
        data={
            "RecordingSid": "RE-TWILIO-OK-1",
            "CallSid": "CA-TWILIO-REC-OK-1",
            "RecordingUrl": "https://api.twilio.com/fake/recording",
            "RecordingDuration": "30",
            "RecordingFormat": "mp3",
            "RecordingStatus": "completed",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    assert "recording processed" in payload["message"].lower()

    session = _db()
    try:
        call = session.query(Call).filter(Call.provider_call_id == "CA-TWILIO-REC-OK-1").one()
        assert call.recording_path
        assert (settings.media_dir / call.recording_path).exists()
        assert call.duration_sec == 30
        event = (
            session.query(WebhookEvent)
            .filter(WebhookEvent.event_key == "twilio:recording:RE-TWILIO-OK-1")
            .one()
        )
        assert event.status == "processed"
    finally:
        session.close()


def test_unknown_webhook_event_is_acknowledged(client):
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": []}]}
    response = _post_meta(client, payload)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "received": 0, "processed": 0, "errors": []}
