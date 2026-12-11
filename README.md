# LabBridge

**Offline-First, Voice-Guided Accessible STEM Lab & Study Companion**

Built by **Eljo Mustafaj** (Stony Brook University, B.E. Computer Engineering, ESE 123 TA).

LabBridge helps university STEM students debug breadboard circuits (ESE 123 Ohm's Law, Kirchhoff's Laws, RC transients) and introductory C/Python code through a **deterministic Socratic state machine**—never dumping final answers—while staying usable on flaky basement lab Wi-Fi and accessible to keyboard-only and screen-reader users (WCAG 2.1 AA/AAA).

## Architecture Overview

```mermaid
flowchart LR
  UI["React + TS Accessible UI (WCAG AA/AAA)"] -->|Online| API["FastAPI Backend + PII Guard"]
  UI -->|Offline| IDB["IndexedDB Offline Queue (Vector Clocks)"]
  IDB -->|Reconnect Batch| SYNC["POST /api/v1/sync/batch (Idempotent LWW)"]
  API --> SOC["Socratic State Machine (Level 1 -> 2 -> 3)"]
  SOC --> GUARD["Answer-Leakage & Prompt-Injection Guardrail"]
  SOC --> ROUTER["Multi-Provider Router + Circuit Breakers"]
  ROUTER -->|Standard| CEREBRAS["Cerebras Low-Latency"]
  ROUTER -->|Sovereign / Privacy| MISTRAL["Mistral Open-Weight (PII-Blocked)"]
  ROUTER -->|Offline / Fallback| LOCAL["Deterministic Local Fallback (0 API Keys)"]
  API --> VOICE["ElevenLabs Voice / Local WAV Fallback"]
  SYNC --> DB["SQLite WAL / PostgreSQL-Ready Store"]
  SOC --> DB
```

### Core Capabilities
- **Deterministic Socratic Rubric Engine (`backend/app/socratic/`)**: Guides students through ordered checkpoints across 5 built-in labs (`ese123_ohms_divider`, `ese123_kirchhoff_mesh`, `ese123_rc_transient`, `c_pointer_segfault`, `python_recursion_bug`) with strict hint progression: **Level 1 (Conceptual Nudge) -> Level 2 (Diagnostic Question) -> Level 3 (Worked Analogy with distinct numbers)**.
- **Answer-Leakage & Prompt-Injection Guardrails (`backend/app/socratic/guardrails.py`)**: Blocks direct answer-extraction attempts pre-inference and scans every provider output against lab-specific forbidden solution patterns post-inference.
- **STEM-Safe Student PII Redaction (`backend/app/middleware/pii.py`)**: Strips emails, phone numbers, SSNs, Stony Brook IDs, self-introduced names, and public IPs before persistence or external inference—while shielding engineering tokens (`10k`, `4.7k`, `100uF`, `555-timer`, `2N2222`, `0x7fff...`, `127.0.0.1`) from false positives.
- **Multi-Provider Failover & Sovereign Mode (`backend/app/providers/`)**: Async adapters for **Cerebras** (low-latency), **Mistral** (sovereign/privacy mode with strict PII enforcement), **ElevenLabs** (voice synthesis with STEM symbol pronunciation), and a **100% local offline fallback** requiring zero API keys.
- **Idempotent Offline Batch Sync (`backend/app/sync/`, `frontend/src/lib/offlineQueue.ts`)**: Reconciles queued IndexedDB mutations via `POST /api/v1/sync/batch` using `event_id` deduplication, vector-clock causal ordering, deterministic `(hlc_timestamp, device_id)` Last-Write-Wins tie-breaking, and server-authoritative conflict logs.
- **WCAG 2.1 AA/AAA Accessible Frontend (`frontend/src/`)**: Skip-links, semantic landmarks, `aria-live="polite"` Socratic turn announcements, `aria-live="assertive"` offline alerts, keyboard shortcuts (`Alt+1/2/3`, `Escape`), 44px touch targets, and a 7:1+ contrast AAA dark theme.

## Quickstart (Zero API Keys Required)

### 1. Backend API
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
PYTHONPATH=backend uvicorn app.main:app --reload --port 8000
```

Verify health and available labs:
```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/labs
```

### 2. Run Automated Tests & Benchmarks
```bash
# Backend pytest suite (Socratic guardrails, PII redaction, failover, sync, API)
pytest -v

# Frontend offline queue, vector clock, and WCAG 2.1 AA/AAA invariant tests
node --test frontend/tests/offlineQueue.test.mjs

# Real latency & offline sync benchmark (writes benchmarks/results.json)
python3 benchmarks/bench_latency_and_sync.py
```

### 3. Frontend Dev Server (Optional)
```bash
cd frontend
npm install
npm run dev
```

## Measured Test & Benchmark Results

All numbers below were measured locally on Python 3.11.2 (`x86_64` Linux) with zero external API keys (`benchmarks/results.json`).

### Test Suite Verification
| Suite | Command | Result |
|---|---|---|
| Backend (`pytest`) | `pytest -v` | **21 / 21 passed** (0.11s) |
| Frontend (`node --test`) | `node --test frontend/tests/offlineQueue.test.mjs` | **3 / 3 passed** (0 failed) |

### Socratic Turn & PII Redaction Performance
| Workload | Sample Size | p50 Latency | p95 Latency | p99 Latency | Throughput |
|---|---|---|---|---|---|
| Socratic Turn Orchestration (full DB + PII + Guardrail) | 500 turns | 0.225 ms | 0.263 ms | 0.338 ms | 4,389.03 turns/sec |
| STEM-Safe PII Redaction (`PIIRedactor`) | 2,000 messages (3,000 redactions) | — | — | — | 40,979.1 msg/sec (3.62 MB/sec) |

### Offline Batch Sync Throughput (`POST /api/v1/sync/batch`)
| Batch Size | Fresh Apply Latency | Fresh Throughput | Idempotent Replay Latency | Replay Throughput |
|---|---|---|---|---|
| 100 events | 2.65 ms | 37,762.3 events/sec | 0.70 ms | 142,875.7 events/sec |
| 500 events | 11.65 ms | 42,930.8 events/sec | 2.87 ms | 174,284.8 events/sec |
| 1,000 events | 23.45 ms | 42,644.8 events/sec | 6.63 ms | 150,846.3 events/sec |
| 5,000 events | 119.09 ms | 41,983.5 events/sec | 52.88 ms | 94,553.5 events/sec |

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | Service health, provider mode, offline readiness |
| `GET` | `/api/v1/labs` | List available ESE 123 & C/Python lab modules |
| `GET` | `/api/v1/labs/{lab_id}` | Public lab specification and rubric checkpoints |
| `POST` | `/api/v1/sessions` | Start a Socratic tutoring session |
| `GET` | `/api/v1/sessions/{session_id}` | Retrieve persisted session state and vector clock |
| `POST` | `/api/v1/sessions/{session_id}/turn` | Submit student reasoning or request next Socratic hint |
| `POST` | `/api/v1/voice/synthesize` | Synthesize accessible voice audio (ElevenLabs or local WAV) |
| `POST` | `/api/v1/sync/batch` | Reconcile offline IndexedDB mutation batch |
| `GET` | `/api/v1/sync/conflicts/{session_id}` | Inspect server-authoritative sync conflict log |
| `GET` | `/api/v1/metrics` | Provider circuit-breaker and PII redaction telemetry |

## Deployment Kits & Campus Workshop Guide

- **AWS SAM (`deploy/aws/template.yaml`)**: S3 static frontend + Python 3.11 ARM64 Lambda (`backend/app/lambda_handler.py`) + HTTP API Gateway with free-tier throttling (`10 req/s`, burst `20`) and a \$5/month AWS Budgets cost alarm.
- **Azure Functions (`deploy/azure/host.json`, `deploy/azure/function_app.py`)**: Azure Functions v2 ASGI parity wrapper for FastAPI.
- **Replit 1-Click Fork (`deploy/replit/.replit`, `deploy/replit/replit.nix`)**: Zero-setup browser environment defaulting to `offline` mode.
- **SBU Build Night Guide (`workshops/60min_sbu_build_night.md`)**: Minute-by-minute 60-minute facilitator playbook for running a hands-on Socratic rubric and offline-sync workshop with undergraduate ECE/CSE students.
- **Engineering Postmortem (`POSTMORTEM.md`)**: Detailed writeup of three real bugs caught and fixed (offline duplicate submission race, PII false positives on resistor/555-timer tokens, and Socratic hint-leakage guardrails).

## License

MIT License — Copyright (c) 2026 Eljo Mustafaj. See [LICENSE](LICENSE).
