"""Public website-enquiry endpoint: validation, honeypot, rate limits, storage."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.public import reset_rate_limits
from app.db import get_db
from app.main import app
from app.models import Contact, Message
from app.models.base import Base
from app.services import settings_store

REMOTE = {"X-Forwarded-For": "203.0.113.50"}


@pytest.fixture()
def ctx():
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
    with session_factory() as setup:
        for key, value in (
            ("llm_provider", "heuristic"),
            ("enable_ai_replies", True),
            ("require_reply_approval", True),
            ("website_form_enabled", True),
        ):
            settings_store.set_value(setup, key, value)
        setup.commit()
    reset_rate_limits()
    client = TestClient(app)
    try:
        yield client, session_factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        engine.dispose()
        reset_rate_limits()


def _payload(**overrides):
    data = {
        "name": "Website Visitor",
        "phone": "+91 98765 01001",
        "email": "visitor@example.com",
        "message": "Looking for a 3 BHK flat in Baner, budget 1.2 crore. Please call me.",
        "source": "homepage",
    }
    data.update(overrides)
    return data


def test_website_enquiry_creates_lead(ctx):
    client, session_factory = ctx
    response = client.post("/api/public/enquiry", json=_payload(), headers=REMOTE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["reference"].startswith("WEB-")

    with session_factory() as session:
        message = session.execute(
            select(Message).where(Message.provider == "website")
        ).scalar_one()
        assert "Looking for a 3 BHK" in (message.body or "")
        contact = session.get(Contact, message.contact_id)
        assert contact is not None
        assert contact.email == "visitor@example.com"
        assert "website" in (contact.tags or [])
        assert "lead" in (contact.tags or [])


def test_website_enquiry_honeypot_is_silently_ignored(ctx):
    client, session_factory = ctx
    response = client.post(
        "/api/public/enquiry",
        json=_payload(website="http://spam.example.com"),
        headers=REMOTE,
    )
    assert response.status_code == 200
    with session_factory() as session:
        count = session.execute(
            select(func.count(Message.id)).where(Message.provider == "website")
        ).scalar_one()
    assert count == 0


def test_website_enquiry_requires_contact_details(ctx):
    client, _ = ctx
    response = client.post(
        "/api/public/enquiry",
        json=_payload(phone=None, email=None),
        headers=REMOTE,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_website_enquiry_can_be_disabled(ctx):
    client, session_factory = ctx
    with session_factory() as session:
        settings_store.set_value(session, "website_form_enabled", False)
        session.commit()
    response = client.post("/api/public/enquiry", json=_payload(), headers=REMOTE)
    assert response.status_code == 404
    with session_factory() as session:
        settings_store.set_value(session, "website_form_enabled", True)
        session.commit()


def test_website_enquiry_rate_limit(ctx):
    client, _ = ctx
    ip = {"X-Forwarded-For": "203.0.113.77"}
    for index in range(5):
        response = client.post(
            "/api/public/enquiry",
            json=_payload(phone=f"+91 98765 0100{index}"),
            headers=ip,
        )
        assert response.status_code == 200, response.text
    blocked = client.post("/api/public/enquiry", json=_payload(), headers=ip)
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


def test_website_endpoint_is_public_but_other_data_is_not(ctx):
    client, _ = ctx
    # The public form is reachable from the internet through the tunnel.
    assert client.post("/api/public/enquiry", json=_payload(), headers=REMOTE).status_code == 200
    # Everything else stays blocked for remote clients.
    for path in ("/api/properties", "/api/settings", "/api/ask/schema", "/media/anything"):
        response = client.get(path, headers=REMOTE)
        assert response.status_code == 403, path
