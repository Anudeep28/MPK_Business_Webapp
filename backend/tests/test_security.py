"""Security regression tests: remote exposure, webhook fail-closed, headers.

The app is a local-first desktop application.  These tests make sure that
connecting a public tunnel for Meta/Twilio webhooks cannot accidentally expose
property data, settings, Text-to-SQL or uploaded media to the internet.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import webhooks as webhooks_api
from app.config import settings
from app.db import get_db
from app.main import app
from app.models.base import Base
from app.services.messaging.whatsapp_cloud import WhatsappCloudProvider

REMOTE = {"X-Forwarded-For": "203.0.113.9"}


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = session_factory()

    def _override():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app.dependency_overrides[get_db] = _override
    # No context manager on purpose: do not run the app lifespan / init_db; the
    # dependency override supplies the isolated in-memory database instead.
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        engine.dispose()


def test_remote_data_access_is_blocked(client: TestClient) -> None:
    for path in (
        "/api/properties",
        "/api/contacts",
        "/api/settings",
        "/api/quality/overview",
        "/api/ask/schema",
        "/media/anything.txt",
        "/api/docs",
        "/",
    ):
        response = client.get(path, headers=REMOTE)
        assert response.status_code == 403, path
        assert response.json()["error"]["code"] == "remote_access_disabled", path


def test_remote_health_is_public(client: TestClient) -> None:
    response = client.get("/api/health", headers=REMOTE)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_local_requests_are_allowed(client: TestClient) -> None:
    assert client.get("/api/properties").status_code == 200
    assert client.get("/api/health").status_code == 200


def test_public_webhook_requires_configuration(client: TestClient) -> None:
    response = client.post("/api/webhooks/whatsapp", headers=REMOTE, json={"entry": []})
    assert response.status_code == 403
    message = response.json()["error"]["message"].lower()
    assert "webhook" in message and "secret" in message

    response = client.post(
        "/api/webhooks/twilio/status", headers=REMOTE, data={"MessageSid": "x"}
    )
    assert response.status_code == 403


def test_public_webhook_with_bad_signature_is_rejected(
    client: TestClient, monkeypatch
) -> None:
    # Pretend the app secret is configured, but make signature verification fail.
    monkeypatch.setattr(webhooks_api, "get_secret", lambda db, key: "test-secret")
    monkeypatch.setattr(
        WhatsappCloudProvider, "verify_signature", lambda self, headers, raw, db=None: False
    )
    response = client.post(
        "/api/webhooks/whatsapp",
        headers={**REMOTE, "X-Hub-Signature-256": "sha256=deadbeef"},
        json={"entry": []},
    )
    assert response.status_code == 401


def test_api_token_allows_remote_access_when_configured(
    client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "access_token", "test-token-123")
    assert client.get("/api/properties", headers=REMOTE).status_code == 403
    allowed = client.get(
        "/api/properties", headers={**REMOTE, "X-API-Token": "test-token-123"}
    )
    assert allowed.status_code == 200
    # Webhooks remain reachable without the token (they authenticate themselves).
    assert client.post("/api/webhooks/whatsapp", headers=REMOTE, json={}).status_code == 403


def test_security_headers(client: TestClient) -> None:
    spa = client.get("/", headers={"Accept": "text/html"})
    assert spa.status_code == 200
    assert spa.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in spa.headers["content-security-policy"]
    assert spa.headers["x-content-type-options"] == "nosniff"
    api = client.get("/api/health")
    assert "content-security-policy" not in api.headers
