"""Buyer/tenant requirement endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import String, cast, func, or_, select

from app.deps import DbSession, Paging
from app.models import Contact, Match, Property, Requirement
from app.schemas.common import OkResponse, Page
from app.schemas.property import PropertyMini
from app.schemas.requirement import (
    MatchRead,
    RequirementCreate,
    RequirementRead,
    RequirementUpdate,
)
from app.services import catalog
from app.utils.crud import apply_sort, paginate
from app.utils.time import utcnow

router = APIRouter(prefix="/requirements", tags=["Requirements"])

SORTABLE = {
    "created_at": Requirement.created_at,
    "updated_at": Requirement.updated_at,
    "budget_max": Requirement.budget_max,
    "budget_min": Requirement.budget_min,
    "urgency": Requirement.urgency,
    "status": Requirement.status,
}


def _serialize(db: DbSession, requirements: list[Requirement]) -> list[RequirementRead]:
    if not requirements:
        return []
    ids = [req.id for req in requirements]
    contact_ids = {req.contact_id for req in requirements if req.contact_id}
    contacts: dict[int, Contact] = {}
    if contact_ids:
        contacts = {c.id: c for c in db.execute(select(Contact).where(Contact.id.in_(contact_ids))).scalars().all()}
    counts = {
        row[0]: int(row[1])
        for row in db.execute(
            select(Match.requirement_id, func.count(Match.id))
            .where(Match.requirement_id.in_(ids))
            .group_by(Match.requirement_id)
        ).all()
    }
    best = {
        row[0]: float(row[1])
        for row in db.execute(
            select(Match.requirement_id, func.max(Match.score))
            .where(Match.requirement_id.in_(ids))
            .group_by(Match.requirement_id)
        ).all()
    }
    out: list[RequirementRead] = []
    for req in requirements:
        item = RequirementRead.model_validate(req)
        contact = contacts.get(req.contact_id or 0)
        item.contact_name = catalog.contact_display_name(contact) if contact else None
        item.contact_phone = contact.phone_e164 if contact else None
        item.match_count = counts.get(req.id, 0)
        item.best_match_score = best.get(req.id)
        out.append(item)
    return out


@router.get("", response_model=Page[RequirementRead])
def list_requirements(
    db: DbSession,
    paging: Paging,
    q: str | None = Query(None),
    intent: str | None = Query(None),
    status: str | None = Query(None),
    locality: str | None = Query(None),
    property_type: str | None = Query(None),
    min_budget: int | None = Query(None, ge=0),
    max_budget: int | None = Query(None, ge=0),
    contact_id: int | None = Query(None),
    sort: str = Query("-created_at"),
):
    stmt = select(Requirement).where(Requirement.deleted_at.is_(None))
    if intent:
        stmt = stmt.where(Requirement.intent == intent)
    if status:
        stmt = stmt.where(Requirement.status == status)
    if contact_id is not None:
        stmt = stmt.where(
            or_(Requirement.contact_id == contact_id, Requirement.source_contact_id == contact_id)
        )
    if min_budget is not None:
        stmt = stmt.where(Requirement.budget_max >= min_budget)
    if max_budget is not None:
        stmt = stmt.where(Requirement.budget_min <= max_budget)
    if locality:
        stmt = stmt.where(cast(Requirement.localities, String).ilike(f"%{locality.strip()}%"))
    if property_type:
        stmt = stmt.where(cast(Requirement.property_types, String).ilike(f"%{property_type.strip()}%"))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Requirement.notes.ilike(like),
                Requirement.floor_preference.ilike(like),
                cast(Requirement.localities, String).ilike(like),
                cast(Requirement.property_types, String).ilike(like),
            )
        )
    stmt = apply_sort(stmt, sort, SORTABLE)
    requirements, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    return Page[RequirementRead](
        items=_serialize(db, requirements),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.get("/options")
def requirement_options(db: DbSession) -> dict[str, Any]:
    return {
        "intents": ["buy", "rent"],
        "statuses": ["new", "matching", "shared", "converted", "closed", "on_hold"],
        "urgencies": ["immediate", "one_to_three_months", "three_to_six_months", "flexible"],
        "purposes": ["self_use", "investment", "both"],
        "property_types": ["flat", "rowhouse", "villa", "bungalow", "plot", "land", "shop", "office"],
        "bhk": [1, 1.5, 2, 2.5, 3, 3.5, 4, 5],
    }


@router.post("", response_model=RequirementRead, status_code=201)
def create_requirement(payload: RequirementCreate, db: DbSession) -> RequirementRead:
    data = payload.model_dump(exclude_unset=True)
    req = catalog.create_requirement(
        db,
        data,
        source_channel=data.get("source_channel") or "manual",
        source_contact_id=data.get("contact_id"),
    )
    return _serialize(db, [req])[0]


@router.get("/{requirement_id}", response_model=RequirementRead)
def get_requirement(requirement_id: int, db: DbSession) -> RequirementRead:
    req = catalog.get_requirement_or_404(db, requirement_id)
    return _serialize(db, [req])[0]


@router.patch("/{requirement_id}", response_model=RequirementRead)
def update_requirement(requirement_id: int, payload: RequirementUpdate, db: DbSession) -> RequirementRead:
    req = catalog.get_requirement_or_404(db, requirement_id)
    data = payload.model_dump(exclude_unset=True)
    updated = catalog.update_requirement(db, req, data)
    return _serialize(db, [updated])[0]


@router.delete("/{requirement_id}", response_model=OkResponse)
def delete_requirement(requirement_id: int, db: DbSession) -> OkResponse:
    req = catalog.get_requirement_or_404(db, requirement_id)
    req.deleted_at = utcnow()
    req.status = "closed"
    db.flush()
    return OkResponse(message="Requirement closed")


@router.get("/{requirement_id}/matches", response_model=list[MatchRead])
def requirement_matches(requirement_id: int, db: DbSession, limit: int = Query(10, ge=1, le=50)) -> list[MatchRead]:
    req = catalog.get_requirement_or_404(db, requirement_id)
    try:
        from app.services import matching

        rows = matching.match_requirement(db, req, limit=limit)
    except Exception:  # pragma: no cover - module optional at boot
        rows = (
            db.execute(
                select(Match)
                .where(Match.requirement_id == req.id)
                .order_by(Match.score.desc())
                .limit(limit)
            )
            .scalars()
            .all()
        )
    property_ids = {match.property_id for match in rows}
    properties: dict[int, Property] = {}
    if property_ids:
        properties = {
            p.id: p for p in db.execute(select(Property).where(Property.id.in_(property_ids))).scalars().all()
        }
    out: list[MatchRead] = []
    for match in rows:
        item = MatchRead.model_validate(match)
        prop = properties.get(match.property_id)
        if prop:
            item.property = PropertyMini.model_validate(prop)
        out.append(item)
    return out


@router.post("/{requirement_id}/refresh-matches", response_model=list[MatchRead])
def refresh_requirement_matches(requirement_id: int, db: DbSession) -> list[MatchRead]:
    req = catalog.get_requirement_or_404(db, requirement_id)
    try:
        from app.services import matching

        matching.match_requirement(db, req, limit=12)
    except Exception:  # pragma: no cover
        pass
    return requirement_matches(requirement_id, db, limit=12)
