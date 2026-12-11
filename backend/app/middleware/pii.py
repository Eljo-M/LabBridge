"""Student PII redaction engine and FastAPI middleware.

Designed specifically for STEM lab transcripts (ESE 123 circuits, C/Python labs):
- Redacts student emails, phone numbers, SSNs, Stony Brook IDs (when labeled or
  formatted as 9-digit campus IDs), self-introduced full names, and public IPv4s.
- Explicitly protects engineering/circuit literals (e.g., 10k, 4.7k, 220uF,
  555-timer, 2N2222, LM741, 0x7fff, 127.0.0.1 loopback, 3.3V) from false-positive
  redaction so circuit values remain intact for Socratic tutoring.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


@dataclass
class RedactionResult:
    """Output of PII redaction on a single text payload."""

    redacted_text: str
    redactions: list[dict[str, str]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.redactions)

    @property
    def had_pii(self) -> bool:
        return len(self.redactions) > 0


# STEM / circuit tokens that must never be mangled by numeric or identifier regexes.
_STEM_SAFE_TOKEN_RE = re.compile(
    r"""
    \b(?:
        \d+(?:\.\d+)?\s*(?:[kKmMuUnNpP]?[oO]hm[s]?|[kKmM]\b|[uUnNpP][fFhH]\b|[mMuU]?[vVaAwW]\b|[kKmMgG]?[hH]z\b|[mMuUnN]?[sS]\b)
        | 0[xX][0-9a-fA-F]+
        | (?:2N|1N|LM|NE|SN74|CD40|ATmega|STM32)[0-9A-Za-z-]+
        | 555(?:\s*-\s*|\s+)timer
        | 127\.0\.0\.1
        | 192\.168\.\d{1,3}\.\d{1,3}
        | 10\.\d{1,3}\.\d{1,3}\.\d{1,3}
    )\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

# High-precision PII patterns
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_SSN_RE = re.compile(
    r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"
)
# US phone numbers: require standard phone separators/parentheses or +1 prefix so
# bare resistor/frequency numbers or lab dates are never misclassified.
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)[-.\s]?|\b\d{3}[-.\s])\d{3}[-.\s]\d{4}\b"
)
# Stony Brook University 9-digit student IDs (e.g., SBU ID: 114239871 or ID #114239871)
_SBU_ID_LABELED_RE = re.compile(
    r"\b(?:sbu\s*id|student\s*id|solar\s*id|id\s*#?)\s*[:#-]?\s*(\d{9})\b",
    re.IGNORECASE,
)
# Bare 9-digit campus ID starting with 10x/11x/17x (avoiding dates/timestamps)
_SBU_ID_BARE_RE = re.compile(r"(?<!\d)(1[017]\d{7})(?!\d)")

# Self-introduced student names ("my name is Alex Rivera", "I'm Jordan Patel")
_NAME_INTRO_RE = re.compile(
    r"\b(my name is|i am|i'm|this is|student name[:\s]+)\s+([A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20})?)\b"
)
# Non-local IPv4 addresses
_IPV4_RE = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
)

# Common non-name words that might follow "I am" / "I'm" when capitalized at sentence boundaries
_NON_NAME_GUARD = {
    "Using",
    "Testing",
    "Measuring",
    "Trying",
    "Building",
    "Debugging",
    "Stuck",
    "Confused",
    "Getting",
    "Reading",
    "Seeing",
    "Working",
    "Calculating",
    "Running",
    "Compiling",
    "Unsure",
}


class PIIRedactor:
    """Deterministic, zero-dependency PII redactor tuned for STEM lab inputs."""

    def __init__(self) -> None:
        self._total_redactions = 0

    @property
    def total_redactions(self) -> int:
        return self._total_redactions

    def _is_private_or_loopback_ip(self, ip: str) -> bool:
        return (
            ip == "127.0.0.1"
            or ip == "0.0.0.0"
            or ip.startswith("10.")
            or ip.startswith("192.168.")
            or ip.startswith("172.16.")
        )

    def redact(self, text: str) -> RedactionResult:
        """Redact student PII while preserving STEM measurements and part numbers."""
        if not text:
            return RedactionResult(redacted_text=text)

        # Protect STEM/circuit tokens with temporary sentinels so numeric rules never touch them.
        protected: dict[str, str] = {}

        def _protect(match: re.Match[str]) -> str:
            key = f"__STEM_SAFE_{len(protected)}__"
            protected[key] = match.group(0)
            return key

        working = _STEM_SAFE_TOKEN_RE.sub(_protect, text)
        redactions: list[dict[str, str]] = []

        def _replace(category: str, token: str):
            def _inner(match: re.Match[str]) -> str:
                redactions.append({"category": category, "replacement": token})
                return token

            return _inner

        working = _EMAIL_RE.sub(_replace("email", "[REDACTED_EMAIL]"), working)
        working = _SSN_RE.sub(_replace("ssn", "[REDACTED_SSN]"), working)
        working = _PHONE_RE.sub(_replace("phone", "[REDACTED_PHONE]"), working)

        def _replace_labeled_id(match: re.Match[str]) -> str:
            prefix = match.group(0)[: match.start(1) - match.start(0)]
            redactions.append({"category": "student_id", "replacement": "[REDACTED_STUDENT_ID]"})
            return f"{prefix}[REDACTED_STUDENT_ID]"

        working = _SBU_ID_LABELED_RE.sub(_replace_labeled_id, working)
        working = _SBU_ID_BARE_RE.sub(
            _replace("student_id", "[REDACTED_STUDENT_ID]"), working
        )

        def _replace_name(match: re.Match[str]) -> str:
            intro = match.group(1)
            candidate = match.group(2)
            first_word = candidate.split()[0]
            if first_word in _NON_NAME_GUARD:
                return match.group(0)
            redactions.append({"category": "student_name", "replacement": "[REDACTED_NAME]"})
            return f"{intro} [REDACTED_NAME]"

        working = _NAME_INTRO_RE.sub(_replace_name, working)

        def _replace_ip(match: re.Match[str]) -> str:
            ip = match.group(0)
            if self._is_private_or_loopback_ip(ip):
                return ip
            redactions.append({"category": "ip_address", "replacement": "[REDACTED_IP]"})
            return "[REDACTED_IP]"

        working = _IPV4_RE.sub(_replace_ip, working)

        # Restore protected STEM tokens verbatim.
        for sentinel, original in protected.items():
            working = working.replace(sentinel, original)

        self._total_redactions += len(redactions)
        return RedactionResult(redacted_text=working, redactions=redactions)

    def contains_unredacted_pii(self, text: str) -> bool:
        """Return True if the supplied text still contains detectable PII."""
        return self.redact(text).had_pii

    def redact_mapping(self, data: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Recursively redact string fields in a JSON-compatible dictionary."""
        count = 0
        out: dict[str, Any] = {}
        for k, v in data.items():
            if isinstance(v, str):
                res = self.redact(v)
                out[k] = res.redacted_text
                count += res.count
            elif isinstance(v, dict):
                nested, c = self.redact_mapping(v)
                out[k] = nested
                count += c
            elif isinstance(v, list):
                new_list = []
                for item in v:
                    if isinstance(item, str):
                        res = self.redact(item)
                        new_list.append(res.redacted_text)
                        count += res.count
                    elif isinstance(item, dict):
                        nested, c = self.redact_mapping(item)
                        new_list.append(nested)
                        count += c
                    else:
                        new_list.append(item)
                out[k] = new_list
            else:
                out[k] = v
        return out, count


class PIIRedactionMiddleware(BaseHTTPMiddleware):
    """ASGI middleware that attaches PII redaction metadata headers to API responses."""

    def __init__(self, app, redactor: PIIRedactor | None = None, enabled: bool = True) -> None:
        super().__init__(app)
        self.redactor = redactor or PIIRedactor()
        self.enabled = enabled

    async def dispatch(self, request: Request, call_next) -> Response:
        redacted_count = 0
        if self.enabled and request.method in ("POST", "PUT", "PATCH"):
            content_type = request.headers.get("content-type", "")
            if "application/json" in content_type:
                raw_body = await request.body()
                if raw_body:
                    try:
                        parsed = json.loads(raw_body.decode("utf-8"))
                        if isinstance(parsed, dict):
                            sanitized, redacted_count = self.redactor.redact_mapping(parsed)
                            new_body = json.dumps(sanitized).encode("utf-8")

                            async def _receive() -> dict[str, Any]:
                                return {
                                    "type": "http.request",
                                    "body": new_body,
                                    "more_body": False,
                                }

                            request._receive = _receive  # type: ignore[attr-defined]
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        pass

        request.state.pii_redacted_count = redacted_count
        response = await call_next(request)
        response.headers["X-LabBridge-PII-Guard"] = "enabled" if self.enabled else "disabled"
        response.headers["X-LabBridge-PII-Redacted"] = str(redacted_count)
        return response
