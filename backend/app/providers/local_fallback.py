"""Deterministic offline/local fallback providers for inference and voice.

Guarantees LabBridge works 100% offline on campus laptops, in CI pipelines,
and in benchmarks without any external API keys or network access.
"""

from __future__ import annotations

import io
import math
import struct
import time
import wave

from app.providers.base import (
    InferenceProvider,
    ProviderRequest,
    ProviderResponse,
    VoiceProvider,
    VoiceRequest,
    VoiceResponse,
)
from app.providers.elevenlabs import normalize_stem_for_speech


class LocalFallbackInferenceProvider(InferenceProvider):
    """Deterministic Socratic local inference provider (zero API keys)."""

    name = "local_fallback"
    sovereign_compliant = True

    def is_configured(self) -> bool:
        return True

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        t0 = time.perf_counter()
        level_label = {
            1: "Conceptual Nudge",
            2: "Diagnostic Check",
            3: "Worked Analogy",
        }.get(request.hint_level, "Socratic Prompt")

        text = (
            f"[{level_label} — {request.step_title}] "
            f"{request.rubric_hint}"
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return ProviderResponse(
            provider_name=self.name,
            text=text,
            latency_ms=latency_ms,
            sovereign_compliant=True,
            used_fallback=True,
        )


def _generate_accessible_earcon_wav(duration_ms: int = 120, freq_hz: float = 523.25) -> bytes:
    """Generate a tiny valid 16-bit PCM WAV earcon cue for offline accessibility tests."""
    sample_rate = 8000
    n_samples = int(sample_rate * (duration_ms / 1000.0))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            envelope = math.sin(math.pi * i / max(1, n_samples - 1))
            val = int(8000 * envelope * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class LocalFallbackVoiceProvider(VoiceProvider):
    """Offline voice provider returning normalized speech text + valid WAV earcon bytes."""

    name = "local_webspeech_fallback"

    def is_configured(self) -> bool:
        return True

    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        spoken = (
            normalize_stem_for_speech(request.text)
            if request.normalize_stem_symbols
            else request.text
        )
        audio = _generate_accessible_earcon_wav()
        word_count = max(1, len(spoken.split()))
        duration_ms = int((word_count / (2.5 * request.speech_rate)) * 1000)
        return VoiceResponse(
            provider_name=self.name,
            normalized_text=spoken,
            content_type="audio/wav",
            audio_bytes=audio,
            duration_estimate_ms=duration_ms,
            fallback_used=True,
        )
