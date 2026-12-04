"""DeepSeek LLM provider (OpenAI-compatible ``/chat/completions``).

DeepSeek is the default cloud brain for extraction and reply drafting: cheap,
fast enough for WhatsApp traffic, and it supports strict JSON mode through
``response_format={"type": "json_object"}``.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.errors import IntegrationNotConfigured
from app.services.ai.openai_compatible import OpenAICompatibleLLM

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


class DeepSeekLLM(OpenAICompatibleLLM):
    """DeepSeek chat model behind the OpenAI-compatible API."""

    name = "deepseek"

    def __init__(
        self,
        *,
        api_key: str,
        model: str | None = None,
        base_url: str | None = None,
        db: Session | None = None,
        purpose: str = "extraction",
        **kwargs: object,
    ) -> None:
        key = (api_key or "").strip()
        if not key:
            raise IntegrationNotConfigured(
                "DeepSeek API key is not configured. Paste it in Settings or set "
                "DEEPSEEK_API_KEY. Rule-based extraction is used meanwhile."
            )
        base = (base_url or DEFAULT_BASE_URL).strip().rstrip("/") or DEFAULT_BASE_URL
        super().__init__(
            name="deepseek",
            base_url=base,
            api_key=key,
            model=model or DEFAULT_MODEL,
            db=db,
            purpose=purpose,
            **kwargs,  # type: ignore[arg-type]
        )
