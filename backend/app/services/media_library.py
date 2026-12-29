"""Property photo gallery + inbound-media linking.

The gallery lives in ``property_media``.  Files that arrive through WhatsApp (or
the Test Console) are stored on the message first — they belong to that
conversation forever.  Saving one to a property copies the bytes into the
property's own folder and records the provenance (message, contact, time,
whether it was auto-attached).  Deleting a property photo therefore never
removes the original WhatsApp attachment from the Inbox.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.errors import NotFoundError, ValidationError
from app.models import Contact, Message, Property, PropertyMedia
from app.models.enums import Directions
from app.models.extraction import Extraction
from app.schemas.conversation import MessagePropertyAttachment
from app.schemas.media import InboxMediaRead
from app.schemas.property import PropertyMediaRead
from app.services.audit import record_audit
from app.services.settings_store import get_bool
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
ALLOWED_DOCUMENT_MIMES = {"application/pdf"}
_IMAGE_MAX_BYTES_HINT = "Only JPG, PNG, WebP or GIF photos can be uploaded as property photos."

MAX_PHOTOS_PER_PROPERTY = 30
MAX_DOCUMENTS_PER_PROPERTY = 20
AUTO_ATTACH_WINDOW_MINUTES = 60
_UNSET = object()


# --------------------------------------------------------------------------- io
def sniff_media(data: bytes) -> tuple[str | None, str | None, str]:
    """Return (mime, kind, extension) from the file's magic bytes.

    We deliberately sniff instead of trusting the browser-supplied MIME type.
    SVG/HTML and other active content are never accepted as property media.
    """
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "photo", ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "photo", ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif", "photo", ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "photo", ".webp"
    if data.lstrip()[:5] == b"%PDF-":
        return "application/pdf", "document", ".pdf"
    return None, None, ""


def _read_upload(file: UploadFile) -> bytes:
    limit = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if not data:
        raise ValidationError("The file is empty.")
    if len(data) > limit:
        raise ValidationError(f"File is larger than {settings.max_upload_mb} MB.")
    return data


def _clean_name(name: str | None, fallback: str) -> str:
    value = (name or "").replace("\\", "/").split("/")[-1].strip()
    value = "".join(ch for ch in value if ch.isprintable()).strip()
    return value[:260] or fallback


def _norm_caption(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned[:300] or None


# ------------------------------------------------------------------ tiny helpers
def _get_media(db: Session, prop: Property, media_id: int) -> PropertyMedia:
    media = db.get(PropertyMedia, media_id)
    if media is None or media.property_id != prop.id:
        raise NotFoundError(f"Photo {media_id} was not found on this property.")
    return media


def _is_photo(media: PropertyMedia) -> bool:
    return media.kind == "photo" or (media.mime_type or "").startswith("image/")


def _count_media(db: Session, property_id: int, *, photo: bool) -> int:
    condition = (
        or_(PropertyMedia.kind == "photo", PropertyMedia.mime_type.like("image/%"))
        if photo
        else ~or_(PropertyMedia.kind == "photo", PropertyMedia.mime_type.like("image/%"))
    )
    return int(
        db.execute(
            select(func.count(PropertyMedia.id)).where(
                PropertyMedia.property_id == property_id, condition
            )
        ).scalar_one()
        or 0
    )


def _next_sort_order(db: Session, property_id: int) -> int:
    current = db.execute(
        select(func.max(PropertyMedia.sort_order)).where(PropertyMedia.property_id == property_id)
    ).scalar_one()
    return int(current or 0) + 1


def _has_cover(db: Session, property_id: int) -> bool:
    return bool(
        db.execute(
            select(PropertyMedia.id).where(
                PropertyMedia.property_id == property_id,
                PropertyMedia.is_cover.is_(True),
                or_(PropertyMedia.kind == "photo", PropertyMedia.mime_type.like("image/%")),
            )
        ).first()
    )


def _check_quota(db: Session, property_id: int, kind: str) -> None:
    if kind == "photo":
        count = _count_media(db, property_id, photo=True)
        if count >= MAX_PHOTOS_PER_PROPERTY:
            raise ValidationError(
                f"This property already has the maximum of {MAX_PHOTOS_PER_PROPERTY} photos. "
                "Remove one before adding another."
            )
    else:
        count = _count_media(db, property_id, photo=False)
        if count >= MAX_DOCUMENTS_PER_PROPERTY:
            raise ValidationError(
                f"This property already has the maximum of {MAX_DOCUMENTS_PER_PROPERTY} documents."
            )


def _find_duplicate(db: Session, property_id: int, sha256: str) -> PropertyMedia | None:
    return db.execute(
        select(PropertyMedia).where(
            PropertyMedia.property_id == property_id, PropertyMedia.sha256 == sha256
        )
    ).scalars().first()


def _unlink_property_copy(path: str) -> bool:
    """Remove a file that lives in this app's property media folder only."""
    if not path.startswith("properties/"):
        return False
    try:
        from app.api.media import resolve_media_path

        target = resolve_media_path(path)
        if target.exists():
            target.unlink()
            return True
    except Exception:  # pragma: no cover - best-effort cleanup
        logger.warning("Could not remove property media file %s", path, exc_info=True)
    return False


# ------------------------------------------------------------------ public reads
def ordered_media(db: Session, property_id: int) -> list[PropertyMedia]:
    return list(
        db.execute(
            select(PropertyMedia)
            .where(PropertyMedia.property_id == property_id)
            .order_by(
                PropertyMedia.is_cover.desc(),
                PropertyMedia.sort_order.asc(),
                PropertyMedia.id.asc(),
            )
        ).scalars().all()
    )


def to_media_reads(db: Session, items: list[PropertyMedia]) -> list[PropertyMediaRead]:
    """Enrich gallery rows with URLs and contact/message context."""
    if not items:
        return []
    from app.api.media import public_url

    contact_ids = {item.source_contact_id for item in items if item.source_contact_id}
    contacts: dict[int, Contact] = {}
    if contact_ids:
        contacts = {
            contact.id: contact
            for contact in db.execute(select(Contact).where(Contact.id.in_(contact_ids))).scalars().all()
        }
    message_ids = {item.source_message_id for item in items if item.source_message_id}
    conversations: dict[int, int] = {}
    if message_ids:
        conversations = {
            int(row[0]): int(row[1])
            for row in db.execute(
                select(Message.id, Message.conversation_id).where(Message.id.in_(message_ids))
            ).all()
        }
    reads: list[PropertyMediaRead] = []
    for item in items:
        read = PropertyMediaRead.model_validate(item)
        read.url = public_url(item.path)
        contact = contacts.get(item.source_contact_id or 0)
        if contact is not None:
            read.source_contact_name = contact.name or contact.phone_e164 or contact.phone_raw
        read.conversation_id = conversations.get(item.source_message_id or 0)
        reads.append(read)
    return reads


def property_media_summary(db: Session, properties: list[Property]) -> dict[int, dict[str, Any]]:
    """Map property id → {photo_count, cover_photo_url} for list views."""
    ids = [prop.id for prop in properties]
    if not ids:
        return {}
    rows = db.execute(
        select(PropertyMedia)
        .where(PropertyMedia.property_id.in_(ids))
        .order_by(
            PropertyMedia.is_cover.desc(),
            PropertyMedia.sort_order.asc(),
            PropertyMedia.id.asc(),
        )
    ).scalars().all()
    from app.api.media import public_url

    summary: dict[int, dict[str, Any]] = {}
    for row in rows:
        entry = summary.setdefault(row.property_id, {"photo_count": 0, "cover_photo_url": None})
        if _is_photo(row):
            entry["photo_count"] += 1
            if entry["cover_photo_url"] is None:
                entry["cover_photo_url"] = public_url(row.path)
    return summary


def normalize_property_cover(db: Session, property_id: int) -> bool:
    """Ensure exactly one cover photo when a property has photos; flush."""
    photos = db.execute(
        select(PropertyMedia)
        .where(
            PropertyMedia.property_id == property_id,
            or_(PropertyMedia.kind == "photo", PropertyMedia.mime_type.like("image/%")),
        )
        .order_by(
            PropertyMedia.is_cover.desc(),
            PropertyMedia.sort_order.asc(),
            PropertyMedia.id.asc(),
        )
    ).scalars().all()
    if not photos:
        return False
    keeper = photos[0]
    changed = False
    for index, photo in enumerate(photos):
        wanted = index == 0
        if bool(photo.is_cover) != wanted:
            photo.is_cover = wanted
            changed = True
    if changed:
        db.flush()
    return changed


def attachments_map(db: Session, message_ids: list[int]) -> dict[int, list[MessagePropertyAttachment]]:
    """Map inbound message id → property media that came from it."""
    if not message_ids:
        return {}
    rows = db.execute(
        select(PropertyMedia, Property.code, Property.title)
        .join(Property, Property.id == PropertyMedia.property_id)
        .where(PropertyMedia.source_message_id.in_(message_ids))
        .order_by(PropertyMedia.id.asc())
    ).all()
    out: dict[int, list[MessagePropertyAttachment]] = {}
    for media, code, title in rows:
        if media.source_message_id is None:
            continue
        out.setdefault(media.source_message_id, []).append(
            MessagePropertyAttachment(
                media_id=media.id,
                property_id=media.property_id,
                property_code=code,
                property_title=title or code or f"Property #{media.property_id}",
                kind=media.kind,
                is_cover=bool(media.is_cover),
            )
        )
    return out


def unassigned_inbound_media(
    db: Session, *, limit: int = 60, contact_id: int | None = None
) -> list[InboxMediaRead]:
    """Inbound photos/PDFs that have not been saved to any property yet."""
    from app.api.media import public_url

    linked = select(PropertyMedia.id).where(PropertyMedia.source_message_id == Message.id).exists()
    stmt = (
        select(Message, Contact)
        .outerjoin(Contact, Contact.id == Message.contact_id)
        .where(
            Message.direction == Directions.INBOUND,
            Message.media_path.is_not(None),
            Message.media_path != "",
            or_(
                Message.kind == "image",
                Message.kind == "document",
                Message.media_mime.like("image/%"),
                Message.media_mime == "application/pdf",
            ),
            ~linked,
        )
        .order_by(func.coalesce(Message.received_at, Message.created_at).desc(), Message.id.desc())
        .limit(max(1, min(limit, 100)))
    )
    if contact_id is not None:
        stmt = stmt.where(Message.contact_id == contact_id)
    items: list[InboxMediaRead] = []
    for message, contact in db.execute(stmt).all():
        mime = (message.media_mime or "").lower()
        # Only attachable content: images and PDFs. Unknown "document" MIME
        # types are omitted so the picker only shows things that will work.
        if not (mime.startswith("image/") or mime == "application/pdf" or message.kind == "image"):
            continue
        items.append(
            InboxMediaRead(
                message_id=message.id,
                conversation_id=message.conversation_id,
                contact_id=message.contact_id,
                contact_name=(contact.name if contact is not None else None),
                contact_phone=(
                    (contact.phone_e164 or contact.phone_raw) if contact is not None else None
                ),
                provider=message.provider,
                kind="image" if (message.kind == "image" or mime.startswith("image/")) else "document",
                media_url=public_url(message.media_path or ""),
                media_original_name=message.media_original_name,
                media_mime=message.media_mime,
                caption=_norm_caption(message.body),
                received_at=message.received_at or message.created_at,
            )
        )
    return items


# ------------------------------------------------------------------- mutations
def add_uploaded_file(
    db: Session,
    prop: Property,
    file: UploadFile,
    *,
    caption: str | None = None,
    actor: str = "owner",
) -> tuple[PropertyMedia, bool]:
    """Validate and store one manually uploaded photo or PDF."""
    from app.api.media import save_bytes

    data = _read_upload(file)
    mime, kind, ext = sniff_media(data)
    if mime is None or kind is None:
        raise ValidationError(_IMAGE_MAX_BYTES_HINT)
    sha = hashlib.sha256(data).hexdigest()
    existing = _find_duplicate(db, prop.id, sha)
    if existing is not None:
        return existing, False
    _check_quota(db, prop.id, kind)
    path, size = save_bytes(
        data,
        filename=f"{kind}{ext}",
        subdir=f"properties/{prop.id}",
    )
    media = PropertyMedia(
        property_id=prop.id,
        kind=kind,
        path=path,
        original_name=_clean_name(file.filename, f"{kind}{ext}"),
        mime_type=mime,
        size_bytes=size,
        caption=_norm_caption(caption),
        source="manual",
        is_cover=(kind == "photo" and not _has_cover(db, prop.id)),
        sort_order=_next_sort_order(db, prop.id),
        sha256=sha,
        auto_attached=False,
    )
    db.add(media)
    db.flush()
    record_audit(
        db,
        entity_type="property",
        entity_id=prop.id,
        action="media_added",
        actor=actor,
        after={"media_id": media.id, "kind": kind, "name": media.original_name, "size": size},
        note=media.caption or media.original_name,
    )
    return media, True


def attach_message_media(
    db: Session,
    prop: Property,
    message: Message,
    *,
    auto: bool = False,
    actor: str = "owner",
) -> tuple[PropertyMedia | None, bool, str | None]:
    """Copy an inbound message's photo/PDF into a property's gallery.

    Returns (media, created, error).  The original message attachment is left
    untouched.  Duplicate bytes on the same property are linked, not copied.
    """
    from app.api.media import public_url, resolve_media_path, save_bytes

    if not message.media_path:
        return None, False, "This message has no attachment."
    try:
        source_path = resolve_media_path(message.media_path)
        if not source_path.exists():
            return None, False, "The attachment file is no longer on disk."
        data = source_path.read_bytes()
    except Exception:
        return None, False, "The attachment could not be read."
    mime, kind, ext = sniff_media(data)
    if mime is None or kind is None:
        return None, False, "Only JPG, PNG, WebP or GIF photos and PDF documents can be saved to a property."
    sha = hashlib.sha256(data).hexdigest()
    existing = _find_duplicate(db, prop.id, sha)
    if existing is not None:
        if existing.source_message_id is None:
            existing.source_message_id = message.id
            existing.source_contact_id = message.contact_id or existing.source_contact_id
            db.flush()
        return existing, False, None
    try:
        _check_quota(db, prop.id, kind)
    except ValidationError as exc:
        return None, False, str(exc)
    try:
        path, size = save_bytes(
            data,
            filename=f"message-{message.id}{ext}",
            subdir=f"properties/{prop.id}",
        )
    except Exception:  # pragma: no cover - disk failures
        logger.exception("Could not copy inbound media to property folder")
        return None, False, "The attachment could not be saved on disk."
    caption = _norm_caption(message.body)
    media = PropertyMedia(
        property_id=prop.id,
        kind=kind,
        path=path,
        original_name=_clean_name(message.media_original_name, f"message-{message.id}{ext}"),
        mime_type=mime,
        size_bytes=size,
        caption=caption,
        source=(message.provider or "inbox")[:20],
        source_message_id=message.id,
        source_contact_id=message.contact_id,
        is_cover=(kind == "photo" and not _has_cover(db, prop.id)),
        sort_order=_next_sort_order(db, prop.id),
        sha256=sha,
        auto_attached=auto,
    )
    db.add(media)
    db.flush()
    record_audit(
        db,
        entity_type="property",
        entity_id=prop.id,
        action="media_auto_attached" if auto else "media_attached_from_message",
        actor=actor,
        after={
            "media_id": media.id,
            "kind": kind,
            "message_id": message.id,
            "contact_id": message.contact_id,
            "source_url": public_url(message.media_path),
            "size": size,
        },
        note=media.caption or media.original_name,
    )
    return media, True, None


def attach_messages_to_property(
    db: Session,
    prop: Property,
    message_ids: list[int],
    *,
    actor: str = "owner",
) -> tuple[list[PropertyMedia], list[PropertyMedia], list[dict[str, Any]]]:
    """Manually attach one or more inbound message attachments to a property."""
    added: list[PropertyMedia] = []
    duplicates: list[PropertyMedia] = []
    errors: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for message_id in message_ids:
        if message_id in seen_ids:
            continue
        seen_ids.add(message_id)
        message = db.get(Message, message_id)
        if message is None or message.direction != Directions.INBOUND:
            errors.append({"filename": f"message #{message_id}", "message": "Message not found."})
            continue
        media, created, error = attach_message_media(db, prop, message, auto=False, actor=actor)
        if error:
            errors.append({"filename": f"message #{message_id}", "message": error})
        elif media is not None:
            (added if created else duplicates).append(media)
    return added, duplicates, errors


def update_media(
    db: Session,
    prop: Property,
    media_id: int,
    *,
    caption: Any = _UNSET,
    is_cover: bool | None = None,
    actor: str = "owner",
) -> PropertyMedia:
    media = _get_media(db, prop, media_id)
    before: dict[str, Any] = {"caption": media.caption, "is_cover": media.is_cover}
    if caption is not _UNSET:
        media.caption = _norm_caption(caption)
    if is_cover is not None:
        if is_cover and not _is_photo(media):
            raise ValidationError("Only photos can be the cover image.")
        if is_cover:
            photos = db.execute(
                select(PropertyMedia).where(
                    PropertyMedia.property_id == prop.id,
                    or_(PropertyMedia.kind == "photo", PropertyMedia.mime_type.like("image/%")),
                )
            ).scalars().all()
            for photo in photos:
                photo.is_cover = photo.id == media.id
        else:
            media.is_cover = False
            db.flush()
            remaining = db.execute(
                select(PropertyMedia)
                .where(
                    PropertyMedia.property_id == prop.id,
                    PropertyMedia.id != media.id,
                    or_(PropertyMedia.kind == "photo", PropertyMedia.mime_type.like("image/%")),
                )
                .order_by(
                    PropertyMedia.is_cover.desc(),
                    PropertyMedia.sort_order.asc(),
                    PropertyMedia.id.asc(),
                )
            ).scalars().all()
            for index, photo in enumerate(remaining):
                photo.is_cover = index == 0
    db.flush()
    record_audit(
        db,
        entity_type="property",
        entity_id=prop.id,
        action="media_updated",
        actor=actor,
        before=before,
        after={"caption": media.caption, "is_cover": media.is_cover, "media_id": media.id},
    )
    return media


def delete_media(db: Session, prop: Property, media_id: int, *, actor: str = "owner") -> str:
    media = _get_media(db, prop, media_id)
    path = media.path
    was_cover = bool(media.is_cover)
    was_photo = _is_photo(media)
    snapshot = {
        "media_id": media.id,
        "kind": media.kind,
        "caption": media.caption,
        "original_name": media.original_name,
        "source_message_id": media.source_message_id,
        "is_cover": was_cover,
    }
    db.delete(media)
    db.flush()
    if was_cover and was_photo:
        normalize_property_cover(db, prop.id)
    other_rows = int(
        db.execute(
            select(func.count(PropertyMedia.id)).where(PropertyMedia.path == path)
        ).scalar_one()
        or 0
    )
    message_refs = int(
        db.execute(select(func.count(Message.id)).where(Message.media_path == path)).scalar_one()
        or 0
    )
    removed_file = False
    if other_rows == 0 and message_refs == 0:
        removed_file = _unlink_property_copy(path)
    record_audit(
        db,
        entity_type="property",
        entity_id=prop.id,
        action="media_deleted",
        actor=actor,
        before=snapshot,
        after={"file_removed": removed_file},
        note=snapshot.get("caption") or snapshot.get("original_name"),
    )
    return "Photo removed" if was_photo else "Document removed"


# ---------------------------------------------------------------- auto-linking
def _auto_attach_enabled(db: Session) -> bool:
    return get_bool(db, "auto_attach_inbound_media", True)


def auto_attach_for_property(
    db: Session, prop: Property, message: Message
) -> list[PropertyMedia]:
    """Attach recently received, not-yet-saved inbound photos to a new/updated property.

    Called after a property is created or updated by the extraction pipeline.
    It picks up the current message (if it has media) plus earlier photos in the
    same conversation (e.g. a seller sends photos, then the details as text).
    """
    if not _auto_attach_enabled(db):
        return []
    cutoff = utcnow() - timedelta(minutes=AUTO_ATTACH_WINDOW_MINUTES)
    added: list[PropertyMedia] = []
    candidate_ids: list[int] = []
    if message.media_path and message.direction == Directions.INBOUND:
        candidate_ids.append(message.id)
    attached_ids = set(
        db.execute(
            select(PropertyMedia.source_message_id).where(
                PropertyMedia.property_id == prop.id,
                PropertyMedia.source_message_id.is_not(None),
            )
        ).scalars().all()
    )
    recent = db.execute(
        select(Message)
        .where(
            Message.conversation_id == message.conversation_id,
            Message.id != message.id,
            Message.direction == Directions.INBOUND,
            Message.media_path.is_not(None),
            Message.media_path != "",
            or_(
                Message.kind.in_(("image", "document")),
                Message.media_mime.like("image/%"),
                Message.media_mime == "application/pdf",
            ),
            Message.created_at >= cutoff,
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
        .limit(20)
    ).scalars().all()
    for row in recent:
        if row.id not in attached_ids and row.id not in candidate_ids:
            candidate_ids.append(row.id)
    for message_id in candidate_ids:
        msg = message if message_id == message.id else db.get(Message, message_id)
        if msg is None:
            continue
        try:
            media, created, error = attach_message_media(db, prop, msg, auto=True)
        except ValidationError:
            continue
        if error:
            continue
        if created and media is not None:
            added.append(media)
    if added:
        db.flush()
    return added


def auto_attach_inbound_media(db: Session, message: Message) -> list[PropertyMedia]:
    """Auto-save an arriving photo/PDF to the property from the current conversation.

    Two cases:
    * an image caption (or a photo message's text) itself produced a property;
    * a seller/broker sent photos shortly after a property offer in the same chat.
    Buyer requirement conversations have no applied property, so their photos
    stay unassigned in the Inbox until the owner chooses to save them.
    """
    if not _auto_attach_enabled(db):
        return []
    if message.direction != Directions.INBOUND or not message.media_path:
        return []
    already = db.execute(
        select(PropertyMedia.id).where(PropertyMedia.source_message_id == message.id)
    ).first()
    if already is not None:
        return []
    cutoff = utcnow() - timedelta(minutes=AUTO_ATTACH_WINDOW_MINUTES)
    # 1) Did this very message produce (or link) a property?
    own = db.execute(
        select(Extraction)
        .where(Extraction.message_id == message.id, Extraction.applied_property_id.is_not(None))
        .order_by(Extraction.created_at.desc(), Extraction.id.desc())
    ).scalars().first()
    prop: Property | None = None
    if own is not None and own.applied_property_id:
        prop = db.get(Property, own.applied_property_id)
    if prop is None:
        # 2) The most recent property-producing message in this conversation.
        rows = db.execute(
            select(Extraction)
            .join(Message, Extraction.message_id == Message.id)
            .where(
                Message.conversation_id == message.conversation_id,
                Message.direction == Directions.INBOUND,
                Message.id < message.id,
                Message.created_at >= cutoff,
                Extraction.applied_property_id.is_not(None),
            )
            .order_by(Message.id.desc())
            .limit(5)
        ).scalars().all()
        for row in rows:
            candidate = db.get(Property, row.applied_property_id) if row.applied_property_id else None
            if candidate is None or candidate.deleted_at is not None:
                continue
            if message.contact_id and candidate.source_contact_id not in (None, message.contact_id):
                continue
            prop = candidate
            break
    if prop is None or prop.deleted_at is not None:
        return []
    try:
        media, created, error = attach_message_media(db, prop, message, auto=True)
    except ValidationError:
        return []
    if error or not created or media is None:
        return []
    db.flush()
    return [media]


# ------------------------------------------------------------------- demo reset
def cleanup_property_media_for_reset(
    db: Session, *, property_ids: list[int], message_ids: list[int]
) -> int:
    """Delete gallery rows created by demo data and their copied files."""
    conditions = []
    if property_ids:
        conditions.append(PropertyMedia.property_id.in_(property_ids))
    if message_ids:
        conditions.append(PropertyMedia.source_message_id.in_(message_ids))
    if not conditions:
        return 0
    rows = list(
        db.execute(select(PropertyMedia).where(or_(*conditions))).scalars().all()
    )
    paths = {row.path for row in rows}
    for row in rows:
        db.delete(row)
    db.flush()
    for path in paths:
        _unlink_property_copy(path)
    return len(rows)
