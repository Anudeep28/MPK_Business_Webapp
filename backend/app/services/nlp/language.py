"""Language detection for the three languages this business uses.

Messages arrive in English, Hindi and Marathi, often romanised ("Hinglish").
Marathi and Hindi share the Devanagari script, so detection keys off function
words and vocabulary that are specific to one language (``आहे``/``पाहिजे`` vs
``है``/``चाहिए``).  Anything Latin-script with Hindi/Urdu markers is treated as
Hinglish (``hi``); clear romanised Marathi markers win for ``mr``.
"""

from __future__ import annotations

import re
import unicodedata

SUPPORTED_LANGUAGES = ("en", "hi", "mr")
DEFAULT_LANGUAGE = "en"

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LETTER_RE = re.compile(r"[A-Za-z\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"[a-zA-Z']+")

_MARATHI_MARKERS = (
    "आहे",
    "आहेत",
    "आहोत",
    "पाहिजे",
    "मला",
    "तुम्हाला",
    "आम्हाला",
    "करा",
    "करायचे",
    "चौ.फूट",
    "चौफूट",
    "गुंठा",
    "जमीन",
    "खरेदी",
    "विक्री",
    "भाडे",
    "भाड्याने",
    "भाडं",
    "माझ्या",
    "आपल्या",
    "हवे",
    "हवा",
    "हवी",
    "द्या",
    "सांगा",
    "किती",
    "कुठे",
    "ताब्यात",
    "शेतजमिन",
    "मजला",
    "फ्लॅट",
    "दुकान",
    "ऑफिस",
    "नमस्कार",
    "धन्यवाद",
    "गरज",
    "आवश्यक",
    "सोसायटी",
    "किंमत",
    "माहिती",
)

_HINDI_MARKERS = (
    "है",
    "हैं",
    "हूँ",
    "हूं",
    "चाहिए",
    "चाहिये",
    "मुझे",
    "आपको",
    "हमें",
    "करो",
    "कीजिए",
    "कीमत",
    "दाम",
    "रुपये",
    "बेचना",
    "बेचनी",
    "किराया",
    "लेना",
    "देना",
    "कहाँ",
    "कितना",
    "क्या",
    "भाई",
    "साहब",
    "धन्यवाद",
    "नमस्ते",
    "बताओ",
    "भेजो",
    "दिखाओ",
    "चर्चा",
)

# Latin-script markers.  Kept deliberately narrow so ordinary English is not
# misclassified: each token is common in Hinglish but rare in English.
_HINGLISH_MARKERS = frozenset(
    {
        "hai",
        "hain",
        "nahi",
        "nhi",
        "chahiye",
        "chahie",
        "chaiye",
        "mujhe",
        "muje",
        "aap",
        "aapko",
        "hume",
        "hame",
        "kitna",
        "kitne",
        "kya",
        "kaise",
        "bhai",
        "karna",
        "karo",
        "bechna",
        "dekhna",
        "milega",
        "milegi",
        "mile",
        "hoga",
        "hogi",
        "mein",
        "bhejo",
        "batao",
        "pathao",
        "dijiye",
        "chahiye",
        "bataiye",
        "kholna",
        "kare",
        "kijiye",
        "accha",
        "theek",
        "kuch",
        "koi",
        "sirf",
        "paisa",
        "rupaye",
        "lakhan",
        "bhaav",
    }
)

_ROMAN_MARATHI_MARKERS = frozenset(
    {
        "aahe",
        "ahe",
        "aahet",
        "ahet",
        "pahije",
        "mala",
        "tumhala",
        "aamhala",
        "amhala",
        "kara",
        "karayche",
        "bhade",
        "bhadane",
        "jamin",
        "vikri",
        "kharid",
        "kharidi",
        "sangto",
        "sanga",
        "kiti",
        "kuthe",
        "namaskar",
        "dhanyavad",
        "tabyat",
        "madhe",
        "aahe ka",
        "havi",
        "havo",
        "dya",
    }
)


def _language_tokens(text: str) -> list[str]:
    return _LATIN_WORD_RE.findall(text.lower())


def detect_language(text: str | None) -> str:
    """Return ``"en"``, ``"hi"``, ``"mr"`` or ``"unknown"`` for a message."""
    if text is None:
        return "unknown"
    value = unicodedata.normalize("NFKC", str(text)).strip()
    if not value or not _LETTER_RE.search(value):
        return "unknown"
    lowered = value.lower()

    if _DEVANAGARI_RE.search(value):
        marathi = sum(lowered.count(marker) for marker in _MARATHI_MARKERS)
        hindi = sum(lowered.count(marker) for marker in _HINDI_MARKERS)
        if hindi > marathi:
            return "hi"
        if marathi > 0:
            return "mr"
        # Devanagari with no marker at all: Pune business defaults to Marathi
        # unless a strong Hindi word is present.
        if "है" in lowered or "चाहिए" in lowered:
            return "hi"
        return "mr"

    tokens = _language_tokens(lowered)
    if not tokens:
        return "unknown"
    hinglish = sum(1 for token in tokens if token in _HINGLISH_MARKERS)
    roman_marathi = sum(1 for token in tokens if token in _ROMAN_MARATHI_MARKERS)
    if roman_marathi > hinglish and roman_marathi > 0:
        return "mr"
    if hinglish or roman_marathi:
        return "hi"
    return "en"


def normalize_language(value: str | None, default: str | None = None) -> str:
    """Map language names / locale codes to ``en`` / ``hi`` / ``mr``."""
    fallback = default or DEFAULT_LANGUAGE
    if not value:
        return fallback
    text = str(value).strip().lower().replace("_", "-")
    if not text:
        return fallback
    if text.startswith("en"):
        return "en"
    if text.startswith("hi"):
        return "hi"
    if text.startswith("mr") or text.startswith("mar"):
        return "mr"
    aliases = {
        "english": "en",
        "hindi": "hi",
        "marathi": "mr",
        "hinglish": "hi",
        "en-in": "en",
        "hi-in": "hi",
        "mr-in": "mr",
    }
    resolved = aliases.get(text) or aliases.get(text.split("-")[0])
    if resolved:
        return resolved
    return fallback if fallback in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def language_name(language: str | None) -> str:
    """Human readable language name for prompts and reply templates."""
    return {
        "en": "English",
        "hi": "Hindi (Hinglish is fine)",
        "mr": "Marathi",
    }.get(normalize_language(language), "English")


def is_marathi(text: str | None) -> bool:
    return detect_language(text) == "mr"


def is_hindi(text: str | None) -> bool:
    return detect_language(text) == "hi"


def is_english(text: str | None) -> bool:
    return detect_language(text) == "en"
