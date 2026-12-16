"""Deterministic demo data for MPK Property Desk (Pune).

:mod:`app.services.bootstrap` seeds the locality gazetteer on every first run and
then, when the database is still empty and ``MPK_SEED_DEMO_DATA`` is true, calls
:func:`seed_demo_data` once.  After that the owner opens a working business:
real-looking Pune listings, buyers and tenants, WhatsApp threads, phone calls,
matches, a populated review queue and one data-quality run.

Design constraints:

* **Deterministic** - fixed lists, fixed index-based timestamps anchored to
  "now" and band-derived prices from the locality gazetteer.  Running the seed
  twice never changes the data set (the public function is guarded by
  :func:`database_is_empty`).
* **Internally consistent** - prices are derived from ``Locality.ppsf_min/max``
  so the integrity engine mostly agrees, foreign keys always point at real rows
  and every display-only media field is left empty instead of 404-ing the UI.
* **Isolated** - all writes happen inside a SAVEPOINT: a failure rolls the whole
  demo set back, so a half-seeded database can never be committed.
* **Optional-module friendly** - dedupe / integrity / matching are used when
  importable and otherwise replaced with equivalent direct model inserts, so
  the seed also works while those modules are still being built.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AiUsage,
    AppSetting,
    Call,
    Contact,
    Conversation,
    DataQualityRun,
    Extraction,
    Locality,
    Match,
    Message,
    Property,
    ReplyDraft,
    Requirement,
    ReviewItem,
    Task,
)
from app.models.enums import (
    Availability,
    CallOutcome,
    CallStatus,
    Channels,
    ConversationStatus,
    Directions,
    ExtractionKinds,
    ExtractionStatus,
    Furnishing,
    MatchStatus,
    MessageKinds,
    MessageStatus,
    OwnershipType,
    PropertyStatus,
    PropertyTypes,
    Purpose,
    ReplyStatus,
    RequirementIntent,
    RequirementStatus,
    ReviewKinds,
    ReviewStatus,
    Roles,
    Severities,
    TaskStatus,
    TransactionTypes,
    Urgency,
)
from app.services import catalog, settings_store
from app.utils.text import normalize_name, truncate
from app.utils.time import LOCAL_TZ, local_now, utcnow

logger = logging.getLogger(__name__)

#: Bumped whenever the data set changes so a future migration can detect it.
DEMO_DATASET_VERSION = 1

#: Used only if a locality is missing from the gazetteer (should never happen).
_FALLBACK_PPSF = (11_000.0, 16_000.0)

#: Owner identity stored in the settings table by the seed.
OWNER_NAME = "Praveen Kulkarni"
OWNER_PHONE = "+919822011223"
BUSINESS_NAME = "MPK Realty"
BUSINESS_TAGLINE = "Property consultants · Pune"

BUILDINGS: tuple[str, ...] = (
    "Sai Residency",
    "Shree Ganesh Heights",
    "Vanaz Corner",
    "Amit Astoria",
    "Rohan Mithila",
    "Kumar Prerana",
    "Pristine Grandeur",
    "Gera's Island",
    "Nyati Elan",
    "Kolte Patil Life Republic",
    "Sobha Habitech",
    "Majestique Towers",
    "Cerebrum IT Park",
    "Business Bay",
)

LANDMARKS: dict[str, tuple[str, ...]] = {
    "Baner": ("near Balewadi High Street", "off Baner Road"),
    "Balewadi": ("near Balewadi Sports Complex", "walking distance to Balewadi High Street"),
    "Wakad": ("near Wakad Bridge", "close to Dange Chowk"),
    "Hinjawadi": ("near Hinjawadi Phase 1 IT Park", "off the Wakad-Hinjawadi road"),
    "Kothrud": ("near Kothrud Depot", "5 minutes from Vanaz Metro station", "off Paud Road"),
    "Aundh": ("near Aundh Gaon", "close to Bremen Chowk"),
    "Pashan": ("near Pashan Lake", "off the Sus-Pashan road"),
    "Bavdhan": ("off the NDA-Pashan road", "near Chandani Chowk"),
    "Kharadi": ("near EON IT Park", "off Kharadi Bypass", "near World Trade Center"),
    "Viman Nagar": ("near Phoenix Marketcity", "off Nagar Road"),
    "Katraj": ("near Katraj Chowk", "off the Pune-Satara road"),
    "Wagholi": ("off Nagar Road", "near Wagholi Bypass"),
    "Undri": ("off Undri Road", "near Corinthians Club"),
    "Moshi": ("near Moshi Pradhikaran", "off the Alandi-Moshi road"),
    "Ravet": ("near Ravet Bridge", "off the Aundh-Ravet road"),
    "Mulshi": ("off Mulshi Road", "near Mulshi Lake"),
    "Deccan Gymkhana": ("near Deccan Gymkhana", "off Fergusson College Road"),
    "Camp": ("near MG Road", "opposite Camp Market"),
    "Koregaon Park": ("lane 5, Koregaon Park", "near North Main Road"),
    "Kalyani Nagar": ("near Joggers Park", "off Kalyani Nagar Road"),
    "Hadapsar": ("near Magarpatta City", "off Solapur Road"),
    "Sinhagad Road": ("near Nanded City", "off the Sinhagad Road bypass"),
    "Magarpatta": ("inside Magarpatta City", "near Magarpatta City Mall"),
    "Pimple Saudagar": ("near Pimple Saudagar Chowk", "off the Aundh-Ravet road"),
    "Shivajinagar": ("near Shivajinagar station", "off FC Road"),
}

FACINGS: tuple[str, ...] = ("East", "West", "North", "South", "North-East", "South-East")
PARKINGS: tuple[str, ...] = ("1 covered", "2 covered", "1 covered + 1 open", "Open parking")
FURN_LABEL = {
    Furnishing.UNFURNISHED: "unfurnished",
    Furnishing.SEMI_FURNISHED: "semi-furnished",
    Furnishing.FURNISHED: "fully furnished",
}

FLAT_AMENITIES: tuple[tuple[str, ...], ...] = (
    ("Lift", "Parking", "24x7 Security", "Power Backup"),
    ("Lift", "Parking", "Gym", "Children's Park", "Clubhouse"),
    ("Lift", "Parking", "Piped Gas", "CCTV", "Power Backup"),
    ("Lift", "Parking", "Swimming Pool", "Gym", "Clubhouse", "24x7 Security"),
)
COMMERCIAL_AMENITIES: dict[str, tuple[str, ...]] = {
    PropertyTypes.SHOP: ("Main Road Frontage", "Power Backup", "Washroom"),
    PropertyTypes.OFFICE: ("Lift", "Parking", "Power Backup", "CCTV", "Piped Gas"),
    PropertyTypes.SHOWROOM: ("Main Road Frontage", "Parking", "Power Backup"),
    PropertyTypes.WAREHOUSE: ("Truck Access", "Loading Dock", "Power Backup", "24x7 Security"),
}
LAND_AMENITIES: dict[str, tuple[str, ...]] = {
    PropertyTypes.PLOT: ("Gated Layout", "Internal Roads", "Water Connection", "Street Lighting"),
    PropertyTypes.LAND: ("Clear Title", "Road Access", "Water Connection"),
    PropertyTypes.AGRICULTURAL_LAND: ("Clear Title", "Approach Road", "Borewell"),
}
VILLA_AMENITIES: tuple[str, ...] = (
    "Private Garden",
    "Parking",
    "24x7 Security",
    "Power Backup",
    "Terrace",
    "Piped Gas",
)

TENANT_HINTS: dict[str, str] = {
    PropertyTypes.SHOP: "retail, clinic or a food counter",
    PropertyTypes.OFFICE: "a consultancy or a small IT team",
    PropertyTypes.SHOWROOM: "a brand showroom or a car studio",
    PropertyTypes.WAREHOUSE: "e-commerce or FMCG stock",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _scalar(session: Session, stmt: Any) -> int:
    return int(session.execute(stmt).scalar_one() or 0)


def _count(session: Session, model: Any, *where: Any) -> int:
    stmt = select(func.count(model.id))
    for condition in where:
        stmt = stmt.where(condition)
    return _scalar(session, stmt)


def _ist_at(days_ago: int, hour: int, minute: int = 0) -> datetime:
    """Aware UTC timestamp for a Pune business-hours moment ``days_ago``.

    ``days_ago`` may be negative to schedule something in the future (open tasks).
    """
    anchor = local_now().date() - timedelta(days=int(days_ago))
    local = datetime.combine(anchor, time(hour, minute), tzinfo=LOCAL_TZ)
    return local.astimezone(timezone.utc)


def _round_inr(value: float, step: int) -> int:
    return int(round(float(value) / step) * step)


def _format_price(price: int | None, *, rent: bool = False) -> str:
    if not price:
        return "price on request"
    if rent:
        return f"₹{price:,}/month"
    if price >= 10_000_000:
        return f"₹{price / 10_000_000:.2f} Cr"
    if price >= 100_000:
        return f"₹{price / 100_000:.1f} L"
    return f"₹{price:,}"


def _sale_price(locality: Locality | None, area: float | None, frac: float) -> int:
    low, high = (locality.ppsf_min, locality.ppsf_max) if locality else (None, None)
    if not low or not high or not area:
        low, high = _FALLBACK_PPSF
    ratio = max(0.0, min(1.0, float(frac)))
    ppsf = float(low) + (float(high) - float(low)) * ratio
    return _round_inr(float(area) * ppsf, 50_000)


def _landmark_for(spec: dict[str, Any], index: int) -> str:
    if spec.get("landmark"):
        return str(spec["landmark"])
    options = LANDMARKS.get(str(spec.get("locality") or ""), ("near the main road",))
    return options[index % len(options)]


def _amenities_for(spec: dict[str, Any], index: int) -> list[str]:
    if spec.get("amenities"):
        return list(spec["amenities"])
    ptype = spec["ptype"]
    if ptype == PropertyTypes.FLAT:
        return list(FLAT_AMENITIES[index % len(FLAT_AMENITIES)])
    if ptype in COMMERCIAL_AMENITIES:
        return list(COMMERCIAL_AMENITIES[ptype])
    if ptype in LAND_AMENITIES:
        return list(LAND_AMENITIES[ptype])
    if ptype in (PropertyTypes.VILLA, PropertyTypes.BUNGALOW, PropertyTypes.ROWHOUSE):
        return list(VILLA_AMENITIES)
    return list(FLAT_AMENITIES[index % len(FLAT_AMENITIES)])


def _describe(
    spec: dict[str, Any],
    price: int | None,
    amenities: list[str],
    index: int,
) -> str:
    """Build a 2-4 sentence English description (a few hand-written ones exist)."""
    if spec.get("desc"):
        return str(spec["desc"])
    ptype = spec["ptype"]
    locality = spec.get("locality") or "Pune"
    label = str(spec.get("ptype_label") or ptype.replace("_", " ").title())
    area = spec.get("area")
    bhk = spec.get("bhk")
    landmark = _landmark_for(spec, index)
    txn = spec["txn"]
    sentences: list[str] = []
    if ptype in (PropertyTypes.PLOT, PropertyTypes.LAND, PropertyTypes.AGRICULTURAL_LAND):
        area_input = spec.get("area_input")
        size = (
            f"{area_input[0]:g} {area_input[1]}"
            if area_input
            else (f"{area:g} sq ft" if area else "a compact parcel")
        )
        sentences.append(f"{label} of {size} in {locality}, {landmark}.")
        sentences.append(
            "Clear title with a proper approach road; suitable for self-use or long-term "
            "land banking."
        )
    elif ptype in COMMERCIAL_AMENITIES:
        area_text = f"{area:g} sq ft" if area else "a compact unit"
        sentences.append(f"{label} of {area_text} in {locality}, {landmark}.")
        hint = TENANT_HINTS.get(ptype, "a small business")
        action = "available for rent" if txn == TransactionTypes.RENT else "available for sale"
        sentences.append(f"Ready to move and {action}; well suited to {hint}.")
        sentences.append(f"Asking {_format_price(price, rent=txn == TransactionTypes.RENT)}.")
    elif ptype in (PropertyTypes.VILLA, PropertyTypes.BUNGALOW, PropertyTypes.ROWHOUSE):
        size = f"{area:g} sq ft" if area else "a generous layout"
        config = f"{bhk:g} BHK " if bhk else ""
        sentences.append(f"{config}{label.lower()} of {size} in {locality}, {landmark}.")
        sentences.append(
            "Private garden, covered parking and a quiet residential lane make this a "
            "comfortable family home."
        )
        sentences.append(f"Quoted at {_format_price(price)}.")
    elif ptype == PropertyTypes.FLAT:
        size = f"{area:g} sq ft" if area else "a well-planned layout"
        config = f"{bhk:g} BHK " if bhk else ""
        sentence = f"{config}flat in {locality} with {size}, {landmark}"
        furn = spec.get("furn")
        if furn:
            sentence += f". The home is {FURN_LABEL.get(furn, str(furn))}"
        sentences.append(sentence + ".")
        if amenities:
            sentences.append(f"Society amenities include {', '.join(amenities[:4])}.")
        if txn == TransactionTypes.RENT:
            sentences.append(f"Available on rent at {_format_price(price, rent=True)}.")
        else:
            sentences.append(f"Asking {_format_price(price)}.")
    else:
        sentences.append(f"{label} in {locality}, {landmark}.")
        sentences.append(f"Asking {_format_price(price, rent=txn == TransactionTypes.RENT)}.")
    if spec.get("rera") and not spec.get("flags"):
        sentences.append(f"MahaRERA: {spec['rera']}.")
    note = spec.get("desc_note")
    if note and len(sentences) < 4:
        sentences.append(str(note))
    return " ".join(sentences[:4])


def _contact_fingerprint(contact: Contact) -> str:
    try:
        from app.services import dedupe

        return dedupe.fingerprint_contact(contact)
    except Exception:  # pragma: no cover - dedupe module optional at seed time
        raw = f"phone:{contact.phone_e164 or ''}|name:{normalize_name(contact.name)}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _spec(
    key: str,
    txn: str,
    ptype: str,
    locality: str | None,
    area: float | None,
    source: str,
    **kwargs: Any,
) -> dict[str, Any]:
    """One demo listing (opinionated defaults + explicit overrides)."""
    return {
        "key": key,
        "txn": txn,
        "ptype": ptype,
        "locality": locality,
        "area": area,
        "source": source,
        **kwargs,
    }


def _req(
    key: str,
    intent: str,
    contact: str,
    *,
    types: list[str],
    localities: list[str],
    bmin: int,
    bmax: int,
    bhk: list[float] | None = None,
    area: tuple[float, float] | None = None,
    furn: str | None = None,
    urgency: str | None = None,
    purpose: str | None = None,
    language: str = "en",
    status: str = RequirementStatus.NEW,
    notes: str | None = None,
    src: tuple[str, int] | None = None,
    pincodes: list[str] | None = None,
    parking: bool | None = None,
    loan: bool | None = None,
    floor_pref: str | None = None,
    facing_pref: str | None = None,
    possession_by: date | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "intent": intent,
        "contact": contact,
        "types": types,
        "localities": localities,
        "bmin": bmin,
        "bmax": bmax,
        "bhk": bhk or [],
        "area": area,
        "furn": furn,
        "urgency": urgency,
        "purpose": purpose,
        "language": language,
        "status": status,
        "notes": notes,
        "src": src,
        "pincodes": pincodes or [],
        "parking": parking,
        "loan": loan,
        "floor_pref": floor_pref,
        "facing_pref": facing_pref,
        "possession_by": possession_by,
    }


def _msg(
    direction: str,
    at: tuple[int, int] | None,
    body: str | None = None,
    *,
    kind: str = MessageKinds.TEXT,
    lang: str | None = None,
    intent: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """One WhatsApp message in a conversation spec.

    ``at`` is an IST hour/minute on the conversation's day.  Conversations marked
    ``relative`` instead pass ``minutes_ago`` in ``kwargs`` so "today's" thread is
    always recent without ever producing a timestamp in the future.
    """
    is_inbound = direction in ("in", Directions.INBOUND)
    return {
        "dir": Directions.INBOUND if is_inbound else Directions.OUTBOUND,
        "at": at,
        "body": body,
        "kind": kind,
        "lang": lang,
        "intent": intent if is_inbound else None,
        **kwargs,
    }


# ---------------------------------------------------------------------------
# Contacts (18): buyers, sellers, brokers, tenants, investors
# ---------------------------------------------------------------------------

CONTACT_SPECS: list[dict[str, Any]] = [
    {
        "key": "rahul",
        "name": "Rahul Deshmukh",
        "phone": "+919822010101",
        "roles": [Roles.BUYER, Roles.INVESTOR],
        "languages": ["en", "hi"],
        "email": "rahul.deshmukh@gmail.com",
        "tags": ["nri", "hot"],
        "notes": "NRI investor from Dubai; evaluates 2-3 BHK flats around Baner-Balewadi. "
        "Prefers ready possession and clean title.",
        "first_days_ago": 44,
        "last_days_ago": 2,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "rahul_broker",
        "name": "Rahul Deshmukh (broker)",
        "phone": "+919822010102",
        "roles": [Roles.BROKER],
        "languages": ["en", "mr"],
        "company": "Deshmukh Estates, Kothrud",
        "email": "deshmukh.estates@gmail.com",
        "tags": ["duplicate-name"],
        "notes": "Broker with the same name as the NRI buyer above; never merge the two "
        "without checking the phone number. Sends Kothrud and Baner inventory.",
        "first_days_ago": 38,
        "last_days_ago": 3,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "sunita",
        "name": "Sunita Patil",
        "phone": "+919822010103",
        "roles": [Roles.SELLER, Roles.LANDLORD],
        "languages": ["mr", "hi"],
        "tags": ["owner"],
        "notes": "Selling a 2 BHK in Kothrud and renting out a Deccan flat. Documents "
        "(7/12, ready reckoner) are ready.",
        "first_days_ago": 41,
        "last_days_ago": 1,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "amit",
        "name": "Amit Kulkarni",
        "phone": "+919822010104",
        "roles": [Roles.BUYER, Roles.TENANT],
        "languages": ["en", "mr"],
        "tags": ["hot", "it-park"],
        "notes": "IT professional at Hinjawadi Phase 2. Wants a 2 BHK near office and "
        "may rent a 1 BHK while he searches.",
        "first_days_ago": 35,
        "last_days_ago": 1,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "prajakta",
        "name": "Prajakta Joshi",
        "phone": "+919822010105",
        "roles": [Roles.TENANT, Roles.BUYER],
        "languages": ["en", "mr"],
        "tags": ["rental"],
        "notes": "Renting in Viman Nagar; also evaluating a small 1 BHK purchase.",
        "first_days_ago": 33,
        "last_days_ago": 3,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "imran",
        "name": "Imran Shaikh",
        "phone": "+919822010106",
        "roles": [Roles.BROKER],
        "languages": ["en", "hi"],
        "company": "Sai Estate Consultants, Kharadi",
        "tags": ["broker", "east-pune"],
        "notes": "Sends regular resale inventory in Kharadi, Wagholi and Mundhwa. Also "
        "wants a small office for his own team.",
        "first_days_ago": 40,
        "last_days_ago": 1,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "neha",
        "name": "Neha Agarwal",
        "phone": "+919822010107",
        "roles": [Roles.BUYER],
        "languages": ["hi", "en"],
        "tags": ["hot", "loan-approved"],
        "notes": "Looking for a 3 BHK in Kharadi for family; home loan pre-approved. "
        "Sends voice notes in Hindi.",
        "first_days_ago": 30,
        "last_days_ago": 1,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "vikram",
        "name": "Vikram Shinde",
        "phone": "+919822010108",
        "roles": [Roles.SELLER, Roles.INVESTOR],
        "languages": ["mr", "en"],
        "tags": ["land-owner", "investor"],
        "notes": "Owns NA plots in Wagholi, Undri and Moshi plus agricultural land near "
        "Ravet; invests in commercial property.",
        "first_days_ago": 45,
        "last_days_ago": 4,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "shweta",
        "name": "Shweta Pawar",
        "phone": "+919822010109",
        "roles": [Roles.TENANT],
        "languages": ["mr"],
        "tags": ["student"],
        "notes": "Student at Deccan; needs a 1 BHK on rent near college.",
        "first_days_ago": 28,
        "last_days_ago": 5,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "ganesh",
        "name": "Ganesh Kale",
        "phone": "+919822010110",
        "roles": [Roles.LANDLORD, Roles.SELLER],
        "languages": ["mr", "en"],
        "tags": ["commercial"],
        "notes": "Has a shop in Camp and an office in Baner; family business looking to "
        "buy or rent a second shop.",
        "first_days_ago": 42,
        "last_days_ago": 2,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "farah",
        "name": "Farah Khan",
        "phone": "+919822010111",
        "roles": [Roles.BUYER],
        "languages": ["en", "hi"],
        "email": "farah.khan@outlook.com",
        "tags": ["luxury", "villa"],
        "notes": "Looking for a 4 BHK villa in Kalyani Nagar or Koregaon Park, budget up "
        "to ₹5 crore. Prefers a weekend site visit.",
        "first_days_ago": 26,
        "last_days_ago": 2,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "praveen",
        "name": "Praveen Jadhav",
        "phone": "+919822010112",
        "roles": [Roles.BROKER, Roles.INVESTOR],
        "languages": ["mr", "en"],
        "company": "Shree Ganesh Properties, Kothrud",
        "tags": ["broker", "kothrud"],
        "notes": "Kothrud specialist; shares ready-possession flats for sale and also "
        "invests in 1 BHK units.",
        "first_days_ago": 39,
        "last_days_ago": 2,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "prasad",
        "name": "Prasad Gokhale",
        "phone": "+919822010113",
        "roles": [Roles.INVESTOR, Roles.BUYER],
        "languages": ["mr", "en"],
        "tags": ["investor", "commercial"],
        "notes": "Investor in commercial property; also buying a 2 BHK in PCMC for "
        "rental yield.",
        "first_days_ago": 31,
        "last_days_ago": 6,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "anjali",
        "name": "Anjali Naik",
        "phone": "+919822010114",
        "roles": [Roles.TENANT],
        "languages": ["en", "mr"],
        "tags": ["relocating"],
        "notes": "HR manager relocating from Mumbai next month; needs a furnished 2 BHK "
        "on rent in Baner or Aundh.",
        "first_days_ago": 24,
        "last_days_ago": 1,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "sameer",
        "name": "Sameer Pathak",
        "phone": "+919822010115",
        "roles": [Roles.BROKER, Roles.INVESTOR],
        "languages": ["en", "hi"],
        "company": "Pathak Realty, Pashan",
        "tags": ["broker", "land"],
        "notes": "Deals in land parcels around Pashan and Sus; invests himself and is "
        "looking for an office for his team.",
        "first_days_ago": 43,
        "last_days_ago": 3,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "vishal",
        "name": "Vishal Chavan",
        "phone": "+919822010116",
        "roles": [Roles.SELLER],
        "languages": ["en", "mr"],
        "tags": ["relocating"],
        "notes": "Selling his 3 BHK in Kharadi; shifting to Bengaluru next quarter.",
        "first_days_ago": 29,
        "last_days_ago": 4,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "meera",
        "name": "Meera Iyer",
        "phone": "+919822010117",
        "roles": [Roles.BUYER, Roles.TENANT],
        "languages": ["en"],
        "tags": ["immediate"],
        "notes": "Wants a 2 BHK in Kalyani Nagar or Viman Nagar with immediate move-in; "
        "office is in Viman Nagar.",
        "first_days_ago": 18,
        "last_days_ago": 1,
        "source_channel": Channels.WHATSAPP,
    },
    {
        "key": "rohan",
        "name": "Rohan Deshpande",
        "phone": "+919822010118",
        "roles": [Roles.BUYER, Roles.TENANT],
        "languages": ["en", "mr"],
        "tags": ["first-home"],
        "notes": "Young couple; renting for now and buying a 2 BHK within the next year. "
        "Home loan required.",
        "first_days_ago": 21,
        "last_days_ago": 2,
        "source_channel": Channels.WHATSAPP,
    },
]


# ---------------------------------------------------------------------------
# Properties (45): 20 sale flats, 7 rent flats, 4 plots, 3 land, 7 commercial,
# 4 rowhouse/villa/bungalow.  Deliberate data-quality issues are tagged with
# ``flags`` so both the review queue and the tests can find them.
# ---------------------------------------------------------------------------

PROPERTY_SPECS: list[dict[str, Any]] = [
    # --- flats for sale -------------------------------------------------
    _spec(
        "F1", "sale", "flat", "Baner", 985, "sameer", bhk=2, bath=2, balc=1, floor=(4, 11),
        furn=Furnishing.SEMI_FURNISHED, age=4, frac=0.50, rera="P52100012345", verified=True,
        facing="East", parking="1 covered", brokerage="1% + GST", flags=("pincode_mismatch",),
        pincode="411057", khata="KH/411045/1024",
        title="2 BHK Flat in Baner near Balewadi High Street",
        desc="Spacious east-facing 2 BHK in a gated society just off Baner Road. "
        "Semi-furnished with a modular kitchen, covered parking and a 24x7 security desk. "
        "Walk to Balewadi High Street - a great fit for a small family. "
        "RERA: P52100012345.",
    ),
    _spec(
        "F2", "sale", "flat", "Koregaon Park", 2350, "ganesh", bhk=4, bath=4, balc=3,
        floor=(8, 16), furn=Furnishing.FURNISHED, age=5, price=44_500_000,
        rera="P52100034567", verified=True, parking="2 covered", brokerage="1% + GST",
        title="4 BHK Luxury Flat in Koregaon Park",
        desc="4 BHK luxury flat of 2,350 sq ft in a Koregaon Park tower with a landscaped "
        "podium and two covered car parks. Fully furnished with imported fittings, a "
        "servant room and a private terrace. Walk to North Main Road restaurants. "
        "RERA: P52100034567.",
    ),
    _spec(
        "F3", "sale", "flat", "Balewadi", 1080, "rahul_broker", bhk=2, bath=2, balc=1,
        floor=(3, 9), furn=Furnishing.SEMI_FURNISHED, age=3, frac=0.40,
        rera="P52100056789", verified=True, parking="1 covered",
        title="2 BHK Flat in Balewadi High Street",
    ),
    _spec(
        "F4", "sale", "flat", "Wakad", 950, "vikram", bhk=2, bath=2, balc=1, floor=(5, 14),
        furn=Furnishing.UNFURNISHED, age=5, price=15_500_000, verified=False,
        flags=("price_outlier",),
        title="2 BHK Flat in Wakad - ready possession",
        notes="Owner is quoting much higher than the Wakad benchmark; verify before matching.",
    ),
    _spec(
        "F5", "sale", "flat", "Hinjawadi", 860, "praveen", bhk=2, bath=2, balc=1, floor=(2, 10),
        furn=Furnishing.SEMI_FURNISHED, age=2, price=8_080_000, rera="P52100067890",
        verified=True, parking="1 covered",
        title="2 BHK Flat near Hinjawadi Phase 1",
        desc_note="Owner adds: 'ready to move, family ke liye perfect'.",
    ),
    _spec(
        "F6", "sale", "flat", "Kothrud", 620, "praveen", bhk=1, bath=1, balc=1, floor=(2, 6),
        furn=Furnishing.UNFURNISHED, age=9, flags=("missing_price",),
        status=PropertyStatus.UNDER_REVIEW,
        title="1 BHK Flat in Kothrud - price on request",
        desc="1 BHK in Kothrud near the depot, 620 sq ft on the 2nd floor. Semi-furnished "
        "with lift and parking. Price on request - the owner is comparing offers.",
    ),
    _spec(
        "F7", "sale", "flat", "Kothrud", 890, "praveen", bhk=2, bath=2, balc=1, floor=(4, 8),
        furn=Furnishing.SEMI_FURNISHED, age=5, price=15_600_000, rera="P52100045678",
        verified=True, parking="1 covered", brokerage="1% + GST", src_msg=("praveen", 0),
        title="2 BHK Flat in Kothrud - Vanaz Corner",
        desc_note="Broker Praveen says: 'client site visit ke liye ready hai'.",
    ),
    _spec(
        "F8", "sale", "flat", "Aundh", 1350, "sameer", bhk=3, bath=3, balc=2, floor=(6, 9),
        furn=Furnishing.FURNISHED, age=1, price=21_000_000, flags=("missing_area",),
        verified=False, parking="2 covered",
        title="3 BHK Flat in Aundh with a large deck",
        desc="3 BHK in Aundh with a large deck and river-facing windows. Society has a "
        "clubhouse, pool and three lifts. Area details are being confirmed with the owner.",
    ),
    _spec(
        "F9", "sale", "flat", "Pashan", 920, "sameer", bhk=2, bath=2, balc=1, floor=(3, 7),
        furn=Furnishing.SEMI_FURNISHED, age=4, frac=0.40, verified=False,
        title="2 BHK Flat in Pashan near Pashan Lake",
    ),
    _spec(
        "F10", "sale", "flat", "NIBM", 1010, "vikram", bhk=2, bath=2, balc=1, floor=(5, 10),
        furn=Furnishing.SEMI_FURNISHED, age=7, frac=0.55, verified=False,
        title="2 BHK Flat on NIBM Road",
    ),
    _spec(
        "F11", "sale", "flat", "Katraj", 380, "vikram", bhk=3, bath=2, balc=1, floor=(1, 5),
        furn=Furnishing.UNFURNISHED, age=1, price=3_800_000, flags=("bhk_area_incoherence",),
        status=PropertyStatus.UNDER_REVIEW,
        title="3 BHK Flat near Katraj Chowk - details pending",
        desc="3 BHK flat in a new project on the Katraj bypass. Listed at Rs 38 lakh with "
        "possession ready; layout details are pending from the seller.",
    ),
    _spec(
        "F12", "sale", "flat", "Kharadi", 980, "imran", bhk=2, bath=2, balc=1, floor=(9, 18),
        furn=Furnishing.SEMI_FURNISHED, age=3, frac=0.65, rera="P52100012",
        flags=("rera_malformed",), verified=False, parking="1 covered",
        title="2 BHK Flat in Kharadi off Kharadi Bypass",
    ),
    _spec(
        "F13", "sale", "flat", "Viman Nagar", 1050, "imran", bhk=2, bath=2, balc=2,
        floor=(5, 8), furn=Furnishing.FURNISHED, age=2, frac=0.45, verified=True,
        parking="1 covered", title="2 BHK Flat in Viman Nagar near Phoenix Mall",
    ),
    # duplicate group D1: the same Kothrud flat listed by the owner and a broker
    _spec(
        "D1a", "sale", "flat", "Kothrud", 1010, "sunita", bhk=2, bath=2, balc=1, floor=(4, 7),
        furn=Furnishing.SEMI_FURNISHED, age=6, price=15_500_000, verified=True,
        parking="1 covered", khata="KH/411038/5521", src_msg=("sunita", 0), days_ago=3,
        title="2 BHK Flat in Kothrud near Vanaz Metro",
        desc="Owner-listed 2 BHK on the 4th floor of a well-maintained society near Vanaz "
        "Metro. Ready possession, clean 7/12 and ready reckoner available. "
        "'Family ke liye best, no brokerage if direct' - owner Sunita Patil.",
    ),
    _spec(
        "D1b", "sale", "flat", "Kothrud", 1015, "praveen", bhk=2, bath=2, balc=1, floor=(4, 7),
        furn=Furnishing.SEMI_FURNISHED, age=6, price=15_300_000, verified=False,
        parking="1 covered", days_ago=3,
        title="Kothrud 2 BHK - spacious 1015 sqft flat for sale",
    ),
    # duplicate group D2: one Kharadi flat circulated by three different brokers
    _spec(
        "D2a", "sale", "flat", "Kharadi", 960, "imran", bhk=2, bath=2, balc=1, floor=(12, 18),
        furn=Furnishing.SEMI_FURNISHED, age=2, price=12_400_000, rera="P52100023456",
        verified=True, parking="1 covered", src_msg=("imran", 0), days_ago=5,
        title="2 BHK Flat in Kharadi (EON IT Park side)",
        desc="Resale 2 BHK in a tower near EON IT Park, Kharadi. 12th floor with a balcony "
        "facing the IT park skyline. Society has lift, gym and covered parking. Broker says "
        "slight negotiation is possible on the asking price.",
    ),
    _spec(
        "D2b", "sale", "flat", "Kharadi", 970, "vishal", bhk=2, bath=2, balc=1, floor=(12, 18),
        furn=Furnishing.SEMI_FURNISHED, age=2, price=12_300_000, rera="P52100023456",
        verified=False, parking="1 covered", days_ago=4,
        title="Kharadi 2 BHK resale - 970 sqft, 12th floor",
    ),
    _spec(
        "D2c", "sale", "flat", "Kharadi", 955, "rahul_broker", bhk=2, bath=2, balc=1,
        floor=(12, 18), furn=Furnishing.SEMI_FURNISHED, age=2, price=12_500_000,
        rera="P52100023456", verified=False, parking="1 covered", days_ago=2,
        title="Premium 2 BHK in Kharadi - ready possession",
    ),
    # duplicate group D3: Viman Nagar 3 BHK listed twice
    _spec(
        "D3a", "sale", "flat", "Viman Nagar", 1450, "imran", bhk=3, bath=3, balc=2,
        floor=(7, 12), furn=Furnishing.SEMI_FURNISHED, age=4, price=21_000_000,
        verified=True, parking="2 covered", days_ago=6,
        title="3 BHK Flat in Viman Nagar, 1450 sqft",
    ),
    _spec(
        "D3b", "sale", "flat", "Viman Nagar", 1470, "ganesh", bhk=3, bath=3, balc=2,
        floor=(7, 12), furn=Furnishing.SEMI_FURNISHED, age=4, price=21_200_000,
        verified=False, parking="2 covered", days_ago=5,
        title="Viman Nagar 3 BHK - Phoenix Mall side, 1470 sqft",
    ),
    # --- flats on rent ---------------------------------------------------
    _spec(
        "R1", "rent", "flat", "Kothrud", 880, "praveen", bhk=2, bath=2, balc=1, floor=(3, 7),
        furn=Furnishing.SEMI_FURNISHED, age=6, price=22_500, deposit=45_000,
        maintenance=3_000, verified=True,
        title="2 BHK Flat for rent in Kothrud",
        desc_note="Broker says: 'parking easily available hai, family ke liye best'.",
    ),
    _spec(
        "R2", "rent", "flat", "Baner", 950, "sameer", bhk=2, bath=2, balc=1, floor=(5, 10),
        furn=Furnishing.FURNISHED, age=5, price=28_000, deposit=84_000,
        maintenance=3_500, verified=True, parking="1 covered",
        title="Furnished 2 BHK for rent in Baner",
        desc="Fully furnished 2 BHK on rent in a Baner society off Baner Road. Comes with "
        "beds, wardrobes, sofa, washing machine and a modular kitchen. Deposit is two "
        "months and the flat is available from next week.",
    ),
    _spec(
        "R3", "rent", "flat", "Viman Nagar", 610, "imran", bhk=1, bath=1, balc=1, floor=(2, 6),
        furn=Furnishing.SEMI_FURNISHED, age=8, price=16_500, deposit=33_000,
        maintenance=2_500, verified=True,
        title="1 BHK for rent in Viman Nagar - immediate",
    ),
    _spec(
        "R4", "rent", "flat", "Kharadi", 1000, "imran", bhk=2, bath=2, balc=1, floor=(4, 14),
        furn=Furnishing.UNFURNISHED, age=3, price=26_000, deposit=78_000,
        maintenance=3_000, verified=False, parking="1 covered",
        title="2 BHK for rent in Kharadi near EON",
    ),
    _spec(
        "R5", "rent", "flat", "Bavdhan", 580, "vikram", bhk=1, bath=1, balc=1, floor=(1, 5),
        furn=Furnishing.SEMI_FURNISHED, age=4, price=13_500, deposit=27_000,
        maintenance=2_000, verified=True,
        title="1 BHK for rent in Bavdhan",
    ),
    _spec(
        "R6", "rent", "flat", "Deccan Gymkhana", 900, "sunita", bhk=2, bath=2, balc=1,
        floor=(2, 4), furn=Furnishing.FURNISHED, age=12, price=30_000, deposit=90_000,
        maintenance=4_000, verified=True,
        title="Furnished 2 BHK for rent near Deccan Gymkhana",
    ),
    _spec(
        "R7", "rent", "flat", "Pimple Saudagar", 920, "praveen", bhk=2, bath=2, balc=1,
        floor=(3, 9), furn=Furnishing.SEMI_FURNISHED, age=6, price=12_500_000,
        deposit=55_000, maintenance=2_500, flags=("rent_sale_confusion",),
        status=PropertyStatus.ON_HOLD,
        title="Semi-furnished 2 BHK for rent in Pimple Saudagar",
        desc="Semi-furnished 2 BHK in Pimple Saudagar available on rent. Close to the "
        "Aundh-Ravet road, a school and a market. Deposit is two months.",
    ),
    # --- plots / land -----------------------------------------------------
    _spec(
        "P1", "sale", "plot", "Wagholi", 1633.5, "vikram", price=3_200_000,
        area_input=(1.5, "guntha"), plot_area=1633.5, survey="147/2", cts="",
        land_use="Residential (NA)", title_clear=True, verified=True,
        ownership=OwnershipType.FREEHOLD, brokerage="1% + GST",
        title="1.5 Guntha NA Plot in Wagholi",
        desc="NA plot of 1.5 guntha (approx. 1,634 sq ft) in a growing Wagholi layout. "
        "Internal roads, water line and street lighting are in place. Survey No. 147/2 "
        "with clear title and ready for registry. Local broker adds: 'clear title aahe, "
        "registry lavkar hoil'.",
    ),
    _spec(
        "P2", "sale", "plot", "Undri", 2178, "vikram", price=4_200_000,
        area_input=(2.0, "guntha"), plot_area=2178, survey="89/1", land_use="Residential (NA)",
        title_clear=True, verified=False, ownership=OwnershipType.FREEHOLD,
        title="2 Guntha NA Plot in Undri",
    ),
    _spec(
        "P3", "sale", "plot", "Moshi", 3267, "vikram", price=5_500_000,
        area_input=(3.0, "guntha"), plot_area=3267, survey="212/3", land_use="Residential (NA)",
        title_clear=True, verified=True, ownership=OwnershipType.FREEHOLD,
        title="3 Guntha NA Plot in Moshi",
        desc="NA plot of 3 guntha (approx. 3,267 sq ft) in Moshi Pradhikaran. 30 ft approach "
        "road, clear title and ready for registry. Survey No. 212/3. Ideal for a small "
        "bungalow or investment.",
    ),
    _spec(
        "P4", "sale", "plot", None, 2722.5, "sameer", price=6_500_000,
        area_input=(2.5, "guntha"), plot_area=2722.5, survey="55/2",
        land_use="Residential (NA)", title_clear=True, verified=False,
        ownership=OwnershipType.FREEHOLD, flags=("missing_locality",),
        address="Off Hinjawadi-Marunji road, Pune",
        title="2.5 Guntha NA Plot off Hinjawadi-Marunji road",
        desc="2.5 guntha NA plot on the Hinjawadi-Marunji road with a 30 ft internal road. "
        "Clear title, water and electricity connections available. Survey No. 55/2 - the "
        "exact locality still needs to be confirmed.",
    ),
    _spec(
        "L1", "sale", "agricultural_land", "Ravet", 32670, "vikram", price=26_000_000,
        area_input=(0.75, "acre"), plot_area=32670, survey="301/2", land_use="Agricultural",
        title_clear=True, verified=False, ownership=OwnershipType.FREEHOLD,
        legal_notes="7/12 extract and 8-A available; part of the parcel has an NA "
        "conversion application in process.",
        title="0.75 Acre Agricultural Land near Ravet",
        desc="Agricultural land of 0.75 acre near Ravet with a 30 ft approach road and a "
        "borewell. Clear 7/12; suitable for a farmhouse or long-term land banking. "
        "Survey No. 301/2.",
    ),
    _spec(
        "L2", "sale", "agricultural_land", "Wagholi", 43560, "vikram", price=42_000_000,
        area_input=(1.0, "acre"), plot_area=43560, land_use="NA",
        title_clear=True, verified=False, ownership=OwnershipType.FREEHOLD,
        flags=("missing_survey",), address="Gat No. to be confirmed, Wagholi, Pune",
        legal_notes="NA order available with the owner; the survey number still has to be "
        "collected before publishing.",
        title="1 Acre Converted Land in Wagholi",
        desc="1 acre of converted NA land in Wagholi with good road access. Suitable for a "
        "farmhouse project or a plotted layout. Survey details are yet to be collected.",
    ),
    _spec(
        "L3", "sale", "agricultural_land", "Mulshi", 21780, "sameer", price=18_000_000,
        area_input=(0.5, "acre"), plot_area=21780, survey="12/2", land_use="Agricultural",
        title_clear=True, verified=False, ownership=OwnershipType.FREEHOLD,
        title="0.5 Acre Farm Land near Mulshi",
    ),
    # --- commercial -------------------------------------------------------
    _spec(
        "C1", "sale", "shop", "Warje", 480, "vikram", floor=(0, 1), age=7, frac=0.50,
        land_use="Commercial", verified=True, parking="Open parking",
        ownership=OwnershipType.FREEHOLD, brokerage="1% + GST",
        title="Ground-floor Shop for sale in Warje",
    ),
    _spec(
        "C2", "sale", "shop", "Camp", 350, "ganesh", floor=(0, 1), age=15, price=5_800_000,
        land_use="Commercial", verified=True, parking="Open parking",
        ownership=OwnershipType.FREEHOLD, src_msg=("ganesh", 0),
        title="Ground-floor Shop in Camp, 350 sqft",
        desc="Ground-floor shop of 350 sq ft on a main road in Camp with a 12 ft frontage. "
        "Suitable for a retail counter or clinic; power backup and washroom available. "
        "Owner will also consider giving it on rent at Rs 45,000 per month.",
    ),
    _spec(
        "C3", "sale", "office", "Shivajinagar", 1250, "sameer", floor=(3, 7), age=5,
        frac=0.45, furn=Furnishing.SEMI_FURNISHED, land_use="Commercial", verified=True,
        parking="2 covered", ownership=OwnershipType.FREEHOLD, brokerage="1% + GST",
        title="Office space for sale in Shivajinagar - 1250 sqft",
    ),
    _spec(
        "C4", "sale", "showroom", "Hadapsar", 1800, "imran", floor=(0, 2), age=6, frac=0.55,
        land_use="Commercial", verified=False, parking="3 open", ownership=OwnershipType.FREEHOLD,
        title="Showroom for sale on Solapur Road, Hadapsar",
    ),
    _spec(
        "C5", "rent", "warehouse", "Kharadi", 3200, "imran", floor=(0, 1), age=3,
        price=89_500, deposit=268_500, maintenance=5_000, verified=True,
        land_use="Commercial", parking="Truck parking",
        title="Ready warehouse for rent in Kharadi",
        desc="Ready warehouse of 3,200 sq ft in Kharadi with truck access and a loading "
        "dock. Suitable for e-commerce or FMCG storage. Rent includes maintenance. "
        "Godown owner says: 'truck loading ke liye ready hai, rent thoda negotiable'.",
    ),
    _spec(
        "D4a", "rent", "office", "Baner", 1200, "sameer", floor=(2, 6), age=4,
        price=90_000, deposit=270_000, maintenance=4_000, furn=Furnishing.SEMI_FURNISHED,
        verified=True, land_use="Commercial", parking="2 covered", days_ago=7,
        title="Office space for rent in Baner - 1200 sqft",
    ),
    _spec(
        "D4b", "rent", "office", "Baner", 1220, "rahul_broker", floor=(2, 6), age=4,
        price=92_000, deposit=276_000, maintenance=4_000, furn=Furnishing.SEMI_FURNISHED,
        verified=False, land_use="Commercial", parking="2 covered", days_ago=6,
        title="Furnished office in Baner, 1220 sqft, near High Street",
    ),
    # --- rowhouse / villa / bungalow -------------------------------------
    _spec(
        "H1", "sale", "rowhouse", "Sinhagad Road", 1850, "rahul_broker", bhk=3, bath=3,
        balc=2, floor=(0, 2), furn=Furnishing.SEMI_FURNISHED, age=3, frac=0.55,
        verified=True, parking="2 covered", title="3 BHK Rowhouse on Sinhagad Road",
    ),
    _spec(
        "H2", "sale", "villa", "Kalyani Nagar", 2400, "ganesh", bhk=4, bath=4, balc=3,
        floor=(0, 2), furn=Furnishing.FURNISHED, age=2, price=42_000_000, verified=True,
        parking="2 covered", title="4 BHK Villa in Kalyani Nagar",
        desc="4 BHK villa in Kalyani Nagar with a private lawn, double covered parking and a "
        "terrace. Ready to move with a clear title. Walk to Joggers Park and North Main Road.",
    ),
    _spec(
        "H3", "sale", "bungalow", "Bavdhan", 2100, "sameer", bhk=3, bath=3, balc=2,
        floor=(0, 2), furn=Furnishing.UNFURNISHED, age=8, frac=0.55, verified=False,
        parking="2 covered", title="3 BHK Bungalow in Bavdhan",
    ),
    _spec(
        "H4", "sale", "villa", "Koregaon Park", 2400, "ganesh", bhk=4, bath=4, balc=3,
        floor=(0, 2), furn=Furnishing.FURNISHED, age=1, price=48_000_000, verified=True,
        parking="2 covered", title="4 BHK Villa in Koregaon Park",
        desc="Luxury 4 BHK villa in a quiet Koregaon Park lane with a landscaped garden and "
        "two covered car parks. Ready possession with all approvals in place.",
    ),
]

DUPLICATE_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "master": "D1a",
        "members": ("D1a", "D1b"),
        "note": "The same Kothrud 2 BHK was listed by the owner and by a broker.",
    },
    {
        "master": "D2a",
        "members": ("D2a", "D2b", "D2c"),
        "note": "One Kharadi 2 BHK circulated by three different brokers with different titles.",
    },
    {
        "master": "D3a",
        "members": ("D3a", "D3b"),
        "note": "The same Viman Nagar 3 BHK appears in two broker sheets.",
    },
    {
        "master": "D4a",
        "members": ("D4a", "D4b"),
        "note": "The same Baner office was offered on rent by two brokers.",
    },
)

#: Deliberate integrity problems; the review queue must contain at least these.
INTEGRITY_SCENARIOS: tuple[dict[str, Any], ...] = (
    {
        "property": "F6",
        "rule": "missing_price",
        "severity": Severities.HIGH,
        "field": "price_inr",
        "title": "Missing price on a Kothrud 1 BHK",
        "detail": "Sale listing has no price; the owner is comparing offers. Ask for a number.",
        "suggested_value": None,
    },
    {
        "property": "F8",
        "rule": "missing_area",
        "severity": Severities.MEDIUM,
        "field": "area_sqft",
        "title": "Missing area on an Aundh 3 BHK",
        "detail": "No built-up or carpet area recorded; matching and price/sqft checks are blocked.",
        "suggested_value": 1350.0,
    },
    {
        "property": "P4",
        "rule": "missing_locality",
        "severity": Severities.HIGH,
        "field": "locality",
        "title": "Plot has no locality",
        "detail": "The plot only says 'off Hinjawadi-Marunji road'; canonical locality is missing.",
        "suggested_value": "Hinjawadi",
    },
    {
        "property": "F1",
        "rule": "pincode_mismatch",
        "severity": Severities.MEDIUM,
        "field": "pincode",
        "title": "Pincode does not match Baner",
        "detail": "Baner listing carries Wakad pincode 411057; expected 411045.",
        "suggested_value": "411045",
    },
    {
        "property": "F4",
        "rule": "price_out_of_locality_band",
        "severity": Severities.MEDIUM,
        "field": "price_inr",
        "title": "Wakad price outside locality benchmark",
        "detail": "Rs 15,500,000 for 950 sq ft is far above the Wakad benchmark band.",
        "suggested_value": 11_400_000,
    },
    {
        "property": "F12",
        "rule": "rera_format",
        "severity": Severities.LOW,
        "field": "rera_id",
        "title": "Malformed MahaRERA number",
        "detail": "RERA id 'P52100012' is too short for a MahaRERA registration number.",
        "suggested_value": None,
    },
    {
        "property": "F11",
        "rule": "bhk_area_incoherence",
        "severity": Severities.MEDIUM,
        "field": "area_sqft",
        "title": "3 BHK listed at only 380 sq ft",
        "detail": "A 3 BHK in 380 sq ft is not plausible; likely a typo in area or BHK.",
        "suggested_value": 1180.0,
    },
    {
        "property": "R7",
        "rule": "rent_vs_sale_confusion",
        "severity": Severities.HIGH,
        "field": "transaction_type",
        "title": "Rent listing carries a sale-like price",
        "detail": "Pimple Saudagar flat is marked 'rent' but price_inr is Rs 1.25 crore.",
        "suggested_value": 20_000,
    },
    {
        "property": "L2",
        "rule": "land_fields",
        "severity": Severities.MEDIUM,
        "field": "survey_number",
        "title": "Land parcel has no survey number",
        "detail": "1 acre land in Wagholi has neither a survey number nor a CTS number.",
        "suggested_value": None,
    },
)


# ---------------------------------------------------------------------------
# Buyer / tenant requirements (24: 14 buy + 10 rent)
# ---------------------------------------------------------------------------

REQUIREMENT_SPECS: list[dict[str, Any]] = [
    # --- buy --------------------------------------------------------------
    _req(
        "B1", RequirementIntent.BUY, "amit", types=["flat"], localities=["Wakad", "Hinjawadi"],
        bmin=7_500_000, bmax=9_500_000, bhk=[2], area=(850, 1100),
        furn=Furnishing.SEMI_FURNISHED, urgency=Urgency.IMMEDIATE,
        purpose=Purpose.SELF_USE, status=RequirementStatus.MATCHING,
        notes="Prefers ready possession; works in Hinjawadi Phase 2.",
        src=("amit", 0),
    ),
    _req(
        "B2", RequirementIntent.BUY, "neha", types=["flat"],
        localities=["Kharadi", "Viman Nagar"], bmin=17_000_000, bmax=23_000_000,
        bhk=[3], area=(1300, 1600), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.ONE_TO_THREE_MONTHS, purpose=Purpose.SELF_USE,
        language="hi", status=RequirementStatus.SHARED, loan=True, parking=True,
        notes="बजट 2 करोड़ तक, होम लोन pre-approved. Family के लिए.",
        src=("neha", 2), pincodes=["411014"],
        possession_by=date.today() + timedelta(days=150),
    ),
    _req(
        "B3", RequirementIntent.BUY, "farah", types=["villa", "bungalow"],
        localities=["Kalyani Nagar", "Koregaon Park"], bmin=35_000_000, bmax=55_000_000,
        bhk=[4], area=(2000, 2600), furn=Furnishing.FURNISHED,
        urgency=Urgency.ONE_TO_THREE_MONTHS, purpose=Purpose.SELF_USE,
        notes="Two covered parking spots; ready to move.", src=("farah", 0), parking=True,
    ),
    _req(
        "B4", RequirementIntent.BUY, "rahul", types=["flat", "rowhouse"],
        localities=["Baner", "Balewadi"], bmin=13_000_000, bmax=19_000_000,
        bhk=[2, 3], area=(800, 1200), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.FLEXIBLE, purpose=Purpose.INVESTMENT,
        status=RequirementStatus.MATCHING,
        notes="NRI buyer; ROI focus, ready possession preferred.",
    ),
    _req(
        "B5", RequirementIntent.BUY, "prasad", types=["flat"],
        localities=["Pimple Saudagar", "Pimpri", "Chinchwad"], bmin=8_000_000,
        bmax=11_000_000, bhk=[2], area=(800, 1050), urgency=Urgency.FLEXIBLE,
        purpose=Purpose.INVESTMENT, language="mr",
        notes="Marathi: गुंतवणुकीसाठी, चांगले भाडे मिळेल असे फ्लॅट हवे.",
    ),
    _req(
        "B6", RequirementIntent.BUY, "rohan", types=["flat"],
        localities=["Kothrud", "Karve Nagar", "Sinhagad Road", "Warje"], bmin=8_500_000,
        bmax=11_500_000, bhk=[2], area=(850, 1100), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.ONE_TO_THREE_MONTHS, purpose=Purpose.SELF_USE, loan=True,
        status=RequirementStatus.MATCHING, notes="First home; home loan required.",
        floor_pref="any floor",
    ),
    _req(
        "B7", RequirementIntent.BUY, "prajakta", types=["flat"], localities=["Viman Nagar"],
        bmin=2_500_000, bmax=4_000_000, bhk=[1], area=(550, 700),
        urgency=Urgency.FLEXIBLE, purpose=Purpose.SELF_USE, language="mr",
        notes="Marathi: १ बीएचके घेण्याचा विचार आहे, बजेट २५-४० लाख.",
    ),
    _req(
        "B8", RequirementIntent.BUY, "meera", types=["flat"],
        localities=["Kalyani Nagar", "Viman Nagar"], bmin=12_000_000, bmax=17_000_000,
        bhk=[2], area=(900, 1200), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.IMMEDIATE, purpose=Purpose.SELF_USE,
        status=RequirementStatus.SHARED, notes="Immediate move-in; office in Viman Nagar.",
        pincodes=["411006"], floor_pref="mid floor", facing_pref="East",
        possession_by=date.today() + timedelta(days=45),
    ),
    _req(
        "B9", RequirementIntent.BUY, "sameer", types=["plot", "land"],
        localities=["Pashan", "Sus"], bmin=15_000_000, bmax=60_000_000,
        area=(2000, 40000), urgency=Urgency.FLEXIBLE, purpose=Purpose.INVESTMENT,
        notes="Looking for a clear-title NA plot or land parcel; survey documents must be ready.",
    ),
    _req(
        "B10", RequirementIntent.BUY, "praveen", types=["flat"], localities=["Kothrud"],
        bmin=4_000_000, bmax=6_000_000, bhk=[1], area=(500, 700),
        urgency=Urgency.FLEXIBLE, purpose=Purpose.INVESTMENT, language="mr",
        status=RequirementStatus.MATCHING,
        notes="Marathi: कोथरूड मध्ये १ बीएचके गुंतवणुकीसाठी.",
    ),
    _req(
        "B11", RequirementIntent.BUY, "ganesh", types=["shop"],
        localities=["Camp", "Shivajinagar"], bmin=5_000_000, bmax=10_000_000,
        area=(250, 600), urgency=Urgency.FLEXIBLE, purpose=Purpose.INVESTMENT,
        notes="Shop for the family business; frontage matters.",
    ),
    _req(
        "B12", RequirementIntent.BUY, "sunita", types=["flat"], localities=["Kothrud"],
        bmin=11_000_000, bmax=15_000_000, bhk=[2], area=(900, 1200),
        urgency=Urgency.ONE_TO_THREE_MONTHS, purpose=Purpose.SELF_USE, language="mr",
        notes="Marathi: मुलीसाठी २ बीएचके घर शोधत आहे.",
    ),
    _req(
        "B13", RequirementIntent.BUY, "vishal", types=["flat"],
        localities=["Kharadi", "Wagholi", "Mundhwa"], bmin=9_000_000,
        bmax=12_000_000, bhk=[2], area=(850, 1100), urgency=Urgency.FLEXIBLE,
        purpose=Purpose.INVESTMENT, notes="Investment flat near EON / IT park.",
    ),
    _req(
        "B14", RequirementIntent.BUY, "imran", types=["office"], localities=["Kharadi"],
        bmin=12_000_000, bmax=20_000_000, area=(900, 1500),
        urgency=Urgency.ONE_TO_THREE_MONTHS, purpose=Purpose.INVESTMENT,
        status=RequirementStatus.MATCHING,
        notes="Small office for a consultancy; ready possession.",
    ),
    # --- rent --------------------------------------------------------------
    _req(
        "R1", RequirementIntent.RENT, "prajakta", types=["flat"],
        localities=["Viman Nagar", "Kharadi"], bmin=15_000, bmax=22_000, bhk=[1],
        area=(500, 700), furn=Furnishing.SEMI_FURNISHED, urgency=Urgency.IMMEDIATE,
        purpose=Purpose.SELF_USE, status=RequirementStatus.MATCHING,
        notes="Needs an immediate shift; deposit up to two months.",
    ),
    _req(
        "R2", RequirementIntent.RENT, "anjali", types=["flat"],
        localities=["Baner", "Aundh"], bmin=25_000, bmax=35_000, bhk=[2],
        area=(850, 1100), furn=Furnishing.FURNISHED, urgency=Urgency.IMMEDIATE,
        purpose=Purpose.SELF_USE, status=RequirementStatus.SHARED,
        notes="Furnished preferred; relocating from Mumbai.", src=("anjali", 0),
        pincodes=["411045"],
    ),
    _req(
        "R3", RequirementIntent.RENT, "shweta", types=["flat"],
        localities=["Deccan Gymkhana", "Shivajinagar"], bmin=10_000, bmax=16_000,
        bhk=[1], area=(450, 650), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.IMMEDIATE, purpose=Purpose.SELF_USE, language="mr",
        notes="Marathi: कॉलेजजवळ १ बीएचके भाड्याने हवे.",
    ),
    _req(
        "R4", RequirementIntent.RENT, "rohan", types=["flat"],
        localities=["Kothrud", "Warje", "Sinhagad Road"], bmin=14_000, bmax=20_000,
        bhk=[1, 2], area=(500, 750), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.ONE_TO_THREE_MONTHS, purpose=Purpose.SELF_USE,
        notes="Temporary home before buying.",
    ),
    _req(
        "R5", RequirementIntent.RENT, "prasad", types=["flat"],
        localities=["Pimple Saudagar", "Wakad", "Chinchwad"], bmin=18_000, bmax=25_000,
        bhk=[2], area=(800, 1050), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.FLEXIBLE, purpose=Purpose.INVESTMENT, language="mr",
        notes="Marathi: कंपनी भाडे करारासाठी २ बीएचके.",
    ),
    _req(
        "R6", RequirementIntent.RENT, "amit", types=["flat"],
        localities=["Wakad", "Hinjawadi", "Ravet"], bmin=13_000, bmax=18_000, bhk=[1],
        area=(500, 700), furn=Furnishing.SEMI_FURNISHED, urgency=Urgency.IMMEDIATE,
        purpose=Purpose.SELF_USE, status=RequirementStatus.MATCHING,
        notes="Backup option while buying; 1 BHK near office.",
    ),
    _req(
        "R7", RequirementIntent.RENT, "ganesh", types=["shop"],
        localities=["Camp", "Koregaon Park"], bmin=40_000, bmax=70_000, area=(300, 700),
        furn=Furnishing.SEMI_FURNISHED, urgency=Urgency.ONE_TO_THREE_MONTHS,
        purpose=Purpose.INVESTMENT, notes="Shop on rent for the family business.",
    ),
    _req(
        "R8", RequirementIntent.RENT, "sameer", types=["office"],
        localities=["Baner", "Balewadi"], bmin=60_000, bmax=95_000, area=(900, 1300),
        furn=Furnishing.SEMI_FURNISHED, urgency=Urgency.FLEXIBLE,
        purpose=Purpose.INVESTMENT, parking=True,
        notes="Office for a small broker team; parking needed.",
    ),
    _req(
        "R9", RequirementIntent.RENT, "imran", types=["warehouse"],
        localities=["Kharadi", "Wagholi", "Mundhwa"], bmin=70_000, bmax=150_000,
        area=(2500, 4000), urgency=Urgency.FLEXIBLE, purpose=Purpose.INVESTMENT,
        notes="Godown for e-commerce stock; truck access required.",
    ),
    _req(
        "R10", RequirementIntent.RENT, "meera", types=["flat"],
        localities=["Viman Nagar", "Kharadi", "Mundhwa"], bmin=22_000, bmax=30_000,
        bhk=[2], area=(850, 1100), furn=Furnishing.SEMI_FURNISHED,
        urgency=Urgency.IMMEDIATE, purpose=Purpose.SELF_USE,
        notes="Temporary rental while her new flat registration completes.",
    ),
]


# ---------------------------------------------------------------------------
# WhatsApp conversations (10) - 42 messages, last ~10 days, business hours IST
# ---------------------------------------------------------------------------

CONVERSATION_SPECS: list[dict[str, Any]] = [
    {
        "key": "amit",
        "contact": "amit",
        "days_ago": 10,
        "language": "en",
        "subject": "2 BHK in Wakad / Hinjawadi",
        "messages": [
            _msg("in", (10, 12), "Hi, I saw your 2 BHK listing in Wakad on the website. "
                 "Is it still available? My budget is around ₹85-95 lakh.",
                 lang="en", intent="requirement"),
            _msg("out", (10, 25), "Hello Amit, yes it is available - 950 sq ft, 5th floor, "
                 "1 covered parking. I can share photos and the exact location.",
                 status=MessageStatus.READ),
            _msg("in", (10, 41), "Great. I work in Hinjawadi Phase 2, so Wakad or Hinjawadi "
                 "both work. Ready possession preferred.", lang="en", intent="requirement"),
            _msg("out", (11, 5), "Noted. I also have an 860 sq ft option in Hinjawadi Phase 1 "
                 "at ₹80.8 lakh - ready possession there too.", status=MessageStatus.DELIVERED),
            _msg("out", (11, 20), "Sharing both options now. Shall we plan a site visit this "
                 "Saturday?", status=MessageStatus.SENT),
            _msg("in", (14, 40), "Saturday works, please confirm the timing.",
                 lang="en", intent="enquiry"),
        ],
    },
    {
        "key": "imran",
        "contact": "imran",
        "days_ago": 8,
        "language": "en",
        "subject": "Kharadi 2 BHK resale offer",
        "messages": [
            _msg("in", (9, 45), "New listing - 2 BHK, 960 sqft, Kharadi, 12th floor, "
                 "₹1.24 Cr, RERA P52100023456. Ready possession. Brokerage 1%.",
                 lang="en", intent="property_offer"),
            _msg("out", (10, 2), "Thanks Imran bhai. Send photos and the society name, "
                 "I will check with my buyer.", status=MessageStatus.READ),
            _msg("in", (10, 15), "Floor plan attached for the Kharadi 2 BHK. Society is "
                 "Shubh Gateway, near EON IT Park.", kind=MessageKinds.DOCUMENT, lang="en",
                 intent="property_offer", media_name="Kharadi_2BHK_floor_plan.pdf",
                 media_mime="application/pdf"),
            _msg("out", (10, 40), "Received. Price looks slightly high for 960 sqft - is the "
                 "seller negotiable?", status=MessageStatus.DELIVERED),
            _msg("in", (11, 5), "Slight negotiation possible, ₹1.21-1.22 Cr final. Let me know "
                 "today.", lang="en", intent="property_offer"),
        ],
    },
    {
        "key": "neha",
        "contact": "neha",
        "days_ago": 1,
        "language": "hi",
        "subject": "3 BHK in Kharadi (voice note)",
        "messages": [
            _msg("in", (11, 10), "नमस्ते, मुझे खराडी या विमान नगर में 3 BHK फ्लैट चाहिए. "
                 "बजट 2 करोड़ तक है, लोन प्री-अप्रूव्ड है.",
                 lang="hi", intent="requirement"),
            _msg("out", (11, 22), "नमस्ते नेहा जी, खराडी में 3 BHK के दो विकल्प हैं - एक "
                 "1480 sqft (₹2.19 Cr) और 1450 sqft (₹2.10 Cr).",
                 status=MessageStatus.READ),
            _msg("in", (18, 35), None, kind=MessageKinds.AUDIO, lang="hi",
                 intent="requirement",
                 transcript="Hello, mera naam Neha Agarwal hai. Mujhe Kharadi ya Viman Nagar "
                 "me 3 BHK chahiye, budget do crore tak. Ready possession ho to aur better. "
                 "Aap shaam ko call kar sakte hain.",
                 transcript_lang="hi", transcript_provider="elevenlabs", duration=34.5),
            _msg("out", (18, 50), "Thanks for the voice note, Neha. I will call you this "
                 "evening with two shortlisted options.", status=MessageStatus.DELIVERED),
            _msg("in", (19, 5), "ठीक है, शाम 7 बजे के बाद कॉल कीजिए.",
                 lang="hi", intent="general"),
        ],
    },
    {
        "key": "prajakta",
        "contact": "prajakta",
        "days_ago": 7,
        "language": "en",
        "subject": "1 BHK on rent in Viman Nagar / Kharadi",
        "messages": [
            _msg("in", (12, 5), "1bhk viman nagar ya kharadi side chahiye, budget 15-20k, "
                 "semi furnished, immediate shift", lang="en", intent="requirement"),
            _msg("out", (12, 30), "Hi Prajakta, I have a 610 sqft 1 BHK in Viman Nagar at "
                 "₹16,500/month, semi-furnished, available immediately.",
                 status=MessageStatus.READ),
            _msg("in", (13, 2), "Photos bhej dijiye aur deposit kitna hai?",
                 lang="en", intent="enquiry"),
            _msg("out", (13, 20), "Deposit is ₹33,000 (2 months) plus ₹2,500 maintenance. "
                 "Sending photos now.", status=MessageStatus.DELIVERED),
        ],
    },
    {
        "key": "vikram",
        "contact": "vikram",
        "days_ago": 9,
        "language": "en",
        "subject": "Moshi 3 guntha NA plot",
        "messages": [
            _msg("in", (10, 20), "Moshi me 3 guntha NA plot available aahe, survey 212/3, "
                 "price 55 lakh. Clear title, ready for registry.",
                 lang="en", intent="property_offer"),
            _msg("out", (10, 45), "Vikram ji, area in sq ft please? And is the approach road "
                 "30 ft?", status=MessageStatus.READ),
            _msg("in", (11, 5), None, kind=MessageKinds.AUDIO, lang="mr",
                 intent="property_offer",
                 transcript="नमस्कार, विक्रम शिंदे बोलतोय. मोशी येथे तीन गुंठा प्लॉट आहे, "
                 "सर्व्हे नंबर २१२/३. रस्ता ३० फूट आहे आणि टायटल क्लिअर आहे. किंमत ५५ लाख बोलतोय.",
                 transcript_lang="mr", transcript_provider="simulator", duration=41.2),
            _msg("out", (11, 25), "Thanks, noted. I will share this with two investors looking "
                 "for NA plots in Moshi.", status=MessageStatus.DELIVERED),
        ],
    },
    {
        "key": "farah",
        "contact": "farah",
        "days_ago": 2,
        "language": "en",
        "subject": "4 BHK villa in Kalyani Nagar / Koregaon Park",
        "messages": [
            _msg("in", (10, 5), "Hello, I'm looking for a 4 BHK villa in Kalyani Nagar or "
                 "Koregaon Park. Budget up to ₹5 crore. Ready to move with parking for two "
                 "cars.", lang="en", intent="requirement"),
            _msg("out", (10, 32), "Hi Farah, we have two villa options - one at ₹4.2 Cr in "
                 "Kalyani Nagar and a larger one in Koregaon Park at ₹4.8 Cr. Both have "
                 "covered parking for two cars.", status=MessageStatus.READ),
            _msg("in", (11, 0), "That sounds good. Can I visit this weekend? Also send me the "
                 "floor plans.", lang="en", intent="enquiry"),
            _msg("out", (11, 15), "Sure, Saturday 11 am works. I'll WhatsApp the floor plans "
                 "today.", status=MessageStatus.DELIVERED),
        ],
    },
    {
        "key": "sunita",
        "contact": "sunita",
        "relative": True,
        "language": "mr",
        "subject": "Kothrud 2 BHK for sale",
        "messages": [
            _msg("in", None, "नमस्कार, कोथरूड मध्ये २ बीएचके फ्लॅट विकायचा आहे. १०१० "
                 "चौ.फूट, ४थ्या मजल्यावर. किंमत १.५५ कोटी.",
                 lang="mr", intent="property_offer", minutes_ago=52),
            _msg("out", None, "नमस्कार सुनीता ताई, माहिती मिळाली. मी दोन ग्राहकांना "
                 "कळवतो आणि आज संध्याकाळी कॉल करतो.", status=MessageStatus.READ,
                 minutes_ago=35),
            _msg("in", None, "ठीक आहे. कागदपत्रे तयार आहेत - ७/१२ आणि रेडी रेकनर आहे.",
                 lang="mr", intent="enquiry", minutes_ago=18),
            _msg("out", None, "उत्तम. कृपया ७/१२ ची प्रत पाठवा, मी तपासून सांगतो.",
                 status=MessageStatus.SENT, minutes_ago=6),
        ],
    },
    {
        "key": "anjali",
        "contact": "anjali",
        "days_ago": 4,
        "language": "en",
        "subject": "Furnished 2 BHK on rent in Baner / Aundh",
        "messages": [
            _msg("in", (14, 10), "Hi, I'm relocating from Mumbai next month. Looking for a "
                 "furnished 2 BHK on rent in Baner or Aundh, budget ₹25-35k.",
                 lang="en", intent="requirement"),
            _msg("out", (14, 35), "Hi Anjali, we have a furnished 2 BHK in Baner at "
                 "₹28,000/month with a ₹84,000 deposit. Available from next week.",
                 status=MessageStatus.READ),
            _msg("in", (15, 2), "That could work. Is it close to Baner Road and does it have "
                 "a lift?", lang="en", intent="enquiry"),
            _msg("out", (15, 20), "Yes - it's off Baner Road with a lift, covered parking and "
                 "24x7 security. I can arrange a video walkthrough tomorrow.",
                 status=MessageStatus.DELIVERED),
        ],
    },
    {
        "key": "praveen",
        "contact": "praveen",
        "days_ago": 6,
        "language": "en",
        "subject": "Kothrud 2 BHK ready possession",
        "messages": [
            _msg("in", (11, 30), "Kothrud me 2 BHK ready possession flat hai - 890 sqft, "
                 "4th floor, ₹1.56 Cr. RERA P52100045678. Client ka number deta hoon.",
                 lang="en", intent="property_offer"),
            _msg("out", (11, 50), "Bhej do Praveen ji. Photos aur society ka naam bhi bhejna.",
                 status=MessageStatus.READ),
            _msg("in", (12, 15), "Society: Vanaz Corner, photos bhej diye hain. Client site "
                 "visit ke liye ready hai.", lang="en", intent="property_offer"),
        ],
    },
    {
        "key": "ganesh",
        "contact": "ganesh",
        "days_ago": 5,
        "language": "en",
        "subject": "Camp shop + Baner office",
        "messages": [
            _msg("in", (16, 10), "Camp me shop available hai - 350 sqft, ground floor, "
                 "₹58 lakh. Rent pe bhi de sakte hain 45k/month.",
                 lang="en", intent="property_offer"),
            _msg("out", (16, 35), "Ganesh ji, frontage kitna hai? Aur Baner office rent ka "
                 "kya scene hai?", status=MessageStatus.DELIVERED),
            _msg("in", (17, 0), "Frontage 12 ft, main road pe hai. Baner office 1200 sqft, "
                 "rent 90k, semi furnished.", lang="en", intent="property_offer"),
        ],
    },
]


# ---------------------------------------------------------------------------
# Extractions (6 applied + 2 low-confidence for the review queue)
# ---------------------------------------------------------------------------

EXTRACTION_SPECS: list[dict[str, Any]] = [
    {
        "key": "E1",
        "conv": "amit",
        "msg": 0,
        "kind": ExtractionKinds.REQUIREMENT,
        "confidence": 0.91,
        "status": ExtractionStatus.APPLIED,
        "apply": ("requirement", "B1"),
        "payload": {
            "intent": "requirement",
            "language": "en",
            "summary": "Buyer wants a ready-possession 2 BHK in Wakad or Hinjawadi, "
            "budget ₹85-95 lakh.",
            "confidence": 0.91,
            "requirement": {
                "intent": "buy",
                "property_types": ["flat"],
                "localities": ["Wakad", "Hinjawadi"],
                "budget_min_inr": 8_500_000,
                "budget_max_inr": 9_500_000,
                "bhk": [2],
                "urgency": "immediate",
                "notes": "Works in Hinjawadi Phase 2; ready possession preferred.",
            },
            "contact_name": "Amit Kulkarni",
            "missing_fields": [],
            "warnings": [],
        },
    },
    {
        "key": "E2",
        "conv": "imran",
        "msg": 0,
        "kind": ExtractionKinds.PROPERTY,
        "confidence": 0.88,
        "status": ExtractionStatus.APPLIED,
        "apply": ("property", "D2a"),
        "payload": {
            "intent": "property_offer",
            "language": "en",
            "summary": "Broker offered a 960 sq ft 2 BHK resale flat in Kharadi at ₹1.24 Cr.",
            "confidence": 0.88,
            "property": {
                "transaction_type": "sale",
                "property_type": "flat",
                "locality": "Kharadi",
                "city": "Pune",
                "bhk": 2,
                "area_sqft": 960,
                "price_inr": 12_400_000,
                "rera_id": "P52100023456",
                "floor_no": 12,
                "notes": "Ready possession; brokerage 1%.",
            },
            "contact_name": "Imran Shaikh",
            "missing_fields": ["pincode"],
            "warnings": [],
        },
    },
    {
        "key": "E3",
        "conv": "neha",
        "msg": 2,
        "kind": ExtractionKinds.REQUIREMENT,
        "confidence": 0.76,
        "status": ExtractionStatus.APPLIED,
        "apply": ("requirement", "B2"),
        "payload": {
            "intent": "requirement",
            "language": "hi",
            "summary": "Neha wants a 3 BHK in Kharadi or Viman Nagar up to ₹2 crore; loan "
            "pre-approved.",
            "confidence": 0.76,
            "requirement": {
                "intent": "buy",
                "property_types": ["flat"],
                "localities": ["Kharadi", "Viman Nagar"],
                "budget_min_inr": 17_000_000,
                "budget_max_inr": 23_000_000,
                "bhk": [3],
                "urgency": "one_to_three_months",
                "loan_required": True,
                "notes": "Voice note in Hindi; ready possession preferred.",
            },
            "contact_name": "Neha Agarwal",
            "missing_fields": [],
            "warnings": ["Localities inferred from the voice-note transcript."],
        },
    },
    {
        "key": "E4",
        "conv": "sunita",
        "msg": 0,
        "kind": ExtractionKinds.PROPERTY,
        "confidence": 0.83,
        "status": ExtractionStatus.APPLIED,
        "apply": ("property", "D1a"),
        "payload": {
            "intent": "property_offer",
            "language": "mr",
            "summary": "Owner listed a 1010 sq ft 2 BHK in Kothrud at ₹1.55 crore.",
            "confidence": 0.83,
            "property": {
                "transaction_type": "sale",
                "property_type": "flat",
                "locality": "Kothrud",
                "city": "Pune",
                "bhk": 2,
                "area_sqft": 1010,
                "price_inr": 15_500_000,
                "floor_no": 4,
                "notes": "Documents ready (7/12, ready reckoner).",
            },
            "contact_name": "Sunita Patil",
            "missing_fields": ["rera_id"],
            "warnings": [],
        },
    },
    {
        "key": "E5",
        "conv": "praveen",
        "msg": 0,
        "kind": ExtractionKinds.PROPERTY,
        "confidence": 0.86,
        "status": ExtractionStatus.APPLIED,
        "apply": ("property", "F7"),
        "payload": {
            "intent": "property_offer",
            "language": "en",
            "summary": "Broker shared a 890 sq ft 2 BHK in Kothrud at ₹1.56 crore.",
            "confidence": 0.86,
            "property": {
                "transaction_type": "sale",
                "property_type": "flat",
                "locality": "Kothrud",
                "city": "Pune",
                "bhk": 2,
                "area_sqft": 890,
                "price_inr": 15_600_000,
                "rera_id": "P52100045678",
                "floor_no": 4,
            },
            "contact_name": "Praveen Jadhav",
            "missing_fields": [],
            "warnings": [],
        },
    },
    {
        "key": "E6",
        "conv": "ganesh",
        "msg": 0,
        "kind": ExtractionKinds.PROPERTY,
        "confidence": 0.80,
        "status": ExtractionStatus.APPLIED,
        "apply": ("property", "C2"),
        "payload": {
            "intent": "property_offer",
            "language": "en",
            "summary": "Ground-floor shop in Camp, 350 sq ft, ₹58 lakh, rent possible.",
            "confidence": 0.80,
            "property": {
                "transaction_type": "sale",
                "property_type": "shop",
                "locality": "Camp",
                "city": "Pune",
                "area_sqft": 350,
                "floor_no": 0,
                "price_inr": 5_800_000,
                "notes": "Owner may also rent it at ₹45,000/month.",
            },
            "contact_name": "Ganesh Kale",
            "missing_fields": ["pincode"],
            "warnings": [],
        },
    },
    {
        "key": "E7",
        "conv": "prajakta",
        "msg": 0,
        "kind": ExtractionKinds.REQUIREMENT,
        "confidence": 0.42,
        "status": ExtractionStatus.NEEDS_REVIEW,
        "apply": None,
        "payload": {
            "intent": "requirement",
            "language": "en",
            "summary": "Hinglish rent enquiry - 1 BHK in Viman Nagar/Kharadi, ₹15-20k, "
            "immediate shift.",
            "confidence": 0.42,
            "requirement": {
                "intent": "rent",
                "property_types": ["flat"],
                "localities": ["Viman Nagar", "Kharadi"],
                "budget_min_inr": 15_000,
                "budget_max_inr": 20_000,
                "bhk": [1],
                "notes": "Furnishing and exact move-in date unclear.",
            },
            "contact_name": "Prajakta Joshi",
            "missing_fields": ["furnishing", "possession_by"],
            "warnings": ["Low confidence: budget and locality inferred from Hinglish shorthand."],
        },
    },
    {
        "key": "E8",
        "conv": "vikram",
        "msg": 0,
        "kind": ExtractionKinds.PROPERTY,
        "confidence": 0.38,
        "status": ExtractionStatus.NEEDS_REVIEW,
        "apply": None,
        "payload": {
            "intent": "property_offer",
            "language": "en",
            "summary": "Moshi land offer - 3 guntha NA plot, ₹55 lakh, survey 212/3.",
            "confidence": 0.38,
            "property": {
                "transaction_type": "sale",
                "property_type": "plot",
                "locality": "Moshi",
                "city": "Pune",
                "area_value": 3,
                "area_unit": "guntha",
                "price_inr": 5_500_000,
                "survey_number": "212/3",
            },
            "contact_name": "Vikram Shinde",
            "missing_fields": ["cts_number", "land_use", "pincode"],
            "warnings": ["Low confidence: unit conversion and survey reference need checking."],
        },
    },
]

#: Reply drafts: 3 pending + 1 already sent (linked to an outbound message).
REPLY_DRAFT_SPECS: list[dict[str, Any]] = [
    {
        "key": "D-hi",
        "conv": "neha",
        "msg": 2,
        "language": "hi",
        "status": ReplyStatus.DRAFT,
        "body": "नमस्ते नेहा जी, खराडी में 3 BHK के दो विकल्प उपलब्ध हैं - ₹2.10 करोड़ से "
        "शुरू. क्या मैं आपको फोटो और फ्लोर प्लान भेज सकता हूँ?",
    },
    {
        "key": "D-mr",
        "conv": "sunita",
        "msg": 0,
        "language": "mr",
        "status": ReplyStatus.DRAFT,
        "body": "नमस्कार सुनीता ताई, कोथरूड येथील २ बीएचके फ्लॅटची माहिती मिळाली. किंमत आणि "
        "कागदपत्रे तपासून उद्या सकाळी तुम्हाला कळवतो.",
    },
    {
        "key": "D-en",
        "conv": "farah",
        "msg": 0,
        "language": "en",
        "status": ReplyStatus.DRAFT,
        "body": "Hi Farah, based on your brief I have two ready-to-move villa options in "
        "Kalyani Nagar (₹4.2 Cr) and Koregaon Park (₹4.8 Cr). Can I arrange a visit this "
        "Saturday at 11 am?",
    },
    {
        "key": "D-sent",
        "conv": "amit",
        "msg": 0,
        "language": "en",
        "status": ReplyStatus.SENT,
        "sent_msg": 4,
        "body": "Hi Amit, sharing two 2 BHK options in Wakad and Hinjawadi within ₹85-95 "
        "lakh. Both are ready possession - details and photos attached.",
    },
]


# ---------------------------------------------------------------------------
# Calls (6) and follow-up tasks (4)
# ---------------------------------------------------------------------------

CALL_SPECS: list[dict[str, Any]] = [
    {
        "key": "CALL1",
        "contact": "amit",
        "conv": "amit",
        "direction": Directions.INBOUND,
        "status": CallStatus.COMPLETED,
        "outcome": CallOutcome.CONNECTED,
        "days_ago": 10,
        "at": (10, 30),
        "duration": 185,
        "language": "en",
        "transcript": "Owner: Good morning, MPK Realty. How can I help?\n"
        "Buyer: Hi, this is Amit Kulkarni. I saw your Wakad 2 BHK listing - is it still "
        "available?\n"
        "Owner: Yes, it is. I am also sending you a Hinjawadi option at ₹80.8 lakh.\n"
        "Buyer: Perfect, please share both. I can visit on Saturday.",
        "summary": "Amit Kulkarni is an active 2 BHK buyer in Wakad/Hinjawadi with an "
        "₹85-95 lakh budget and wants ready possession.",
        "next_action": "Share both listings and confirm the Saturday site visit.",
    },
    {
        "key": "CALL2",
        "contact": "neha",
        "conv": "neha",
        "direction": Directions.INBOUND,
        "status": CallStatus.NO_ANSWER,
        "outcome": CallOutcome.MISSED,
        "days_ago": 1,
        "at": (19, 20),
        "duration": None,
        "language": "hi",
        "transcript": None,
        "summary": "Missed call from Neha Agarwal; she followed up with a WhatsApp voice note "
        "about a 3 BHK in Kharadi.",
        "next_action": "Call back Neha tomorrow morning.",
    },
    {
        "key": "CALL3",
        "contact": "farah",
        "conv": "farah",
        "direction": Directions.OUTBOUND,
        "status": CallStatus.COMPLETED,
        "outcome": CallOutcome.FOLLOW_UP,
        "days_ago": 2,
        "at": (16, 5),
        "duration": 320,
        "language": "en",
        "transcript": "Owner: Hi Farah, this is Praveen from MPK Realty about the villas.\n"
        "Buyer: Yes, I saw the two options you sent. The Kalyani Nagar one looks better.\n"
        "Owner: Both are ready to move. The Koregaon Park villa is larger at 2400 sq ft.\n"
        "Buyer: Let's do a site visit on Saturday morning - please confirm by Friday.",
        "summary": "Farah Khan confirmed she wants a ready-to-move 4 BHK villa in Kalyani "
        "Nagar or Koregaon Park up to ₹5 crore.",
        "next_action": "Arrange the Kalyani Nagar villa visit for Saturday 11 am.",
    },
    {
        "key": "CALL4",
        "contact": "sunita",
        "conv": "sunita",
        "direction": Directions.INBOUND,
        "status": CallStatus.COMPLETED,
        "outcome": CallOutcome.CONNECTED,
        "rel_minutes": 62,
        "duration": 140,
        "language": "mr",
        "transcript": "Owner: नमस्कार, MPK Realty मधून बोलतोय.\n"
        "Seller: नमस्कार, कोथरूड मधील फ्लॅटबद्दल बोलत होते. किंमत १.५५ कोटी आहे.\n"
        "Owner: ठीक आहे ताई, कागदपत्रे तयार आहेत ना? मी दोन ग्राहकांना दाखवतो.",
        "summary": "Sunita Patil wants to sell her 1010 sq ft 2 BHK in Kothrud for ₹1.55 "
        "crore; documents are ready.",
        "next_action": "Verify the 7/12 and ready reckoner before sharing with buyers.",
    },
    {
        "key": "CALL5",
        "contact": "vikram",
        "conv": "vikram",
        "direction": Directions.INBOUND,
        "status": CallStatus.COMPLETED,
        "outcome": CallOutcome.INTERESTED,
        "days_ago": 9,
        "at": (12, 15),
        "duration": 95,
        "language": "hi",
        "transcript": "Owner: Namaste Vikram ji, MPK Realty se.\n"
        "Seller: Moshi me teen guntha plot hai, 55 lakh. Survey number 212/3 hai.\n"
        "Owner: Theek hai, main do investors ko bhejta hoon.",
        "summary": "Vikram Shinde offered a 3 guntha NA plot in Moshi at ₹55 lakh with clear "
        "title.",
        "next_action": "Collect the survey number and title documents.",
    },
    {
        "key": "CALL6",
        "contact": "prajakta",
        "conv": "prajakta",
        "direction": Directions.OUTBOUND,
        "status": CallStatus.NO_ANSWER,
        "outcome": CallOutcome.MISSED,
        "days_ago": 7,
        "at": (17, 50),
        "duration": None,
        "language": "en",
        "transcript": None,
        "summary": "Outbound call to Prajakta Joshi missed; she had asked for rent photos and "
        "deposit details.",
        "next_action": "WhatsApp the 1 BHK photos and call again in the evening.",
    },
]

TASK_SPECS: list[dict[str, Any]] = [
    {
        "key": "T1",
        "title": "Share shortlisted Kharadi 3 BHK options with Neha",
        "contact": "neha",
        "requirement": "B2",
        "status": TaskStatus.OPEN,
        "priority": "high",
        "due_days_ago": 0,
        "due_at": (18, 30),
        "notes": "She prefers ready possession and has a pre-approved home loan.",
    },
    {
        "key": "T2",
        "title": "Send Viman Nagar 1 BHK photos and call Prajakta back",
        "contact": "prajakta",
        "requirement": "R1",
        "status": TaskStatus.OPEN,
        "priority": "medium",
        "due_days_ago": 1,
        "due_at": (11, 0),
        "notes": "Deposit is ₹33,000 plus ₹2,500 maintenance.",
    },
    {
        "key": "T3",
        "title": "Site visit - Hinjawadi 2 BHK for Amit",
        "contact": "amit",
        "property": "F5",
        "status": TaskStatus.DONE,
        "priority": "medium",
        "created_days_ago": 5,
        "due_days_ago": 3,
        "due_at": (11, 0),
        "completed_days_ago": 2,
        "notes": "Buyer liked the society; comparing with the Wakad option.",
    },
    {
        "key": "T4",
        "title": "Follow up with Imran on the Kharadi 2 BHK price",
        "contact": "imran",
        "property": "D2a",
        "status": TaskStatus.OPEN,
        "priority": "high",
        "due_days_ago": -1,
        "due_at": (12, 0),
        "notes": "Seller may come down to ₹1.21-1.22 Cr.",
    },
]


# ---------------------------------------------------------------------------
# Contact / property / requirement creation
# ---------------------------------------------------------------------------


def _load_localities(session: Session) -> dict[str, Locality]:
    rows = session.execute(select(Locality).where(Locality.is_active.is_(True))).scalars().all()
    return {row.name: row for row in rows}


def _seed_localities_if_missing(session: Session) -> None:
    """Bootstrap is supposed to run first, but never depend on import order."""
    try:
        if _count(session, Locality) > 0:
            return
        from app.services import bootstrap

        bootstrap.seed_localities(session)
        session.flush()
        logger.info("Locality gazetteer was empty; seeded it from seed_data")
    except Exception:  # pragma: no cover - defensive, bootstrap is the normal path
        logger.warning("Could not seed the locality gazetteer", exc_info=True)


def _create_contacts(session: Session) -> dict[str, Contact]:
    """Create the 18 demo contacts; returns a slug -> Contact mapping."""
    now = utcnow()
    contacts: dict[str, Contact] = {}
    for index, spec in enumerate(CONTACT_SPECS):
        contact, _created = catalog.upsert_contact(
            session,
            phone=spec["phone"],
            name=spec["name"],
            channel=spec.get("source_channel") or Channels.WHATSAPP,
            whatsapp_id=str(spec["phone"]).lstrip("+"),
        )
        contact.company = spec.get("company")
        contact.email = spec.get("email")
        contact.roles = list(spec.get("roles") or [])
        contact.languages = list(spec.get("languages") or [])
        contact.tags = list(spec.get("tags") or [])
        contact.notes = spec.get("notes")
        contact.phone_raw = spec["phone"]
        contact.source_ref = f"demo-contact-{index + 1:02d}"
        contact.status = "active"
        contact.first_seen_at = _ist_at(spec.get("first_days_ago", 30), 10 + index % 8, (index * 7) % 60)
        contact.last_seen_at = _ist_at(spec.get("last_days_ago", 2), 11 + index % 7, (index * 11) % 60)
        contact.dedupe_fingerprint = _contact_fingerprint(contact)
        contact.quality_score = catalog.compute_quality_score(
            "contact",
            {"phone_e164": contact.phone_e164, "name": contact.name, "roles": contact.roles},
        )
        if contact.last_seen_at and contact.last_seen_at > now:
            contact.last_seen_at = now - timedelta(hours=2)
        contacts[spec["key"]] = contact
    session.flush()
    return contacts


def _property_payload(
    spec: dict[str, Any],
    contacts: dict[str, Contact],
    messages: dict[tuple[str, int], Message],
    localities: dict[str, Locality],
    index: int,
) -> dict[str, Any]:
    """Translate a demo listing spec into a ``catalog.create_property`` payload."""
    flags = set(spec.get("flags") or ())
    ptype = spec["ptype"]
    txn = spec["txn"]
    locality_name = spec.get("locality")
    locality = localities.get(locality_name) if locality_name else None
    landmark = _landmark_for(spec, index)
    area = spec.get("area")
    if "missing_area" in flags:
        area = None
    price: int | None
    if txn == TransactionTypes.SALE:
        price = spec.get("price")
        if "missing_price" in flags:
            price = None
        elif price is None:
            price = _sale_price(locality, area, float(spec.get("frac", 0.5)))
    else:
        price = spec.get("price")
        if "rent_sale_confusion" in flags:
            price = 12_500_000
    amenities = _amenities_for(spec, index)
    description = _describe(spec, price, amenities, index)
    source_msg = spec.get("src_msg")
    message = messages.get(source_msg) if source_msg else None
    building = spec.get("building") or BUILDINGS[index % len(BUILDINGS)]
    if ptype in (PropertyTypes.PLOT, PropertyTypes.LAND, PropertyTypes.AGRICULTURAL_LAND):
        survey = spec.get("survey")
        address = spec.get("address") or (
            f"Survey No. {survey}, {landmark}, {locality_name or 'Pune'}"
            if survey
            else f"{landmark}, {locality_name or 'Pune'}"
        )
    else:
        address = spec.get("address") or f"{building}, {landmark}, {locality_name}, Pune"

    data: dict[str, Any] = {
        "transaction_type": txn,
        "property_type": ptype,
        "city": "Pune",
        "status": spec.get("status", PropertyStatus.ACTIVE),
        "locality": locality_name,
        "address": address,
        "landmark": landmark,
        "availability": Availability.READY,
        "ownership_type": spec.get("ownership", OwnershipType.SOCIETY),
        "amenities": amenities,
        "photos": [],
        "description": description,
        "notes": spec.get("notes"),
        "verified": bool(spec.get("verified")),
        "price_negotiable": bool(spec.get("negotiable", True)),
        "source_label": "WhatsApp forward" if message else "Walk-in / phone enquiry",
    }
    title = spec.get("title")
    if title:
        data["title"] = title
    if spec.get("pincode"):
        data["pincode"] = spec["pincode"]
    if "missing_locality" in flags:
        data["locality"] = None
    # --- size ------------------------------------------------------------
    area_input = spec.get("area_input")
    if area_input:
        data["area_input_value"] = float(area_input[0])
        data["area_input_unit"] = str(area_input[1])
        data["plot_area_sqft"] = float(spec.get("plot_area") or area or 0) or None
    elif area is not None:
        data["area_sqft"] = float(area)
        if ptype in (PropertyTypes.FLAT, PropertyTypes.VILLA, PropertyTypes.ROWHOUSE):
            data["carpet_area_sqft"] = round(float(area) * 0.82, 1)
    # --- configuration ---------------------------------------------------
    if spec.get("bhk") is not None:
        data["bhk"] = float(spec["bhk"])
        data["bathrooms"] = int(spec.get("bath") or spec["bhk"])
        data["balconies"] = int(spec.get("balc", 1))
    floor = spec.get("floor")
    if floor:
        data["floor_no"] = int(floor[0])
        data["total_floors"] = int(floor[1])
        if floor[0] == 0:
            data["floor_text"] = f"Ground floor of {floor[1]}"
        else:
            data["floor_text"] = f"{floor[0]}th floor of {floor[1]}"
    data["age_years"] = int(spec.get("age", 5))
    if spec.get("furn"):
        data["furnishing"] = spec["furn"]
    data["parking"] = spec.get("parking") or PARKINGS[index % len(PARKINGS)]
    data["facing"] = spec.get("facing") or FACINGS[index % len(FACINGS)]
    # --- money -----------------------------------------------------------
    if price is not None:
        data["price_inr"] = int(price)
    if txn == TransactionTypes.RENT and price:
        data["deposit_inr"] = int(spec.get("deposit") or price * 2)
        data["maintenance_inr"] = int(spec.get("maintenance") or 3_000)
    if spec.get("brokerage"):
        data["brokerage"] = spec["brokerage"]
    # --- legal / land ----------------------------------------------------
    if spec.get("rera"):
        data["rera_id"] = spec["rera"]
    if spec.get("survey"):
        data["survey_number"] = spec["survey"]
    if spec.get("cts"):
        data["cts_number"] = spec["cts"]
    if spec.get("khata"):
        data["khata_number"] = spec["khata"]
    if spec.get("land_use"):
        data["land_use"] = spec["land_use"]
    if spec.get("title_clear") is not None:
        data["title_clear"] = bool(spec["title_clear"])
    if spec.get("legal_notes"):
        data["legal_notes"] = spec["legal_notes"]
    return data


def _create_properties(
    session: Session,
    contacts: dict[str, Contact],
    messages: dict[tuple[str, int], Message],
    localities: dict[str, Locality],
) -> dict[str, Property]:
    properties: dict[str, Property] = {}
    now = utcnow()
    for index, spec in enumerate(PROPERTY_SPECS):
        payload = _property_payload(spec, contacts, messages, localities, index)
        source_contact = contacts[spec["source"]]
        source_msg = spec.get("src_msg")
        message = messages.get(source_msg) if source_msg else None
        prop = catalog.create_property(
            session,
            payload,
            source_channel=Channels.WHATSAPP if message else Channels.MANUAL,
            source_contact_id=source_contact.id,
            source_message_id=message.id if message else None,
            confidence=0.88 if message else 0.78,
        )
        days_ago = int(spec.get("days_ago", 1 + (index * 5) % 35))
        created = _ist_at(days_ago, 10 + index % 8, (index * 17) % 60)
        prop.created_at = created
        prop.updated_at = created + timedelta(hours=2)
        seen = created + timedelta(hours=6 + (index * 7) % 48, minutes=(index * 13) % 60)
        prop.last_seen_at = min(now - timedelta(minutes=30), seen)
        if prop.verified and not prop.verification_notes:
            prop.verification_notes = "Verified with the source contact on a call."
        properties[spec["key"]] = prop
    session.flush()
    return properties


def _create_requirements(
    session: Session,
    contacts: dict[str, Contact],
    messages: dict[tuple[str, int], Message],
) -> dict[str, Requirement]:
    requirements: dict[str, Requirement] = {}
    for index, spec in enumerate(REQUIREMENT_SPECS):
        source_msg = spec.get("src")
        message = messages.get(source_msg) if source_msg else None
        data: dict[str, Any] = {
            "contact_id": contacts[spec["contact"]].id,
            "intent": spec["intent"],
            "status": spec["status"],
            "property_types": list(spec["types"]),
            "localities": list(spec["localities"]),
            "pincodes": list(spec.get("pincodes") or []),
            "budget_min": spec["bmin"],
            "budget_max": spec["bmax"],
            "bhk": list(spec.get("bhk") or []),
            "furnishing": spec.get("furn"),
            "floor_preference": spec.get("floor_pref"),
            "facing_preference": spec.get("facing_pref"),
            "urgency": spec.get("urgency"),
            "purpose": spec.get("purpose"),
            "possession_by": spec.get("possession_by"),
            "notes": spec.get("notes"),
            "language": spec.get("language"),
            "parking_required": spec.get("parking"),
            "loan_required": spec.get("loan"),
        }
        if spec.get("area"):
            data["area_min_sqft"], data["area_max_sqft"] = spec["area"]
        req = catalog.create_requirement(
            session,
            data,
            source_channel=Channels.WHATSAPP if message else Channels.MANUAL,
            source_contact_id=contacts[spec["contact"]].id,
            source_message_id=message.id if message else None,
            confidence=0.82 if message else 0.7,
        )
        created = _ist_at(1 + (index * 3) % 28, 11 + index % 7, (index * 13) % 60)
        req.created_at = created
        req.updated_at = created + timedelta(hours=1)
        if spec["status"] in (RequirementStatus.MATCHING, RequirementStatus.SHARED):
            req.last_matched_at = created + timedelta(days=1, hours=2)
        requirements[spec["key"]] = req
    session.flush()
    return requirements


def _create_conversations(
    session: Session, contacts: dict[str, Contact]
) -> tuple[dict[str, Conversation], dict[tuple[str, int], Message]]:
    conversations: dict[str, Conversation] = {}
    messages: dict[tuple[str, int], Message] = {}
    external = 0
    for conv_index, spec in enumerate(CONVERSATION_SPECS):
        contact = contacts[spec["contact"]]
        conv = Conversation(
            contact_id=contact.id,
            channel=Channels.WHATSAPP,
            external_thread_id=f"demo-thread-{conv_index + 1:02d}",
            subject=spec["subject"],
            status=ConversationStatus.OPEN,
            unread_count=0,
            language=spec.get("language"),
        )
        session.add(conv)
        session.flush()
        timestamps: list[datetime] = []
        for msg_index, item in enumerate(spec["messages"]):
            external += 1
            if spec.get("relative"):
                received = utcnow() - timedelta(minutes=int(item.get("minutes_ago", 30)))
            else:
                hour, minute = item["at"]
                received = _ist_at(spec["days_ago"], hour, minute)
            timestamps.append(received)
            is_inbound = item["dir"] == Directions.INBOUND
            if is_inbound:
                status = MessageStatus.RECEIVED
            else:
                status = item.get("status") or (
                    MessageStatus.READ if msg_index % 3 == 0 else MessageStatus.DELIVERED
                )
            message = Message(
                conversation_id=conv.id,
                contact_id=contact.id,
                external_id=f"demo-wamid-{external:03d}",
                provider="simulator",
                direction=item["dir"],
                kind=item["kind"],
                status=status,
                body=item.get("body"),
                transcript=item.get("transcript"),
                transcript_language=item.get("transcript_lang"),
                transcript_provider=item.get("transcript_provider"),
                media_mime=item.get("media_mime"),
                media_original_name=item.get("media_name"),
                media_duration_sec=item.get("duration"),
                language=item.get("lang"),
                intent=item.get("intent") if is_inbound else None,
                raw={"demo": True, "dataset": DEMO_DATASET_VERSION},
                received_at=received,
                created_at=received,
                updated_at=received,
            )
            session.add(message)
            messages[(spec["key"], msg_index)] = message
        session.flush()
        unread = 0
        for item in reversed(spec["messages"]):
            if item["dir"] == Directions.INBOUND:
                unread += 1
            else:
                break
        conv.created_at = timestamps[0] - timedelta(minutes=4)
        conv.updated_at = timestamps[-1]
        conv.last_message_at = timestamps[-1]
        last_item = spec["messages"][-1]
        conv.last_message_preview = truncate(
            str(last_item.get("body") or last_item.get("transcript") or "[media]"), 280
        )
        conv.unread_count = unread
        conversations[spec["key"]] = conv
    session.flush()
    return conversations, messages


def _create_extractions(
    session: Session,
    contacts: dict[str, Contact],
    messages: dict[tuple[str, int], Message],
    properties: dict[str, Property],
    requirements: dict[str, Requirement],
) -> dict[str, Extraction]:
    extractions: dict[str, Extraction] = {}
    for spec in EXTRACTION_SPECS:
        message = messages[(spec["conv"], spec["msg"])]
        payload = spec["payload"]
        applied_property_id = None
        applied_requirement_id = None
        apply = spec.get("apply")
        if apply:
            kind, key = apply
            if kind == "property":
                applied_property_id = properties[key].id
            else:
                applied_requirement_id = requirements[key].id
        created = (message.received_at or utcnow()) + timedelta(minutes=1)
        extraction = Extraction(
            message_id=message.id,
            contact_id=message.contact_id,
            kind=spec["kind"],
            provider="heuristic",
            model=None,
            prompt_version="heuristic-v1",
            source_text=message.body or message.transcript,
            raw_output=json.dumps(payload, ensure_ascii=False),
            parsed=payload,
            confidence=spec["confidence"],
            status=spec["status"],
            applied_property_id=applied_property_id,
            applied_requirement_id=applied_requirement_id,
            created_at=created,
            updated_at=created,
        )
        session.add(extraction)
        extractions[spec["key"]] = extraction
    session.flush()
    return extractions


# ---------------------------------------------------------------------------
# Review queue, drafts, calls, tasks, matches, quality run, settings
# ---------------------------------------------------------------------------


def _duplicate_score(first: Property, other: Property) -> tuple[float, list[str]]:
    try:
        from app.services import dedupe

        return dedupe.score_property_pair(first, other)
    except Exception:  # pragma: no cover - dedupe optional at seed time
        reasons = ["Same locality, configuration and price band"]
        if first.area_sqft and other.area_sqft:
            delta = abs(first.area_sqft - other.area_sqft) / max(first.area_sqft, other.area_sqft)
            reasons.append(f"Area within {delta:.0%}")
        return 0.82, reasons


def _choose_master(session: Session, props: list[Property]) -> Property:
    try:
        from app.services import dedupe

        return dedupe.choose_property_master(props)
    except Exception:  # pragma: no cover
        return props[0]


def _create_review_items(
    session: Session,
    contacts: dict[str, Contact],
    properties: dict[str, Property],
    extractions: dict[str, Extraction],
    messages: dict[tuple[str, int], Message],
) -> None:
    now = utcnow()
    # --- duplicate property groups --------------------------------------
    for group_index, group in enumerate(DUPLICATE_GROUPS):
        member_props = [properties[key] for key in group["members"]]
        master = _choose_master(session, member_props)
        scored: list[dict[str, Any]] = []
        best_score = 0.0
        best_reasons: list[str] = []
        for prop in member_props:
            if prop.id == master.id:
                scored.append({"property_id": prop.id, "score": 1.0})
                continue
            score, reasons = _duplicate_score(master, prop)
            best_score = max(best_score, score)
            if not best_reasons:
                best_reasons = list(reasons)
            scored.append({"property_id": prop.id, "score": round(float(score), 3)})
        severity = (
            Severities.HIGH
            if best_score >= 0.9 or len(member_props) >= 3
            else Severities.MEDIUM
        )
        review = ReviewItem(
            kind=ReviewKinds.DUPLICATE_PROPERTY,
            severity=severity,
            status=ReviewStatus.OPEN,
            title=f"Possible duplicate: {len(member_props)} listings in "
            f"{master.locality or master.city or 'Pune'}",
            detail=(
                f"{len(member_props)} listings look like the same property "
                f"(best score {best_score:.0%}). "
                f"Best evidence: {', '.join(best_reasons[:3]) or 'similar fields'}. "
                f"{group['note']}"
            ),
            entity_type="property",
            entity_id=master.id,
            payload={
                "master_id": master.id,
                "property_ids": sorted(prop.id for prop in member_props),
                "max_score": round(best_score, 3),
                "candidates": scored,
                "reasons": best_reasons[:5],
                "fingerprint": master.dedupe_fingerprint,
                "group_key": f"demo-dup-{group_index + 1}",
            },
            created_at=now - timedelta(days=2, hours=group_index * 5),
            updated_at=now - timedelta(days=2, hours=group_index * 5),
        )
        session.add(review)

    # --- duplicate contact pair -----------------------------------------
    first = contacts["rahul"]
    second = contacts["rahul_broker"]
    try:
        from app.services import dedupe

        contact_score, contact_reasons = dedupe.score_contact_pair(first, second)
    except Exception:  # pragma: no cover
        contact_score, contact_reasons = 0.79, ["Similar name (79%)"]
    session.add(
        ReviewItem(
            kind=ReviewKinds.DUPLICATE_CONTACT,
            severity=Severities.MEDIUM,
            status=ReviewStatus.OPEN,
            title="Possible duplicate contact: Rahul Deshmukh",
            detail=(
                "The buyer 'Rahul Deshmukh' and the broker 'Rahul Deshmukh (broker)' share a "
                "name but have different phone numbers. Keep them separate unless the owner "
                "confirms it is one person."
            ),
            entity_type="contact",
            entity_id=first.id,
            payload={
                "master_id": first.id,
                "candidate_ids": [first.id, second.id],
                "candidates": [
                    {"contact_id": first.id, "score": 1.0},
                    {"contact_id": second.id, "score": round(float(contact_score), 3)},
                ],
                "max_score": round(float(contact_score), 3),
                "reasons": list(contact_reasons),
            },
            created_at=now - timedelta(days=4),
            updated_at=now - timedelta(days=4),
        )
    )

    # --- deliberate integrity problems -----------------------------------
    created_integrity = 0
    for scenario_index, scenario in enumerate(INTEGRITY_SCENARIOS):
        prop = properties[scenario["property"]]
        created: list[ReviewItem] = []
        try:
            from app.services import integrity

            findings = integrity.check_property(session, prop)
            created = integrity.record_findings(session, "property", prop.id, findings)
            if created:
                session.flush()
        except Exception:  # pragma: no cover - integrity module optional at seed time
            logger.warning("Integrity check unavailable while seeding", exc_info=True)
        has_expected_rule = any(
            (item.payload or {}).get("rule") == scenario["rule"] for item in created
        )
        if not has_expected_rule:
            stamp = now - timedelta(days=1, hours=scenario_index % 12)
            session.add(
                ReviewItem(
                    kind=ReviewKinds.INTEGRITY,
                    severity=scenario["severity"],
                    status=ReviewStatus.OPEN,
                    title=scenario["title"],
                    detail=scenario["detail"],
                    entity_type="property",
                    entity_id=prop.id,
                    payload={
                        "rule": scenario["rule"],
                        "field": scenario["field"],
                        "suggested_value": scenario.get("suggested_value"),
                    },
                    created_at=stamp,
                    updated_at=stamp,
                )
            )
        created_integrity += 1
    session.flush()

    # --- low-confidence extraction items ---------------------------------
    for key, severity in (("E7", Severities.MEDIUM), ("E8", Severities.MEDIUM)):
        spec = next(item for item in EXTRACTION_SPECS if item["key"] == key)
        extraction = extractions[key]
        message = messages[(spec["conv"], spec["msg"])]
        payload = spec["payload"]
        stamp = (message.received_at or now) + timedelta(minutes=2)
        session.add(
            ReviewItem(
                kind=ReviewKinds.EXTRACTION,
                severity=severity,
                status=ReviewStatus.OPEN,
                title="Low-confidence extraction needs review",
                detail=(
                    f"The heuristic extractor is only {spec['confidence']:.0%} confident about "
                    f"this {spec['kind']} message. Missing fields: "
                    f"{', '.join(payload.get('missing_fields') or []) or 'none listed'}."
                ),
                entity_type="message",
                entity_id=message.id,
                payload={
                    "extraction_id": extraction.id,
                    "message_id": message.id,
                    "kind": spec["kind"],
                    "confidence": spec["confidence"],
                    "missing_fields": payload.get("missing_fields") or [],
                    "warnings": payload.get("warnings") or [],
                    "suggested_action": "Review the parsed fields, then apply or discard.",
                },
                source_extraction_id=extraction.id,
                created_at=stamp,
                updated_at=stamp,
            )
        )
    session.flush()
    logger.debug(
        "Seeded %s duplicate, %s integrity and 2 extraction review items",
        len(DUPLICATE_GROUPS) + 1,
        created_integrity,
    )


def _create_reply_drafts(
    session: Session,
    contacts: dict[str, Contact],
    conversations: dict[str, Conversation],
    messages: dict[tuple[str, int], Message],
) -> None:
    for spec in REPLY_DRAFT_SPECS:
        conversation = conversations[spec["conv"]]
        message = messages[(spec["conv"], spec["msg"])]
        created = (message.received_at or utcnow()) + timedelta(minutes=4)
        sent_message = messages[(spec["conv"], spec["sent_msg"])] if spec.get("sent_msg") else None
        draft = ReplyDraft(
            conversation_id=conversation.id,
            contact_id=contacts[spec["conv"]].id,
            in_reply_to_message_id=message.id,
            body=spec["body"],
            language=spec["language"],
            provider="heuristic",
            model=None,
            status=spec["status"],
            sent_message_id=sent_message.id if sent_message else None,
            created_at=created,
            updated_at=created,
        )
        session.add(draft)
    session.flush()


def _create_calls(
    session: Session,
    contacts: dict[str, Contact],
    conversations: dict[str, Conversation],
) -> None:
    for index, spec in enumerate(CALL_SPECS):
        contact = contacts[spec["contact"]]
        conversation = conversations[spec["conv"]]
        if spec.get("rel_minutes") is not None:
            started = utcnow() - timedelta(minutes=int(spec["rel_minutes"]))
        else:
            hour, minute = spec["at"]
            started = _ist_at(spec["days_ago"], hour, minute)
        duration = spec.get("duration")
        answered = started + timedelta(seconds=12) if duration else None
        ended = started + timedelta(seconds=duration) if duration else None
        inbound = spec["direction"] == Directions.INBOUND
        call = Call(
            contact_id=contact.id,
            conversation_id=conversation.id,
            provider="simulator",
            provider_call_id=f"demo-call-{index + 1:03d}",
            direction=spec["direction"],
            status=spec["status"],
            outcome=spec["outcome"],
            from_number=contact.phone_e164 if inbound else OWNER_PHONE,
            to_number=OWNER_PHONE if inbound else contact.phone_e164,
            started_at=started,
            answered_at=answered,
            ended_at=ended,
            duration_sec=duration,
            transcript=spec.get("transcript"),
            language=spec.get("language"),
            summary=spec.get("summary"),
            next_action=spec.get("next_action"),
            raw={"demo": True, "dataset": DEMO_DATASET_VERSION},
            confidence=0.84 if spec.get("transcript") else 0.6,
            created_at=started,
            updated_at=ended or started,
        )
        session.add(call)
    session.flush()


def _create_ai_usage(session: Session, messages: dict[tuple[str, int], Message]) -> None:
    """A little recent AI ledger so the dashboard counters are not all zero."""
    now = utcnow()
    voice = messages.get(("neha", 2))
    pending = messages.get(("prajakta", 0))
    rows = [
        AiUsage(
            provider="heuristic",
            model=None,
            purpose="extraction",
            chars_in=len(pending.body or "") if pending and pending.body else 84,
            chars_out=340,
            latency_ms=37,
            ok=True,
            created_at=now - timedelta(minutes=52),
        ),
        AiUsage(
            provider="elevenlabs",
            model="scribe_v1",
            purpose="transcription",
            chars_in=None,
            chars_out=len(voice.transcript or "") if voice and voice.transcript else 129,
            latency_ms=860,
            ok=True,
            created_at=now - timedelta(minutes=46),
        ),
        AiUsage(
            provider="heuristic",
            model=None,
            purpose="reply_draft",
            chars_in=96,
            chars_out=214,
            latency_ms=29,
            ok=True,
            created_at=now - timedelta(minutes=40),
        ),
        AiUsage(
            provider="heuristic",
            model=None,
            purpose="extraction",
            chars_in=71,
            chars_out=198,
            latency_ms=44,
            ok=True,
            created_at=_ist_at(2, 15, 20),
        ),
    ]
    session.add_all(rows)
    session.flush()


def _create_tasks(
    session: Session,
    contacts: dict[str, Contact],
    properties: dict[str, Property],
    requirements: dict[str, Requirement],
) -> None:
    now = utcnow()
    for spec in TASK_SPECS:
        hour, minute = spec["due_at"]
        due_at = _ist_at(spec["due_days_ago"], hour, minute)
        created_at = _ist_at(spec.get("created_days_ago", 6), 9, 30)
        completed_at = (
            _ist_at(spec["completed_days_ago"], 16, 0)
            if spec.get("completed_days_ago") is not None
            else None
        )
        task = Task(
            title=spec["title"],
            notes=spec.get("notes"),
            status=spec["status"],
            priority=spec["priority"],
            due_at=due_at,
            completed_at=completed_at,
            contact_id=contacts[spec["contact"]].id,
            property_id=properties[spec["property"]].id if spec.get("property") else None,
            requirement_id=(
                requirements[spec["requirement"]].id if spec.get("requirement") else None
            ),
            created_at=created_at,
            updated_at=completed_at or now,
        )
        session.add(task)
    session.flush()


def _reason(label: str, detail: str, impact: str = "positive") -> dict[str, Any]:
    return {"label": label, "detail": detail, "impact": impact}


def _create_matches(
    session: Session,
    properties: dict[str, Property],
    requirements: dict[str, Requirement],
) -> None:
    """Persist four explainable matches, preferring the real matching service."""
    wanted_pairs: list[tuple[str, str, float, list[dict[str, Any]]]] = [
        (
            "D3a",
            "B2",
            88.0,
            [
                _reason("Property type match", "flat is exactly what was requested."),
                _reason("Locality match", "Viman Nagar is inside the requested localities."),
                _reason("BHK match", "3 BHK exactly requested."),
                _reason("Within budget", "₹2.10 Cr fits the ₹2.30 Cr budget."),
            ],
        ),
        (
            "D3b",
            "B2",
            85.0,
            [
                _reason("Property type match", "flat is exactly what was requested."),
                _reason("Locality match", "Viman Nagar is inside the requested localities."),
                _reason("BHK match", "3 BHK exactly requested."),
                _reason("Within budget", "₹2.12 Cr fits the ₹2.30 Cr budget."),
            ],
        ),
        (
            "F1",
            "B4",
            83.0,
            [
                _reason("Locality match", "Baner is inside the requested localities."),
                _reason("BHK match", "2 BHK exactly requested."),
                _reason("Within budget", "₹1.38 Cr fits the ₹1.30-1.90 Cr range."),
            ],
        ),
        (
            "F3",
            "B4",
            78.0,
            [
                _reason("Locality match", "Balewadi is inside the requested localities."),
                _reason("BHK match", "2 BHK exactly requested."),
                _reason(
                    "Below budget range",
                    "₹1.24 Cr is slightly below the ₹1.30 Cr minimum; still a strong option.",
                    "neutral",
                ),
            ],
        ),
    ]
    service_matches: list[Match] = []
    try:
        from app.services import matching

        for requirement_key in ("B2", "B4"):
            produced = matching.match_requirement(
                session, requirements[requirement_key], limit=2
            )
            service_matches.extend(produced or [])
    except Exception:  # pragma: no cover - matching module optional at seed time
        logger.warning("Matching service unavailable while seeding demo matches", exc_info=True)
    session.flush()

    # Fill any gap with direct rows so the Matches page always has four examples.
    existing = {
        (int(match.property_id), int(match.requirement_id))
        for match in session.execute(select(Match)).scalars().all()
    }
    created_directly: list[Match] = []
    for property_key, requirement_key, score, reasons in wanted_pairs:
        prop = properties[property_key]
        req = requirements[requirement_key]
        if (prop.id, req.id) in existing:
            continue
        match = Match(
            property_id=prop.id,
            requirement_id=req.id,
            score=score,
            reasons=reasons,
            status=MatchStatus.SUGGESTED,
            owner_note="Shared with the buyer on WhatsApp" if score >= 80 else None,
        )
        session.add(match)
        created_directly.append(match)
        existing.add((prop.id, req.id))
    if created_directly:
        session.flush()

    all_matches = list(session.execute(select(Match)).scalars().all())
    all_matches.sort(key=lambda item: float(item.score or 0.0), reverse=True)
    now = utcnow()
    for index, match in enumerate(all_matches):
        if index == 0:
            match.status = MatchStatus.SHARED
            match.shared_at = now - timedelta(days=1)
            match.owner_note = match.owner_note or "Shared with the buyer on WhatsApp"
        else:
            match.status = MatchStatus.SUGGESTED
            match.created_at = now - timedelta(days=2, hours=index)
            match.updated_at = now - timedelta(days=2, hours=index)
    session.flush()


def _write_quality_run(session: Session) -> None:
    counts = _counts(session)
    integrity_count = counts["integrity_review_items"]
    duplicate_pairs = 6  # D1:1, D2:3, D3:1, D4:1
    low_confidence = counts["extraction_review_items"]
    now = utcnow()
    session.add(
        DataQualityRun(
            started_at=now - timedelta(hours=3),
            finished_at=now - timedelta(hours=3) + timedelta(seconds=4, milliseconds=120),
            score=79.5,
            stats={
                "seeded": True,
                "dataset_version": DEMO_DATASET_VERSION,
                "properties": counts["properties"],
                "contacts": counts["contacts"],
                "requirements": counts["requirements"],
                "conversations": counts["conversations"],
                "messages": counts["messages"],
                "calls": counts["calls"],
                "duplicate_groups": len(DUPLICATE_GROUPS),
                "duplicate_pairs": duplicate_pairs,
                "integrity_findings": integrity_count,
                "extraction_needs_review": low_confidence,
                "review_items_created": counts["review_items"],
                "duration_ms": 4120,
                "thresholds": {
                    "review": 0.75,
                    "auto_merge": 0.92,
                    "auto_merge_enabled": False,
                },
            },
            findings_count=integrity_count + duplicate_pairs + low_confidence,
            triggered_by="seed",
        )
    )
    session.flush()


def _apply_settings(session: Session) -> None:
    settings_store.set_value(session, "demo_mode", True)
    settings_store.set_value(session, "business_name", BUSINESS_NAME)
    settings_store.set_value(session, "business_tagline", BUSINESS_TAGLINE)
    settings_store.set_value(session, "business_city", "Pune")
    settings_store.set_value(session, "owner_name", OWNER_NAME)
    settings_store.set_value(session, "owner_phone", OWNER_PHONE)
    settings_store.set_value(session, "default_language", "en")
    settings_store.set_value(session, "reply_languages", ["en", "hi", "mr"])


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def database_is_empty(session: Session) -> bool:
    """True only when there is no property **and** no contact yet.

    Re-running the application therefore never appends a second demo data set:
    bootstrap checks this before calling :func:`seed_demo_data`.
    """
    try:
        session.flush()
    except Exception:  # pragma: no cover - a broken session is not "empty"
        logger.warning("Could not flush before the demo-data emptiness check", exc_info=True)
    properties = _count(session, Property)
    contacts = _count(session, Contact)
    return properties == 0 and contacts == 0


def _counts(session: Session) -> dict[str, int]:
    session.flush()
    return {
        "contacts": _count(session, Contact),
        "properties": _count(session, Property),
        "requirements": _count(session, Requirement),
        "conversations": _count(session, Conversation),
        "messages": _count(session, Message),
        "calls": _count(session, Call),
        "tasks": _count(session, Task),
        "matches": _count(session, Match),
        "extractions": _count(session, Extraction),
        "reply_drafts": _count(session, ReplyDraft),
        "review_items": _count(session, ReviewItem),
        "duplicate_review_items": _count(
            session,
            ReviewItem,
            ReviewItem.kind.in_((ReviewKinds.DUPLICATE_PROPERTY, ReviewKinds.DUPLICATE_CONTACT)),
        ),
        "integrity_review_items": _count(
            session, ReviewItem, ReviewItem.kind == ReviewKinds.INTEGRITY
        ),
        "extraction_review_items": _count(
            session, ReviewItem, ReviewItem.kind == ReviewKinds.EXTRACTION
        ),
        "data_quality_runs": _count(session, DataQualityRun),
        "ai_usage": _count(session, AiUsage),
        "settings": _count(session, AppSetting),
    }


def _seed_all(session: Session) -> None:
    """Insert the complete demo data set (assumes an empty business database)."""
    _seed_localities_if_missing(session)
    localities = _load_localities(session)
    if not localities:  # pragma: no cover - packaging issue
        logger.warning("Demo data will have no canonical localities (gazetteer missing)")
    contacts = _create_contacts(session)
    conversations, messages = _create_conversations(session, contacts)
    properties = _create_properties(session, contacts, messages, localities)
    requirements = _create_requirements(session, contacts, messages)
    extractions = _create_extractions(session, contacts, messages, properties, requirements)
    _create_review_items(session, contacts, properties, extractions, messages)
    _create_reply_drafts(session, contacts, conversations, messages)
    _create_calls(session, contacts, conversations)
    _create_ai_usage(session, messages)
    _create_tasks(session, contacts, properties, requirements)
    _create_matches(session, properties, requirements)
    _write_quality_run(session)
    _apply_settings(session)
    session.flush()


def seed_demo_data(session: Session) -> dict[str, int]:
    """Create the demo business data set and return row counts.

    Safe to call more than once: when the database already contains properties
    or contacts the function only reports the current counts.  All inserts run
    inside a SAVEPOINT, so an unexpected error rolls the whole data set back and
    the caller never commits a half-seeded workspace.
    """
    session.flush()
    if not database_is_empty(session):
        logger.info("Demo data skipped: database already has properties or contacts")
        return _counts(session)

    nested = session.begin_nested()
    try:
        _seed_all(session)
        nested.commit()
    except Exception:
        nested.rollback()
        logger.exception("Demo data seeding failed and was rolled back")
        raise
    counts = _counts(session)
    logger.info("Demo data seeded: %s", counts)
    return counts


__all__ = ["DEMO_DATASET_VERSION", "database_is_empty", "seed_demo_data"]
