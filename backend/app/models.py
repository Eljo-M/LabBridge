"""Pydantic v2 domain models for LabBridge API, Socratic engine, and offline sync."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import IntEnum, Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class HintLevel(IntEnum):
    """Deterministic Socratic hint progression levels."""

    CONCEPTUAL_NUDGE = 1
    DIAGNOSTIC_QUESTION = 2
    WORKED_ANALOGY = 3


class SessionPhase(str, Enum):
    """State-machine phases for a Socratic lab session."""

    OBSERVE = "observe"
    DIAGNOSE = "diagnose"
    GUIDE = "guide"
    VERIFY = "verify"
    COMPLETE = "complete"


class LabSummary(BaseModel):
    """Compact summary of an available STEM lab module."""

    lab_id: str
    course: str
    title: str
    domain: Literal["circuits", "c_programming", "python_programming"]
    difficulty: Literal["intro", "intermediate"]
    step_count: int
    estimated_minutes: int
    accessibility_notes: str


class LabStepPublic(BaseModel):
    """Public view of a rubric step (excludes exact solution values)."""

    step_id: str
    title: str
    objective: str
    concept_tags: list[str]


class LabDetail(LabSummary):
    """Detailed lab specification safe to send to the client."""

    problem_statement: str
    given_parameters: dict[str, str]
    steps: list[LabStepPublic]


class CreateSessionRequest(BaseModel):
    """Payload to start a new Socratic tutoring session."""

    lab_id: str
    student_alias: str = Field(default="student", min_length=1, max_length=64)
    device_id: str = Field(default="web-default", min_length=1, max_length=64)
    privacy_mode: Literal["standard", "sovereign", "offline"] = "offline"
    voice_enabled: bool = True


class SessionState(BaseModel):
    """Persisted Socratic tutoring session state."""

    session_id: str
    lab_id: str
    student_alias: str
    device_id: str
    privacy_mode: Literal["standard", "sovereign", "offline"]
    voice_enabled: bool
    phase: SessionPhase
    current_step_index: int
    current_hint_level: HintLevel
    attempts_on_step: int
    completed_steps: list[str]
    vector_clock: dict[str, int]
    created_at: str
    updated_at: str


class TurnRequest(BaseModel):
    """Student turn submitted to the Socratic engine."""

    message: str = Field(..., min_length=1, max_length=4000)
    request_hint: bool = False
    device_id: str = Field(default="web-default", min_length=1, max_length=64)
    client_turn_id: str | None = None


class TurnResponse(BaseModel):
    """Structured Socratic tutor turn response."""

    turn_id: str
    session_id: str
    step_id: str
    phase: SessionPhase
    hint_level: HintLevel
    tutor_message: str
    speech_text: str
    aria_announcement: str
    step_advanced: bool
    session_completed: bool
    provider_used: str
    guardrail_triggered: bool
    pii_redacted_count: int
    latency_ms: float
    created_at: str


class VoiceSynthesizeRequest(BaseModel):
    """Request to synthesize voice audio or accessible speech cues."""

    text: str = Field(..., min_length=1, max_length=2500)
    speech_rate: float = Field(default=1.0, ge=0.5, le=1.8)
    normalize_stem_symbols: bool = True
    prefer_offline: bool = False


class VoiceSynthesizeResponse(BaseModel):
    """Response from voice synthesis provider or local fallback."""

    provider_used: str
    normalized_text: str
    content_type: str
    audio_base64: str
    duration_estimate_ms: int
    fallback_used: bool


class SyncEvent(BaseModel):
    """Single offline client mutation queued in IndexedDB."""

    event_id: str = Field(..., min_length=4, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=64)
    entity_type: Literal["session_note", "step_checkpoint", "turn_draft", "accessibility_pref"]
    entity_key: str = Field(..., min_length=1, max_length=128)
    payload: dict[str, Any]
    vector_clock: dict[str, int] = Field(default_factory=dict)
    hlc_timestamp: int = Field(..., ge=0, description="Hybrid logical clock ms")


class SyncBatchRequest(BaseModel):
    """Batch sync payload sent when connectivity returns."""

    device_id: str = Field(..., min_length=1, max_length=64)
    events: list[SyncEvent] = Field(default_factory=list)


class SyncEventOutcome(BaseModel):
    """Per-event reconciliation status."""

    event_id: str
    status: Literal["applied", "already_applied", "conflict_resolved_server_wins", "conflict_resolved_client_wins", "rejected"]
    resolved_vector_clock: dict[str, int] = Field(default_factory=dict)
    reason: str | None = None


class SyncBatchResponse(BaseModel):
    """Batch sync reconciliation report."""

    batch_id: str
    device_id: str
    processed_count: int
    applied_count: int
    duplicate_count: int
    conflict_count: int
    rejected_count: int
    outcomes: list[SyncEventOutcome]
    server_timestamp: str


class ConflictRecord(BaseModel):
    """Server-authoritative conflict audit entry."""

    conflict_id: str
    session_id: str
    entity_key: str
    winning_event_id: str
    losing_event_id: str
    resolution_strategy: str
    server_clock: dict[str, int]
    client_clock: dict[str, int]
    recorded_at: str
