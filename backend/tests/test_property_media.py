"""Property photo gallery + inbound WhatsApp photo linking.

Covers the property photo APIs (upload, bulk upload, cover, caption, delete),
automatic linking of inbound photos to a recent property offer, manual
"save to property" from an Inbox message, provenance and file lifecycle, and
the lightweight schema upgrade for existing databases.
"""

from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import ensure_schema_upgrades, get_db
from app.main import app
from app.models import Message, Property, PropertyMedia
from app.models.base import Base
from app.services import media_library
from app.services.settings_store import set_value

# Real 1x1 image files (the server sniffs the magic bytes, not the MIME header).
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
HTML = b"<html><body>not an image</body></html>"


class Ctx:
    def __init__(self, client, session_factory, session, tmpdir):
        self.client = client
        self.session_factory = session_factory
        self.session = session
        self.tmpdir = tmpdir


@pytest.fixture()
def ctx():
    old_data_dir = settings.data_dir
    tmpdir = Path(tempfile.mkdtemp(prefix="mpk_media_test_"))
    settings.data_dir = tmpdir
    settings.ensure_dirs()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()

    def _override():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app.dependency_overrides[get_db] = _override
    with factory() as setup:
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
            set_value(setup, key, value)
        setup.commit()
    client = TestClient(app)
    try:
        yield Ctx(client, factory, session, tmpdir)
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        engine.dispose()
        settings.data_dir = old_data_dir


def _create_property(ctx: Ctx, **overrides) -> dict:
    payload = {
        "title": "Test 2 BHK in Kothrud",
        "transaction_type": "sale",
        "property_type": "flat",
        "locality": "Kothrud",
        "price_inr": 8500000,
    }
    payload.update(overrides)
    response = ctx.client.post("/api/properties", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _sim_photo(
    ctx: Ctx,
    *,
    phone: str = "+919800000001",
    name: str = "Photo Seller",
    caption: str = "",
    data: bytes = PNG,
    filename: str = "room.png",
    mime: str = "image/png",
) -> dict:
    response = ctx.client.post(
        "/api/simulator/photo",
        data={"from_number": phone, "contact_name": name, "caption": caption},
        files={"file": (filename, data, mime)},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _sim_text(
    ctx: Ctx,
    text: str,
    *,
    phone: str = "+919800000001",
    name: str = "Photo Seller",
) -> dict:
    response = ctx.client.post(
        "/api/simulator/message",
        json={"text": text, "from_number": phone, "contact_name": name},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _detail(ctx: Ctx, property_id: int) -> dict:
    response = ctx.client.get(f"/api/properties/{property_id}")
    assert response.status_code == 200, response.text
    return response.json()


# ----------------------------------------------------------------- manual gallery
def test_manual_photo_upload_cover_caption_duplicate_and_delete(ctx):
    prop = _create_property(ctx)
    pid = prop["id"]

    first = ctx.client.post(
        f"/api/properties/{pid}/media", files={"file": ("living.png", PNG, "image/png")}
    )
    assert first.status_code == 201, first.text
    photo1 = first.json()
    assert photo1["is_cover"] is True
    assert photo1["kind"] == "photo"
    assert photo1["source"] == "manual"
    assert photo1["auto_attached"] is False
    assert photo1["url"].startswith(f"/media/properties/{pid}/")
    assert (settings.media_dir / photo1["path"]).exists()

    second = ctx.client.post(
        f"/api/properties/{pid}/media", files={"file": ("kitchen.gif", GIF, "image/gif")}
    )
    assert second.status_code == 201, second.text
    photo2 = second.json()
    assert photo2["is_cover"] is False
    detail = _detail(ctx, pid)
    assert [m["id"] for m in detail["media"]] == [photo1["id"], photo2["id"]]
    assert detail["media"][0]["is_cover"] is True

    # Make the second photo the cover and give it a caption.
    patched = ctx.client.patch(
        f"/api/properties/{pid}/media/{photo2['id']}",
        json={"is_cover": True, "caption": "Kitchen with modular cabinets"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["is_cover"] is True
    assert patched.json()["caption"] == "Kitchen with modular cabinets"
    detail = _detail(ctx, pid)
    assert detail["media"][0]["id"] == photo2["id"]
    assert sum(1 for m in detail["media"] if m["is_cover"]) == 1

    # Edit the first caption.
    caption = ctx.client.patch(
        f"/api/properties/{pid}/media/{photo1['id']}", json={"caption": "Living room"}
    )
    assert caption.status_code == 200
    assert caption.json()["caption"] == "Living room"

    # Uploading the same bytes again is linked to the existing item, not duplicated.
    duplicate = ctx.client.post(
        f"/api/properties/{pid}/media", files={"file": ("living-copy.png", PNG, "image/png")}
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == photo1["id"]
    assert len(_detail(ctx, pid)["media"]) == 2

    # Dangerous / unsupported content is refused.
    bad = ctx.client.post(
        f"/api/properties/{pid}/media", files={"file": ("evil.html", HTML, "text/html")}
    )
    assert bad.status_code == 422

    # The list view carries a cover thumbnail and photo count.
    listing = ctx.client.get("/api/properties", params={"q": "Test 2 BHK"}).json()
    row = next(item for item in listing["items"] if item["id"] == pid)
    assert row["photo_count"] == 2
    assert row["cover_photo_url"] == photo2["url"]

    # Deleting the cover promotes the remaining photo and removes the copied file.
    removed = ctx.client.delete(f"/api/properties/{pid}/media/{photo2['id']}")
    assert removed.status_code == 200, removed.text
    detail = _detail(ctx, pid)
    assert [m["id"] for m in detail["media"]] == [photo1["id"]]
    assert detail["media"][0]["is_cover"] is True
    assert not (settings.media_dir / photo2["path"]).exists()
    assert (settings.media_dir / photo1["path"]).exists()


def test_bulk_upload_reports_bad_files_and_handles_pdf(ctx):
    prop = _create_property(ctx)
    pid = prop["id"]
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    response = ctx.client.post(
        f"/api/properties/{pid}/media/bulk",
        files=[
            ("files", ("a.png", PNG, "image/png")),
            ("files", ("b.gif", GIF, "image/gif")),
            ("files", ("bad.html", HTML, "text/html")),
            ("files", ("brochure.pdf", pdf, "application/pdf")),
        ],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert len(body["added"]) == 3
    assert len(body["errors"]) == 1
    assert body["errors"][0]["filename"] == "bad.html"
    kinds = {item["kind"] for item in body["added"]}
    assert kinds == {"photo", "document"}
    photos = [m for m in _detail(ctx, pid)["media"] if m["kind"] == "photo"]
    docs = [m for m in _detail(ctx, pid)["media"] if m["kind"] == "document"]
    assert len(photos) == 2 and sum(1 for p in photos if p["is_cover"]) == 1
    assert len(docs) == 1 and docs[0]["is_cover"] is False
    # A document cannot become the cover image.
    bad_cover = ctx.client.patch(
        f"/api/properties/{pid}/media/{docs[0]['id']}", json={"is_cover": True}
    )
    assert bad_cover.status_code == 422


# ------------------------------------------------------------- inbound auto-link
def test_photo_sent_before_property_details_is_auto_attached(ctx):
    photo = _sim_photo(ctx, phone="+919811110001", name="Sunita Photo Seller", caption="")
    assert photo["property_id"] is None
    assert photo["property_attachments"] == []
    photo_message_id = photo["message_id"]
    conversation_id = photo["conversation_id"]

    unassigned = ctx.client.get("/api/media/inbox").json()
    assert any(item["message_id"] == photo_message_id for item in unassigned)

    details = _sim_text(
        ctx,
        "2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh, semi furnished, ready possession.",
        phone="+919811110001",
        name="Sunita Photo Seller",
    )
    pid = details["property_id"]
    assert pid
    assert any("attachment" in warning.lower() for warning in details["warnings"])

    detail = _detail(ctx, pid)
    assert len(detail["media"]) == 1
    media = detail["media"][0]
    assert media["source_message_id"] == photo_message_id
    assert media["auto_attached"] is True
    assert media["is_cover"] is True
    assert media["source"] == "simulator"
    assert media["source_contact_name"] == "Sunita Photo Seller"
    assert media["conversation_id"] == conversation_id

    # The original inbound message now tells the Inbox it is on a property.
    message = ctx.client.get(f"/api/inbox/messages/{photo_message_id}").json()
    assert len(message["property_attachments"]) == 1
    assert message["property_attachments"][0]["property_id"] == pid
    assert message["property_attachments"][0]["media_id"] == media["id"]
    assert message["property_attachments"][0]["property_code"] == detail["code"]

    conversation = ctx.client.get(f"/api/inbox/conversations/{conversation_id}").json()
    photo_msg = next(m for m in conversation["messages"] if m["id"] == photo_message_id)
    assert photo_msg["property_attachments"][0]["property_id"] == pid

    # It is no longer offered as "unassigned".
    unassigned = ctx.client.get("/api/media/inbox").json()
    assert all(item["message_id"] != photo_message_id for item in unassigned)


def test_photo_sent_after_property_details_is_auto_attached(ctx):
    details = _sim_text(
        ctx,
        "3 BHK flat for sale in Baner, 1450 sqft, 1.85 Cr, semi furnished, 7th floor.",
        phone="+919811110002",
        name="Imran Photo Broker",
    )
    pid = details["property_id"]
    assert pid
    photo = _sim_photo(ctx, phone="+919811110002", name="Imran Photo Broker", caption="")
    assert photo["property_id"] is None  # photo itself has no text
    detail = _detail(ctx, pid)
    assert len(detail["media"]) == 1
    assert detail["media"][0]["source_message_id"] == photo["message_id"]
    assert detail["media"][0]["auto_attached"] is True
    attachments = photo["property_attachments"]
    assert len(attachments) == 1 and attachments[0]["property_id"] == pid


def test_buyer_photo_stays_unassigned_until_saved_to_property(ctx):
    seller = _sim_text(
        ctx,
        "2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh, semi furnished.",
        phone="+919811110003",
        name="Seller One",
    )
    seller_pid = seller["property_id"]
    buyer = _sim_text(
        ctx,
        "Mujhe Baner me 2 BHK flat chahiye, budget 1 crore tak, ready possession.",
        phone="+919811110004",
        name="Buyer Photo",
    )
    assert buyer["requirement_id"] is not None
    buyer_photo = _sim_photo(
        ctx, phone="+919811110004", name="Buyer Photo", caption="Reference photo from buyer"
    )
    buyer_message_id = buyer_photo["message_id"]

    # Buyer photos must NOT be attached to a random property automatically.
    assert len(_detail(ctx, seller_pid)["media"]) == 0
    unassigned = ctx.client.get("/api/media/inbox").json()
    entry = next(item for item in unassigned if item["message_id"] == buyer_message_id)
    assert entry["contact_name"] == "Buyer Photo"
    assert entry["caption"] == "Reference photo from buyer"
    assert entry["media_url"].startswith("/media/inbound/")

    # Save the buyer's photo to the seller's property manually (Inbox → Save to property).
    attached = ctx.client.post(
        f"/api/properties/{seller_pid}/media/from-message",
        json={"message_ids": [buyer_message_id]},
    )
    assert attached.status_code == 200, attached.text
    result = attached.json()
    assert len(result["added"]) == 1
    media = result["added"][0]
    assert media["source_message_id"] == buyer_message_id
    assert media["auto_attached"] is False
    assert media["source_contact_name"] == "Buyer Photo"
    assert media["caption"] == "Reference photo from buyer"
    assert media["is_cover"] is True  # first photo on this property

    detail = _detail(ctx, seller_pid)
    assert len(detail["media"]) == 1
    msg = ctx.client.get(f"/api/inbox/messages/{buyer_message_id}").json()
    assert msg["property_attachments"][0]["property_id"] == seller_pid
    unassigned = ctx.client.get("/api/media/inbox").json()
    assert all(item["message_id"] != buyer_message_id for item in unassigned)

    # Removing it from the gallery must not delete the original WhatsApp attachment.
    original_rel_path = msg["media_path"]
    original_file = settings.media_dir / original_rel_path
    assert original_file.exists()
    removed = ctx.client.delete(f"/api/properties/{seller_pid}/media/{media['id']}")
    assert removed.status_code == 200
    assert original_file.exists()
    assert _detail(ctx, seller_pid)["media"] == []
    msg = ctx.client.get(f"/api/inbox/messages/{buyer_message_id}").json()
    assert msg["property_attachments"] == []
    # It is offered as unassigned again.
    unassigned = ctx.client.get("/api/media/inbox").json()
    assert any(item["message_id"] == buyer_message_id for item in unassigned)


def test_photo_only_message_shows_photo_in_conversation_preview(ctx):
    photo = _sim_photo(ctx, phone="+919811110006", name="Preview Tester", caption="")
    conversation = ctx.client.get(f"/api/inbox/conversations/{photo['conversation_id']}").json()
    assert conversation["last_message_preview"] == "Photo"
    listing = ctx.client.get("/api/inbox/conversations", params={"page_size": 20}).json()
    row = next(item for item in listing["items"] if item["id"] == photo["conversation_id"])
    assert row["last_message_preview"] == "Photo"


def test_auto_attach_can_be_disabled(ctx):
    from app.services.settings_store import set_value as _set

    with ctx.session_factory() as session:
        _set(session, "auto_attach_inbound_media", False)
        session.commit()
    details = _sim_text(
        ctx,
        "2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh.",
        phone="+919811110005",
        name="Seller No Auto",
    )
    pid = details["property_id"]
    photo = _sim_photo(ctx, phone="+919811110005", name="Seller No Auto", caption="")
    assert _detail(ctx, pid)["media"] == []
    unassigned = ctx.client.get("/api/media/inbox").json()
    assert any(item["message_id"] == photo["message_id"] for item in unassigned)


# ----------------------------------------------------------- merge + cover rules
def test_merge_moves_photos_and_keeps_one_cover(ctx):
    master = _create_property(ctx, title="Master flat Kothrud")
    duplicate = _create_property(ctx, title="Duplicate flat Kothrud")
    for pid, filename, data in (
        (master["id"], "master.png", PNG),
        (duplicate["id"], "dup.gif", GIF),
    ):
        response = ctx.client.post(
            f"/api/properties/{pid}/media", files={"file": (filename, data, "image/png")}
        )
        assert response.status_code == 201, response.text
    merged = ctx.client.post(
        "/api/properties/merge",
        json={"master_id": master["id"], "merge_ids": [duplicate["id"]]},
    )
    assert merged.status_code == 200, merged.text
    detail = _detail(ctx, master["id"])
    assert len(detail["media"]) == 2
    assert sum(1 for item in detail["media"] if item["is_cover"]) == 1
    # Merged duplicate photos keep their provenance and move to the master.
    assert {item["original_name"] for item in detail["media"]} == {"master.png", "dup.gif"}


def test_normalize_cover_picks_single_cover(ctx):
    prop = _create_property(ctx)
    for name, data in (("a.png", PNG), ("b.gif", GIF)):
        response = ctx.client.post(
            f"/api/properties/{prop['id']}/media", files={"file": (name, data, "image/png")}
        )
        assert response.status_code == 201
    with ctx.session_factory() as session:
        rows = session.query(PropertyMedia).filter_by(property_id=prop["id"]).all()
        for row in rows:
            row.is_cover = True
        session.commit()
        media_library.normalize_property_cover(session, prop["id"])
        session.commit()
        flags = [row.is_cover for row in session.query(PropertyMedia).filter_by(property_id=prop["id"]).all()]
        assert flags.count(True) == 1


# ------------------------------------------------------------------- migration
def test_existing_property_media_table_gets_new_columns_and_cover(tmp_path):
    old_db = tmp_path / "old.sqlite3"
    engine = create_engine(f"sqlite:///{old_db.as_posix()}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE property_media ("
                "id INTEGER PRIMARY KEY, property_id INTEGER NOT NULL, "
                "kind VARCHAR(20) NOT NULL DEFAULT 'photo', path VARCHAR(500) NOT NULL, "
                "original_name VARCHAR(260), mime_type VARCHAR(120), size_bytes INTEGER, "
                "caption VARCHAR(300), created_at DATETIME, updated_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO property_media (property_id, kind, path) VALUES "
                "(1, 'photo', 'properties/1/a.png'), "
                "(1, 'photo', 'properties/1/b.png'), "
                "(2, 'photo', 'properties/2/c.png')"
            )
        )
    ensure_schema_upgrades(engine)
    columns = {col["name"] for col in inspect(engine).get_columns("property_media")}
    assert {
        "source",
        "source_message_id",
        "source_contact_id",
        "is_cover",
        "sort_order",
        "sha256",
        "auto_attached",
    }.issubset(columns)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT property_id, is_cover, source, sort_order, auto_attached FROM property_media ORDER BY id")
        ).all()
    assert [bool(row[1]) for row in rows] == [True, False, True]
    assert {row[2] for row in rows} == {"manual"}
    assert all(row[4] in (0, False) for row in rows)
    # Running the upgrade again is safe.
    ensure_schema_upgrades(engine)
    assert len(rows) == 3
    engine.dispose()


def test_simulator_reset_removes_photo_rows_and_copied_files(ctx):
    photo = _sim_photo(ctx, phone="+919811110099", name="Reset Seller", caption="")
    assert photo["property_id"] is None
    # Attach to a property via a manual property so it is a simulator message attachment.
    prop = _create_property(ctx, title="Reset target flat")
    attached = ctx.client.post(
        f"/api/properties/{prop['id']}/media/from-message",
        json={"message_ids": [photo["message_id"]]},
    )
    assert attached.status_code == 200
    copied = attached.json()["added"][0]
    copied_path = settings.media_dir / copied["path"]
    assert copied_path.exists()
    reset = ctx.client.post("/api/simulator/reset")
    assert reset.status_code == 200, reset.text
    with ctx.session_factory() as session:
        row = session.get(PropertyMedia, copied["id"])
        assert row is None
        msg = session.get(Message, photo["message_id"])
        assert msg is None
    assert not copied_path.exists()
