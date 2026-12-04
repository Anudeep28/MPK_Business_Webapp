"""Property CRUD, media, verification and export endpoints."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.media import public_url, save_upload
from app.deps import DbSession, Paging
from app.errors import NotFoundError
from app.models import Contact, Match, Property, PropertyMedia, Requirement
from app.models.enums import (
    PROPERTY_STATUS_VALUES,
    PROPERTY_TYPE_LABELS,
    PROPERTY_TYPE_VALUES,
    TRANSACTION_VALUES,
)
from app.schemas.common import OkResponse, Page
from app.schemas.property import (
    PropertyCreate,
    PropertyDetail,
    PropertyListItem,
    PropertyMediaRead,
    PropertyMini,
    PropertyRead,
    PropertyUpdate,
)
from app.services import catalog, settings_store
from app.services.audit import record_audit
from app.utils.crud import apply_sort, paginate
from app.utils.time import utcnow

router = APIRouter(prefix="/properties", tags=["Properties"])

SORTABLE = {
    "created_at": Property.created_at,
    "updated_at": Property.updated_at,
    "price_inr": Property.price_inr,
    "area_sqft": Property.area_sqft,
    "locality": Property.locality,
    "property_type": Property.property_type,
    "status": Property.status,
    "quality_score": Property.quality_score,
}

AMENITY_SUGGESTIONS = [
    "Lift",
    "Parking",
    "Swimming Pool",
    "Gym",
    "24x7 Security",
    "CCTV",
    "Power Backup",
    "Garden",
    "Clubhouse",
    "Children's Park",
    "Play Area",
    "24x7 Water",
    "Piped Gas",
    "Vaastu Compliant",
    "Modular Kitchen",
    "Servant Room",
    "Terrace",
    "Balcony",
]


class VerifyRequest(BaseModel):
    verified: bool = True
    note: str | None = None


def _base_query():
    return select(Property).where(Property.deleted_at.is_(None))


def _apply_filters(stmt, *, q, transaction_type, property_type, status, locality, min_price, max_price,
                   min_area, max_area, bhk, source_contact_id, verified):
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Property.title.ilike(like),
                Property.description.ilike(like),
                Property.locality.ilike(like),
                Property.address.ilike(like),
                Property.code.ilike(like),
                Property.rera_id.ilike(like),
                Property.survey_number.ilike(like),
                Property.cts_number.ilike(like),
            )
        )
    if transaction_type:
        stmt = stmt.where(Property.transaction_type == transaction_type)
    if property_type:
        stmt = stmt.where(Property.property_type == property_type)
    if status:
        stmt = stmt.where(Property.status == status)
    if locality:
        stmt = stmt.where(Property.locality_norm.like(f"%{locality.strip().lower()}%"))
    if min_price is not None:
        stmt = stmt.where(Property.price_inr >= min_price)
    if max_price is not None:
        stmt = stmt.where(Property.price_inr <= max_price)
    if min_area is not None:
        stmt = stmt.where(Property.area_sqft >= min_area)
    if max_area is not None:
        stmt = stmt.where(Property.area_sqft <= max_area)
    if bhk is not None:
        stmt = stmt.where(Property.bhk == bhk)
    if source_contact_id is not None:
        stmt = stmt.where(Property.source_contact_id == source_contact_id)
    if verified is not None:
        stmt = stmt.where(Property.verified.is_(verified))
    return stmt


def _serialize_items(db: Session, props: list[Property]) -> list[PropertyListItem]:
    if not props:
        return []
    ids = [p.id for p in props]
    contact_ids = {p.source_contact_id for p in props if p.source_contact_id}
    names: dict[int, str] = {}
    if contact_ids:
        rows = db.execute(select(Contact.id, Contact.name, Contact.phone_e164).where(Contact.id.in_(contact_ids))).all()
        names = {row[0]: (row[1] or row[2] or f"Contact #{row[0]}") for row in rows}
    match_counts: dict[int, int] = {}
    rows = db.execute(
        select(Match.property_id, func.count(Match.id)).where(Match.property_id.in_(ids)).group_by(Match.property_id)
    ).all()
    match_counts = {row[0]: int(row[1]) for row in rows}
    items: list[PropertyListItem] = []
    for prop in props:
        item = PropertyListItem.model_validate(prop)
        item.source_contact_name = names.get(prop.source_contact_id or 0)
        item.photo_count = len(prop.photos or [])
        item.match_count = match_counts.get(prop.id, 0)
        items.append(item)
    return items


@router.get("", response_model=Page[PropertyListItem])
def list_properties(
    db: DbSession,
    paging: Paging,
    q: str | None = Query(None, description="Search title, locality, address, code"),
    transaction_type: str | None = Query(None),
    property_type: str | None = Query(None),
    status: str | None = Query(None),
    locality: str | None = Query(None),
    min_price: int | None = Query(None, ge=0),
    max_price: int | None = Query(None, ge=0),
    min_area: float | None = Query(None, ge=0),
    max_area: float | None = Query(None, ge=0),
    bhk: float | None = Query(None, ge=0),
    source_contact_id: int | None = Query(None),
    verified: bool | None = Query(None),
    sort: str = Query("-created_at"),
):
    stmt = _apply_filters(
        _base_query(),
        q=q,
        transaction_type=transaction_type,
        property_type=property_type,
        status=status,
        locality=locality,
        min_price=min_price,
        max_price=max_price,
        min_area=min_area,
        max_area=max_area,
        bhk=bhk,
        source_contact_id=source_contact_id,
        verified=verified,
    )
    stmt = apply_sort(stmt, sort, SORTABLE)
    props, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[PropertyListItem](
        items=_serialize_items(db, props),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.get("/options")
def property_options(db: DbSession) -> dict[str, Any]:
    from app.models import Locality

    localities = db.execute(select(Locality.name).where(Locality.is_active.is_(True)).order_by(Locality.name)).scalars().all()
    return {
        "transaction_types": list(TRANSACTION_VALUES),
        "property_types": [{"value": value, "label": PROPERTY_TYPE_LABELS.get(value, value)} for value in PROPERTY_TYPE_VALUES],
        "statuses": list(PROPERTY_STATUS_VALUES),
        "localities": localities,
        "amenities": AMENITY_SUGGESTIONS,
        "furnishing": ["unfurnished", "semi_furnished", "furnished"],
        "availability": ["ready", "under_construction", "available_now", "from_date"],
        "sort_options": list(SORTABLE),
        "city": settings_store.get_str(db, "business_city", "Pune"),
    }


@router.get("/export")
def export_properties(
    db: DbSession,
    q: str | None = Query(None),
    transaction_type: str | None = Query(None),
    property_type: str | None = Query(None),
    status: str | None = Query(None),
    locality: str | None = Query(None),
    min_price: int | None = Query(None, ge=0),
    max_price: int | None = Query(None, ge=0),
):
    stmt = _apply_filters(
        _base_query(),
        q=q,
        transaction_type=transaction_type,
        property_type=property_type,
        status=status,
        locality=locality,
        min_price=min_price,
        max_price=max_price,
        min_area=None,
        max_area=None,
        bhk=None,
        source_contact_id=None,
        verified=None,
    ).order_by(Property.id.desc())
    props = list(db.execute(stmt).scalars().all())
    contact_ids = {p.source_contact_id for p in props if p.source_contact_id}
    contacts = {}
    if contact_ids:
        contacts = {
            c.id: c for c in db.execute(select(Contact).where(Contact.id.in_(contact_ids))).scalars().all()
        }
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "code", "title", "transaction_type", "property_type", "status", "locality", "pincode",
            "area_sqft", "area_input", "bhk", "bathrooms", "floor", "furnishing", "price_inr",
            "price_per_sqft", "deposit_inr", "maintenance_inr", "rera_id", "survey_number",
            "source_contact", "source_phone", "confidence", "quality_score", "created_at",
        ]
    )
    for prop in props:
        contact = contacts.get(prop.source_contact_id or 0)
        writer.writerow(
            [
                prop.code or f"MPK-P-{prop.id:05d}",
                prop.title or "",
                prop.transaction_type,
                prop.property_type,
                prop.status,
                prop.locality or "",
                prop.pincode or "",
                prop.area_sqft or "",
                f"{prop.area_input_value or ''} {prop.area_input_unit or ''}".strip(),
                prop.bhk or "",
                prop.bathrooms or "",
                prop.floor_text or prop.floor_no or "",
                prop.furnishing or "",
                prop.price_inr or "",
                prop.price_per_sqft or "",
                prop.deposit_inr or "",
                prop.maintenance_inr or "",
                prop.rera_id or "",
                prop.survey_number or "",
                (contact.name if contact else "") or "",
                (contact.phone_e164 if contact else "") or "",
                prop.confidence or "",
                prop.quality_score or "",
                prop.created_at.isoformat() if prop.created_at else "",
            ]
        )
    buffer.seek(0)
    filename = f"mpk-properties-{datetime.now().strftime('%Y%m%d-%H%M')}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"content-disposition": f'attachment; filename="{filename}"'},
    )


@router.post("", response_model=PropertyRead, status_code=201)
def create_property(payload: PropertyCreate, db: DbSession) -> PropertyRead:
    data = payload.model_dump(exclude_unset=True)
    prop = catalog.create_property(
        db,
        data,
        source_channel=data.get("source_channel") or "manual",
        source_contact_id=data.get("source_contact_id"),
        actor="owner",
    )
    return PropertyRead.model_validate(prop)


@router.get("/{property_id}", response_model=PropertyDetail)
def get_property(property_id: int, db: DbSession) -> PropertyDetail:
    prop = catalog.get_property_or_404(db, property_id)
    detail = PropertyDetail.model_validate(prop)
    media = db.execute(select(PropertyMedia).where(PropertyMedia.property_id == prop.id)).scalars().all()
    detail.media = [PropertyMediaRead.model_validate(item) for item in media]
    if prop.source_contact_id:
        contact = db.get(Contact, prop.source_contact_id)
        detail.source_contact_name = catalog.contact_display_name(contact) if contact else None
    try:
        from app.services import dedupe

        candidates = dedupe.find_property_duplicates(db, prop, limit=5)
        detail.duplicate_candidates = [
            PropertyMini.model_validate(candidate) for candidate, _score, _reasons in candidates
        ]
    except Exception:  # pragma: no cover - dedupe module optional at boot
        detail.duplicate_candidates = []
    try:
        from app.services import integrity

        detail.issues = [
            finding.message if hasattr(finding, "message") else str(finding)
            for finding in integrity.check_property(db, prop)
        ]
    except Exception:  # pragma: no cover
        detail.issues = []
    return detail


@router.patch("/{property_id}", response_model=PropertyRead)
def update_property(property_id: int, payload: PropertyUpdate, db: DbSession) -> PropertyRead:
    prop = catalog.get_property_or_404(db, property_id)
    data = payload.model_dump(exclude_unset=True)
    note = data.pop("status_note", None)
    updated = catalog.update_property(db, prop, data, actor="owner")
    if note:
        record_audit(
            db, entity_type="property", entity_id=prop.id, action="status_note", actor="owner", note=note
        )
    return PropertyRead.model_validate(updated)


@router.delete("/{property_id}", response_model=OkResponse)
def delete_property(property_id: int, db: DbSession) -> OkResponse:
    prop = catalog.get_property_or_404(db, property_id)
    catalog.delete_property(db, prop, actor="owner")
    return OkResponse(message="Property archived")


@router.post("/{property_id}/verify", response_model=PropertyRead)
def verify_property(property_id: int, payload: VerifyRequest, db: DbSession) -> PropertyRead:
    prop = catalog.get_property_or_404(db, property_id)
    before = {"verified": prop.verified, "verification_notes": prop.verification_notes}
    prop.verified = payload.verified
    prop.verification_notes = payload.note
    db.flush()
    record_audit(
        db,
        entity_type="property",
        entity_id=prop.id,
        action="verify" if payload.verified else "unverify",
        before=before,
        after={"verified": prop.verified, "verification_notes": prop.verification_notes},
        note=payload.note,
    )
    return PropertyRead.model_validate(prop)


@router.get("/{property_id}/media", response_model=list[PropertyMediaRead])
def list_media(property_id: int, db: DbSession) -> list[PropertyMediaRead]:
    catalog.get_property_or_404(db, property_id)
    media = db.execute(select(PropertyMedia).where(PropertyMedia.property_id == property_id)).scalars().all()
    return [PropertyMediaRead.model_validate(item) for item in media]


@router.post("/{property_id}/media", response_model=PropertyMediaRead, status_code=201)
def upload_media(property_id: int, db: DbSession, file: UploadFile = File(...)) -> PropertyMediaRead:
    prop = catalog.get_property_or_404(db, property_id)
    path, mime, size = save_upload(file, subdir=f"properties/{prop.id}")
    media = PropertyMedia(
        property_id=prop.id,
        kind="photo" if (mime or "").startswith("image/") else "document",
        path=path,
        original_name=file.filename,
        mime_type=mime,
        size_bytes=size,
    )
    db.add(media)
    photos = list(prop.photos or [])
    photo_entry = {"url": public_url(path), "caption": file.filename or ""}
    photos.append(photo_entry)
    prop.photos = photos[:30]
    db.flush()
    record_audit(db, entity_type="property", entity_id=prop.id, action="media_added", note=file.filename)
    return PropertyMediaRead.model_validate(media)


@router.get("/{property_id}/matches", response_model=list[dict])
def property_matches(property_id: int, db: DbSession, limit: int = Query(10, ge=1, le=50)) -> list[dict]:
    catalog.get_property_or_404(db, property_id)
    try:
        from app.services import matching

        matches = matching.match_property(db, db.get(Property, property_id), limit=limit)
    except Exception:  # pragma: no cover
        matches = []
    out: list[dict] = []
    for match in matches:
        requirement = db.get(Requirement, match.requirement_id)
        out.append(
            {
                "id": match.id,
                "property_id": match.property_id,
                "requirement_id": match.requirement_id,
                "score": match.score,
                "reasons": match.reasons,
                "status": match.status,
                "requirement": {
                    "id": requirement.id,
                    "intent": requirement.intent,
                    "localities": requirement.localities,
                    "budget_min": requirement.budget_min,
                    "budget_max": requirement.budget_max,
                    "bhk": requirement.bhk,
                    "contact_id": requirement.contact_id,
                }
                if requirement
                else None,
            }
        )
    return out


@router.get("/{property_id}/duplicates", response_model=list[dict])
def property_duplicates(property_id: int, db: DbSession) -> list[dict]:
    prop = catalog.get_property_or_404(db, property_id)
    try:
        from app.services import dedupe

        candidates = dedupe.find_property_duplicates(db, prop, limit=10)
    except Exception:  # pragma: no cover
        return []
    return [
        {"property": PropertyMini.model_validate(candidate).model_dump(), "score": score, "reasons": reasons}
        for candidate, score, reasons in candidates
    ]


class MergeRequest(BaseModel):
    master_id: int
    merge_ids: list[int]
    note: str | None = None
    field_choices: dict[str, Any] | None = None


@router.post("/merge", response_model=dict)
def merge_properties(payload: MergeRequest, db: DbSession) -> dict:
    try:
        from app.services import dedupe

        record = dedupe.merge_properties(
            db,
            payload.master_id,
            payload.merge_ids,
            field_choices=payload.field_choices,
            actor="owner",
            reason=payload.note,
        )
    except ImportError as exc:  # pragma: no cover
        raise NotFoundError("Duplicate merging is not available yet") from exc
    return {
        "master_id": record.master_id,
        "merged_ids": record.merged_ids,
        "merge_record_id": record.id,
        "message": "Properties merged",
    }
