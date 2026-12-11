"""End-to-end FastAPI endpoint tests for LabBridge."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_lab_catalog_endpoints(client: TestClient) -> None:
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["offline_ready"] is True

    labs = client.get("/api/v1/labs")
    assert labs.status_code == 200
    lab_list = labs.json()
    assert len(lab_list) >= 5
    lab_ids = {item["lab_id"] for item in lab_list}
    assert "ese123_ohms_divider" in lab_ids
    assert "c_pointer_segfault" in lab_ids

    detail = client.get("/api/v1/labs/ese123_ohms_divider")
    assert detail.status_code == 200
    assert detail.json()["course"] == "ESE 123"
    assert len(detail.json()["steps"]) == 3


def test_session_lifecycle_pii_middleware_and_voice_endpoint(client: TestClient) -> None:
    created = client.post(
        "/api/v1/sessions",
        json={
            "lab_id": "ese123_ohms_divider",
            "student_alias": "student_eljo",
            "device_id": "sbu-lab-laptop",
            "privacy_mode": "offline",
            "voice_enabled": True,
        },
    )
    assert created.status_code == 201
    session_id = created.json()["session_id"]

    # Send turn containing both student PII and real circuit tokens
    turn = client.post(
        f"/api/v1/sessions/{session_id}/turn",
        json={
            "message": "My email is test.student@stonybrook.edu and I used 10k and 5k resistors.",
            "request_hint": False,
            "device_id": "sbu-lab-laptop",
        },
    )
    assert turn.status_code == 200
    assert turn.headers["X-LabBridge-PII-Guard"] == "enabled"
    assert int(turn.headers["X-LabBridge-PII-Redacted"]) >= 1
    turn_body = turn.json()
    assert turn_body["pii_redacted_count"] >= 1
    assert turn_body["hint_level"] == 1
    assert "test.student@stonybrook.edu" not in turn_body["tutor_message"]

    # Verify voice synthesis fallback works without ElevenLabs key
    voice = client.post(
        "/api/v1/voice/synthesize",
        json={"text": "Measure R1 = 10k ohm and Vout at Node B.", "speech_rate": 1.0},
    )
    assert voice.status_code == 200
    vbody = voice.json()
    assert vbody["fallback_used"] is True
    assert "10 kilo-ohms" in vbody["normalized_text"]
    assert len(vbody["audio_base64"]) > 20


def test_sync_batch_and_conflicts_endpoints(client: TestClient) -> None:
    batch_payload = {
        "device_id": "tablet-1",
        "events": [
            {
                "event_id": "evt_api_001",
                "session_id": "sess_api_1",
                "device_id": "tablet-1",
                "entity_type": "session_note",
                "entity_key": "rc_note",
                "payload": {"tau_note": "convert k and uF"},
                "vector_clock": {"tablet-1": 1},
                "hlc_timestamp": 1000,
            }
        ],
    }
    r1 = client.post("/api/v1/sync/batch", json=batch_payload)
    assert r1.status_code == 200
    assert r1.json()["applied_count"] == 1

    # Replay same batch -> duplicate_count == 1
    r2 = client.post("/api/v1/sync/batch", json=batch_payload)
    assert r2.status_code == 200
    assert r2.json()["duplicate_count"] == 1

    # Concurrent conflict from another device
    conflict_payload = {
        "device_id": "phone-2",
        "events": [
            {
                "event_id": "evt_api_002",
                "session_id": "sess_api_1",
                "device_id": "phone-2",
                "entity_type": "session_note",
                "entity_key": "rc_note",
                "payload": {"tau_note": "check oscilloscope Ch2"},
                "vector_clock": {"phone-2": 1},
                "hlc_timestamp": 2000,
            }
        ],
    }
    r3 = client.post("/api/v1/sync/batch", json=conflict_payload)
    assert r3.status_code == 200
    assert r3.json()["conflict_count"] == 1

    conflicts = client.get("/api/v1/sync/conflicts/sess_api_1")
    assert conflicts.status_code == 200
    assert len(conflicts.json()) == 1

    metrics = client.get("/api/v1/metrics")
    assert metrics.status_code == 200
    assert "router" in metrics.json()
