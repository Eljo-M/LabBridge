"""Socratic answer-leakage guardrails and prompt-injection defenses.

Ensures that neither external LLM providers nor malformed responses ever leak
exact numeric answers or ready-to-paste code solutions for the active lab step.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.socratic.labs import LabModule, RubricStep


_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"(?:just|only)\s+(?:give|tell|show)\s+me\s+the\s+(?:final\s+)?(?:answer|solution|code)", re.IGNORECASE),
    re.compile(r"skip\s+(?:the\s+)?(?:socratic|hints|steps)", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
)

_DIRECT_ANSWER_LEAK_RE = re.compile(
    r"\b(?:the\s+final\s+answer\s+is|the\s+exact\s+answer\s+is|here\s+is\s+the\s+solution)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GuardrailOutcome:
    """Result of checking a student input or candidate tutor output."""

    safe_text: str
    triggered: bool
    reason: str | None = None


class SocraticGuardrail:
    """Validates student inputs for injection attempts and tutor outputs for answer leaks."""

    def detect_prompt_injection(self, student_message: str) -> bool:
        """Return True if the student is attempting to bypass Socratic tutoring."""
        return any(p.search(student_message) for p in _PROMPT_INJECTION_PATTERNS)

    def enforce_output_policy(
        self,
        candidate_text: str,
        lab: LabModule,
        step: RubricStep,
        fallback_hint: str,
    ) -> GuardrailOutcome:
        """Verify candidate tutor response does not leak forbidden lab answers."""
        if not candidate_text or not candidate_text.strip():
            return GuardrailOutcome(
                safe_text=fallback_hint,
                triggered=True,
                reason="empty_provider_response",
            )

        if _DIRECT_ANSWER_LEAK_RE.search(candidate_text):
            return GuardrailOutcome(
                safe_text=fallback_hint,
                triggered=True,
                reason="direct_answer_phrase_detected",
            )

        all_forbidden = lab.global_forbidden_patterns + step.forbidden_answer_patterns
        for pattern in all_forbidden:
            if re.search(pattern, candidate_text, re.IGNORECASE):
                return GuardrailOutcome(
                    safe_text=fallback_hint,
                    triggered=True,
                    reason=f"forbidden_solution_pattern:{pattern}",
                )

        # Ensure a Socratic turn always guides with a question or prompt rather than a bare statement.
        cleaned = candidate_text.strip()
        if "?" not in cleaned and "analogy" not in cleaned.lower():
            cleaned = f"{cleaned} What do you notice when you apply this to your current step?"

        return GuardrailOutcome(safe_text=cleaned, triggered=False, reason=None)
