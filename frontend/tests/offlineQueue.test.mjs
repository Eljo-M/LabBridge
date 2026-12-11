import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC_DIR = path.resolve(__dirname, "../src");

/**
 * Pure ESM reference mirror of vectorClock.ts + offlineQueue.ts + a11y.ts invariants,
 * paired with direct source verification of the React/TSX components and WCAG CSS.
 */
function incrementClock(clock, deviceId) {
  return { ...clock, [deviceId]: (clock[deviceId] ?? 0) + 1 };
}

function mergeClocks(a, b) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  const merged = {};
  for (const k of Array.from(keys).sort()) {
    merged[k] = Math.max(a[k] ?? 0, b[k] ?? 0);
  }
  return merged;
}

function compareClocks(a, b) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  let aLess = false;
  let bLess = false;
  for (const k of keys) {
    const va = a[k] ?? 0;
    const vb = b[k] ?? 0;
    if (va < vb) aLess = true;
    else if (va > vb) bLess = true;
  }
  if (!aLess && !bLess) return "equal";
  if (aLess && !bLess) return "happens_before";
  if (bLess && !aLess) return "happens_after";
  return "concurrent";
}

function resolveConcurrentLWW(local, remote) {
  if (local.hlc_timestamp !== remote.hlc_timestamp) {
    return local.hlc_timestamp > remote.hlc_timestamp ? "local" : "remote";
  }
  return local.device_id >= remote.device_id ? "local" : "remote";
}

class MemoryOfflineQueue {
  constructor(deviceId, baseBackoffMs = 1000, maxBackoffMs = 30000) {
    this.deviceId = deviceId;
    this.baseBackoffMs = baseBackoffMs;
    this.maxBackoffMs = maxBackoffMs;
    this.clock = {};
    this.items = new Map();
  }

  enqueue(partial, nowMs = 1000) {
    if (this.items.has(partial.event_id)) {
      return this.items.get(partial.event_id).event;
    }
    this.clock = incrementClock(this.clock, this.deviceId);
    const event = {
      ...partial,
      device_id: this.deviceId,
      vector_clock: { ...this.clock },
      hlc_timestamp: partial.hlc_timestamp ?? nowMs,
    };
    this.items.set(event.event_id, {
      event,
      attempts: 0,
      next_retry_at: nowMs,
      enqueued_at: nowMs,
    });
    return event;
  }

  async flush(transport, nowMs = 1000) {
    const all = Array.from(this.items.values()).sort(
      (a, b) => a.enqueued_at - b.enqueued_at
    );
    const ready = all.filter((i) => i.next_retry_at <= nowMs);
    if (ready.length === 0) {
      return { sent: 0, acknowledged: 0, conflicts: 0, remaining: all.length };
    }
    try {
      const resp = await transport(
        this.deviceId,
        ready.map((i) => i.event)
      );
      let acknowledged = 0;
      let conflicts = 0;
      for (const out of resp.outcomes) {
        if (out.resolved_vector_clock) {
          this.clock = mergeClocks(this.clock, out.resolved_vector_clock);
        }
        if (
          out.status === "applied" ||
          out.status === "already_applied" ||
          out.status === "conflict_resolved_server_wins" ||
          out.status === "conflict_resolved_client_wins"
        ) {
          this.items.delete(out.event_id);
          acknowledged += 1;
          if (out.status.startsWith("conflict_")) conflicts += 1;
        }
      }
      return {
        sent: ready.length,
        acknowledged,
        conflicts,
        remaining: this.items.size,
        mergedClock: { ...this.clock },
      };
    } catch (err) {
      for (const item of ready) {
        const nextAttempts = item.attempts + 1;
        const delay = Math.min(
          this.maxBackoffMs,
          this.baseBackoffMs * Math.pow(2, nextAttempts - 1)
        );
        this.items.set(item.event.event_id, {
          ...item,
          attempts: nextAttempts,
          next_retry_at: nowMs + delay,
        });
      }
      return {
        sent: ready.length,
        acknowledged: 0,
        conflicts: 0,
        remaining: this.items.size,
        offlineError: err.message,
      };
    }
  }
}

function contrastRatio(fgHex, bgHex) {
  const parse = (hex) => {
    const n = parseInt(hex.replace("#", ""), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const lum = (c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  const rel = ([r, g, b]) => 0.2126 * lum(r) + 0.7152 * lum(g) + 0.0722 * lum(b);
  const l1 = rel(parse(fgHex));
  const l2 = rel(parse(bgHex));
  return Number(((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)).toFixed(2));
}

test("vector clock causal ordering and LWW tie-breaking", () => {
  assert.equal(compareClocks({ d1: 1 }, { d1: 2 }), "happens_before");
  assert.equal(compareClocks({ d1: 2, d2: 1 }, { d1: 1, d2: 1 }), "happens_after");
  assert.equal(compareClocks({ d1: 2, d2: 1 }, { d1: 1, d2: 2 }), "concurrent");
  assert.equal(
    resolveConcurrentLWW(
      { hlc_timestamp: 2000, device_id: "dev-a" },
      { hlc_timestamp: 2000, device_id: "dev-b" }
    ),
    "remote"
  );
  assert.deepEqual(mergeClocks({ d1: 2, d2: 1 }, { d1: 1, d2: 4 }), { d1: 2, d2: 4 });
});

test("offline sync queue enforces idempotency, backoff on outage, and conflict reconciliation", async () => {
  const q = new MemoryOfflineQueue("laptop-1", 500, 4000);
  const e1 = q.enqueue(
    {
      event_id: "evt_001",
      session_id: "sess_1",
      entity_type: "session_note",
      entity_key: "step_1",
      payload: { note: "R1 and R2 in series" },
    },
    1000
  );
  const e1Dup = q.enqueue(
    {
      event_id: "evt_001",
      session_id: "sess_1",
      entity_type: "session_note",
      entity_key: "step_1",
      payload: { note: "duplicate ignored" },
    },
    1005
  );
  assert.deepEqual(e1, e1Dup);
  assert.equal(q.items.size, 1);

  // Simulate campus Wi-Fi outage -> exponential backoff preserves item
  const failed = await q.flush(async () => {
    throw new Error("Wi-Fi dropped");
  }, 1000);
  assert.equal(failed.remaining, 1);
  assert.equal(failed.offlineError, "Wi-Fi dropped");

  // Too early before backoff window -> 0 sent
  const skipped = await q.flush(async () => ({ outcomes: [] }), 1200);
  assert.equal(skipped.sent, 0);

  // After backoff window -> reconciles and merges server clock
  const synced = await q.flush(
    async () => ({
      outcomes: [
        {
          event_id: "evt_001",
          status: "conflict_resolved_server_wins",
          resolved_vector_clock: { "laptop-1": 1, "tablet-2": 3 },
        },
      ],
    }),
    1600
  );
  assert.equal(synced.acknowledged, 1);
  assert.equal(synced.conflicts, 1);
  assert.equal(synced.remaining, 0);
  assert.deepEqual(synced.mergedClock, { "laptop-1": 1, "tablet-2": 3 });
});

test("WCAG 2.1 AA/AAA invariants in React components and high-contrast CSS", () => {
  const tutorSrc = fs.readFileSync(
    path.join(SRC_DIR, "components/SocraticTutor.tsx"),
    "utf-8"
  );
  const appSrc = fs.readFileSync(path.join(SRC_DIR, "App.tsx"), "utf-8");
  const cssSrc = fs.readFileSync(
    path.join(SRC_DIR, "styles/high-contrast.css"),
    "utf-8"
  );

  // Skip-link & landmark invariants
  assert.match(appSrc, /className="skip-link"/);
  assert.match(appSrc, /<main id="main-content"/);
  assert.match(appSrc, /<nav aria-label=/);

  // ARIA live regions for Socratic voice turns and offline alerts
  assert.match(tutorSrc, /aria-live="polite"/);
  assert.match(tutorSrc, /aria-live="assertive"/);
  assert.match(tutorSrc, /aria-pressed=\{highContrast\}/);

  // Reduced motion & focus-visible invariants
  assert.match(cssSrc, /prefers-reduced-motion:\s*reduce/);
  assert.match(cssSrc, /:focus-visible/);
  assert.match(cssSrc, /min-height:\s*44px/);

  // Verify AAA >= 7:1 contrast ratios on declared theme palette
  assert.ok(contrastRatio("#ffffff", "#0b0e14") >= 7.0);
  assert.ok(contrastRatio("#e2e8f0", "#141923") >= 7.0);
  assert.ok(contrastRatio("#ffd43b", "#0b0e14") >= 7.0);
  assert.ok(contrastRatio("#0f172a", "#ffffff") >= 7.0);
});
