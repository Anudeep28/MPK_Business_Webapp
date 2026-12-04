"""TwiML generation for inbound voice calls.

Twilio expects an XML response to the voice webhook: greet the caller in the
business language (English / Hindi / Marathi) and record the voicemail so the
transcription + extraction pipeline can work on it.
"""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from sqlalchemy.orm import Session

from app.config import settings
from app.services.settings_store import business_name, get_str

#: Twilio/Polly language codes for the three supported languages.
LANGUAGE_CODES = {"en": "en-IN", "hi": "hi-IN", "mr": "mr-IN"}

#: Where Twilio should POST the recording once the caller hangs up.
RECORDING_PATH = "/api/webhooks/twilio/voice/recording"


def normalize_language(value: str | None) -> str:
    """Map a language setting/code on to one of ``en``, ``hi``, ``mr``."""
    text = (value or "").strip().lower()
    if text.startswith("hi"):
        return "hi"
    if text.startswith("mr") or text.startswith("mar"):
        return "mr"
    return "en"


def language_code(value: str | None) -> str:
    return LANGUAGE_CODES.get(normalize_language(value), LANGUAGE_CODES["en"])


def greeting_text(db: Session, language: str | None = None) -> str:
    """Greeting for ``call_greeting_<lang>`` with ``{business}`` interpolated."""
    lang = normalize_language(language)
    raw = get_str(db, f"call_greeting_{lang}").strip()
    if not raw:
        raw = get_str(db, "call_greeting_en").strip()
    if not raw:
        raw = "Hello, thank you for calling {business}. How may I help you?"
    name = business_name(db)
    # ``str.replace`` on purpose: a stray brace inside the greeting must not
    # raise (format() would), and the owner can type any text in Settings.
    return raw.replace("{business}", name)


def recording_action_url(db: Session) -> str:
    """Absolute URL for Twilio's recording callback when a public URL is known."""
    base = (get_str(db, "public_base_url").strip() or settings.public_base_url.strip()).rstrip("/")
    return f"{base}{RECORDING_PATH}" if base else RECORDING_PATH


def build_greeting_twiml(
    db: Session,
    *,
    language: str | None = None,
    action_url: str | None = None,
) -> str:
    """``<Response><Say/><Record/></Response>`` with safe XML escaping."""
    lang = normalize_language(language or get_str(db, "default_language", "en"))
    say_language = language_code(lang)
    greet = escape(greeting_text(db, lang))
    record_action = action_url or recording_action_url(db)
    record = (
        f"<Record action={quoteattr(record_action)} method=\"POST\" "
        'maxLength="180" playBeep="true" timeout="5" transcribe="false" '
        'finishOnKey="#" />'
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Say language={quoteattr(say_language)}>{greet}</Say>{record}</Response>"
    )


__all__ = [
    "LANGUAGE_CODES",
    "RECORDING_PATH",
    "build_greeting_twiml",
    "greeting_text",
    "language_code",
    "normalize_language",
    "recording_action_url",
]
