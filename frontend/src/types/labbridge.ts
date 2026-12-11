export type HintLevel = 1 | 2 | 3;

export type SessionPhase = "observe" | "diagnose" | "guide" | "verify" | "complete";

export type PrivacyMode = "standard" | "sovereign" | "offline";

export type VectorClock = Record<string, number>;

export interface LabSummary {
  lab_id: string;
  course: string;
  title: string;
  domain: "circuits" | "c_programming" | "python_programming";
  difficulty: "intro" | "intermediate";
  step_count: number;
  estimated_minutes: number;
  accessibility_notes: string;
}

export interface SessionState {
  session_id: string;
  lab_id: string;
  student_alias: string;
  device_id: string;
  privacy_mode: PrivacyMode;
  voice_enabled: boolean;
  phase: SessionPhase;
  current_step_index: number;
  current_hint_level: HintLevel;
  attempts_on_step: number;
  completed_steps: string[];
  vector_clock: VectorClock;
  created_at: string;
  updated_at: string;
}

export interface TurnResponse {
  turn_id: string;
  session_id: string;
  step_id: string;
  phase: SessionPhase;
  hint_level: HintLevel;
  tutor_message: string;
  speech_text: string;
  aria_announcement: string;
  step_advanced: boolean;
  session_completed: boolean;
  provider_used: string;
  guardrail_triggered: boolean;
  pii_redacted_count: number;
  latency_ms: number;
  created_at: string;
}

export type SyncEntityType =
  | "session_note"
  | "step_checkpoint"
  | "turn_draft"
  | "accessibility_pref";

export interface SyncEvent {
  event_id: string;
  session_id: string;
  device_id: string;
  entity_type: SyncEntityType;
  entity_key: string;
  payload: Record<string, unknown>;
  vector_clock: VectorClock;
  hlc_timestamp: number;
}

export interface QueuedSyncItem {
  event: SyncEvent;
  attempts: number;
  next_retry_at: number;
  enqueued_at: number;
}

export type SyncOutcomeStatus =
  | "applied"
  | "already_applied"
  | "conflict_resolved_server_wins"
  | "conflict_resolved_client_wins"
  | "rejected";

export interface SyncEventOutcome {
  event_id: string;
  status: SyncOutcomeStatus;
  resolved_vector_clock: VectorClock;
  reason?: string | null;
}

export interface SyncBatchResponse {
  batch_id: string;
  device_id: string;
  processed_count: number;
  applied_count: number;
  duplicate_count: number;
  conflict_count: number;
  rejected_count: number;
  outcomes: SyncEventOutcome[];
  server_timestamp: string;
}
