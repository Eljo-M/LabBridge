"""ElevenLabs voice synthesis & streaming adapter with STEM symbol normalization."""

from __future__ import annotations

import re
import httpx

from app.providers.base import ProviderError, VoiceProvider, VoiceRequest, VoiceResponse


_STEM_SPEECH_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(\d+(?:\.\d+)?)\s*k(?:ohm|Ω)\b", re.IGNORECASE), r"\1 kilo-ohms"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*k\b"), r"\1 kilo-ohms"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*[uµ]F\b"), r"\1 microfarads"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*mA\b"), r"\1 milliamps"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*ms\b"), r"\1 milliseconds"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*V\b"), r"\1 volts"),
    (re.compile(r"\bKVL\b"), "Kirchhoff's Voltage Law"),
    (re.compile(r"\bKCL\b"), "Kirchhoff's Current Law"),
    (re.compile(r"\bVs\b"), "V source"),
    (re.compile(r"\bVout\b"), "V out"),
    (re.compile(r"\btau\b", re.IGNORECASE), "tau"),
)


def normalize_stem_for_speech(text: str) -> str:
    """Convert dense engineering notation into screen-reader & TTS-friendly phrasing."""
    out = text
    for pattern, repl in _STEM_SPEECH_REPLACEMENTS:
        out = pattern.sub(repl, out)
    return out


class ElevenLabsVoiceProvider(VoiceProvider):
    """Async streaming/REST adapter for ElevenLabs accessible voice synthesis."""

    name = "elevenlabs"

    def __init__(
        self,
        api_key: str,
        voice_id: str = "21m00Tcm4TlvDq8ikWAM",
        base_url: str = "https://api.elevenlabs.io/v1",
        timeout_seconds: float = 10.0,
    ) -> None:
        self._api_key = api_key.strip()
        self._voice_id = voice_id
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        if not self.is_configured():
            raise ProviderError(self.name, "ELEVENLABS_API_KEY is not configured.", retryable=True)

        spoken = (
            normalize_stem_for_speech(request.text)
            if request.normalize_stem_symbols
            else request.text
        )
        headers = {
            "xi-api-key": self._api_key,
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        }
        payload = {
            "text": spoken,
            "model_id": "eleven_turbo_v2_5",
            "voice_settings": {
                "stability": 0.6,
                "similarity_boost": 0.75,
                "speed": request.speech_rate,
            },
        }

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(
                    f"{self._base_url}/text-to-speech/{self._voice_id}/stream",
                    json=payload,
                    headers=headers,
                )
            if resp.status_code >= 400:
                raise ProviderError(
                    self.name,
                    f"HTTP {resp.status_code}: {resp.text[:160]}",
                    retryable=resp.status_code >= 500 or resp.status_code == 429,
                )
            audio = resp.content
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(self.name, f"Voice synthesis failed: {exc}", retryable=True) from exc

        word_count = max(1, len(spoken.split()))
        duration_ms = int((word_count / (2.5 * request.speech_rate)) * 1000)
        return VoiceResponse(
            provider_name=self.name,
            normalized_text=spoken,
            content_type="audio/mpeg",
            audio_bytes=audio,
            duration_estimate_ms=duration_ms,
            fallback_used=False,
        )
