"""Settings API tests: masking, validation, round-trips, systems and localities.

Secrets are exercised through the API only through their masked status; the
tests assert the plaintext secret never appears in a response.
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB_PATH = Path(tempfile.gettempdir()) / "mpk_test_d.sqlite3"
TEST_DB_URL = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["MPK_DATABASE_URL"] = TEST_DB_URL
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from app.config import settings  # noqa: E402
from app.models import Property  # noqa: E402
from app.services import settings_store  # noqa: E402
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


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def test_get_settings_masks_secrets(client, db):
    settings_store.set_value(db, "deepseek_api_key", "sk-supersecret-123456789", is_secret=True)
    db.commit()

    response = client.get("/api/settings")
    assert response.status_code == 200
    payload = response.json()
    assert payload["values"]["business_name"]
    assert payload["secrets"]["deepseek_api_key"]["is_set"] is True
    assert payload["secrets"]["deepseek_api_key"]["masked"] == "********"
    assert payload["app_version"]
    assert payload["database"] == "sqlite"
    assert "sk-supersecret" not in response.text


def test_put_settings_round_trip_and_type_coercion(client):
    response = client.put(
        "/api/settings",
        json={
            "values": {
                "business_name": "MPK Realty Pune",
                "match_min_score": 70,
                "auto_detect_language": "false",
                "reply_languages": "en,hi",
                "llm_model": "deepseek-chat",
            }
        },
    )
    assert response.status_code == 200
    values = response.json()["values"]
    assert values["business_name"] == "MPK Realty Pune"
    assert values["match_min_score"] == 70.0
    assert values["auto_detect_language"] is False
    assert values["reply_languages"] == ["en", "hi"]

    persisted = client.get("/api/settings").json()["values"]
    assert persisted["business_name"] == "MPK Realty Pune"
    assert persisted["match_min_score"] == 70.0
    assert persisted["auto_detect_language"] is False


@pytest.mark.parametrize(
    "values",
    [
        {"unknown_setting": 1},
        {"whatsapp_provider": "carrier_pigeon"},
        {"llm_provider": "chatgpt"},
        {"match_min_score": 150},
        {"ai_confidence_threshold": 1.5},
        {"reply_languages": ["fr"]},
        {"default_language": "de"},
        {"auto_archive_stale_days": -1},
        {"deepseek_api_key": "sk-via-values"},
    ],
)
def test_put_settings_rejects_invalid_values(client, values):
    response = client.put("/api/settings", json={"values": values})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_put_secret_then_clear(client, db):
    response = client.put(
        "/api/settings", json={"secrets": {"deepseek_api_key": "sk-abcdef123456789"}}
    )
    assert response.status_code == 200
    assert response.json()["secrets"]["deepseek_api_key"]["is_set"] is True
    assert "sk-abcdef" not in response.text

    # The UI sends the mask back when saving other settings: the secret must survive.
    masked = client.put(
        "/api/settings", json={"secrets": {"deepseek_api_key": "********"}}
    )
    assert masked.json()["secrets"]["deepseek_api_key"]["is_set"] is True

    cleared = client.put("/api/settings", json={"clear_secrets": ["deepseek_api_key"]})
    assert cleared.status_code == 200
    assert cleared.json()["secrets"]["deepseek_api_key"]["is_set"] is False


def test_provider_test_endpoint_is_graceful(client):
    whatsapp = client.post("/api/settings/test", json={"kind": "whatsapp"})
    assert whatsapp.status_code == 200
    body = whatsapp.json()
    assert body["kind"] == "whatsapp"
    assert isinstance(body["ok"], bool)
    assert body["provider"]

    llm = client.post("/api/settings/test", json={"kind": "llm"})
    assert llm.status_code == 200
    assert llm.json()["kind"] == "llm"
    assert isinstance(llm.json()["ok"], bool)

    invalid = client.post("/api/settings/test", json={"kind": "telepathy"})
    assert invalid.status_code == 422


def test_system_info_and_backup(client):
    info = client.get("/api/settings/system")
    assert info.status_code == 200
    payload = info.json()
    assert payload["database_dialect"] == "sqlite"
    assert payload["tables"]["properties"] == 0
    assert payload["disk_free_mb"] is not None
    assert payload["python_version"]
    assert payload["database_url_masked"].startswith("sqlite:")

    backup = client.post("/api/settings/backup")
    assert backup.status_code == 200
    result = backup.json()
    assert result["ok"] is True
    assert result["path"]
    backup_path = Path(result["path"])
    try:
        assert backup_path.exists()
        assert result["bytes"] and result["bytes"] > 0
    finally:
        backup_path.unlink(missing_ok=True)


def test_localities_crud_and_validation(client, db):
    created = client.post(
        "/api/settings/localities",
        json={"name": "Test Nagar", "city": "Pune", "ppsf_min": 5000, "ppsf_max": 9000},
    )
    assert created.status_code == 201
    locality = created.json()
    locality_id = locality["id"]
    assert locality["name"] == "Test Nagar"
    assert locality["is_active"] is True

    duplicate = client.post(
        "/api/settings/localities", json={"name": "Test Nagar", "city": "Pune"}
    )
    assert duplicate.status_code == 409

    bad_range = client.post(
        "/api/settings/localities",
        json={"name": "Broken Nagar", "ppsf_min": 9000, "ppsf_max": 1000},
    )
    assert bad_range.status_code == 422

    listed = client.get("/api/settings/localities?q=Test Nagar").json()
    assert any(item["id"] == locality_id for item in listed)

    patched = client.patch(
        f"/api/settings/localities/{locality_id}", json={"ppsf_min": 6000, "zone": "west"}
    )
    assert patched.status_code == 200
    assert patched.json()["ppsf_min"] == 6000
    assert patched.json()["zone"] == "west"

    invalid_patch = client.patch(
        f"/api/settings/localities/{locality_id}", json={"ppsf_min": 20000}
    )
    assert invalid_patch.status_code == 422

    deleted = client.delete(f"/api/settings/localities/{locality_id}")
    assert deleted.status_code == 200
    remaining = client.get("/api/settings/localities?q=Test Nagar").json()
    assert all(item["id"] != locality_id for item in remaining)


def test_deleting_referenced_locality_soft_deactivates(client, db):
    created = client.post(
        "/api/settings/localities", json={"name": "Linked Nagar", "city": "Pune"}
    )
    assert created.status_code == 201
    locality_id = created.json()["id"]

    db.add(
        Property(
            code="MPK-P-00001",
            title="Listing in Linked Nagar",
            transaction_type="sale",
            property_type="flat",
            status="active",
            locality="Linked Nagar",
            locality_norm="linked nagar",
            locality_id=locality_id,
            price_inr=5_000_000,
            area_sqft=900,
            created_at=utcnow(),
        )
    )
    db.commit()

    response = client.delete(f"/api/settings/localities/{locality_id}")
    assert response.status_code == 200
    assert response.json()["is_active"] is False

    # Still listed by name (inactive), but excluded from active-only pickers.
    listed = client.get("/api/settings/localities?q=Linked Nagar").json()
    matching = [item for item in listed if item["id"] == locality_id]
    assert matching and matching[0]["is_active"] is False
    active_only = client.get(
        "/api/settings/localities?q=Linked Nagar&active_only=true"
    ).json()
    assert all(item["id"] != locality_id for item in active_only)
