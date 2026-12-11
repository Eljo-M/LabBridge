"""Idempotent conflict-resolving offline sync engine.

Handles flaky campus Wi-Fi reconnection batches from browser IndexedDB queues:
- Strictly idempotent on event_id (duplicate submissions return already_applied).
- Vector-clock causal ordering (happens_before, happens_after, equal, concurrent).
- Deterministic Last-Write-Wins (LWW) tie-breaking on concurrent edits using
  (hlc_timestamp, device_id) with server-authoritative conflict logging.
"""

from __future__ import annotations

import json
import uuid
from typing import Literal

from app.db import DatabaseStore
from app.models import (
    ConflictRecord,
    SyncBatchRequest,
    SyncBatchResponse,
    SyncEvent,
    SyncEventOutcome,
    utc_now_iso,
)

ClockRelation = Literal["equal", "happens_before", "happens_after", "concurrent"]


def compare_vector_clocks(
    clock_a: dict[str, int], clock_b: dict[str, int]
) -> ClockRelation:
    """Compare two vector clocks causally."""
    keys = set(clock_a.keys()) | set(clock_b.keys())
    a_less = False
    b_less = False

    for k in keys:
        va = clock_a.get(k, 0)
        vb = clock_b.get(k, 0)
        if va < vb:
            a_less = True
        elif va > vb:
            b_less = True

    if not a_less and not b_less:
        return "equal"
    if a_less and not b_less:
        return "happens_before"
    if b_less and not a_less:
        return "happens_after"
    return "concurrent"


def merge_vector_clocks(
    clock_a: dict[str, int], clock_b: dict[str, int]
) -> dict[str, int]:
    """Return the element-wise maximum of two vector clocks."""
    keys = set(clock_a.keys()) | set(clock_b.keys())
    return {k: max(clock_a.get(k, 0), clock_b.get(k, 0)) for k in sorted(keys)}


class SyncEngine:
    """Transactional batch synchronization engine with conflict audit logging."""

    def __init__(self, store: DatabaseStore, max_batch_size: int = 5000) -> None:
        self.store = store
        self.max_batch_size = max_batch_size

    def _validate_event(self, event: SyncEvent) -> str | None:
        if not event.event_id.strip():
            return "empty_event_id"
        if not event.entity_key.strip():
            return "empty_entity_key"
        if any(v < 0 for v in event.vector_clock.values()):
            return "negative_vector_clock_component"
        return None

    def process_batch(self, batch: SyncBatchRequest) -> SyncBatchResponse:
        """Apply a batch of offline client events atomically inside a single transaction."""
        if len(batch.events) > self.max_batch_size:
            raise ValueError(
                f"Batch size {len(batch.events)} exceeds limit {self.max_batch_size}"
            )

        now = utc_now_iso()
        batch_id = f"batch_{uuid.uuid4().hex[:12]}"
        outcomes: list[SyncEventOutcome] = []

        applied_count = 0
        duplicate_count = 0
        conflict_count = 0
        rejected_count = 0

        with self.store.transaction() as conn:
            for event in batch.events:
                validation_err = self._validate_event(event)
                if validation_err is not None:
                    rejected_count += 1
                    outcomes.append(
                        SyncEventOutcome(
                            event_id=event.event_id,
                            status="rejected",
                            reason=validation_err,
                        )
                    )
                    continue

                # 1. Idempotency check: has this exact event_id already been recorded?
                existing = conn.execute(
                    "SELECT status, vector_clock_json FROM sync_events WHERE event_id = ?",
                    (event.event_id,),
                ).fetchone()
                if existing is not None:
                    duplicate_count += 1
                    outcomes.append(
                        SyncEventOutcome(
                            event_id=event.event_id,
                            status="already_applied",
                            resolved_vector_clock=json.loads(existing["vector_clock_json"]),
                            reason="idempotent_duplicate",
                        )
                    )
                    continue

                # 2. Fetch current server-authoritative entity state
                state_row = conn.execute(
                    """
                    SELECT last_event_id, last_device_id, last_hlc_timestamp,
                           vector_clock_json, payload_json
                    FROM sync_entity_state
                    WHERE session_id = ? AND entity_key = ?
                    """,
                    (event.session_id, event.entity_key),
                ).fetchone()

                if state_row is None:
                    # First write for this entity
                    merged_clock = dict(event.vector_clock)
                    conn.execute(
                        """
                        INSERT INTO sync_entity_state (
                            session_id, entity_key, last_event_id, last_device_id,
                            last_hlc_timestamp, vector_clock_json, payload_json, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            event.session_id,
                            event.entity_key,
                            event.event_id,
                            event.device_id,
                            event.hlc_timestamp,
                            json.dumps(merged_clock),
                            json.dumps(event.payload),
                            now,
                        ),
                    )
                    status = "applied"
                    applied_count += 1
                    reason = None
                else:
                    server_clock = json.loads(state_row["vector_clock_json"])
                    relation = compare_vector_clocks(event.vector_clock, server_clock)
                    merged_clock = merge_vector_clocks(event.vector_clock, server_clock)

                    if relation == "happens_after":
                        # Strictly newer causal event -> clean fast-forward
                        conn.execute(
                            """
                            UPDATE sync_entity_state
                            SET last_event_id = ?, last_device_id = ?, last_hlc_timestamp = ?,
                                vector_clock_json = ?, payload_json = ?, updated_at = ?
                            WHERE session_id = ? AND entity_key = ?
                            """,
                            (
                                event.event_id,
                                event.device_id,
                                event.hlc_timestamp,
                                json.dumps(merged_clock),
                                json.dumps(event.payload),
                                now,
                                event.session_id,
                                event.entity_key,
                            ),
                        )
                        status = "applied"
                        applied_count += 1
                        reason = None
                    elif relation in ("happens_before", "equal"):
                        # Stale causal event -> server state wins; log conflict
                        conflict_count += 1
                        status = "conflict_resolved_server_wins"
                        reason = f"stale_causal_clock:{relation}"
                        conn.execute(
                            """
                            INSERT INTO sync_conflicts (
                                conflict_id, session_id, entity_key, winning_event_id,
                                losing_event_id, resolution_strategy, server_clock_json,
                                client_clock_json, recorded_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"conf_{uuid.uuid4().hex[:12]}",
                                event.session_id,
                                event.entity_key,
                                state_row["last_event_id"],
                                event.event_id,
                                "causal_order_server_wins",
                                json.dumps(server_clock),
                                json.dumps(event.vector_clock),
                                now,
                            ),
                        )
                    else:
                        # Concurrent edit -> deterministic LWW on (hlc_timestamp, device_id)
                        conflict_count += 1
                        client_rank = (event.hlc_timestamp, event.device_id)
                        server_rank = (
                            int(state_row["last_hlc_timestamp"]),
                            str(state_row["last_device_id"]),
                        )
                        if client_rank > server_rank:
                            winning_id = event.event_id
                            losing_id = state_row["last_event_id"]
                            strategy = "lww_hlc_client_wins"
                            status = "conflict_resolved_client_wins"
                            reason = "concurrent_lww_client_wins"
                            conn.execute(
                                """
                                UPDATE sync_entity_state
                                SET last_event_id = ?, last_device_id = ?, last_hlc_timestamp = ?,
                                    vector_clock_json = ?, payload_json = ?, updated_at = ?
                                WHERE session_id = ? AND entity_key = ?
                                """,
                                (
                                    event.event_id,
                                    event.device_id,
                                    event.hlc_timestamp,
                                    json.dumps(merged_clock),
                                    json.dumps(event.payload),
                                    now,
                                    event.session_id,
                                    event.entity_key,
                                ),
                            )
                        else:
                            winning_id = state_row["last_event_id"]
                            losing_id = event.event_id
                            strategy = "lww_hlc_server_wins"
                            status = "conflict_resolved_server_wins"
                            reason = "concurrent_lww_server_wins"
                            conn.execute(
                                """
                                UPDATE sync_entity_state
                                SET vector_clock_json = ?, updated_at = ?
                                WHERE session_id = ? AND entity_key = ?
                                """,
                                (
                                    json.dumps(merged_clock),
                                    now,
                                    event.session_id,
                                    event.entity_key,
                                ),
                            )

                        conn.execute(
                            """
                            INSERT INTO sync_conflicts (
                                conflict_id, session_id, entity_key, winning_event_id,
                                losing_event_id, resolution_strategy, server_clock_json,
                                client_clock_json, recorded_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"conf_{uuid.uuid4().hex[:12]}",
                                event.session_id,
                                event.entity_key,
                                winning_id,
                                losing_id,
                                strategy,
                                json.dumps(server_clock),
                                json.dumps(event.vector_clock),
                                now,
                            ),
                        )

                # 3. Record event in idempotency ledger
                conn.execute(
                    """
                    INSERT INTO sync_events (
                        event_id, session_id, device_id, entity_type, entity_key,
                        payload_json, vector_clock_json, hlc_timestamp, status, applied_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.session_id,
                        event.device_id,
                        event.entity_type,
                        event.entity_key,
                        json.dumps(event.payload),
                        json.dumps(merged_clock),
                        event.hlc_timestamp,
                        status,
                        now,
                    ),
                )
                outcomes.append(
                    SyncEventOutcome(
                        event_id=event.event_id,
                        status=status,  # type: ignore[arg-type]
                        resolved_vector_clock=merged_clock,
                        reason=reason,
                    )
                )

        return SyncBatchResponse(
            batch_id=batch_id,
            device_id=batch.device_id,
            processed_count=len(batch.events),
            applied_count=applied_count,
            duplicate_count=duplicate_count,
            conflict_count=conflict_count,
            rejected_count=rejected_count,
            outcomes=outcomes,
            server_timestamp=now,
        )

    def list_conflicts(self, session_id: str) -> list[ConflictRecord]:
        return self.store.list_conflicts(session_id)
