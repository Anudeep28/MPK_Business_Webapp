"""Domain vocabulary for property, transaction, furnishing, urgency and amenities.

Pune WhatsApp traffic is a mix of English, Hinglish and Marathi
(``फ्लॅट``, ``जमीन``, ``विक्री``, ``भाड्याने``, ``गुंठा``...).  This module maps
all of those words onto the canonical enums in :mod:`app.models.enums` so the
rest of the pipeline never deals with free text.
"""

from __future__ import annotations

import re

from app.models.enums import (
    PROPERTY_TYPE_VALUES,
    Furnishing,
    PropertyTypes,
    Purpose,
    RequirementIntent,
    TransactionTypes,
    Urgency,
)
from app.services.nlp.prices import devanagari_digits_to_ascii

_DEVANAGARI = "\u0900-\u097F"
_LOOKBEHIND = f"(?<![a-zA-Z{_DEVANAGARI}])"
_LOOKAHEAD = f"(?![a-zA-Z{_DEVANAGARI}])"


# ---------------------------------------------------------------------------
# Lookup tables
# ---------------------------------------------------------------------------

PROPERTY_TYPE_PHRASES: dict[str, tuple[str, ...]] = {
    PropertyTypes.FLAT: (
        "flat",
        "flats",
        "apartment",
        "apartments",
        "अपार्टमेंट",
        "फ्लॅट",
        "फ्लैट",
        "फ्ल्याट",
    ),
    PropertyTypes.ROWHOUSE: (
        "rowhouse",
        "row house",
        "row-house",
        "townhouse",
        "town house",
        "टाऊनहाऊस",
    ),
    PropertyTypes.VILLA: ("villa", "villas", "व्हिला", "विला"),
    PropertyTypes.BUNGALOW: ("bungalow", "bunglow", "बंगला", "बंगळा"),
    PropertyTypes.PLOT: ("plot", "plots", "प्लॉट", "प्लॉट्स"),
    PropertyTypes.LAND: ("land", "जमीन", "जमिन"),
    PropertyTypes.AGRICULTURAL_LAND: (
        "agricultural land",
        "agriculture land",
        "agri land",
        "farm land",
        "farming land",
        "शेतजमिन",
        "शेत जमीन",
        "शेतजमीन",
        "शेती",
        "शेत",
    ),
    PropertyTypes.SHOP: ("shop", "shops", "dukan", "dukaan", "दुकान", "दुकाने", "शॉप"),
    PropertyTypes.OFFICE: ("office", "offices", "ऑफिस", "ऑफीस", "कार्यालय"),
    PropertyTypes.SHOWROOM: ("showroom", "show room", "शोरूम"),
    PropertyTypes.WAREHOUSE: ("warehouse", "ware house", "godown", "गोदाम", "वेअरहाऊस"),
    PropertyTypes.INDUSTRIAL_SHED: ("industrial shed", "shed", "शेड"),
    PropertyTypes.PG: ("paying guest", "pg", "hostel", "पीजी", "हॉस्टेल"),
}

TRANSACTION_PHRASES: dict[str, tuple[str, ...]] = {
    TransactionTypes.SALE: (
        "for sale",
        "on sale",
        "resale",
        "re-sale",
        "sale",
        "selling",
        "sell",
        "सेल",
        "विक्री",
        "विकण्यासाठी",
        "विकायचे",
        "विकायचा",
        "विकणे",
        "बेचना",
        "बेचनी",
        "bechna",
        "bechni",
        "bikri",
        "vikri",
    ),
    TransactionTypes.RENT: (
        "for rent",
        "on rent",
        "rent",
        "rents",
        "rental",
        "to let",
        "lease",
        "per month",
        "monthly",
        "pcm",
        "/month",
        "भाडे",
        "भाडं",
        "भाड्याने",
        "भाड्यासाठी",
        "भाड्याचे",
        "किराया",
        "किराये",
        "महिन्याला",
        "bhade",
        "bhadyane",
        "kiraya",
        "kiryala",
    ),
}

FURNISHING_PHRASES: dict[str, tuple[str, ...]] = {
    Furnishing.SEMI_FURNISHED: (
        "semi furnished",
        "semi-furnished",
        "semifurnished",
        "semi furnished flat",
        "अर्ध सुसज्ज",
        "अर्धसुसज्ज",
    ),
    Furnishing.UNFURNISHED: (
        "unfurnished",
        "un furnished",
        "un-furnished",
        "without furnishing",
        "अनफर्निश्ड",
    ),
    Furnishing.FURNISHED: (
        "fully furnished",
        "furnished",
        "फर्निश्ड",
        "फर्निश",
        "सुसज्ज",
    ),
}

AVAILABILITY_PHRASES: dict[str, tuple[str, ...]] = {
    "ready": (
        "ready to move",
        "ready possession",
        "ready to move in",
        "ready for possession",
        "ताब्यात",
        "ताबा मिळाल्यावर",
        "रेडी",
    ),
    "under_construction": (
        "under construction",
        "under-construction",
        "बांधकामाधीन",
        "बांधकाम सुरू",
        "बांधकाम",
    ),
    "available_now": ("available now", "immediately available", "आत्ता उपलब्ध", "आता उपलब्ध"),
    "from_date": ("possession from", "from possession", "ताबा दिनांक"),
}

URGENCY_PHRASES: dict[str, tuple[str, ...]] = {
    Urgency.IMMEDIATE: (
        "immediate",
        "immediately",
        "urgent",
        "urgently",
        "asap",
        "तातडीने",
        "तात्काळ",
        "जल्दी",
        "तुरंत",
        "आजच",
    ),
    Urgency.ONE_TO_THREE_MONTHS: (
        "1 to 3 months",
        "1-3 months",
        "within 3 months",
        "one to three months",
        "एक ते तीन महिने",
    ),
    Urgency.THREE_TO_SIX_MONTHS: (
        "3 to 6 months",
        "3-6 months",
        "within 6 months",
        "three to six months",
        "सहा महिन्यांत",
    ),
    Urgency.FLEXIBLE: (
        "flexible",
        "no hurry",
        "any time",
        "anytime",
        "कोणत्याही वेळी",
        "कधीही",
    ),
}

PURPOSE_PHRASES: dict[str, tuple[str, ...]] = {
    Purpose.INVESTMENT: (
        "investment",
        "invest",
        "investor",
        "investors",
        "गुंतवणूक",
        "गुंतवणुकीसाठी",
    ),
    Purpose.SELF_USE: ("self use", "self-use", "own use", "राहण्यासाठी", "स्वतःसाठी"),
    Purpose.BOTH: ("both", "दोन्ही"),
}

AMENITY_PHRASES: dict[str, tuple[str, ...]] = {
    "Lift": ("lift", "elevator", "लिफ्ट"),
    "Parking": ("car parking", "parking", "पार्किंग"),
    "Swimming Pool": ("swimming pool", "pool", "स्विमिंग पूल"),
    "Gym": ("gym", "gymnasium", "जिम"),
    "24x7 Security": ("24x7 security", "security", "सिक्युरिटी"),
    "CCTV": ("cctv",),
    "Power Backup": ("power backup", "generator", "जनरेटर"),
    "Garden": ("garden", "बगीचा"),
    "Children's Park": ("children park", "children's park", "kids park"),
    "Clubhouse": ("clubhouse", "club house", "क्लबहाऊस"),
    "Play Area": ("play area",),
    "24x7 Water": ("24x7 water", "water supply", "पाणीपुरवठा"),
    "Piped Gas": ("piped gas",),
    "Vaastu Compliant": ("vaastu", "vastu", "वास्तू"),
    "Modular Kitchen": ("modular kitchen", "मॉड्युलर किचन"),
    "Terrace": ("terrace", "टेरेस"),
}

#: Property types implied when only a BHK string is present (2 BHK => flat).
BHK_IMPLIED_TYPE = PropertyTypes.FLAT


# ---------------------------------------------------------------------------
# Compiled lookup helpers
# ---------------------------------------------------------------------------


def _compile(mapping: dict[str, tuple[str, ...]]) -> tuple[re.Pattern[str], dict[str, str]]:
    pairs: list[tuple[str, str]] = []
    for canonical, phrases in mapping.items():
        for phrase in phrases:
            pairs.append((phrase.lower(), canonical))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    by_phrase = dict(pairs)
    alternation = "|".join(re.escape(phrase) for phrase, _ in pairs)
    pattern = re.compile(_LOOKBEHIND + r"(?P<hit>" + alternation + r")" + _LOOKAHEAD, re.IGNORECASE)
    return pattern, by_phrase


_PROPERTY_PATTERN, _PROPERTY_LOOKUP = _compile(PROPERTY_TYPE_PHRASES)
_TRANSACTION_PATTERN, _TRANSACTION_LOOKUP = _compile(TRANSACTION_PHRASES)
_FURNISHING_PATTERN, _FURNISHING_LOOKUP = _compile(FURNISHING_PHRASES)
_AVAILABILITY_PATTERN, _AVAILABILITY_LOOKUP = _compile(AVAILABILITY_PHRASES)
_URGENCY_PATTERN, _URGENCY_LOOKUP = _compile(URGENCY_PHRASES)
_PURPOSE_PATTERN, _PURPOSE_LOOKUP = _compile(PURPOSE_PHRASES)
_AMENITY_PATTERN, _AMENITY_LOOKUP = _compile(AMENITY_PHRASES)

_BHK_RE = re.compile(
    r"(?<![\d.])(?P<bhk>\d{1,2}(?:\.\d)?)\s*[- ]?\s*(?:bhk|b\.h\.k\.?|बीएचके)",
    re.IGNORECASE,
)
_RK_RE = re.compile(r"(?<![\d.])(?P<rk>[1-3])\s*[- ]?\s*rk\b", re.IGNORECASE)


def _find_all(text: str | None, pattern: re.Pattern[str], lookup: dict[str, str]) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    for match in pattern.finditer(str(text)):
        canonical = lookup.get(match.group("hit").lower())
        if canonical and canonical not in found:
            found.append(canonical)
    return found


def _find_first(text: str | None, pattern: re.Pattern[str], lookup: dict[str, str]) -> str | None:
    found = _find_all(text, pattern, lookup)
    return found[0] if found else None


# ---------------------------------------------------------------------------
# Public vocabulary helpers
# ---------------------------------------------------------------------------


def normalize_property_type(text: str | None) -> str | None:
    """First canonical property type mentioned in the text."""
    return _find_first(text, _PROPERTY_PATTERN, _PROPERTY_LOOKUP)


def find_property_types(text: str | None) -> list[str]:
    """All canonical property types mentioned, most specific first."""
    found = _find_all(text, _PROPERTY_PATTERN, _PROPERTY_LOOKUP)
    if PropertyTypes.AGRICULTURAL_LAND in found and PropertyTypes.LAND in found:
        found = [item for item in found if item != PropertyTypes.LAND]
    return [item for item in found if item in PROPERTY_TYPE_VALUES]


def normalize_transaction_type(text: str | None) -> str | None:
    """``sale`` / ``rent`` when the text says so, else ``None``."""
    found = _find_all(text, _TRANSACTION_PATTERN, _TRANSACTION_LOOKUP)
    return found[0] if found else None


def normalize_requirement_intent(text: str | None) -> str | None:
    """``buy`` / ``rent`` intent for a requirement message.

    ``खरेदी``/"kharidi" (purchase) also marks a buy intent; plain "buy" /
    "purchase" is accepted from English/Hinglish requirements.
    """
    lowered = str(text or "").lower()
    rent = normalize_transaction_type(lowered)
    if rent == TransactionTypes.RENT:
        return RequirementIntent.RENT
    buy_markers = ("buy", "buying", "purchase", "kharidi", "kharid", "खरेदी", "खरेदीची")
    if any(marker in lowered for marker in buy_markers):
        return RequirementIntent.BUY
    if rent == TransactionTypes.SALE:
        return RequirementIntent.BUY
    return None


def normalize_furnishing(text: str | None) -> str | None:
    return _find_first(text, _FURNISHING_PATTERN, _FURNISHING_LOOKUP)


def normalize_availability(text: str | None) -> str | None:
    return _find_first(text, _AVAILABILITY_PATTERN, _AVAILABILITY_LOOKUP)


def normalize_urgency(text: str | None) -> str | None:
    return _find_first(text, _URGENCY_PATTERN, _URGENCY_LOOKUP)


def normalize_purpose(text: str | None) -> str | None:
    return _find_first(text, _PURPOSE_PATTERN, _PURPOSE_LOOKUP)


def find_amenities(text: str | None) -> list[str]:
    return _find_all(text, _AMENITY_PATTERN, _AMENITY_LOOKUP)


def extract_bhk_values(text: str | None) -> list[float]:
    """All BHK configurations mentioned (``2 BHK``, ``2bhk``, ``२ बीएचके``)."""
    if not text:
        return []
    value = devanagari_digits_to_ascii(text)
    out: list[float] = []
    for match in _BHK_RE.finditer(value):
        try:
            number = float(match.group("bhk"))
        except (TypeError, ValueError):
            continue
        if 0 < number <= 20 and number not in out:
            out.append(number)
    for match in _RK_RE.finditer(value):
        number = float(match.group("rk"))
        if number not in out:
            out.append(number)
    return out


def has_property_vocabulary(text: str | None) -> bool:
    """True when the text looks like it talks about a property at all."""
    if not text:
        return False
    if find_property_types(text) or extract_bhk_values(text):
        return True
    lowered = str(text).lower()
    keywords = (
        "property",
        "sqft",
        "sq ft",
        "चौ",
        "guntha",
        "गुंठा",
        "acre",
        "plot",
        "flat",
        "rent",
        "sale",
        "भाडे",
        "विक्री",
        "जमीन",
        "possession",
        "survey",
        "rera",
    )
    return any(keyword in lowered for keyword in keywords)
