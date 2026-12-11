"""Tests for STEM-safe student PII redaction and middleware enforcement."""

from __future__ import annotations

from app.middleware.pii import PIIRedactor


def test_redacts_student_emails_phones_ssns_sbu_ids_and_names() -> None:
    redactor = PIIRedactor()
    raw = (
        "Hi, my name is Jordan Patel. My email is jordan.patel@stonybrook.edu, "
        "SBU ID: 114892341, phone (631) 555-0194, SSN 123-45-6789, IP 203.0.113.42."
    )
    res = redactor.redact(raw)

    assert res.had_pii is True
    assert res.count == 6
    assert "Jordan Patel" not in res.redacted_text
    assert "jordan.patel@stonybrook.edu" not in res.redacted_text
    assert "114892341" not in res.redacted_text
    assert "555-0194" not in res.redacted_text
    assert "123-45-6789" not in res.redacted_text
    assert "203.0.113.42" not in res.redacted_text
    assert "[REDACTED_NAME]" in res.redacted_text
    assert "[REDACTED_EMAIL]" in res.redacted_text
    assert "[REDACTED_STUDENT_ID]" in res.redacted_text
    assert "[REDACTED_PHONE]" in res.redacted_text
    assert "[REDACTED_SSN]" in res.redacted_text
    assert "[REDACTED_IP]" in res.redacted_text


def test_preserves_ese123_circuit_values_and_c_debugging_literals() -> None:
    redactor = PIIRedactor()
    stem_text = (
        "I wired R1=10k and R2=4.7k with a 100uF cap and 555-timer plus a 2N2222 transistor "
        "powered at 5.0V (1.5mA) on 127.0.0.1; pointer at 0x7fff5fbff8c0 crashed."
    )
    res = redactor.redact(stem_text)

    assert res.had_pii is False
    assert res.count == 0
    assert res.redacted_text == stem_text
    for token in ("10k", "4.7k", "100uF", "555-timer", "2N2222", "5.0V", "1.5mA", "127.0.0.1", "0x7fff5fbff8c0"):
        assert token in res.redacted_text


def test_non_name_verbs_after_i_am_are_not_redacted() -> None:
    redactor = PIIRedactor()
    text = "I am Measuring 3.3V across R2 and I'm Stuck on KVL."
    res = redactor.redact(text)
    assert res.had_pii is False
    assert res.redacted_text == text


def test_mixed_stem_and_pii_preserves_measurements_while_stripping_identity() -> None:
    redactor = PIIRedactor()
    text = (
        "Email me at alex.kim@stonybrook.edu about the 10k / 5k divider at 9V; "
        "my SBU ID is 113456789."
    )
    res = redactor.redact(text)
    assert res.count == 2
    assert "[REDACTED_EMAIL]" in res.redacted_text
    assert "[REDACTED_STUDENT_ID]" in res.redacted_text
    assert "10k" in res.redacted_text
    assert "5k" in res.redacted_text
    assert "9V" in res.redacted_text


def test_recursive_mapping_redaction() -> None:
    redactor = PIIRedactor()
    payload = {
        "message": "Call 631-555-0144 about 4.7k resistor",
        "meta": {"email": "ta@stonybrook.edu", "notes": ["100uF cap", "SSN 123-45-6789"]},
    }
    clean, count = redactor.redact_mapping(payload)
    assert count == 3
    assert "4.7k" in clean["message"]
    assert "[REDACTED_PHONE]" in clean["message"]
    assert clean["meta"]["email"] == "[REDACTED_EMAIL]"
    assert clean["meta"]["notes"][0] == "100uF cap"
    assert clean["meta"]["notes"][1] == "SSN [REDACTED_SSN]"
