"""Configuration management for LabBridge backend."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal

ProviderMode = Literal["standard", "sovereign", "offline"]


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables with safe local defaults."""

    app_name: str = "LabBridge"
    app_version: str = "1.0.0"
    environment: str = "development"
    database_url: str = "sqlite:///./labbridge.db"
    provider_mode: ProviderMode = "offline"

    # External provider credentials (optional; local fallback activates automatically)
    cerebras_api_key: str = ""
    cerebras_base_url: str = "https://api.cerebras.ai/v1"
    cerebras_model: str = "llama-3.3-70b"

    mistral_api_key: str = ""
    mistral_base_url: str = "https://api.mistral.ai/v1"
    mistral_model: str = "mistral-small-latest"
    mistral_sovereign_only: bool = True

    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "21m00Tcm4TlvDq8ikWAM"
    elevenlabs_base_url: str = "https://api.elevenlabs.io/v1"

    # Latency & resilience controls
    provider_timeout_seconds: float = 8.0
    circuit_breaker_threshold: int = 3
    circuit_breaker_cooldown_seconds: float = 30.0

    # Sync & free-tier guardrails
    max_sync_batch_size: int = 5000
    enforce_pii_redaction: bool = True
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: ("http://localhost:5173", "http://127.0.0.1:5173")
    )

    @classmethod
    def from_env(cls) -> "Settings":
        """Construct Settings from process environment variables."""
        raw_mode = os.getenv("LABBRIDGE_PROVIDER_MODE", "offline").strip().lower()
        mode: ProviderMode = (
            raw_mode if raw_mode in ("standard", "sovereign", "offline") else "offline"
        )
        origins_raw = os.getenv(
            "LABBRIDGE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        )
        origins = tuple(o.strip() for o in origins_raw.split(",") if o.strip())

        return cls(
            environment=os.getenv("LABBRIDGE_ENV", "development"),
            database_url=os.getenv("LABBRIDGE_DATABASE_URL", "sqlite:///./labbridge.db"),
            provider_mode=mode,
            cerebras_api_key=os.getenv("CEREBRAS_API_KEY", ""),
            cerebras_base_url=os.getenv("CEREBRAS_BASE_URL", "https://api.cerebras.ai/v1"),
            cerebras_model=os.getenv("CEREBRAS_MODEL", "llama-3.3-70b"),
            mistral_api_key=os.getenv("MISTRAL_API_KEY", ""),
            mistral_base_url=os.getenv("MISTRAL_BASE_URL", "https://api.mistral.ai/v1"),
            mistral_model=os.getenv("MISTRAL_MODEL", "mistral-small-latest"),
            mistral_sovereign_only=os.getenv("MISTRAL_SOVEREIGN_ONLY", "true").lower()
            == "true",
            elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", ""),
            elevenlabs_voice_id=os.getenv(
                "ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM"
            ),
            elevenlabs_base_url=os.getenv(
                "ELEVENLABS_BASE_URL", "https://api.elevenlabs.io/v1"
            ),
            provider_timeout_seconds=float(
                os.getenv("LABBRIDGE_PROVIDER_TIMEOUT_S", "8.0")
            ),
            circuit_breaker_threshold=int(
                os.getenv("LABBRIDGE_CB_THRESHOLD", "3")
            ),
            circuit_breaker_cooldown_seconds=float(
                os.getenv("LABBRIDGE_CB_COOLDOWN_S", "30.0")
            ),
            max_sync_batch_size=int(os.getenv("LABBRIDGE_MAX_SYNC_BATCH", "5000")),
            enforce_pii_redaction=os.getenv("LABBRIDGE_ENFORCE_PII", "true").lower()
            == "true",
            cors_origins=origins,
        )
