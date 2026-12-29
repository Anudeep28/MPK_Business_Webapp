"""Duplicate merge: union duplicate rows into one master, atomically and audited.

Merges are always soft: the duplicate row is kept for traceability but marked
``duplicate`` / ``merged`` with ``deleted_at`` set, and every related row (matches,
review items, tasks, media, conversations, ...) is re-pointed at the master.
A :class:`~app.models.quality.MergeRecord` snapshot plus audit rows preserve the
exact decision, which is what makes an automatic merge defensible later.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import NotFoundError, ValidationError
from app.models import (
    Call,
    Contact,
    Conversation,
    Extraction,
    Match,
    Message,
    Property,
    PropertyMedia,
    Requirement,
    ReplyDraft,
    ReviewItem,
    Task,
)
from app.models.quality import MergeRecord
from app.services.audit import record_audit
from app.services.dedupe.fingerprints import fingerprint_property
from app.utils.jsonable import model_to_dict, to_jsonable
from app.utils.time import utcnow

#: Columns the master inherits when it does not have its own value.
PROPERTY_FILL_FIELDS: tuple[str, ...] = (
    "title",
    "description",
    "property_type",
    "city",
    "locality",
    "locality_norm",
    "locality_id",
    "pincode",
    "address",
    "landmark",
    "latitude",
    "longitude",
    "area_sqft",
    "area_input_value",
    "area_input_unit",
    "carpet_area_sqft",
    "plot_area_sqft",
    "bhk",
    "bathrooms",
    "balconies",
    "floor_no",
    "total_floors",
    "floor_text",
    "age_years",
    "furnishing",
    "parking",
    "facing",
    "ownership_type",
    "availability",
    "possession_date",
    "price_inr",
    "price_negotiable",
    "deposit_inr",
    "maintenance_inr",
    "brokerage",
    "price_notes",
    "rera_id",
    "survey_number",
    "cts_number",
    "khata_number",
    "land_use",
    "title_clear",
    "legal_notes",
    "source_channel",
    "source_label",
    "source_contact_id",
    "source_message_id",
    "verified",
    "verification_notes",
    "confidence",
)

#: Same idea for contacts (phone is handled separately because of uniqueness).
CONTACT_FILL_FIELDS: tuple[str, ...] = (
    "name",
    "name_norm",
    "company",
    "email",
    "phone_raw",
    "whatsapp_id",
    "notes",
    "source_channel",
    "source_ref",
)


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _completeness(row: Any, fields: tuple[str, ...]) -> int:
    return sum(1 for field in fields if not _empty(getattr(row, field, None)))


def choose_property_master(properties: list[Property]) -> Property:
    """Pick the canonical row for a duplicate group.

    Preference order: verified, most complete record, oldest listing (the first
    broker who reported it), then lowest id.
    """

    def sort_key(prop: Property) -> tuple:
        created = _as_aware(prop.created_at)
        created_ts = created.timestamp() if created else 0.0
        return (
            1 if prop.verified else 0,
            _completeness(prop, PROPERTY_FILL_FIELDS),
            -created_ts,
            -(prop.id or 0),
        )

    return max(properties, key=sort_key)


def _normalise_ids(master_id: int, merge_ids: list[int]) -> list[int]:
    if master_id is None:
        raise ValidationError("A master id is required")
    cleaned: list[int] = []
    for raw in merge_ids or []:
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"Invalid id in merge_ids: {raw!r}") from exc
        if value == master_id:
            raise ValidationError("The master id cannot also be in merge_ids")
        if value not in cleaned:
            cleaned.append(value)
    if not cleaned:
        raise ValidationError("At least one duplicate id is required")
    return cleaned


def _load_property_group(
    db: Session, master_id: int, merge_ids: list[int]
) -> tuple[Property, list[Property]]:
    master = db.get(Property, master_id)
    if master is None:
        raise NotFoundError(f"Property {master_id} not found")
    if master.deleted_at is not None:
        raise ValidationError(f"Property {master_id} is deleted and cannot be a merge master")
    if master.duplicate_of_id is not None:
        raise ValidationError(f"Property {master_id} is itself a merged duplicate")
    duplicates: list[Property] = []
    for merge_id in merge_ids:
        duplicate = db.get(Property, merge_id)
        if duplicate is None:
            raise NotFoundError(f"Property {merge_id} not found")
        if duplicate.deleted_at is not None or duplicate.duplicate_of_id is not None:
            raise ValidationError(f"Property {merge_id} is deleted or already merged")
        if (duplicate.transaction_type or "") != (master.transaction_type or ""):
            raise ValidationError(
                f"Cannot merge {duplicate.transaction_type} listing {merge_id} "
                f"into {master.transaction_type} listing {master_id}"
            )
        if (duplicate.city or "").strip().lower() != (master.city or "").strip().lower():
            raise ValidationError(
                f"Cannot merge properties from different cities ({duplicate.city} -> {master.city})"
            )
        duplicates.append(duplicate)
    return master, duplicates


def _merge_json_lists(values: list[Any]) -> list[Any]:
    """Union JSON list columns preserving order (dicts compared by content)."""
    out: list[Any] = []
    seen: set[str] = set()
    for value in values:
        for item in value or []:
            if isinstance(item, dict):
                key = json.dumps(item, sort_keys=True, default=str)
            else:
                key = str(item)
            if key not in seen:
                seen.add(key)
                out.append(item)
    return out


def _resolve_choice(
    key: str, value: Any, duplicates: list[Property | Contact]
) -> tuple[Any, int | None]:
    """Interpret a ``field_choices`` entry.

    A value that is the id of one of the merged rows copies that row's field;
    anything else is used literally.  Copying is only attempted for non-numeric
    fields so a price such as ``8500000`` is never mistaken for a row id.
    """
    numeric_fields = {
        "price_inr",
        "deposit_inr",
        "maintenance_inr",
        "area_sqft",
        "carpet_area_sqft",
        "plot_area_sqft",
        "area_input_value",
        "bhk",
        "bathrooms",
        "balconies",
        "floor_no",
        "total_floors",
        "age_years",
        "latitude",
        "longitude",
        "confidence",
        "quality_score",
        "locality_id",
    }
    if isinstance(value, int) and key not in numeric_fields:
        for duplicate in duplicates:
            if getattr(duplicate, "id", None) == value:
                return getattr(duplicate, key, None), value
    return value, None


def _apply_field_choices(
    row: Any,
    choices: dict[str, Any] | None,
    duplicates: list[Property | Contact],
    allowed_fields: set[str],
) -> dict[str, dict]:
    changes: dict[str, dict] = {}
    for key, requested in (choices or {}).items():
        if key not in allowed_fields:
            raise ValidationError(f"Field {key!r} cannot be overridden during a merge")
        value, source_id = _resolve_choice(key, requested, duplicates)
        previous = getattr(row, key, None)
        setattr(row, key, value)
        changes[key] = {
            "from": previous,
            "to": value,
            "source_id": source_id,
            "override": True,
        }
    return changes


def _fill_from_duplicates(
    row: Any, duplicates: list[Property | Contact], fields: tuple[str, ...]
) -> dict[str, dict]:
    changes: dict[str, dict] = {}
    for field in fields:
        if not _empty(getattr(row, field, None)):
            continue
        for duplicate in duplicates:
            value = getattr(duplicate, field, None)
            if not _empty(value):
                setattr(row, field, value)
                changes[field] = {"from": None, "to": value, "source_id": duplicate.id}
                break
    return changes


def _close_duplicate_reviews(
    db: Session,
    *,
    kind: str,
    entity_type: str,
    master_id: int,
    merged_ids: list[int],
    actor: str,
    merge_record_id: int | None,
) -> int:
    """Resolve every open review item that concerns this duplicate group."""
    entity_ids = [master_id, *merged_ids]
    items = list(
        db.execute(
            select(ReviewItem).where(
                ReviewItem.kind == kind,
                ReviewItem.status == "open",
                ReviewItem.entity_type == entity_type,
                ReviewItem.entity_id.in_(entity_ids),
            )
        )
        .scalars()
        .all()
    )
    now = utcnow()
    for item in items:
        item.status = "resolved"
        item.resolved_by = actor
        item.resolved_at = now
        resolution = dict(item.resolution or {})
        resolution.update(
            {
                "merged_into_id": master_id,
                "merged_ids": list(merged_ids),
                "merge_record_id": merge_record_id,
                "action": "auto_merge" if actor == "system" else "merge",
            }
        )
        item.resolution = resolution
        if entity_type == "property":
            item.entity_id = master_id
    return len(items)


def _record_merge_review(
    db: Session,
    *,
    kind: str,
    entity_type: str,
    master_id: int,
    merged_ids: list[int],
    merge_record_id: int,
    title: str,
    actor: str,
) -> ReviewItem:
    """Create a resolved review item so the merge is visible in the review log."""
    now = utcnow()
    item = ReviewItem(
        kind=kind,
        severity="low",
        status="resolved",
        title=title[:240],
        detail=f"Merged {len(merged_ids)} record(s) into #{master_id}.",
        entity_type=entity_type,
        entity_id=master_id,
        payload={
            "master_id": master_id,
            "merged_ids": list(merged_ids),
            "merge_record_id": merge_record_id,
        },
        resolution={
            "merged_into_id": master_id,
            "merged_ids": list(merged_ids),
            "merge_record_id": merge_record_id,
            "action": "merge",
        },
        resolved_by=actor,
        resolved_at=now,
    )
    db.add(item)
    return item


def _move_property_relations(
    db: Session, master: Property, merged_ids: list[int]
) -> dict[str, int]:
    """Re-point related rows from duplicate properties to the master."""
    moved: dict[str, int] = {}

    # Matches: pair uniqueness (property_id, requirement_id) is enforced.
    master_matches = {
        match.requirement_id: match
        for match in db.execute(select(Match).where(Match.property_id == master.id)).scalars().all()
    }
    match_moved = 0
    for match in list(
        db.execute(select(Match).where(Match.property_id.in_(merged_ids))).scalars().all()
    ):
        existing = master_matches.get(match.requirement_id)
        if existing is not None:
            if (match.score or 0) > (existing.score or 0):
                existing.score = match.score
                existing.reasons = match.reasons
                if existing.status == "suggested" and match.status != "suggested":
                    existing.status = match.status
            db.delete(match)
        else:
            match.property_id = master.id
            master_matches[match.requirement_id] = match
            match_moved += 1
    moved["matches"] = match_moved

    # Review items about the duplicates (integrity, extraction, ...) follow the
    # master; duplicate review items are resolved separately.
    reviews = list(
        db.execute(
            select(ReviewItem).where(
                ReviewItem.entity_type == "property", ReviewItem.entity_id.in_(merged_ids)
            )
        )
        .scalars()
        .all()
    )
    review_moved = 0
    for item in reviews:
        if item.kind == "duplicate_property":
            continue
        item.entity_id = master.id
        review_moved += 1
    moved["review_items"] = review_moved

    moved["tasks"] = int(
        db.execute(
            update(Task).where(Task.property_id.in_(merged_ids)).values(property_id=master.id)
        ).rowcount
        or 0
    )
    moved["media"] = int(
        db.execute(
            update(PropertyMedia)
            .where(PropertyMedia.property_id.in_(merged_ids))
            .values(property_id=master.id)
        ).rowcount
        or 0
    )
    moved["requirements"] = int(
        db.execute(
            update(Requirement)
            .where(Requirement.converted_property_id.in_(merged_ids))
            .values(converted_property_id=master.id)
        ).rowcount
        or 0
    )
    moved["extractions"] = int(
        db.execute(
            update(Extraction)
            .where(Extraction.applied_property_id.in_(merged_ids))
            .values(applied_property_id=master.id)
        ).rowcount
        or 0
    )
    # Chains: rows that pointed at a duplicate now point at the master.
    moved["duplicate_pointers"] = int(
        db.execute(
            update(Property)
            .where(Property.duplicate_of_id.in_(merged_ids))
            .values(duplicate_of_id=master.id)
        ).rowcount
        or 0
    )
    db.flush()
    return moved


def merge_properties(
    db: Session,
    master_id: int,
    merge_ids: list[int],
    *,
    field_choices: dict[str, Any] | None = None,
    actor: str = "owner",
    score: float | None = None,
    reason: str | None = None,
) -> MergeRecord:
    """Merge duplicate properties into ``master_id`` atomically.

    Master fields are filled from duplicates only where empty; ``field_choices``
    may force a specific value (or copy a field from a duplicate by passing its
    id).  Cross-transaction and cross-city merges are refused.
    """
    cleaned_ids = _normalise_ids(master_id, merge_ids)
    master, duplicates = _load_property_group(db, master_id, cleaned_ids)
    db.flush()

    allowed_fields = set(PROPERTY_FILL_FIELDS) | {"amenities", "photos"}
    if field_choices is not None and not isinstance(field_choices, dict):
        raise ValidationError("field_choices must be an object of field -> value")

    with db.begin_nested():
        master_before = model_to_dict(master)
        duplicates_before = [model_to_dict(duplicate) for duplicate in duplicates]

        changes = _fill_from_duplicates(master, duplicates, PROPERTY_FILL_FIELDS)
        choices = _apply_field_choices(master, field_choices, duplicates, allowed_fields)

        # List columns are unioned instead of "first non-empty wins".
        amenities = _merge_json_lists([master.amenities, *[d.amenities for d in duplicates]])
        if amenities != list(master.amenities or []):
            changes["amenities"] = {"count": len(amenities)}
            master.amenities = amenities
        photos = _merge_json_lists([master.photos, *[d.photos for d in duplicates]])
        photos = photos[:60]
        if photos != list(master.photos or []):
            changes["photos"] = {"count": len(photos)}
            master.photos = photos

        # Freshest provenance wins.
        latest_seen = max(
            (
                _as_aware(value)
                for value in [master.last_seen_at, *[d.last_seen_at for d in duplicates]]
                if value
            ),
            default=None,
        )
        if latest_seen is not None:
            master.last_seen_at = latest_seen
        if master.price_inr and master.area_sqft and master.transaction_type == "sale":
            master.price_per_sqft = round(master.price_inr / master.area_sqft, 2)
        master.dedupe_fingerprint = fingerprint_property(master)
        master.updated_at = utcnow()
        db.flush()

        moved = _move_property_relations(db, master, cleaned_ids)
        # Photos from the merged listings now belong to the master.  Keep
        # exactly one cover image after the move.
        try:
            from app.services import media_library

            media_library.normalize_property_cover(db, master.id)
        except Exception:  # pragma: no cover - cover cleanup is best-effort
            pass

        for duplicate in duplicates:
            duplicate.status = "duplicate"
            duplicate.duplicate_of_id = master.id
            duplicate.deleted_at = utcnow()
            duplicate.updated_at = utcnow()
        db.flush()

        record = MergeRecord(
            entity_type="property",
            master_id=master.id,
            merged_ids=list(cleaned_ids),
            score=round(float(score), 3) if score is not None else None,
            reason=(reason or "")[:400] or None,
            snapshot={
                "entity_type": "property",
                "master_before": master_before,
                "master_after": model_to_dict(master),
                "duplicates_before": duplicates_before,
                "field_changes": to_jsonable(changes),
                "field_choices": to_jsonable(choices),
                "moved": moved,
            },
            created_by=actor,
        )
        db.add(record)
        db.flush()

        for duplicate, before in zip(duplicates, duplicates_before):
            record_audit(
                db,
                entity_type="property",
                entity_id=duplicate.id,
                action="merge",
                before=before,
                after={
                    "duplicate_of_id": master.id,
                    "status": duplicate.status,
                    "deleted_at": (
                        duplicate.deleted_at.isoformat() if duplicate.deleted_at else None
                    ),
                },
                actor=actor,
                note=f"Merged into property #{master.id}",
            )
        record_audit(
            db,
            entity_type="property",
            entity_id=master.id,
            action="merge",
            before=master_before,
            after=model_to_dict(master),
            actor=actor,
            note=f"Merged {len(cleaned_ids)} duplicate listing(s)",
        )

        closed = _close_duplicate_reviews(
            db,
            kind="duplicate_property",
            entity_type="property",
            master_id=master.id,
            merged_ids=cleaned_ids,
            actor=actor,
            merge_record_id=record.id,
        )
        if closed == 0:
            _record_merge_review(
                db,
                kind="duplicate_property",
                entity_type="property",
                master_id=master.id,
                merged_ids=cleaned_ids,
                merge_record_id=record.id,
                title=(
                    f"Merged {len(cleaned_ids)} duplicate listing(s) into "
                    f"{master.code or master.id}"
                ),
                actor=actor,
            )
        db.flush()

    return record


def _load_contact_group(
    db: Session, master_id: int, merge_ids: list[int]
) -> tuple[Contact, list[Contact]]:
    master = db.get(Contact, master_id)
    if master is None:
        raise NotFoundError(f"Contact {master_id} not found")
    if master.deleted_at is not None or master.status == "merged":
        raise ValidationError(f"Contact {master_id} is deleted or already merged")
    duplicates: list[Contact] = []
    for merge_id in merge_ids:
        duplicate = db.get(Contact, merge_id)
        if duplicate is None:
            raise NotFoundError(f"Contact {merge_id} not found")
        if duplicate.deleted_at is not None or duplicate.merged_into_id is not None:
            raise ValidationError(f"Contact {merge_id} is deleted or already merged")
        duplicates.append(duplicate)
    return master, duplicates


def _move_contact_relations(db: Session, master: Contact, merged_ids: list[int]) -> dict[str, int]:
    moved: dict[str, int] = {}
    for table, column, key in (
        (Conversation, Conversation.contact_id, "conversations"),
        (Message, Message.contact_id, "messages"),
        (ReplyDraft, ReplyDraft.contact_id, "reply_drafts"),
        (Call, Call.contact_id, "calls"),
        (Extraction, Extraction.contact_id, "extractions"),
        (Task, Task.contact_id, "tasks"),
        (Property, Property.source_contact_id, "properties"),
    ):
        moved[key] = int(
            db.execute(
                update(table)
                .where(column.in_(merged_ids))
                .values({column.key: master.id})
            ).rowcount
            or 0
        )
    moved["requirements"] = int(
        db.execute(
            update(Requirement)
            .where(Requirement.contact_id.in_(merged_ids))
            .values(contact_id=master.id)
        ).rowcount
        or 0
    )
    moved["requirement_sources"] = int(
        db.execute(
            update(Requirement)
            .where(Requirement.source_contact_id.in_(merged_ids))
            .values(source_contact_id=master.id)
        ).rowcount
        or 0
    )
    reviews = list(
        db.execute(
            select(ReviewItem).where(
                ReviewItem.entity_type == "contact", ReviewItem.entity_id.in_(merged_ids)
            )
        )
        .scalars()
        .all()
    )
    review_moved = 0
    for item in reviews:
        if item.kind == "duplicate_contact":
            continue
        item.entity_id = master.id
        review_moved += 1
    moved["review_items"] = review_moved
    moved["merged_pointers"] = int(
        db.execute(
            update(Contact)
            .where(Contact.merged_into_id.in_(merged_ids))
            .values(merged_into_id=master.id)
        ).rowcount
        or 0
    )
    db.flush()
    return moved


def merge_contacts(
    db: Session,
    master_id: int,
    merge_ids: list[int],
    *,
    actor: str = "owner",
) -> MergeRecord:
    """Merge duplicate contacts into ``master_id`` (conversations follow the master)."""
    cleaned_ids = _normalise_ids(master_id, merge_ids)
    master, duplicates = _load_contact_group(db, master_id, cleaned_ids)
    db.flush()

    with db.begin_nested():
        master_before = model_to_dict(master)
        duplicates_before = [model_to_dict(duplicate) for duplicate in duplicates]

        changes = _fill_from_duplicates(master, duplicates, CONTACT_FILL_FIELDS)

        # Phone numbers are unique: inherit the first one when the master has
        # none and release it from every merged row (phone_raw keeps the trace).
        inherited_phone = None
        for duplicate in duplicates:
            if duplicate.phone_e164:
                if not master.phone_e164 and inherited_phone is None:
                    inherited_phone = duplicate.phone_e164
                    master.phone_e164 = duplicate.phone_e164
                    if not master.phone_raw:
                        master.phone_raw = duplicate.phone_raw
                    changes["phone_e164"] = {
                        "from": None,
                        "to": duplicate.phone_e164,
                        "source_id": duplicate.id,
                    }
                duplicate.phone_e164 = None

        roles = _merge_json_lists([master.roles, *[d.roles for d in duplicates]])
        if roles != list(master.roles or []):
            changes["roles"] = {"count": len(roles)}
            master.roles = roles
        languages = _merge_json_lists([master.languages, *[d.languages for d in duplicates]])
        if languages != list(master.languages or []):
            changes["languages"] = {"count": len(languages)}
            master.languages = languages
        tags = _merge_json_lists([master.tags, *[d.tags for d in duplicates]])
        if tags != list(master.tags or []):
            changes["tags"] = {"count": len(tags)}
            master.tags = tags

        first_seen = min(
            (
                _as_aware(value)
                for value in [master.first_seen_at, *[d.first_seen_at for d in duplicates]]
                if value
            ),
            default=None,
        )
        if first_seen is not None:
            master.first_seen_at = first_seen
        last_seen = max(
            (
                _as_aware(value)
                for value in [master.last_seen_at, *[d.last_seen_at for d in duplicates]]
                if value
            ),
            default=None,
        )
        if last_seen is not None:
            master.last_seen_at = last_seen
        master.updated_at = utcnow()
        db.flush()

        moved = _move_contact_relations(db, master, cleaned_ids)

        for duplicate in duplicates:
            duplicate.status = "merged"
            duplicate.merged_into_id = master.id
            duplicate.deleted_at = utcnow()
            duplicate.updated_at = utcnow()
        db.flush()

        record = MergeRecord(
            entity_type="contact",
            master_id=master.id,
            merged_ids=list(cleaned_ids),
            reason=f"Contact merge by {actor}",
            snapshot={
                "entity_type": "contact",
                "master_before": master_before,
                "master_after": model_to_dict(master),
                "duplicates_before": duplicates_before,
                "field_changes": to_jsonable(changes),
                "moved": moved,
            },
            created_by=actor,
        )
        db.add(record)
        db.flush()

        for duplicate, before in zip(duplicates, duplicates_before):
            record_audit(
                db,
                entity_type="contact",
                entity_id=duplicate.id,
                action="merge",
                before=before,
                after={
                    "merged_into_id": master.id,
                    "status": duplicate.status,
                    "deleted_at": (
                        duplicate.deleted_at.isoformat() if duplicate.deleted_at else None
                    ),
                },
                actor=actor,
                note=f"Merged into contact #{master.id}",
            )
        record_audit(
            db,
            entity_type="contact",
            entity_id=master.id,
            action="merge",
            before=master_before,
            after=model_to_dict(master),
            actor=actor,
            note=f"Merged {len(cleaned_ids)} duplicate contact(s)",
        )

        closed = _close_duplicate_reviews(
            db,
            kind="duplicate_contact",
            entity_type="contact",
            master_id=master.id,
            merged_ids=cleaned_ids,
            actor=actor,
            merge_record_id=record.id,
        )
        if closed == 0:
            _record_merge_review(
                db,
                kind="duplicate_contact",
                entity_type="contact",
                master_id=master.id,
                merged_ids=cleaned_ids,
                merge_record_id=record.id,
                title=f"Merged {len(cleaned_ids)} duplicate contact(s)",
                actor=actor,
            )
        db.flush()

    return record
