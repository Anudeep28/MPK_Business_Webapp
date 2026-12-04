"""AI integrations: LLM, speech-to-text and text-to-speech providers.

Public entry points live in :mod:`app.services.ai.registry` (``get_llm``,
``get_stt``, ``get_tts``, ``llm_available``, ``test_provider``).  Result models
and provider protocols live in :mod:`app.services.ai.base`.
"""

from __future__ import annotations

from app.services.ai.base import (
    AudioResult,
    LLMProvider,
    LLMResult,
    STTProvider,
    TTSProvider,
    Transcript,
)

__all__ = [
    "AudioResult",
    "LLMProvider",
    "LLMResult",
    "STTProvider",
    "TTSProvider",
    "Transcript",
]
