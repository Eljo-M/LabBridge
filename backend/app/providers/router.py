"""Multi-provider failover router with circuit breakers and sovereign privacy routing."""

from __future__ import annotations

from typing import Any, Literal

from app.providers.base import (
    CircuitBreaker,
    InferenceProvider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    VoiceProvider,
    VoiceRequest,
    VoiceResponse,
)

RoutingMode = Literal["standard", "sovereign", "offline"]


class ProviderRouter:
    """Orchestrates Cerebras -> Mistral Sovereign -> Local Fallback inference routing."""

    def __init__(
        self,
        cerebras: InferenceProvider,
        mistral: InferenceProvider,
        local_inference: InferenceProvider,
        elevenlabs: VoiceProvider,
        local_voice: VoiceProvider,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ) -> None:
        self.cerebras = cerebras
        self.mistral = mistral
        self.local_inference = local_inference
        self.elevenlabs = elevenlabs
        self.local_voice = local_voice

        self.breakers: dict[str, CircuitBreaker] = {
            cerebras.name: CircuitBreaker(failure_threshold, cooldown_seconds),
            mistral.name: CircuitBreaker(failure_threshold, cooldown_seconds),
            local_inference.name: CircuitBreaker(failure_threshold, cooldown_seconds),
            elevenlabs.name: CircuitBreaker(failure_threshold, cooldown_seconds),
            local_voice.name: CircuitBreaker(failure_threshold, cooldown_seconds),
        }
        self.failover_events: int = 0

    def _candidate_chain(self, mode: RoutingMode) -> list[InferenceProvider]:
        if mode == "offline":
            return [self.local_inference]
        if mode == "sovereign":
            return [self.mistral, self.local_inference]
        return [self.cerebras, self.mistral, self.local_inference]

    async def generate(
        self, request: ProviderRequest, mode: RoutingMode = "standard"
    ) -> ProviderResponse:
        """Route an inference request through the failover chain."""
        chain = self._candidate_chain(mode)
        last_error: Exception | None = None

        for idx, provider in enumerate(chain):
            breaker = self.breakers[provider.name]
            if not provider.is_configured():
                if idx < len(chain) - 1:
                    self.failover_events += 1
                continue
            if not breaker.allow_request():
                if idx < len(chain) - 1:
                    self.failover_events += 1
                continue
            try:
                response = await provider.generate(request)
                breaker.record_success(response.latency_ms)
                return response
            except ProviderError as exc:
                last_error = exc
                breaker.record_failure()
                # If sovereign privacy guard explicitly blocked unredacted PII, do not silently bypass.
                if (
                    provider.name == self.mistral.name
                    and request.sovereign_required
                    and not exc.retryable
                    and "PII" in str(exc)
                ):
                    raise
                if idx < len(chain) - 1:
                    self.failover_events += 1

        # Guaranteed local fallback safety net
        fallback_resp = await self.local_inference.generate(request)
        self.breakers[self.local_inference.name].record_success(fallback_resp.latency_ms)
        if last_error is not None:
            return ProviderResponse(
                provider_name=fallback_resp.provider_name,
                text=fallback_resp.text,
                latency_ms=fallback_resp.latency_ms,
                sovereign_compliant=True,
                used_fallback=True,
            )
        return fallback_resp

    async def synthesize_voice(
        self, request: VoiceRequest, prefer_offline: bool = False
    ) -> VoiceResponse:
        """Synthesize accessible voice via ElevenLabs with automatic offline fallback."""
        if not prefer_offline and self.elevenlabs.is_configured():
            breaker = self.breakers[self.elevenlabs.name]
            if breaker.allow_request():
                try:
                    resp = await self.elevenlabs.synthesize(request)
                    breaker.record_success(float(resp.duration_estimate_ms))
                    return resp
                except ProviderError:
                    breaker.record_failure()
                    self.failover_events += 1

        resp = await self.local_voice.synthesize(request)
        self.breakers[self.local_voice.name].record_success(1.0)
        return resp

    def metrics_snapshot(self) -> dict[str, Any]:
        """Return operational telemetry for all providers."""
        return {
            "failover_events": self.failover_events,
            "providers": {
                name: {
                    "total_calls": cb.total_calls,
                    "total_failures": cb.total_failures,
                    "circuit_open": cb.is_open,
                }
                for name, cb in self.breakers.items()
            },
        }
