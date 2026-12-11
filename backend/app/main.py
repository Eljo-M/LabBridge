"""FastAPI application entrypoint for LabBridge."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings
from app.db import DatabaseStore
from app.middleware.pii import PIIRedactionMiddleware, PIIRedactor
from app.models import (
    ConflictRecord,
    CreateSessionRequest,
    LabDetail,
    LabSummary,
    SessionState,
    SyncBatchRequest,
    SyncBatchResponse,
    TurnRequest,
    TurnResponse,
    VoiceSynthesizeRequest,
    VoiceSynthesizeResponse,
)
from app.providers.base import VoiceRequest
from app.providers.cerebras import CerebrasProvider
from app.providers.elevenlabs import ElevenLabsVoiceProvider
from app.providers.local_fallback import (
    LocalFallbackInferenceProvider,
    LocalFallbackVoiceProvider,
)
from app.providers.mistral import MistralSovereignProvider
from app.providers.router import ProviderRouter
from app.socratic.engine import SocraticEngine
from app.socratic.labs import get_lab, list_lab_summaries
from app.sync.engine import SyncEngine


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and wire the LabBridge FastAPI application."""
    cfg = settings or Settings.from_env()
    store = DatabaseStore(cfg.database_url)
    redactor = PIIRedactor()

    router = ProviderRouter(
        cerebras=CerebrasProvider(
            api_key=cfg.cerebras_api_key,
            base_url=cfg.cerebras_base_url,
            model=cfg.cerebras_model,
            timeout_seconds=cfg.provider_timeout_seconds,
        ),
        mistral=MistralSovereignProvider(
            api_key=cfg.mistral_api_key,
            base_url=cfg.mistral_base_url,
            model=cfg.mistral_model,
            timeout_seconds=cfg.provider_timeout_seconds,
            redactor=redactor,
        ),
        local_inference=LocalFallbackInferenceProvider(),
        elevenlabs=ElevenLabsVoiceProvider(
            api_key=cfg.elevenlabs_api_key,
            voice_id=cfg.elevenlabs_voice_id,
            base_url=cfg.elevenlabs_base_url,
            timeout_seconds=cfg.provider_timeout_seconds,
        ),
        local_voice=LocalFallbackVoiceProvider(),
        failure_threshold=cfg.circuit_breaker_threshold,
        cooldown_seconds=cfg.circuit_breaker_cooldown_seconds,
    )

    socratic = SocraticEngine(store=store, router=router, redactor=redactor)
    sync_engine = SyncEngine(store=store, max_batch_size=cfg.max_sync_batch_size)

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="Offline-First, Voice-Guided Accessible STEM Lab & Study Companion API",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(
        PIIRedactionMiddleware,
        redactor=redactor,
        enabled=cfg.enforce_pii_redaction,
    )

    # Expose components on app.state for testing and diagnostics
    app.state.settings = cfg
    app.state.store = store
    app.state.redactor = redactor
    app.state.router = router
    app.state.socratic = socratic
    app.state.sync_engine = sync_engine

    @app.get("/api/v1/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": cfg.app_name,
            "version": cfg.app_version,
            "provider_mode": cfg.provider_mode,
            "offline_ready": True,
            "pii_guard_enabled": cfg.enforce_pii_redaction,
        }

    @app.get("/api/v1/labs", response_model=list[LabSummary])
    async def get_labs() -> list[LabSummary]:
        return list_lab_summaries()

    @app.get("/api/v1/labs/{lab_id}", response_model=LabDetail)
    async def get_lab_detail(lab_id: str) -> LabDetail:
        lab = get_lab(lab_id)
        if lab is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Lab '{lab_id}' not found.",
            )
        return lab.to_detail()

    @app.post(
        "/api/v1/sessions",
        response_model=SessionState,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_session(payload: CreateSessionRequest) -> SessionState:
        try:
            return socratic.create_session(payload)
        except KeyError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

    @app.get("/api/v1/sessions/{session_id}", response_model=SessionState)
    async def get_session(session_id: str) -> SessionState:
        session = store.get_session(session_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session '{session_id}' not found.",
            )
        return session

    @app.post("/api/v1/sessions/{session_id}/turn", response_model=TurnResponse)
    async def submit_turn(
        session_id: str, payload: TurnRequest, request: Request
    ) -> TurnResponse:
        middleware_pii = int(getattr(request.state, "pii_redacted_count", 0))
        try:
            return await socratic.process_turn(
                session_id=session_id,
                req=payload,
                middleware_pii_count=middleware_pii,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

    @app.post("/api/v1/voice/synthesize", response_model=VoiceSynthesizeResponse)
    async def synthesize_voice(payload: VoiceSynthesizeRequest) -> VoiceSynthesizeResponse:
        resp = await router.synthesize_voice(
            VoiceRequest(
                text=payload.text,
                speech_rate=payload.speech_rate,
                normalize_stem_symbols=payload.normalize_stem_symbols,
            ),
            prefer_offline=payload.prefer_offline,
        )
        return VoiceSynthesizeResponse(
            provider_used=resp.provider_name,
            normalized_text=resp.normalized_text,
            content_type=resp.content_type,
            audio_base64=base64.b64encode(resp.audio_bytes).decode("ascii"),
            duration_estimate_ms=resp.duration_estimate_ms,
            fallback_used=resp.fallback_used,
        )

    @app.post("/api/v1/sync/batch", response_model=SyncBatchResponse)
    async def sync_batch(payload: SyncBatchRequest) -> SyncBatchResponse:
        try:
            return sync_engine.process_batch(payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc

    @app.get("/api/v1/sync/conflicts/{session_id}", response_model=list[ConflictRecord])
    async def get_sync_conflicts(session_id: str) -> list[ConflictRecord]:
        return sync_engine.list_conflicts(session_id)

    @app.get("/api/v1/metrics")
    async def get_metrics() -> dict[str, Any]:
        return {
            "pii_total_redactions": redactor.total_redactions,
            "router": router.metrics_snapshot(),
        }

    return app


app = create_app()
