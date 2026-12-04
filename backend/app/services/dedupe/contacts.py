"""Contact duplicate detection (phone-first, then fuzzy identity matching)."""

from __future__ import annotations

import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Contact
from app.services.dedupe.fingerprints import fingerprint_contact
from app.utils.text import normalize_name, similarity

_DIGITS_RE = re.compile(r"\D+")

#: Weight split for the fuzzy (non-phone) contact score.
NAME_WEIGHT = 0.75
COMPANY_WEIGHT = 0.10
ROLES_WEIGHT = 0.08
EMAIL_WEIGHT = 0.07

_MAX_CANDIDATES = 200


def _digits(value: str | None) -> str:
    if not value:
        return ""
    digits = _DIGITS_RE.sub("", str(value))
    if len(digits) > 10:
        digits = digits[-10:]
    return digits


def _phone_identity(contact: Contact) -> str:
    """Normalised phone identity usable even when only ``phone_raw`` is set."""
    if contact.phone_e164:
        return _digits(contact.phone_e164)
    return _digits(contact.phone_raw)


def _roles_set(contact: Contact) -> set[str]:
    return {str(role).strip().lower() for role in (contact.roles or []) if role}


def score_contact_pair(one: Contact, other: Contact) -> tuple[float, list[str]]:
    """Score how likely two contact rows are the same person / business."""
    reasons: list[str] = []
    phone = _phone_identity(one)
    if phone and phone == _phone_identity(other):
        return 1.0, [f"Same phone number ({one.phone_e164 or one.phone_raw})"]

    score = 0.0
    name_similarity = similarity(one.name, other.name)
    if name_similarity > 0.25:
        score += NAME_WEIGHT * name_similarity
        reasons.append(f"Similar name ({name_similarity:.0%})")

    company_a, company_b = normalize_name(one.company), normalize_name(other.company)
    if company_a and company_a == company_b:
        score += COMPANY_WEIGHT
        reasons.append(f"Same company ({one.company})")

    shared_roles = _roles_set(one) & _roles_set(other)
    if shared_roles:
        score += ROLES_WEIGHT
        reasons.append(f"Shared roles: {', '.join(sorted(shared_roles))}")

    if one.email and other.email and one.email.strip().lower() == other.email.strip().lower():
        score += EMAIL_WEIGHT
        reasons.append(f"Same email ({one.email})")

    if one.whatsapp_id and one.whatsapp_id == other.whatsapp_id:
        score += 0.10
        reasons.append("Same WhatsApp id")

    return round(max(0.0, min(1.0, score)), 3), reasons


def _base_contact_query(contact: Contact):
    return select(Contact).where(
        Contact.id != contact.id,
        Contact.deleted_at.is_(None),
        Contact.merged_into_id.is_(None),
        Contact.status != "merged",
    )


def _blocked_candidates(db: Session, contact: Contact) -> list[Contact]:
    base = _base_contact_query(contact)
    conditions = []
    if contact.phone_e164:
        conditions.append(Contact.phone_e164 == contact.phone_e164)
    if contact.phone_raw:
        conditions.append(Contact.phone_raw == contact.phone_raw)
    if contact.whatsapp_id:
        conditions.append(Contact.whatsapp_id == contact.whatsapp_id)
    name_norm = normalize_name(contact.name)
    if name_norm:
        first = name_norm.split()[0]
        conditions.append(Contact.name_norm == name_norm)
        if len(first) >= 3:
            conditions.append(Contact.name_norm.like(f"{first}%"))
            conditions.append(func.lower(Contact.name).like(f"{first}%"))
    if contact.company:
        conditions.append(func.lower(Contact.company) == contact.company.strip().lower())
    if contact.email:
        conditions.append(func.lower(Contact.email) == contact.email.strip().lower())

    candidates: list[Contact] = []
    if conditions:
        candidates = list(
            db.execute(base.where(or_(*conditions)).limit(_MAX_CANDIDATES)).scalars().all()
        )
    if not candidates and (name_norm or _phone_identity(contact)):
        # Blocking was too tight (e.g. only a raw phone number was captured):
        # fall back to a bounded fuzzy scan so the review queue is not missed.
        candidates = list(
            db.execute(base.order_by(Contact.id).limit(_MAX_CANDIDATES)).scalars().all()
        )
    return candidates


def find_contact_duplicates(
    db: Session,
    contact: Contact,
    threshold: float = 0.85,
    *,
    limit: int = 10,
) -> list[tuple[Contact, float, list[str]]]:
    """Return likely duplicate contacts sorted by descending score.

    An exact phone match is always returned with score ``1.0`` ("definite
    duplicate").  Merged / deleted contacts are excluded.
    """
    if contact is None or contact.id is None:
        return []
    if contact.deleted_at is not None or contact.merged_into_id is not None:
        return []
    threshold = max(0.0, min(1.0, float(threshold or 0.0)))
    limit = max(1, int(limit or 10))

    if not contact.dedupe_fingerprint:
        contact.dedupe_fingerprint = fingerprint_contact(contact)
        db.flush()

    scored: list[tuple[Contact, float, list[str]]] = []
    for candidate in _blocked_candidates(db, contact):
        if candidate.deleted_at is not None or candidate.merged_into_id is not None:
            continue
        score, reasons = score_contact_pair(contact, candidate)
        if score >= threshold:
            scored.append((candidate, score, reasons))

    scored.sort(key=lambda item: (-item[1], item[0].id))
    return scored[:limit]
