"""Shared types, protocols and helpers for AI providers.

Providers are thin, synchronous HTTP clients.  They never make network calls at
import time, they record every call in the ``ai_usage`` ledger, and they raise
:class:`app.errors.ExternalServiceError` (or ``IntegrationNotConfigured`` for
optional local backends) so callers can degrade gracefully.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.errors import ExternalServiceError
from app.models.ops import AiUsage

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 45.0
DEFAULT_RETRIES = 2
DEFAULT_BACKOFF = 0.4
MAX_ERROR_CHARS = 380


class LLMResult(BaseModel):
    """Result of one large-language-model completion."""

    text: str
    provider: str
    model: str
    latency_ms: int = 0


class Transcript(BaseModel):
    """Result of one speech-to-text transcription."""

    text: str
    language: str | None = None
    provider: str = ""
    duration_ms: int = 0


class AudioResult(BaseModel):
    """Result of one text-to-speech synthesis."""

    data: bytes
    mime: str = "audio/mpeg"
    provider: str = ""


@runtime_checkable
class LLMProvider(Protocol):
    """Text completion provider (DeepSeek, OpenAI-compatible, ...)."""

    name: str
    model: str

    def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.1,
        max_tokens: int = 2000,
        json_mode: bool = False,
    ) -> LLMResult: ...


@runtime_checkable
class STTProvider(Protocol):
    """Speech-to-text provider (ElevenLabs Scribe, faster-whisper, ...)."""

    name: str

    def transcribe(self, path: Path, *, language: str | None = None) -> Transcript: ...


@runtime_checkable
class TTSProvider(Protocol):
    """Text-to-speech provider (ElevenLabs, local IndicTTS, ...)."""

    name: str

    def synthesize(
        self, text: str, *, language: str = "en", voice_id: str | None = None
    ) -> AudioResult: ...


# ---------------------------------------------------------------------------
# Usage ledger
# ---------------------------------------------------------------------------


def record_ai_usage(
    db: Session | None,
    *,
    provider: str,
    purpose: str,
    model: str | None = None,
    chars_in: int | None = None,
    chars_out: int | None = None,
    latency_ms: int | None = None,
    ok: bool = True,
    error: str | None = None,
) -> None:
    """Append one row to ``ai_usage``; never let telemetry break a call."""
    if db is None:
        return
    try:
        db.add(
            AiUsage(
                provider=provider,
                model=(model or "")[:80] or None,
                purpose=purpose[:60],
                chars_in=chars_in,
                chars_out=chars_out,
                latency_ms=latency_ms,
                ok=ok,
                error=_short_error(error),
            )
        )
        db.flush()
    except Exception:  # pragma: no cover - telemetry must never fail the call
        logger.warning("Could not record AI usage row", exc_info=True)


def _short_error(error: str | None) -> str | None:
    if not error:
        return None
    return error[:MAX_ERROR_CHARS]


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def elapsed_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000)))


def strip_code_fences(text: str) -> str:
    """Remove ```json ... ``` fences so JSON output can be parsed directly."""
    value = (text or "").strip()
    if not value.startswith("```"):
        return value
    lines = value.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def request_with_retries(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    retries: int = DEFAULT_RETRIES,
    backoff: float = DEFAULT_BACKOFF,
    **kwargs: Any,
) -> httpx.Response:
    """HTTP request with retries on 429 / 5xx / transport errors.

    Returns the final response (which may still be a 4xx for the caller to
    interpret); raises :class:`ExternalServiceError` when retries are exhausted.
    """
    last_error: Exception | None = None
    for attempt in range(max(0, retries) + 1):
        try:
            response = client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            last_error = ExternalServiceError(f"Network error calling {url}: {exc}")
            if attempt < retries:
                time.sleep(backoff * (2**attempt))
                continue
            raise last_error from exc
        if response.status_code == 429 or response.status_code >= 500:
            detail = response.text[:300] if response.text else ""
            last_error = ExternalServiceError(
                f"HTTP {response.status_code} from {url}: {detail}".strip()
            )
            if attempt < retries:
                time.sleep(backoff * (2**attempt))
                continue
            raise last_error
        return response
    raise last_error or ExternalServiceError(f"Request to {url} failed")


def ensure_success(response: httpx.Response, *, what: str) -> httpx.Response:
    """Raise a helpful ``ExternalServiceError`` for a non-2xx response."""
    if 200 <= response.status_code < 300:
        return response
    detail = ""
    try:
        detail = response.text[:300]
    except Exception:  # pragma: no cover - defensive
        detail = ""
    raise ExternalServiceError(
        f"{what} failed with HTTP {response.status_code}" + (f": {detail}" if detail else "")
    )


def guess_mime(path: Path | str) -> str:
    """Best-effort audio MIME type from a file suffix."""
    suffix = str(path).lower().rsplit(".", 1)[-1] if "." in str(path) else ""
    return {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "ogg": "audio/ogg",
        "oga": "audio/ogg",
        "opus": "audio/ogg",
        "m4a": "audio/mp4",
        "mp4": "audio/mp4",
        "webm": "video/webm",
        "flac": "audio/flac",
        "amr": "audio/amr",
        "aac": "audio/aac",
    }.get(suffix, "application/octet-stream")
