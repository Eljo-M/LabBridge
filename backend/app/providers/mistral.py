"""Mistral open-weight privacy / sovereign mode inference adapter.

Enforces strict student PII redaction before transmitting any payload off-device.
"""

from __future__ import annotations

import time
import httpx

from app.middleware.pii import PIIRedactor
from app.providers.base import (
    InferenceProvider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)


class MistralSovereignProvider(InferenceProvider):
    """Async adapter for Mistral open-weight / sovereign inference endpoints."""

    name = "mistral_sovereign"
    sovereign_compliant = True

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.mistral.ai/v1",
        model: str = "mistral-small-latest",
        timeout_seconds: float = 10.0,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._redactor = redactor or PIIRedactor()

    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        if not request.pii_redacted or self._redactor.contains_unredacted_pii(
            request.student_message_redacted
        ):
            raise ProviderError(
                self.name,
                "Blocked outbound request: unredacted student PII detected in sovereign mode.",
                retryable=False,
            )

        if not self.is_configured():
            raise ProviderError(self.name, "MISTRAL_API_KEY is not configured.", retryable=True)

        t0 = time.perf_counter()
        payload = {
            "model": self._model,
            "temperature": 0.2,
            "max_tokens": 220,
            "safe_prompt": True,
            "messages": [
                {"role": "system", "content": request.system_instruction},
                {
                    "role": "user",
                    "content": (
                        f"Lab: {request.lab_id} | Step: {request.step_title} | "
                        f"Hint Level: {request.hint_level}\n"
                        f"Student: {request.student_message_redacted}\n"
                        f"Rubric Guidance: {request.rubric_hint}"
                    ),
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
            if resp.status_code >= 400:
                raise ProviderError(
                    self.name,
                    f"HTTP {resp.status_code}: {resp.text[:200]}",
                    retryable=resp.status_code >= 500 or resp.status_code == 429,
                )
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(self.name, f"Request failed: {exc}", retryable=True) from exc

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return ProviderResponse(
            provider_name=self.name,
            text=text,
            latency_ms=latency_ms,
            sovereign_compliant=True,
        )
