"""Call recordings: persistence, speech-to-text and LLM/heuristic summaries.

Recordings arrive as bytes (downloaded by the Twilio webhook) and are stored in
``data/media/recordings`` through the shared upload helper.  Transcription uses
the AI registry when a provider is configured; otherwise the call is kept with
a clear warning so nothing is lost and the owner can paste a transcript.
"""

from __future__ import annotations

import logging
import mimetypes
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.call import Call
from app.schemas.ingest import TranscribeResponse
from app.services.messaging.base import optional_import
from app.utils.text import truncate
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

SUMMARY_SYSTEM_PROMPT = (
    "You summarise phone calls for a Pune (India) real-estate business. "
    "Reply with 2-3 short plain-English sentences: what the caller wants, the key "
    "locality/budget/property details, and the recommended next action. "
    "Do not use markdown, headings or bullet points."
)


# --------------------------------------------------------------------- helpers
def _media_file(media_path: str) -> Path | None:
    """Resolve a stored media path to an existing file, or ``None``."""
    if not media_path:
        return None
    from app.api.media import resolve_media_path

    candidate = Path(media_path)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    try:
        resolved = resolve_media_path(media_path)
    except Exception:  # invalid path / traversal attempt
        return None
    return resolved if resolved.is_file() else None


def get_stt(db: Session):
    """Return the configured STT provider or ``None`` (module may still be landing)."""
    registry = optional_import("app.services.ai.registry")
    if registry is None:
        return None
    try:
        return registry.get_stt(db)
    except Exception as exc:  # pragma: no cover - depends on AI module state
        logger.info("STT provider unavailable: %s", exc)
        return None


def get_llm(db: Session):
    registry = optional_import("app.services.ai.registry")
    if registry is None:
        return None
    try:
        return registry.get_llm(db)
    except Exception as exc:  # pragma: no cover - depends on AI module state
        logger.info("LLM provider unavailable: %s", exc)
        return None


def detect_language(text: str | None) -> str | None:
    """Use ``services.nlp`` when available, with a small script-based fallback."""
    if not text or not text.strip():
        return None
    nlp = optional_import("app.services.nlp")
    if nlp is not None:
        try:
            return nlp.detect_language(text)
        except Exception:  # pragma: no cover - defensive
            logger.debug("nlp.detect_language failed", exc_info=True)
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        marathi_markers = ("आहे", "आहेत", "पाहिजे", "कृपया", "मला", "तुमच्या", "नमस्कार")
        return "mr" if any(marker in text for marker in marathi_markers) else "hi"
    return "en"


# ------------------------------------------------------------------ recording
def save_recording(db: Session, call: Call, data: bytes, *, filename: str) -> str:
    """Persist recording bytes and attach them to the call; returns the path."""
    from app.api.media import save_bytes

    path, _size = save_bytes(data, filename=filename, subdir="recordings")
    call.recording_path = path
    call.recording_mime = mimetypes.guess_type(filename)[0] or "audio/mpeg"
    db.flush()
    return path


# --------------------------------------------------------------- transcription
def transcribe_file(
    db: Session, media_path: str, *, language: str | None = None
) -> TranscribeResponse:
    """Transcribe one audio file.  Never raises; reports the reason on failure."""
    provider = get_stt(db)
    if provider is None:
        return TranscribeResponse(
            ok=False,
            error=(
                "Speech-to-text is not configured. Add an ElevenLabs API key in Settings "
                "or paste the transcript manually."
            ),
        )
    path = _media_file(media_path)
    if path is None:
        return TranscribeResponse(ok=False, error="Audio file not found in the media store")
    try:
        transcript = provider.transcribe(path, language=language)
    except Exception as exc:  # pragma: no cover - provider/network path
        logger.warning("Transcription failed for %s: %s", media_path, exc)
        return TranscribeResponse(ok=False, error=f"Transcription failed: {exc}")
    text = str(getattr(transcript, "text", "") or "").strip()
    detected = getattr(transcript, "language", None) or detect_language(text)
    duration_ms = getattr(transcript, "duration_ms", None)
    return TranscribeResponse(
        ok=bool(text),
        transcript=text or None,
        language=detected,
        provider=getattr(transcript, "provider", None) or getattr(provider, "name", None),
        duration_ms=int(duration_ms) if duration_ms is not None else None,
        error=None if text else "The transcription came back empty",
    )


def transcribe_call(db: Session, call: Call, *, language: str | None = None) -> TranscribeResponse:
    """Transcribe a call recording and store transcript/language on the row."""
    if not call.recording_path:
        if call.transcript:
            return TranscribeResponse(
                ok=True, transcript=call.transcript, language=call.language
            )
        return TranscribeResponse(
            ok=False,
            error="This call has no recording and no transcript yet",
        )
    result = transcribe_file(db, call.recording_path, language=language or call.language)
    if result.ok and result.transcript:
        call.transcript = result.transcript
        call.language = result.language or call.language or detect_language(result.transcript)
        if call.status in (None, "", "ringing", "in_progress"):
            call.status = "completed"
        db.flush()
    return result


# -------------------------------------------------------------------- summary
def summarize_call(db: Session, call: Call, *, transcript: str | None = None) -> dict:
    """Create a short call summary with the LLM, falling back to a heuristic.

    Returns ``{ok, summary, provider, error}``.  The summary is always stored on
    the call so the Calls screen can show it immediately.
    """
    text = (transcript if transcript is not None else call.transcript) or ""
    text = text.strip()
    if transcript is not None:
        call.transcript = transcript or None
    if not text:
        return {
            "ok": False,
            "summary": None,
            "provider": None,
            "error": "There is no transcript to summarise yet",
        }
    llm = get_llm(db)
    if llm is not None:
        try:
            result = llm.complete(
                system=SUMMARY_SYSTEM_PROMPT,
                user=text[:6000],
                temperature=0.2,
                max_tokens=400,
            )
            summary = str(getattr(result, "text", "") or "").strip()
            if summary:
                call.summary = summary[:4000]
                call.updated_at = utcnow()
                db.flush()
                return {
                    "ok": True,
                    "summary": call.summary,
                    "provider": getattr(result, "provider", None) or getattr(llm, "name", None),
                    "error": None,
                }
        except Exception as exc:  # pragma: no cover - provider/network path
            logger.warning("LLM call summary failed, using heuristic: %s", exc)
    summary = _heuristic_summary(call, text)
    call.summary = summary
    call.updated_at = utcnow()
    db.flush()
    return {"ok": True, "summary": summary, "provider": "heuristic", "error": None}


def _heuristic_summary(call: Call, text: str) -> str:
    """Deterministic fallback summary — always available, no API key needed."""
    snippet = truncate(text, 280)
    bits = [f"Call summary (rules): {snippet}"]
    if call.outcome:
        bits.append(f"Outcome: {call.outcome.replace('_', ' ')}.")
    if call.duration_sec:
        bits.append(f"Duration: {call.duration_sec}s.")
    if call.language and call.language != "en":
        bits.append(f"Language: {call.language}.")
    return " ".join(bits)


__all__ = [
    "detect_language",
    "get_llm",
    "get_stt",
    "save_recording",
    "summarize_call",
    "transcribe_call",
    "transcribe_file",
]
