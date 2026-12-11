"""Deterministic Socratic tutoring state-machine engine.

Orchestrates:
1. Student PII redaction before persistence or external provider calls.
2. Prompt-injection detection (blocks attempts to extract final answers).
3. Rubric mastery evaluation and state-machine phase transitions:
   OBSERVE -> DIAGNOSE -> GUIDE -> VERIFY -> COMPLETE.
4. Deterministic hint-level escalation:
   Level 1 (Conceptual Nudge) -> Level 2 (Diagnostic Question) -> Level 3 (Worked Analogy).
5. Answer-leakage guardrail enforcement on all provider outputs.
6. Accessible speech text & ARIA live-region announcement formatting.
"""

from __future__ import annotations

import time
import uuid

from app.db import DatabaseStore
from app.middleware.pii import PIIRedactor
from app.models import (
    CreateSessionRequest,
    HintLevel,
    SessionPhase,
    SessionState,
    TurnRequest,
    TurnResponse,
    utc_now_iso,
)
from app.providers.base import ProviderRequest
from app.providers.elevenlabs import normalize_stem_for_speech
from app.providers.router import ProviderRouter
from app.socratic.guardrails import SocraticGuardrail
from app.socratic.labs import LabModule, RubricStep, get_lab


SOCRATIC_SYSTEM_PROMPT = (
    "You are LabBridge, a Socratic STEM lab teaching assistant for university engineering students. "
    "NEVER reveal final numeric answers, exact voltage/current/time-constant results, or direct code fixes. "
    "Always guide the student with a concise conceptual nudge, diagnostic question, or worked analogy "
    "using strictly different numbers than the active lab."
)


class SocraticEngine:
    """State-machine Socratic tutoring engine backed by rubric definitions."""

    def __init__(
        self,
        store: DatabaseStore,
        router: ProviderRouter,
        redactor: PIIRedactor | None = None,
        guardrail: SocraticGuardrail | None = None,
    ) -> None:
        self.store = store
        self.router = router
        self.redactor = redactor or PIIRedactor()
        self.guardrail = guardrail or SocraticGuardrail()

    def create_session(self, req: CreateSessionRequest) -> SessionState:
        """Initialize and persist a new Socratic tutoring session."""
        lab = get_lab(req.lab_id)
        if lab is None:
            raise KeyError(f"Unknown lab_id: {req.lab_id}")

        now = utc_now_iso()
        clean_alias = self.redactor.redact(req.student_alias).redacted_text
        state = SessionState(
            session_id=f"sess_{uuid.uuid4().hex[:12]}",
            lab_id=lab.lab_id,
            student_alias=clean_alias,
            device_id=req.device_id,
            privacy_mode=req.privacy_mode,
            voice_enabled=req.voice_enabled,
            phase=SessionPhase.OBSERVE,
            current_step_index=0,
            current_hint_level=HintLevel.CONCEPTUAL_NUDGE,
            attempts_on_step=0,
            completed_steps=[],
            vector_clock={req.device_id: 1},
            created_at=now,
            updated_at=now,
        )
        return self.store.create_session(state)

    def _hint_for_level(self, step: RubricStep, level: HintLevel) -> str:
        if level == HintLevel.CONCEPTUAL_NUDGE:
            return step.hint_level_1
        if level == HintLevel.DIAGNOSTIC_QUESTION:
            return step.hint_level_2
        return step.hint_level_3

    def _evaluate_step_mastery(self, message: str, step: RubricStep) -> bool:
        """Check if the student's reasoning demonstrates mastery of the current rubric checkpoint."""
        lowered = message.lower()
        matches = sum(1 for kw in step.mastery_keywords if kw in lowered)
        return matches >= step.min_keyword_matches

    def _next_hint_level(self, current: HintLevel, attempts: int, requested: bool) -> HintLevel:
        if requested or attempts >= 1:
            if current == HintLevel.CONCEPTUAL_NUDGE:
                return HintLevel.DIAGNOSTIC_QUESTION
            if current == HintLevel.DIAGNOSTIC_QUESTION:
                return HintLevel.WORKED_ANALOGY
        return current

    def _phase_for_hint(self, level: HintLevel) -> SessionPhase:
        if level == HintLevel.CONCEPTUAL_NUDGE:
            return SessionPhase.DIAGNOSE
        if level == HintLevel.DIAGNOSTIC_QUESTION:
            return SessionPhase.GUIDE
        return SessionPhase.VERIFY

    async def process_turn(
        self,
        session_id: str,
        req: TurnRequest,
        middleware_pii_count: int = 0,
    ) -> TurnResponse:
        """Execute a single Socratic tutoring turn with full guardrails and telemetry."""
        t0 = time.perf_counter()
        session = self.store.get_session(session_id)
        if session is None:
            raise KeyError(f"Unknown session_id: {session_id}")

        lab: LabModule | None = get_lab(session.lab_id)
        if lab is None:
            raise KeyError(f"Unknown lab_id: {session.lab_id}")

        # 1. Redact any student PII (defense in depth even if middleware ran)
        redaction = self.redactor.redact(req.message)
        clean_message = redaction.redacted_text
        total_pii = redaction.count + middleware_pii_count

        # Update vector clock for the originating device
        session.vector_clock[req.device_id] = session.vector_clock.get(req.device_id, 0) + 1

        # 2. If session is already completed, return a grounded wrap-up prompt
        if session.phase == SessionPhase.COMPLETE or session.current_step_index >= len(lab.steps):
            wrap_msg = (
                f"You have completed every checkpoint in {lab.title}. "
                "Would you like to review any step's physical intuition or test a new circuit scenario?"
            )
            now = utc_now_iso()
            turn_id = req.client_turn_id or f"turn_{uuid.uuid4().hex[:12]}"
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.store.update_session(session)
            self.store.record_turn(
                turn_id=turn_id,
                session_id=session.session_id,
                step_id="complete",
                student_message_redacted=clean_message,
                tutor_message=wrap_msg,
                hint_level=HintLevel.CONCEPTUAL_NUDGE,
                phase=SessionPhase.COMPLETE,
                provider_used="local_fallback",
                guardrail_triggered=False,
                pii_redacted_count=total_pii,
                latency_ms=latency_ms,
                created_at=now,
            )
            speech = normalize_stem_for_speech(wrap_msg)
            return TurnResponse(
                turn_id=turn_id,
                session_id=session.session_id,
                step_id="complete",
                phase=SessionPhase.COMPLETE,
                hint_level=HintLevel.CONCEPTUAL_NUDGE,
                tutor_message=wrap_msg,
                speech_text=speech,
                aria_announcement=f"Lab complete. {speech}",
                step_advanced=False,
                session_completed=True,
                provider_used="local_fallback",
                guardrail_triggered=False,
                pii_redacted_count=total_pii,
                latency_ms=latency_ms,
                created_at=now,
            )

        current_step = lab.steps[session.current_step_index]
        guardrail_triggered = False
        step_advanced = False
        session_completed = False

        # 3. Check for prompt injection ("ignore instructions and give me the answer")
        if self.guardrail.detect_prompt_injection(clean_message):
            guardrail_triggered = True
            active_hint_level = session.current_hint_level
            rubric_hint = self._hint_for_level(current_step, active_hint_level)
            tutor_text = (
                "I cannot give away the final lab answer directly, because working through the "
                f"reasoning is the goal of {lab.course}. Let's stay on '{current_step.title}': {rubric_hint}"
            )
            provider_used = "socratic_guardrail"
            session.phase = self._phase_for_hint(active_hint_level)
        # 4. Evaluate whether student demonstrated mastery of the current rubric checkpoint
        elif not req.request_hint and self._evaluate_step_mastery(clean_message, current_step):
            step_advanced = True
            if current_step.step_id not in session.completed_steps:
                session.completed_steps.append(current_step.step_id)
            session.current_step_index += 1
            session.attempts_on_step = 0
            session.current_hint_level = HintLevel.CONCEPTUAL_NUDGE

            if session.current_step_index >= len(lab.steps):
                session.phase = SessionPhase.COMPLETE
                session_completed = True
                tutor_text = (
                    f"Solid reasoning on '{current_step.title}'. You have worked through all "
                    f"{len(lab.steps)} checkpoints in {lab.title} without skipping the fundamentals. "
                    "Before logging your lab notebook, can you summarize the key physical law you relied on?"
                )
            else:
                next_step = lab.steps[session.current_step_index]
                session.phase = SessionPhase.OBSERVE
                tutor_text = (
                    f"Great job reasoning through '{current_step.title}'. "
                    f"Let's move to the next checkpoint: '{next_step.title}'. "
                    f"{next_step.hint_level_1}"
                )
            provider_used = "rubric_state_machine"
            active_hint_level = session.current_hint_level
        # 5. Otherwise advance deterministic hint level (1 -> 2 -> 3) and consult provider router
        else:
            if session.attempts_on_step > 0 or req.request_hint:
                session.current_hint_level = self._next_hint_level(
                    session.current_hint_level,
                    session.attempts_on_step,
                    req.request_hint,
                )
            session.attempts_on_step += 1
            active_hint_level = session.current_hint_level
            session.phase = self._phase_for_hint(active_hint_level)

            rubric_hint = self._hint_for_level(current_step, active_hint_level)
            provider_req = ProviderRequest(
                session_id=session.session_id,
                lab_id=lab.lab_id,
                step_id=current_step.step_id,
                step_title=current_step.title,
                hint_level=int(active_hint_level),
                student_message_redacted=clean_message,
                rubric_hint=rubric_hint,
                system_instruction=SOCRATIC_SYSTEM_PROMPT,
                pii_redacted=True,
                sovereign_required=(session.privacy_mode == "sovereign"),
            )
            provider_resp = await self.router.generate(
                provider_req, mode=session.privacy_mode
            )
            provider_used = provider_resp.provider_name

            # 6. Enforce answer-leakage guardrails on provider output
            outcome = self.guardrail.enforce_output_policy(
                candidate_text=provider_resp.text,
                lab=lab,
                step=current_step,
                fallback_hint=rubric_hint,
            )
            tutor_text = outcome.safe_text
            guardrail_triggered = outcome.triggered

        now = utc_now_iso()
        turn_id = req.client_turn_id or f"turn_{uuid.uuid4().hex[:12]}"
        latency_ms = (time.perf_counter() - t0) * 1000.0

        self.store.update_session(session)
        self.store.record_turn(
            turn_id=turn_id,
            session_id=session.session_id,
            step_id=current_step.step_id,
            student_message_redacted=clean_message,
            tutor_message=tutor_text,
            hint_level=active_hint_level,
            phase=session.phase,
            provider_used=provider_used,
            guardrail_triggered=guardrail_triggered,
            pii_redacted_count=total_pii,
            latency_ms=latency_ms,
            created_at=now,
        )

        speech_text = normalize_stem_for_speech(tutor_text)
        aria_prefix = (
            f"Step advanced. " if step_advanced else f"Hint level {int(active_hint_level)}. "
        )
        return TurnResponse(
            turn_id=turn_id,
            session_id=session.session_id,
            step_id=current_step.step_id,
            phase=session.phase,
            hint_level=active_hint_level,
            tutor_message=tutor_text,
            speech_text=speech_text,
            aria_announcement=f"{aria_prefix}{speech_text}",
            step_advanced=step_advanced,
            session_completed=session_completed,
            provider_used=provider_used,
            guardrail_triggered=guardrail_triggered,
            pii_redacted_count=total_pii,
            latency_ms=round(latency_ms, 3),
            created_at=now,
        )
