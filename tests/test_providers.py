"""Tests for multi-provider failover, circuit breakers, sovereign privacy mode, and voice fallback."""

from __future__ import annotations

import asyncio
import pytest

from app.providers.base import (
    InferenceProvider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    VoiceRequest,
)
from app.providers.elevenlabs import normalize_stem_for_speech
from app.providers.local_fallback import (
    LocalFallbackInferenceProvider,
    LocalFallbackVoiceProvider,
)
from app.providers.mistral import MistralSovereignProvider
from app.providers.router import ProviderRouter


class StubProvider(InferenceProvider):
    def __init__(
        self,
        name: str,
        sovereign_compliant: bool,
        should_fail: bool = False,
        configured: bool = True,
    ) -> None:
        self.name = name
        self.sovereign_compliant = sovereign_compliant
        self._should_fail = should_fail
        self._configured = configured
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        if self._should_fail:
            raise ProviderError(self.name, "simulated upstream 503", retryable=True)
        return ProviderResponse(
            provider_name=self.name,
            text=f"Response from {self.name}: what law links V and I?",
            latency_ms=12.5,
            sovereign_compliant=self.sovereign_compliant,
        )


def _sample_request(
    student_msg: str = "R1 is 10k",
    pii_redacted: bool = True,
    sovereign_required: bool = False,
) -> ProviderRequest:
    return ProviderRequest(
        session_id="sess_test",
        lab_id="ese123_ohms_divider",
        step_id="divider_r_total",
        step_title="Identify Series Equivalent Resistance",
        hint_level=1,
        student_message_redacted=student_msg,
        rubric_hint="Are R1 and R2 in series?",
        system_instruction="Be Socratic.",
        pii_redacted=pii_redacted,
        sovereign_required=sovereign_required,
    )


def test_failover_chain_cerebras_to_mistral_to_local() -> None:
    cerebras = StubProvider("cerebras", sovereign_compliant=False, should_fail=True)
    mistral = StubProvider("mistral_sovereign", sovereign_compliant=True, should_fail=True)
    local_inf = LocalFallbackInferenceProvider()

    router = ProviderRouter(
        cerebras=cerebras,
        mistral=mistral,
        local_inference=local_inf,
        elevenlabs=LocalFallbackVoiceProvider(),
        local_voice=LocalFallbackVoiceProvider(),
        failure_threshold=2,
    )

    resp = asyncio.run(router.generate(_sample_request(), mode="standard"))
    assert resp.provider_name == "local_fallback"
    assert resp.used_fallback is True
    assert cerebras.calls == 1
    assert mistral.calls == 1
    assert router.failover_events >= 2


def test_circuit_breaker_opens_after_threshold_and_skips_failing_provider() -> None:
    cerebras = StubProvider("cerebras", sovereign_compliant=False, should_fail=True)
    mistral = StubProvider("mistral_sovereign", sovereign_compliant=True, should_fail=False)
    router = ProviderRouter(
        cerebras=cerebras,
        mistral=mistral,
        local_inference=LocalFallbackInferenceProvider(),
        elevenlabs=LocalFallbackVoiceProvider(),
        local_voice=LocalFallbackVoiceProvider(),
        failure_threshold=2,
        cooldown_seconds=60.0,
    )

    # First two calls fail on Cerebras and failover to Mistral, tripping Cerebras breaker
    for _ in range(2):
        r = asyncio.run(router.generate(_sample_request(), mode="standard"))
        assert r.provider_name == "mistral_sovereign"
    assert cerebras.calls == 2
    assert router.breakers["cerebras"].is_open is True

    # Third call skips Cerebras entirely
    r3 = asyncio.run(router.generate(_sample_request(), mode="standard"))
    assert r3.provider_name == "mistral_sovereign"
    assert cerebras.calls == 2


def test_sovereign_mode_skips_cerebras_and_blocks_unredacted_pii() -> None:
    cerebras = StubProvider("cerebras", sovereign_compliant=False, should_fail=False)
    mistral = MistralSovereignProvider(api_key="dummy-key-for-pii-check")
    router = ProviderRouter(
        cerebras=cerebras,
        mistral=mistral,
        local_inference=LocalFallbackInferenceProvider(),
        elevenlabs=LocalFallbackVoiceProvider(),
        local_voice=LocalFallbackVoiceProvider(),
    )

    # Unredacted PII in sovereign mode must raise ProviderError and never hit Cerebras
    with pytest.raises(ProviderError, match="unredacted student PII"):
        asyncio.run(
            router.generate(
                _sample_request(
                    student_msg="Email me at student@stonybrook.edu",
                    pii_redacted=False,
                    sovereign_required=True,
                ),
                mode="sovereign",
            )
        )
    assert cerebras.calls == 0


def test_voice_synthesis_stem_normalization_and_local_wav_fallback() -> None:
    spoken = normalize_stem_for_speech("Use KVL on R1 = 10k and C = 100uF with Vs = 5V.")
    assert "Kirchhoff's Voltage Law" in spoken
    assert "10 kilo-ohms" in spoken
    assert "100 microfarads" in spoken
    assert "5 volts" in spoken

    voice_provider = LocalFallbackVoiceProvider()
    resp = asyncio.run(
        voice_provider.synthesize(VoiceRequest(text="Check 4.7k and 5V.", speech_rate=1.0))
    )
    assert resp.fallback_used is True
    assert resp.content_type == "audio/wav"
    assert resp.audio_bytes[:4] == b"RIFF"
    assert "4.7 kilo-ohms" in resp.normalized_text
