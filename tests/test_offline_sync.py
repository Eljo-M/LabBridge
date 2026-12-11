"""Tests for idempotent offline batch sync, vector clocks, and conflict logging."""

from __future__ import annotations

from app.db import DatabaseStore
from app.models import SyncBatchRequest, SyncEvent
from app.sync.engine import SyncEngine, compare_vector_clocks, merge_vector_clocks


def test_vector_clock_relations_and_merge() -> None:
    assert compare_vector_clocks({"a": 1}, {"a": 1}) == "equal"
    assert compare_vector_clocks({"a": 1}, {"a": 2}) == "happens_before"
    assert compare_vector_clocks({"a": 2, "b": 1}, {"a": 1, "b": 1}) == "happens_after"
    assert compare_vector_clocks({"a": 2, "b": 1}, {"a": 1, "b": 2}) == "concurrent"
    assert merge_vector_clocks({"a": 2, "b": 1}, {"a": 1, "b": 3}) == {"a": 2, "b": 3}


def test_idempotent_duplicate_submission_replay(db_store: DatabaseStore) -> None:
    engine = SyncEngine(db_store)
    evt = SyncEvent(
        event_id="evt_idemp_001",
        session_id="sess_sync_1",
        device_id="laptop-1",
        entity_type="session_note",
        entity_key="divider_step_1",
        payload={"note": "R1 + R2 series"},
        vector_clock={"laptop-1": 1},
        hlc_timestamp=1700000001000,
    )
    first = engine.process_batch(SyncBatchRequest(device_id="laptop-1", events=[evt]))
    assert first.applied_count == 1
    assert first.duplicate_count == 0
    assert first.outcomes[0].status == "applied"

    # Exact replay (e.g. client retried after campus Wi-Fi dropped mid-response)
    replay = engine.process_batch(SyncBatchRequest(device_id="laptop-1", events=[evt]))
    assert replay.applied_count == 0
    assert replay.duplicate_count == 1
    assert replay.outcomes[0].status == "already_applied"


def test_concurrent_conflict_lww_resolution_and_audit_log(db_store: DatabaseStore) -> None:
    engine = SyncEngine(db_store)

    # Device A writes at t=1000
    e_a = SyncEvent(
        event_id="evt_dev_a_1",
        session_id="sess_sync_2",
        device_id="device-a",
        entity_type="session_note",
        entity_key="kvl_note",
        payload={"note": "Loop 1 clockwise"},
        vector_clock={"device-a": 1},
        hlc_timestamp=1000,
    )
    engine.process_batch(SyncBatchRequest(device_id="device-a", events=[e_a]))

    # Device B writes concurrently (offline) at t=2000 -> client wins via LWW
    e_b = SyncEvent(
        event_id="evt_dev_b_1",
        session_id="sess_sync_2",
        device_id="device-b",
        entity_type="session_note",
        entity_key="kvl_note",
        payload={"note": "Loop 1 + Loop 2 shared R3"},
        vector_clock={"device-b": 1},
        hlc_timestamp=2000,
    )
    res_b = engine.process_batch(SyncBatchRequest(device_id="device-b", events=[e_b]))
    assert res_b.conflict_count == 1
    assert res_b.outcomes[0].status == "conflict_resolved_client_wins"
    assert res_b.outcomes[0].resolved_vector_clock == {"device-a": 1, "device-b": 1}

    # Device C writes concurrently with older timestamp t=1500 -> server wins
    e_c = SyncEvent(
        event_id="evt_dev_c_1",
        session_id="sess_sync_2",
        device_id="device-c",
        entity_type="session_note",
        entity_key="kvl_note",
        payload={"note": "Stale offline edit"},
        vector_clock={"device-c": 1},
        hlc_timestamp=1500,
    )
    res_c = engine.process_batch(SyncBatchRequest(device_id="device-c", events=[e_c]))
    assert res_c.conflict_count == 1
    assert res_c.outcomes[0].status == "conflict_resolved_server_wins"

    # Server-authoritative state should preserve Device B's winning payload
    state = db_store.get_entity_state("sess_sync_2", "kvl_note")
    assert state is not None
    assert state["last_event_id"] == "evt_dev_b_1"
    assert state["payload"]["note"] == "Loop 1 + Loop 2 shared R3"

    # Both conflicts are recorded in the server audit log
    conflicts = engine.list_conflicts("sess_sync_2")
    assert len(conflicts) == 2
    assert conflicts[0].resolution_strategy == "lww_hlc_client_wins"
    assert conflicts[1].resolution_strategy == "lww_hlc_server_wins"


def test_partial_batch_validation_does_not_abort_valid_events(db_store: DatabaseStore) -> None:
    engine = SyncEngine(db_store)
    valid = SyncEvent(
        event_id="evt_valid_1",
        session_id="sess_sync_3",
        device_id="laptop-1",
        entity_type="accessibility_pref",
        entity_key="theme",
        payload={"high_contrast": True},
        vector_clock={"laptop-1": 1},
        hlc_timestamp=5000,
    )
    invalid = SyncEvent(
        event_id="evt_bad_clock",
        session_id="sess_sync_3",
        device_id="laptop-1",
        entity_type="accessibility_pref",
        entity_key="theme",
        payload={"high_contrast": False},
        vector_clock={"laptop-1": -3},
        hlc_timestamp=5001,
    )
    resp = engine.process_batch(SyncBatchRequest(device_id="laptop-1", events=[valid, invalid]))
    assert resp.applied_count == 1
    assert resp.rejected_count == 1
    assert resp.outcomes[0].status == "applied"
    assert resp.outcomes[1].status == "rejected"
