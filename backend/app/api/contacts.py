"""Contact endpoints with timeline and merge support."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select

from app.deps import DbSession, Paging
from app.models import Call, Contact, Conversation, Property, Requirement
from app.schemas.common import Page
from app.schemas.contact import ContactCreate, ContactListItem, ContactMergeRequest, ContactRead, ContactUpdate
from app.services import catalog
from app.utils.crud import apply_sort, paginate
from app.utils.time import utcnow

router = APIRouter(prefix="/contacts", tags=["Contacts"])

SORTABLE = {
    "created_at": Contact.created_at,
    "updated_at": Contact.updated_at,
    "last_seen_at": Contact.last_seen_at,
    "name": Contact.name,
}


@router.get("", response_model=Page[ContactListItem])
def list_contacts(
    db: DbSession,
    paging: Paging,
    q: str | None = Query(None),
    role: str | None = Query(None),
    status: str | None = Query(None),
    sort: str = Query("-last_seen_at"),
):
    stmt = select(Contact).where(Contact.merged_into_id.is_(None))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Contact.name.ilike(like),
                Contact.phone_e164.ilike(like),
                Contact.phone_raw.ilike(like),
                Contact.company.ilike(like),
                Contact.email.ilike(like),
            )
        )
    if role:
        stmt = stmt.where(Contact.roles.contains([role]))
    if status:
        stmt = stmt.where(Contact.status == status)
    stmt = apply_sort(stmt, sort, SORTABLE)
    contacts, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    items: list[ContactListItem] = []
    if contacts:
        ids = [c.id for c in contacts]
        property_counts = {
            row[0]: int(row[1])
            for row in db.execute(
                select(Property.source_contact_id, func.count(Property.id))
                .where(Property.source_contact_id.in_(ids), Property.deleted_at.is_(None))
                .group_by(Property.source_contact_id)
            ).all()
        }
        requirement_counts = {
            row[0]: int(row[1])
            for row in db.execute(
                select(Requirement.contact_id, func.count(Requirement.id))
                .where(Requirement.contact_id.in_(ids), Requirement.deleted_at.is_(None))
                .group_by(Requirement.contact_id)
            ).all()
        }
        conversation_counts = {
            row[0]: int(row[1])
            for row in db.execute(
                select(Conversation.contact_id, func.count(Conversation.id))
                .where(Conversation.contact_id.in_(ids), Conversation.status == "open")
                .group_by(Conversation.contact_id)
            ).all()
        }
        for contact in contacts:
            item = ContactListItem.model_validate(contact)
            item.property_count = property_counts.get(contact.id, 0)
            item.requirement_count = requirement_counts.get(contact.id, 0)
            item.open_conversations = conversation_counts.get(contact.id, 0)
            items.append(item)
    return Page[ContactListItem](
        items=items, total=total, page=paging.page, page_size=paging.page_size, pages=pages
    )


@router.post("", response_model=ContactRead, status_code=201)
def create_contact(payload: ContactCreate, db: DbSession) -> ContactRead:
    data = payload.model_dump(exclude_unset=True)
    phone = data.get("phone_e164") or data.get("phone_raw")
    contact, _created = catalog.upsert_contact(
        db,
        phone=phone,
        name=data.get("name"),
        channel=data.get("source_channel") or "manual",
        roles=data.get("roles") or [],
    )
    for key in ("company", "email", "notes", "tags", "languages", "source_ref"):
        value = data.get(key)
        if value not in (None, [], ""):
            setattr(contact, key, value)
    if data.get("phone_raw") and not contact.phone_raw:
        contact.phone_raw = data["phone_raw"]
    db.flush()
    return ContactRead.model_validate(contact)


@router.post("/merge", response_model=dict)
def merge_contacts(payload: ContactMergeRequest, db: DbSession) -> dict:
    try:
        from app.services import dedupe

        record = dedupe.merge_contacts(db, payload.master_id, payload.merge_ids, actor="owner")
    except ImportError as exc:  # pragma: no cover
        raise catalog.NotFoundError("Contact merging is not available yet") from exc
    return {
        "master_id": record.master_id,
        "merged_ids": record.merged_ids,
        "merge_record_id": record.id,
        "message": "Contacts merged",
    }


@router.get("/{contact_id}", response_model=dict)
def get_contact(contact_id: int, db: DbSession) -> dict[str, Any]:
    contact = catalog.get_contact_or_404(db, contact_id)
    properties = (
        db.execute(
            select(Property)
            .where(Property.source_contact_id == contact.id, Property.deleted_at.is_(None))
            .order_by(Property.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    requirements = (
        db.execute(
            select(Requirement)
            .where(Requirement.contact_id == contact.id, Requirement.deleted_at.is_(None))
            .order_by(Requirement.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    conversations = (
        db.execute(
            select(Conversation)
            .where(Conversation.contact_id == contact.id)
            .order_by(Conversation.last_message_at.desc().nullslast())
            .limit(20)
        )
        .scalars()
        .all()
    )
    calls = (
        db.execute(
            select(Call).where(Call.contact_id == contact.id).order_by(Call.started_at.desc().nullslast()).limit(20)
        )
        .scalars()
        .all()
    )
    return {
        "contact": ContactRead.model_validate(contact).model_dump(),
        "properties": [
            {
                "id": p.id,
                "code": p.code,
                "title": p.title,
                "transaction_type": p.transaction_type,
                "property_type": p.property_type,
                "locality": p.locality,
                "price_inr": p.price_inr,
                "status": p.status,
            }
            for p in properties
        ],
        "requirements": [
            {
                "id": r.id,
                "intent": r.intent,
                "localities": r.localities,
                "budget_min": r.budget_min,
                "budget_max": r.budget_max,
                "bhk": r.bhk,
                "status": r.status,
            }
            for r in requirements
        ],
        "conversations": [
            {
                "id": c.id,
                "channel": c.channel,
                "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
                "last_message_preview": c.last_message_preview,
                "unread_count": c.unread_count,
            }
            for c in conversations
        ],
        "calls": [
            {
                "id": call.id,
                "direction": call.direction,
                "outcome": call.outcome,
                "started_at": call.started_at.isoformat() if call.started_at else None,
                "duration_sec": call.duration_sec,
                "summary": call.summary,
            }
            for call in calls
        ],
        "stats": {
            "property_count": len(properties),
            "requirement_count": len(requirements),
            "conversation_count": len(conversations),
            "call_count": len(calls),
        },
    }


@router.patch("/{contact_id}", response_model=ContactRead)
def update_contact(contact_id: int, payload: ContactUpdate, db: DbSession) -> ContactRead:
    contact = catalog.get_contact_or_404(db, contact_id)
    data = payload.model_dump(exclude_unset=True)
    if "phone_e164" in data and data["phone_e164"]:
        normalized = catalog.normalize_phone(data["phone_e164"])
        if normalized and normalized != contact.phone_e164:
            existing = db.execute(select(Contact).where(Contact.phone_e164 == normalized)).scalar_one_or_none()
            if existing and existing.id != contact.id:
                raise catalog.ConflictError("Another contact already has this phone number")
            contact.phone_e164 = normalized
    for key in ("name", "company", "email", "notes", "status"):
        if key in data:
            setattr(contact, key, data[key])
    if "name" in data:
        contact.name_norm = catalog.normalize_name(data["name"])
    for list_key in ("roles", "languages", "tags"):
        if list_key in data and data[list_key] is not None:
            setattr(contact, list_key, data[list_key])
    contact.quality_score = catalog.compute_quality_score(
        "contact", {"phone_e164": contact.phone_e164, "name": contact.name, "roles": contact.roles}
    )
    contact.updated_at = utcnow()
    db.flush()
    return ContactRead.model_validate(contact)


@router.delete("/{contact_id}", response_model=dict)
def delete_contact(contact_id: int, db: DbSession) -> dict[str, Any]:
    contact = catalog.get_contact_or_404(db, contact_id)
    contact.status = "inactive"
    contact.deleted_at = utcnow()
    db.flush()
    return {"ok": True, "message": "Contact archived"}


@router.get("/{contact_id}/timeline", response_model=list[dict])
def contact_timeline(contact_id: int, db: DbSession, limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    contact = catalog.get_contact_or_404(db, contact_id)
    from app.models import Message

    messages = (
        db.execute(
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.contact_id == contact.id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    calls = (
        db.execute(select(Call).where(Call.contact_id == contact.id).order_by(Call.started_at.desc().nullslast()).limit(limit))
        .scalars()
        .all()
    )
    events: list[dict] = []
    for message in messages:
        events.append(
            {
                "kind": message.kind,
                "title": (message.body or message.transcript or f"[{message.kind}]")[:160],
                "subtitle": f"{message.direction} · {message.status}",
                "timestamp": (message.received_at or message.created_at).isoformat()
                if (message.received_at or message.created_at)
                else None,
                "ref_type": "message",
                "ref_id": message.id,
                "badge": message.intent,
            }
        )
    for call in calls:
        events.append(
            {
                "kind": "call",
                "title": call.summary or f"{call.direction} call · {call.duration_sec or 0}s",
                "subtitle": f"{call.status} · {call.outcome or 'no outcome'}",
                "timestamp": call.started_at.isoformat() if call.started_at else None,
                "ref_type": "call",
                "ref_id": call.id,
                "badge": call.outcome,
            }
        )
    events.sort(key=lambda item: item["timestamp"] or "", reverse=True)
    return events[:limit]
