"""OpenAI-compatible chat-completions provider.

Works with any server implementing ``POST /chat/completions``: DeepSeek, Ollama
(``http://127.0.0.1:11434/v1``), vLLM, LM Studio, llama.cpp...  The DeepSeek
provider is a thin subclass; this class owns the HTTP/retry/usage logic.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.errors import ExternalServiceError, IntegrationNotConfigured
from app.services.ai.base import (
    DEFAULT_BACKOFF,
    DEFAULT_RETRIES,
    DEFAULT_TIMEOUT,
    LLMResult,
    elapsed_ms,
    ensure_success,
    record_ai_usage,
    request_with_retries,
    strip_code_fences,
)

logger = logging.getLogger(__name__)


class OpenAICompatibleLLM:
    """A chat-completions LLM behind an OpenAI-compatible endpoint."""

    name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        db: Session | None = None,
        purpose: str = "extraction",
        timeout: float = DEFAULT_TIMEOUT,
        retries: int = DEFAULT_RETRIES,
        backoff: float = DEFAULT_BACKOFF,
        supports_json_mode: bool = True,
        client: httpx.Client | None = None,
        name: str | None = None,
    ) -> None:
        base = (base_url or "").strip().rstrip("/")
        if not base:
            raise IntegrationNotConfigured(
                "No LLM endpoint configured. Set a DeepSeek API key or an "
                "OpenAI-compatible base URL in Settings."
            )
        self.base_url = base
        self.model = (model or "").strip() or "local-model"
        self.api_key = (api_key or "").strip()
        self.db = db
        self.purpose = purpose
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.supports_json_mode = supports_json_mode
        self._client = client
        if name:
            self.name = name

    # -- HTTP plumbing --------------------------------------------------
    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout, follow_redirects=True)
        return self._client

    def _chat_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(
        self,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode and self.supports_json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    # -- public API -----------------------------------------------------
    def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.1,
        max_tokens: int = 2000,
        json_mode: bool = False,
    ) -> LLMResult:
        """Run one completion and return ``LLMResult`` (records ``AiUsage``)."""
        started = time.perf_counter()
        payload = self._payload(system, user, temperature, max_tokens, json_mode)
        response: httpx.Response | None = None
        try:
            response = request_with_retries(
                self._http(),
                "POST",
                self._chat_url(),
                retries=self.retries,
                backoff=self.backoff,
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
            # Some local servers reject ``response_format``; retry once without it.
            if (
                json_mode
                and self.supports_json_mode
                and response.status_code in (400, 422)
                and "response_format" in (response.text or "").lower()
            ):
                logger.info("%s rejected response_format; retrying without JSON mode", self.name)
                payload.pop("response_format", None)
                response = request_with_retries(
                    self._http(),
                    "POST",
                    self._chat_url(),
                    retries=self.retries,
                    backoff=self.backoff,
                    headers=self._headers(),
                    json=payload,
                    timeout=self.timeout,
                )
            ensure_success(response, what=f"{self.name} chat completion")
            data = response.json()
            try:
                text = data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise ExternalServiceError(
                    f"{self.name} returned an unexpected response shape"
                ) from exc
            text = strip_code_fences(str(text)).strip()
            latency = elapsed_ms(started)
            record_ai_usage(
                self.db,
                provider=self.name,
                model=self.model,
                purpose=self.purpose,
                chars_in=len(system) + len(user),
                chars_out=len(text),
                latency_ms=latency,
                ok=True,
            )
            return LLMResult(
                text=text, provider=self.name, model=self.model, latency_ms=latency
            )
        except Exception as exc:
            record_ai_usage(
                self.db,
                provider=self.name,
                model=self.model,
                purpose=self.purpose,
                chars_in=len(system) + len(user),
                chars_out=None,
                latency_ms=elapsed_ms(started),
                ok=False,
                error=str(exc),
            )
            if isinstance(exc, (ExternalServiceError, IntegrationNotConfigured)):
                raise
            raise ExternalServiceError(f"{self.name} call failed: {exc}") from exc
