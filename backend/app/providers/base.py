"""Shared async interfaces and data structures for inference and voice providers."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class ProviderError(RuntimeError):
    """Raised when an upstream inference or voice provider fails or rejects a call."""

    def __init__(self, provider_name: str, message: str, retryable: bool = True) -> None:
        super().__init__(f"[{provider_name}] {message}")
        self.provider_name = provider_name
        self.retryable = retryable


@dataclass(frozen=True)
class ProviderRequest:
    """Normalized Socratic prompt payload passed to an inference provider."""

    session_id: str
    lab_id: str
    step_id: str
    step_title: str
    hint_level: int
    student_message_redacted: str
    rubric_hint: str
    system_instruction: str
    pii_redacted: bool = True
    sovereign_required: bool = False


@dataclass(frozen=True)
class ProviderResponse:
    """Normalized response from an inference provider."""

    provider_name: str
    text: str
    latency_ms: float
    sovereign_compliant: bool
    used_fallback: bool = False


@dataclass(frozen=True)
class VoiceRequest:
    """Normalized request for accessible STEM voice synthesis."""

    text: str
    speech_rate: float = 1.0
    normalize_stem_symbols: bool = True


@dataclass(frozen=True)
class VoiceResponse:
    """Normalized audio synthesis payload."""

    provider_name: str
    normalized_text: str
    content_type: str
    audio_bytes: bytes
    duration_estimate_ms: int
    fallback_used: bool = False


@dataclass
class CircuitBreaker:
    """Simple per-provider circuit breaker to avoid cascading timeouts."""

    failure_threshold: int = 3
    cooldown_seconds: float = 30.0
    consecutive_failures: int = 0
    opened_at: float | None = None
    total_calls: int = 0
    total_failures: int = 0
    latencies_ms: list[float] = field(default_factory=list)

    def allow_request(self) -> bool:
        if self.opened_at is None:
            return True
        if (time.monotonic() - self.opened_at) >= self.cooldown_seconds:
            # Half-open probe allowed
            self.opened_at = None
            self.consecutive_failures = 0
            return True
        return False

    def record_success(self, latency_ms: float) -> None:
        self.total_calls += 1
        self.consecutive_failures = 0
        self.opened_at = None
        self.latencies_ms.append(latency_ms)
        if len(self.latencies_ms) > 500:
            self.latencies_ms = self.latencies_ms[-500:]

    def record_failure(self) -> None:
        self.total_calls += 1
        self.total_failures += 1
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.opened_at = time.monotonic()

    @property
    def is_open(self) -> bool:
        return self.opened_at is not None and not self.allow_request()


class InferenceProvider(ABC):
    """Abstract async inference provider interface."""

    name: str
    sovereign_compliant: bool = False

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials or local runtime are ready."""

    @abstractmethod
    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Generate a Socratic response for the given request."""


class VoiceProvider(ABC):
    """Abstract async voice synthesis provider interface."""

    name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if voice synthesis can be executed."""

    @abstractmethod
    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        """Synthesize accessible speech audio for the given text."""
