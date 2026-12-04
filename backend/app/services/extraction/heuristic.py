"""Deterministic, offline extraction from one message.

This is the fallback (and default) extractor when no LLM API key is configured:
fast, explainable, deterministic and good enough for typical Pune broker /
buyer WhatsApp messages such as::

    "2 BHK flat available for sale in Kothrud, 950 sqft, 85 lakh, 3rd floor,
     semi furnished, good society, contact 98220xxxxx"
    "plot 2.5 guntha in Hinjawadi 45 lakh negotiable, survey no 123/4"
    "requirement 3BHK Baner budget 1.4 crore ready possession"
    "2bhk rent available wakad 25k per month deposit 1 lakh"
    "1 acre agricultural land near Saswad 60 lakh"
    "shop 400 sqft kharadi 45k rent"

Rules: classify into property_offer / requirement / enquiry / general / spam,
only fill fields that are actually present in the text, and expose a 0..1
confidence so uncertain extractions land in the review queue.
"""

from __future__ import annotations

import logging
import re

from app.models.enums import (
    PropertyTypes,
    RequirementIntent,
    TransactionTypes,
)
from app.schemas.extraction import ExtractionPayload, ExtractedProperty, ExtractedRequirement
from app.services import nlp
from app.services.nlp import (
    clean_message_text,
    detect_language,
    devanagari_digits_to_ascii,
    extract_area_mention,
    extract_bhk_values,
    extract_price_fields,
    find_amenities,
    find_locality_mentions,
    format_inr,
    normalize_availability,
    normalize_furnishing,
    normalize_property_type,
    normalize_purpose,
    normalize_requirement_intent,
    normalize_transaction_type,
    normalize_urgency,
    parse_price_range,
)

logger = logging.getLogger(__name__)

INTENT_PROPERTY_OFFER = "property_offer"
INTENT_REQUIREMENT = "requirement"
INTENT_ENQUIRY = "enquiry"
INTENT_GENERAL = "general"
INTENT_SPAM = "spam"

INTENT_VALUES = (
    INTENT_PROPERTY_OFFER,
    INTENT_REQUIREMENT,
    INTENT_ENQUIRY,
    INTENT_GENERAL,
    INTENT_SPAM,
)

_INTENT_ALIASES = {
    "property": INTENT_PROPERTY_OFFER,
    "property_offer": INTENT_PROPERTY_OFFER,
    "offer": INTENT_PROPERTY_OFFER,
    "listing": INTENT_PROPERTY_OFFER,
    "sale": INTENT_PROPERTY_OFFER,
    "rent": INTENT_PROPERTY_OFFER,
    "requirement": INTENT_REQUIREMENT,
    "buyer_requirement": INTENT_REQUIREMENT,
    "buy_requirement": INTENT_REQUIREMENT,
    "rent_requirement": INTENT_REQUIREMENT,
    "demand": INTENT_REQUIREMENT,
    "enquiry": INTENT_ENQUIRY,
    "inquiry": INTENT_ENQUIRY,
    "question": INTENT_ENQUIRY,
    "general": INTENT_GENERAL,
    "chat": INTENT_GENERAL,
    "greeting": INTENT_GENERAL,
    "other": INTENT_GENERAL,
    "spam": INTENT_SPAM,
    "marketing": INTENT_SPAM,
    "promotional": INTENT_SPAM,
}


def normalize_intent(value: str | None) -> str:
    """Map a model-provided intent onto the five canonical intents."""
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _INTENT_ALIASES.get(text, INTENT_GENERAL)


# ---------------------------------------------------------------------------
# Classification vocabulary
# ---------------------------------------------------------------------------

_OFFER_MARKERS: tuple[tuple[str, int], ...] = (
    ("available for sale", 4),
    ("available for rent", 4),
    ("for sale", 3),
    ("for rent", 3),
    ("on sale", 2),
    ("on rent", 2),
    ("selling", 2),
    ("sale", 1),
    ("rent", 1),
    ("rental", 1),
    ("available", 1),
    ("negotiable", 1),
    ("विक्री", 3),
    ("विक्रीसाठी", 3),
    ("विकण्यासाठी", 3),
    ("विकायचे", 3),
    ("भाड्याने", 3),
    ("भाडे", 2),
    ("भाडं", 2),
    ("किराया", 2),
    ("bechna", 2),
    ("vikri", 3),
    ("vikaych", 3),
    ("bhade", 2),
    ("bhadyane", 3),
    ("kiraya", 2),
)

_REQUIREMENT_MARKERS: tuple[tuple[str, int], ...] = (
    ("requirement", 5),
    ("required", 4),
    ("looking for", 4),
    ("searching for", 4),
    ("want to buy", 4),
    ("want to rent", 4),
    ("wanted", 3),
    ("need", 2),
    ("want", 2),
    ("budget", 2),
    ("buyer", 2),
    ("purchase", 2),
    ("chahiye", 4),
    ("chahie", 4),
    ("chaiye", 4),
    ("pahije", 4),
    ("चाहिए", 4),
    ("चाहिये", 4),
    ("पाहिजे", 4),
    ("गरज", 4),
    ("आवश्यक", 3),
    ("हवे", 3),
    ("हवा", 3),
    ("बजट", 2),
    ("बजेट", 2),
    ("खरेदी", 3),
    ("kharidi", 3),
)

#: Unambiguous desire words: if one is present and no explicit availability
#: wording follows, the message is a buyer/tenant requirement even when it
#: mentions rent/budget/PG etc.
_REQUIREMENT_STRONG: tuple[str, ...] = (
    "requirement",
    "looking for",
    "searching for",
    "want to buy",
    "want to rent",
    "wanted",
    "chahiye",
    "chahie",
    "chaiye",
    "pahije",
    "चाहिए",
    "चाहिये",
    "पाहिजे",
    "गरज",
    "आवश्यक",
    "हवा",
    "हवे",
    "हवी",
)

#: Unambiguous "this is offered" wording.
_OFFER_STRONG: tuple[str, ...] = (
    "available for sale",
    "available for rent",
    "for sale",
    "for rent",
    "on sale",
    "on rent",
    "available",
    "selling",
    "विक्री",
    "विक्रीसाठी",
    "विकण्यासाठी",
    "विकायचे",
    "भाड्याने देणे",
    "भाड्याने दिले",
)

_ENQUIRY_MARKERS: tuple[tuple[str, int], ...] = (
    ("details", 2),
    ("detail", 1),
    ("more info", 2),
    ("information", 1),
    ("jankari", 2),
    ("जानकारी", 2),
    ("माहिती", 2),
    ("price", 1),
    ("rate", 1),
    ("kitna", 2),
    ("kitne", 2),
    ("kya", 2),
    ("kiti", 2),
    ("किती", 2),
    ("किंमत", 2),
    ("photos", 1),
    ("photo", 1),
    ("send photos", 2),
    ("is it available", 2),
    ("still available", 2),
    ("share", 1),
    ("batao", 1),
    ("बताओ", 1),
    ("sanga", 1),
    ("call me", 1),
)

_SPAM_STRONG: tuple[str, ...] = (
    "personal loan",
    "home loan approval",
    "loan approved",
    "pre-approved",
    "pre approved",
    "instant loan",
    "credit card",
    "insurance policy",
    "term plan",
    "mutual fund",
    "sip investment",
    "digital marketing",
    "seo service",
    "seo services",
    "website design",
    "web development",
    "work from home",
    "part time job",
    "earn money",
    "crypto",
    "bitcoin",
    "lottery",
    "you have won",
    "click here",
    "click the link",
    "guaranteed returns",
    "instagram followers",
    "visa service",
    "satta",
    "betting",
    "trading tips",
    "stock tips",
    "franchise opportunity",
)

_SPAM_WEAK: tuple[str, ...] = (
    "loan",
    "insurance",
    "finance",
    "marketing",
    "website",
    "vacancy",
    "prize",
    "discount",
    "limited offer",
)

_RENT_HINTS = ("rent", "rental", "भाडे", "भाडं", "भाड्याने", "किराया", "bhade", "kiraya")

_NEGOTIABLE_RE = re.compile(r"(?i)\b(?:negotiable|nego|चर्चा)\b")
_NON_NEGOTIABLE_RE = re.compile(r"(?i)\b(?:non[\s-]?negotiable|fix(?:ed)?\s*price)\b")
_PINCODE_RE = re.compile(r"(?<!\d)(4\d{5})(?!\d)")
_CARPET_RE = re.compile(
    r"(?i)(?:carpet|कार्पेट)\s*(?:area)?\s*[:=\-]?\s*"
    r"(\d{2,6}(?:\.\d{1,2})?)\s*(?:sq\.?\s*ft|sqft|square\s*feet|चौ\.?\s*फूट)"
)
_FLOOR_WORD_RE = re.compile(r"(?i)(?<![\d])(\d{1,2})\s*(?:st|nd|rd|th)\s*floor")
_FLOOR_NO_RE = re.compile(r"(?i)floor\s*(?:no\.?|number|#)?\s*[:=\-]?\s*(\d{1,2})(?![\d])")
_TOTAL_FLOORS_RE = re.compile(r"(?i)(?:total|building)\s*(?:of\s*)?(\d{1,2})\s*floors?")
_GF_PLUS_RE = re.compile(r"(?i)\bg\s*\+\s*(\d{1,2})\b")
_BATHROOM_RE = re.compile(
    r"(?i)(?<![\d])(\d{1,2})\s*(?:bath(?:room)?s?|bathroom|toilet|वॉशरूम)"
)
_BALCONY_RE = re.compile(r"(?i)(?<![\d])(\d{1,2})\s*(?:balcon(?:y|ies)|बाल्कनी)")
_PARKING_RE = re.compile(r"(?i)(\d{1,2})\s*(?:car\s*)?parking")
_FACING_RE = re.compile(r"(?i)\b(east|west|north|south)(?:ern)?\s*(?:facing|मुखी)\b")
_AGE_RE = re.compile(r"(?i)(\d{1,2})\s*(?:year|yrs?|वर्ष)s?\s*(?:old|जुना|जुनी)")
_AGE_PREFIX_RE = re.compile(r"(?i)(?:age|वय)\s*(?:of\s*)?[:=\-]?\s*(\d{1,2})")
_RERA_RE = re.compile(r"\b(P\d{10,12})\b", re.IGNORECASE)
_SURVEY_RE = re.compile(
    r"(?i)\bsurvey\s*(?:no\.?|number|#)?\s*[:=\-]?\s*([0-9]+(?:/[0-9A-Za-z]+)*)"
)
_CTS_RE = re.compile(r"(?i)\bcts\s*(?:no\.?|number|#)?\s*[:=\-]?\s*([0-9]+(?:/[0-9A-Za-z]+)*)")
_KHATA_RE = re.compile(r"(?i)\bkhata\s*(?:no\.?|number|#)?\s*[:=\-]?\s*([0-9]+(?:/[0-9A-Za-z]+)*)")
_LOCALITY_PHRASE_RE = re.compile(
    r"(?i)(?:^|\b)(?:in|at|near|opp(?:osite)?|behind|beside|off)\s+"
    r"([A-Za-z][A-Za-z .'-]{1,30})"
)
_TRAILING_LOCALITY_WORDS = {
    "pune",
    "for",
    "with",
    "and",
    "near",
    "at",
    "the",
    "only",
    "road",
    "area",
    "city",
    "price",
    "budget",
    "ready",
    "available",
    "contact",
}

_OWNERSHIP_MARKERS = (
    ("freehold", ("freehold", "free hold")),
    ("leasehold", ("leasehold", "lease hold")),
    ("society", ("society flat", "society")),
    ("power_of_attorney", ("power of attorney", "poa")),
)


# ---------------------------------------------------------------------------
# Small scoring helpers
# ---------------------------------------------------------------------------


def _marker_score(text: str, markers: tuple[tuple[str, int], ...]) -> int:
    lowered = text.lower()
    return sum(weight for phrase, weight in markers if phrase in lowered)


def _enquiry_score(text: str) -> int:
    lower_norm = text.lower()
    score = _marker_score(text, _ENQUIRY_MARKERS)
    score += 2 * min(2, lower_norm.count("?")) if "?" in text else 0
    if "!" in text and "?" in text:
        score += 1
    return score


def _spam_score(text: str) -> tuple[int, int]:
    lowered = text.lower()
    strong = sum(1 for phrase in _SPAM_STRONG if phrase in lowered)
    weak = sum(1 for phrase in _SPAM_WEAK if phrase in lowered)
    return strong, weak


def classify_intent(text: str) -> str:
    """Deterministic intent classification for one cleaned message."""
    if not text:
        return INTENT_GENERAL
    strong_spam, weak_spam = _spam_score(text)
    has_property_hint = nlp.has_property_vocabulary(text)
    if strong_spam >= 1:
        return INTENT_SPAM
    if weak_spam >= 2 and not has_property_hint:
        return INTENT_SPAM

    lowered = text.lower()
    wants = any(marker in lowered for marker in _REQUIREMENT_STRONG)
    offers = any(marker in lowered for marker in _OFFER_STRONG)
    if wants and not offers:
        return INTENT_REQUIREMENT

    offer = _marker_score(text, _OFFER_MARKERS)
    requirement = _marker_score(text, _REQUIREMENT_MARKERS)
    enquiry = _enquiry_score(text)

    # Property-ish concrete data strengthens the offer interpretation.
    if nlp.find_property_types(text):
        offer += 2
    bhk_values = extract_bhk_values(text)
    if bhk_values:
        offer += 1
    area_value, _area_unit = extract_area_mention(text)
    if area_value:
        offer += 2
    price_fields = extract_price_fields(text)
    if price_fields and (has_property_hint or offer > 0):
        offer += 2
    lowered = text.lower()
    if any(word in lowered for word in ("survey", "cts", "khata", "सर्वे")):
        offer += 2
    if nlp.normalize_availability(text):
        offer += 1

    if requirement >= 3 and requirement >= offer:
        return INTENT_REQUIREMENT
    if offer >= 2:
        if enquiry >= 2 and offer <= 4 and requirement < 3:
            return INTENT_ENQUIRY
        return INTENT_PROPERTY_OFFER
    if enquiry >= 2:
        return INTENT_ENQUIRY
    if has_property_hint:
        return INTENT_ENQUIRY
    return INTENT_GENERAL


# ---------------------------------------------------------------------------
# Property field extraction
# ---------------------------------------------------------------------------


def _safe_int(value: str | None, *, minimum: int = 0, maximum: int = 200) -> int | None:
    if value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if minimum <= number <= maximum else None


def _extract_floor(text: str) -> tuple[int | None, str | None]:
    for pattern in (_FLOOR_WORD_RE, _FLOOR_NO_RE):
        match = pattern.search(text)
        if match:
            floor = _safe_int(match.group(1), maximum=90)
            if floor is not None:
                return floor, match.group(0).strip()[:60]
    lowered = text.lower()
    if "ground floor" in lowered or "ground फ्लोर" in lowered:
        return 0, "Ground floor"
    return None, None


def _extract_total_floors(text: str) -> int | None:
    match = _TOTAL_FLOORS_RE.search(text)
    if match:
        return _safe_int(match.group(1), maximum=90)
    match = _GF_PLUS_RE.search(text)
    if match:
        floors = _safe_int(match.group(1), maximum=90)
        if floors is not None:
            return floors + 1
    return None


def _extract_ownership(text: str) -> str | None:
    lowered = text.lower()
    for canonical, markers in _OWNERSHIP_MARKERS:
        if any(marker in lowered for marker in markers):
            return canonical
    return None


def _extract_facing(text: str) -> str | None:
    match = _FACING_RE.search(text)
    return match.group(1).capitalize() if match else None


def _extract_parking(text: str) -> str | None:
    lowered = text.lower()
    if "no parking" in lowered:
        return None
    match = _PARKING_RE.search(text)
    if match:
        return f"{match.group(1)} car parking"
    if "parking" in lowered or "पार्किंग" in lowered:
        return "Parking"
    return None


def _extract_locality_phrase(text: str) -> str | None:
    """Fallback: pull a place name from "in/near <Place>" phrasing."""
    for match in _LOCALITY_PHRASE_RE.finditer(text):
        candidate = match.group(1).strip()
        words: list[str] = []
        for word in candidate.split():
            cleaned_word = word.strip(",;:")
            if not cleaned_word or cleaned_word.lower() in _TRAILING_LOCALITY_WORDS:
                break
            words.append(cleaned_word)
            if len(words) >= 3:
                break
        phrase = " ".join(words).strip(" ,.-'")
        if len(phrase) >= 3 and phrase.lower() not in _TRAILING_LOCALITY_WORDS:
            return phrase
    return None


def _rent_intent(text: str) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in _RENT_HINTS)


def extract_property_fields(text: str) -> ExtractedProperty:
    """Fill an :class:`ExtractedProperty` from one message (no invention)."""
    prop = ExtractedProperty()
    if not text:
        return prop
    text = devanagari_digits_to_ascii(text)

    bhk_values = extract_bhk_values(text)
    prop.bhk = bhk_values[0] if bhk_values else None

    prop.property_type = normalize_property_type(text)
    if prop.property_type is None and prop.bhk is not None:
        # "2 BHK" can only mean a residential flat configuration.
        prop.property_type = PropertyTypes.FLAT

    transaction = normalize_transaction_type(text)
    price_fields = extract_price_fields(text)
    if transaction is None:
        if _rent_intent(text) or price_fields.get("rent_inr") or price_fields.get("deposit_inr"):
            transaction = TransactionTypes.RENT
        else:
            transaction = TransactionTypes.SALE
    prop.transaction_type = transaction

    localities = find_locality_mentions(text)
    if localities:
        prop.locality = localities[0]
    else:
        prop.locality = _extract_locality_phrase(text)

    pincode = _PINCODE_RE.search(text)
    prop.pincode = pincode.group(1) if pincode else None

    area_value, area_unit = extract_area_mention(text)
    if area_value is not None:
        prop.area_value = area_value
        prop.area_unit = area_unit
        prop.area_sqft = nlp.convert_area(area_value, area_unit)
    carpet = _CARPET_RE.search(text)
    if carpet:
        prop.carpet_area_sqft = nlp.parse_area_sqft(float(carpet.group(1)), "sqft")
    if prop.area_sqft and prop.property_type in (
        PropertyTypes.PLOT,
        PropertyTypes.LAND,
        PropertyTypes.AGRICULTURAL_LAND,
    ):
        prop.plot_area_sqft = prop.area_sqft

    deposit = price_fields.get("deposit_inr")
    if deposit:
        prop.deposit_inr = deposit
    maintenance = price_fields.get("maintenance_inr")
    if maintenance:
        prop.maintenance_inr = maintenance
    if transaction == TransactionTypes.RENT:
        prop.price_inr = price_fields.get("rent_inr") or price_fields.get("price_inr")
    else:
        prop.price_inr = price_fields.get("price_inr") or price_fields.get("rent_inr")

    if _NON_NEGOTIABLE_RE.search(text):
        prop.price_negotiable = False
    elif _NEGOTIABLE_RE.search(text):
        prop.price_negotiable = True

    prop.furnishing = normalize_furnishing(text)
    prop.availability = normalize_availability(text)
    if prop.availability is None and re.search(r"(?i)\bready\s+possession\b", text):
        prop.availability = "ready"

    floor_no, floor_text = _extract_floor(text)
    prop.floor_no = floor_no
    prop.floor_text = floor_text
    prop.total_floors = _extract_total_floors(text)

    bathrooms = _BATHROOM_RE.search(text)
    if bathrooms:
        prop.bathrooms = _safe_int(bathrooms.group(1), maximum=30)
    balconies = _BALCONY_RE.search(text)
    if balconies:
        prop.balconies = _safe_int(balconies.group(1), maximum=20)

    prop.parking = _extract_parking(text)
    prop.facing = _extract_facing(text)
    prop.ownership_type = _extract_ownership(text)

    age = _AGE_RE.search(text)
    if age:
        prop.age_years = _safe_int(age.group(1), maximum=150)
    else:
        age_prefix = _AGE_PREFIX_RE.search(text)
        if age_prefix:
            prop.age_years = _safe_int(age_prefix.group(1), maximum=150)

    rera = _RERA_RE.search(text)
    if rera:
        prop.rera_id = rera.group(1).upper()
    survey = _SURVEY_RE.search(text)
    if survey:
        prop.survey_number = survey.group(1)
    cts = _CTS_RE.search(text)
    if cts:
        prop.cts_number = cts.group(1)
    khata = _KHATA_RE.search(text)
    if khata:
        prop.khata_number = khata.group(1)

    if prop.property_type == PropertyTypes.AGRICULTURAL_LAND:
        prop.land_use = "Agricultural"

    prop.amenities = find_amenities(text)[:15]
    return prop


# ---------------------------------------------------------------------------
# Requirement field extraction
# ---------------------------------------------------------------------------


def extract_requirement_fields(text: str) -> ExtractedRequirement:
    """Fill an :class:`ExtractedRequirement` from one message (no invention)."""
    req = ExtractedRequirement()
    if not text:
        return req
    text = devanagari_digits_to_ascii(text)

    intent = normalize_requirement_intent(text)
    if intent is None:
        intent = RequirementIntent.RENT if _rent_intent(text) else RequirementIntent.BUY
    req.intent = intent

    bhk_values = extract_bhk_values(text)
    req.bhk = bhk_values
    property_types = nlp.find_property_types(text)
    if not property_types and bhk_values:
        property_types = [PropertyTypes.FLAT]
    req.property_types = property_types

    req.localities = find_locality_mentions(text)
    if not req.localities:
        phrase = _extract_locality_phrase(text)
        if phrase:
            req.localities = [phrase]

    pincodes = _PINCODE_RE.findall(text)
    req.pincodes = list(dict.fromkeys(pincodes))

    price_range = parse_price_range(text)
    price_fields = extract_price_fields(text)
    if price_range:
        req.budget_min_inr = price_range[0]
        req.budget_max_inr = price_range[1]
    else:
        budget = price_fields.get("price_inr") or price_fields.get("rent_inr")
        if budget:
            req.budget_max_inr = budget

    area_value, area_unit = extract_area_mention(text)
    if area_value is not None:
        sqft = nlp.convert_area(area_value, area_unit)
        if sqft:
            req.area_min_sqft = sqft
            req.area_max_sqft = sqft

    req.furnishing = normalize_furnishing(text)
    req.urgency = normalize_urgency(text)
    req.purpose = normalize_purpose(text)
    if "parking" in text.lower() or "पार्किंग" in text:
        req.parking_required = True
    if re.search(r"(?i)\b(?:home\s+)?loan\b", text):
        req.loan_required = True
    return req


# ---------------------------------------------------------------------------
# Confidence / missing fields / summary
# ---------------------------------------------------------------------------


def _clamp(value: float) -> float:
    return round(min(0.97, max(0.0, value)), 2)


def property_confidence(prop: ExtractedProperty) -> float:
    weights = (
        ("property_type", 0.10),
        ("transaction_type", 0.10),
        ("locality", 0.14),
        ("bhk", 0.08),
        ("area_sqft", 0.12),
        ("price_inr", 0.16),
    )
    score = 0.22
    for field, weight in weights:
        if getattr(prop, field, None):
            score += weight
    if any((prop.furnishing, prop.availability, prop.deposit_inr, prop.floor_no is not None)):
        score += 0.05
    return _clamp(score)


def requirement_confidence(req: ExtractedRequirement) -> float:
    weights = (
        ("property_types", 0.12),
        ("localities", 0.16),
        ("budget_max_inr", 0.18),
        ("bhk", 0.10),
    )
    score = 0.20
    for field, weight in weights:
        if getattr(req, field, None):
            score += weight
    if req.furnishing or req.urgency:
        score += 0.05
    return _clamp(score)


def missing_property_fields(prop: ExtractedProperty | None) -> list[str]:
    """Fields a reviewable property record should have but the message lacked."""
    if prop is None:
        return ["property"]
    missing: list[str] = []
    if not prop.transaction_type:
        missing.append("transaction_type")
    if not prop.property_type:
        missing.append("property_type")
    if not prop.locality:
        missing.append("locality")
    if not prop.price_inr:
        missing.append("price_inr")
    return missing


def missing_requirement_fields(req: ExtractedRequirement | None) -> list[str]:
    """Fields a reviewable requirement record should have but the message lacked."""
    if req is None:
        return ["requirement"]
    missing: list[str] = []
    if not req.property_types:
        missing.append("property_types")
    if not req.localities:
        missing.append("localities")
    if not req.budget_max_inr:
        missing.append("budget_max_inr")
    return missing


def missing_fields_for(payload: ExtractionPayload) -> list[str]:
    """Compute the missing-required-field list for any extraction payload."""
    missing: list[str] = []
    if payload.intent == INTENT_PROPERTY_OFFER:
        missing = missing_property_fields(payload.property)
    elif payload.intent == INTENT_REQUIREMENT:
        missing = missing_requirement_fields(payload.requirement)
    for item in payload.missing_fields:
        if item and item not in missing:
            missing.append(item)
    return missing


_TYPE_LABELS = {
    PropertyTypes.FLAT: "Flat",
    PropertyTypes.ROWHOUSE: "Rowhouse",
    PropertyTypes.VILLA: "Villa",
    PropertyTypes.BUNGALOW: "Bungalow",
    PropertyTypes.PLOT: "Plot",
    PropertyTypes.LAND: "Land",
    PropertyTypes.AGRICULTURAL_LAND: "Agricultural Land",
    PropertyTypes.SHOP: "Shop",
    PropertyTypes.OFFICE: "Office",
    PropertyTypes.SHOWROOM: "Showroom",
    PropertyTypes.WAREHOUSE: "Warehouse",
    PropertyTypes.INDUSTRIAL_SHED: "Industrial Shed",
    PropertyTypes.PG: "PG",
}

_TXN_LABELS = {
    TransactionTypes.SALE: "for sale",
    TransactionTypes.RENT: "for rent",
}


def property_summary(prop: ExtractedProperty) -> str:
    parts: list[str] = []
    if prop.bhk:
        parts.append(f"{prop.bhk:g} BHK")
    parts.append(_TYPE_LABELS.get(prop.property_type or "", "Property"))
    if prop.transaction_type:
        parts.append(_TXN_LABELS.get(prop.transaction_type, prop.transaction_type))
    if prop.locality:
        parts.append(f"in {prop.locality}")
    if prop.area_sqft:
        parts.append(f"{prop.area_sqft:,.0f} sq.ft")
    if prop.price_inr:
        parts.append(f"at {format_inr(prop.price_inr)}")
    elif prop.deposit_inr:
        parts.append(f"deposit {format_inr(prop.deposit_inr)}")
    return " ".join(parts)[:300]


def requirement_summary(req: ExtractedRequirement) -> str:
    parts: list[str] = ["Requirement:"]
    parts.append("rent" if req.intent == RequirementIntent.RENT else "buy")
    if req.bhk:
        parts.append(" & ".join(f"{value:g} BHK" for value in req.bhk))
    if req.property_types:
        parts.append(", ".join(_TYPE_LABELS.get(item, item) for item in req.property_types))
    if req.localities:
        parts.append("in " + ", ".join(req.localities))
    if req.budget_max_inr:
        parts.append(f"budget {format_inr(req.budget_max_inr)}")
    return " ".join(parts)[:300]


def summarize(payload: ExtractionPayload) -> str:
    if payload.property is not None and payload.intent == INTENT_PROPERTY_OFFER:
        return property_summary(payload.property)
    if payload.requirement is not None and payload.intent == INTENT_REQUIREMENT:
        return requirement_summary(payload.requirement)
    return payload.summary or ""


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def heuristic_extract(
    text: str | None,
    *,
    contact_name: str | None = None,
    language: str | None = None,
) -> ExtractionPayload:
    """Deterministically extract one message.  Never raises, never invents."""
    cleaned = clean_message_text(text)
    detected = language or detect_language(cleaned)
    payload = ExtractionPayload(
        intent=INTENT_GENERAL,
        language=detected,
        confidence=0.0,
        contact_name=contact_name,
    )
    if not cleaned:
        payload.summary = ""
        return payload

    try:
        intent = classify_intent(cleaned)
    except Exception:  # pragma: no cover - defensive
        logger.warning("Heuristic classification failed", exc_info=True)
        intent = INTENT_GENERAL
    payload.intent = intent

    if intent == INTENT_SPAM:
        payload.confidence = 0.9
        payload.summary = "Promotional / spam message - not property related."
        return payload

    if intent == INTENT_PROPERTY_OFFER:
        prop = extract_property_fields(cleaned)
        payload.property = prop
        payload.confidence = property_confidence(prop)
        payload.missing_fields = missing_property_fields(prop)
        payload.summary = property_summary(prop)
        if prop.price_inr is None and prop.deposit_inr is None:
            payload.warnings.append("No price found in the message.")
        return payload

    if intent == INTENT_REQUIREMENT:
        req = extract_requirement_fields(cleaned)
        payload.requirement = req
        payload.confidence = requirement_confidence(req)
        payload.missing_fields = missing_requirement_fields(req)
        payload.summary = requirement_summary(req)
        return payload

    if intent == INTENT_ENQUIRY:
        payload.confidence = 0.55
        bhk_values = extract_bhk_values(cleaned)
        if bhk_values or nlp.find_property_types(cleaned):
            payload.confidence = 0.7
        payload.summary = cleaned[:200]
        return payload

    payload.confidence = 0.35
    payload.summary = cleaned[:200]
    return payload
