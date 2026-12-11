"""SQLite / PostgreSQL-ready persistence layer for LabBridge.

Uses Python's built-in sqlite3 with WAL mode by default so the entire backend,
test suite, and benchmarks run locally with zero external DB server dependencies.
The repository interface isolates SQL execution so PostgreSQL (psycopg) can be
swapped in cleanly via DATABASE_URL in production deployments.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.models import ConflictRecord, HintLevel, SessionPhase, SessionState, utc_now_iso


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    lab_id TEXT NOT NULL,
    student_alias TEXT NOT NULL,
    device_id TEXT NOT NULL,
    privacy_mode TEXT NOT NULL,
    voice_enabled INTEGER NOT NULL DEFAULT 1,
    phase TEXT NOT NULL,
    current_step_index INTEGER NOT NULL DEFAULT 0,
    current_hint_level INTEGER NOT NULL DEFAULT 1,
    attempts_on_step INTEGER NOT NULL DEFAULT 0,
    completed_steps_json TEXT NOT NULL DEFAULT '[]',
    vector_clock_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS turns (
    turn_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    student_message_redacted TEXT NOT NULL,
    tutor_message TEXT NOT NULL,
    hint_level INTEGER NOT NULL,
    phase TEXT NOT NULL,
    provider_used TEXT NOT NULL,
    guardrail_triggered INTEGER NOT NULL DEFAULT 0,
    pii_redacted_count INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(session_id) REFERENCES sessions(session_id)
);

CREATE TABLE IF NOT EXISTS sync_events (
    event_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    vector_clock_json TEXT NOT NULL,
    hlc_timestamp INTEGER NOT NULL,
    status TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_entity_state (
    session_id TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    last_event_id TEXT NOT NULL,
    last_device_id TEXT NOT NULL,
    last_hlc_timestamp INTEGER NOT NULL,
    vector_clock_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, entity_key)
);

CREATE TABLE IF NOT EXISTS sync_conflicts (
    conflict_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    winning_event_id TEXT NOT NULL,
    losing_event_id TEXT NOT NULL,
    resolution_strategy TEXT NOT NULL,
    server_clock_json TEXT NOT NULL,
    client_clock_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sync_events_session ON sync_events(session_id);
CREATE INDEX IF NOT EXISTS idx_sync_conflicts_session ON sync_conflicts(session_id);
"""


def _resolve_sqlite_path(database_url: str) -> str:
    if database_url == ":memory:" or database_url.endswith(":memory:"):
        return ":memory:"
    if database_url.startswith("sqlite:///"):
        path = database_url[len("sqlite:///") :]
        parent = Path(path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        return path
    if database_url.startswith("postgresql://") or database_url.startswith("postgres://"):
        raise NotImplementedError(
            "PostgreSQL DSN detected: install psycopg and configure PostgresDatabaseStore."
        )
    return database_url


class DatabaseStore:
    """Thread-safe SQLite repository with WAL journaling and atomic transactions."""

    def __init__(self, database_url: str = "sqlite:///./labbridge.db") -> None:
        self.database_url = database_url
        self._sqlite_path = _resolve_sqlite_path(database_url)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self._sqlite_path,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            if self._sqlite_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL;")
                self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(SCHEMA_SQL)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a series of statements inside a single atomic transaction."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                yield self._conn
                self._conn.execute("COMMIT;")
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---- Session operations ----

    def create_session(self, state: SessionState) -> SessionState:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, lab_id, student_alias, device_id, privacy_mode,
                    voice_enabled, phase, current_step_index, current_hint_level,
                    attempts_on_step, completed_steps_json, vector_clock_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    state.session_id,
                    state.lab_id,
                    state.student_alias,
                    state.device_id,
                    state.privacy_mode,
                    1 if state.voice_enabled else 0,
                    state.phase.value,
                    state.current_step_index,
                    int(state.current_hint_level),
                    state.attempts_on_step,
                    json.dumps(state.completed_steps),
                    json.dumps(state.vector_clock),
                    state.created_at,
                    state.updated_at,
                ),
            )
        return state

    def get_session(self, session_id: str) -> SessionState | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            return None
        return SessionState(
            session_id=row["session_id"],
            lab_id=row["lab_id"],
            student_alias=row["student_alias"],
            device_id=row["device_id"],
            privacy_mode=row["privacy_mode"],
            voice_enabled=bool(row["voice_enabled"]),
            phase=SessionPhase(row["phase"]),
            current_step_index=row["current_step_index"],
            current_hint_level=HintLevel(row["current_hint_level"]),
            attempts_on_step=row["attempts_on_step"],
            completed_steps=json.loads(row["completed_steps_json"]),
            vector_clock=json.loads(row["vector_clock_json"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def update_session(self, state: SessionState) -> SessionState:
        state.updated_at = utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET phase = ?,
                    current_step_index = ?,
                    current_hint_level = ?,
                    attempts_on_step = ?,
                    completed_steps_json = ?,
                    vector_clock_json = ?,
                    updated_at = ?
                WHERE session_id = ?
                """,
                (
                    state.phase.value,
                    state.current_step_index,
                    int(state.current_hint_level),
                    state.attempts_on_step,
                    json.dumps(state.completed_steps),
                    json.dumps(state.vector_clock),
                    state.updated_at,
                    state.session_id,
                ),
            )
        return state

    # ---- Turn operations ----

    def record_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        step_id: str,
        student_message_redacted: str,
        tutor_message: str,
        hint_level: HintLevel,
        phase: SessionPhase,
        provider_used: str,
        guardrail_triggered: bool,
        pii_redacted_count: int,
        latency_ms: float,
        created_at: str,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO turns (
                    turn_id, session_id, step_id, student_message_redacted,
                    tutor_message, hint_level, phase, provider_used,
                    guardrail_triggered, pii_redacted_count, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    session_id,
                    step_id,
                    student_message_redacted,
                    tutor_message,
                    int(hint_level),
                    phase.value,
                    provider_used,
                    1 if guardrail_triggered else 0,
                    pii_redacted_count,
                    latency_ms,
                    created_at,
                ),
            )

    def list_turns(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- Sync operations ----

    def get_sync_event(self, event_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sync_events WHERE event_id = ?", (event_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_entity_state(self, session_id: str, entity_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM sync_entity_state
                WHERE session_id = ? AND entity_key = ?
                """,
                (session_id, entity_key),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["vector_clock"] = json.loads(result["vector_clock_json"])
        result["payload"] = json.loads(result["payload_json"])
        return result

    def list_conflicts(self, session_id: str) -> list[ConflictRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM sync_conflicts
                WHERE session_id = ?
                ORDER BY recorded_at ASC
                """,
                (session_id,),
            ).fetchall()
        return [
            ConflictRecord(
                conflict_id=r["conflict_id"],
                session_id=r["session_id"],
                entity_key=r["entity_key"],
                winning_event_id=r["winning_event_id"],
                losing_event_id=r["losing_event_id"],
                resolution_strategy=r["resolution_strategy"],
                server_clock=json.loads(r["server_clock_json"]),
                client_clock=json.loads(r["client_clock_json"]),
                recorded_at=r["recorded_at"],
            )
            for r in rows
        ]
