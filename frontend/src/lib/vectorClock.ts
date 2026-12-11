import type { VectorClock } from "../types/labbridge";

export type ClockRelation =
  | "equal"
  | "happens_before"
  | "happens_after"
  | "concurrent";

/** Increment the logical clock counter for a given device. */
export function incrementClock(clock: VectorClock, deviceId: string): VectorClock {
  return {
    ...clock,
    [deviceId]: (clock[deviceId] ?? 0) + 1,
  };
}

/** Element-wise maximum merge of two vector clocks. */
export function mergeClocks(a: VectorClock, b: VectorClock): VectorClock {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  const merged: VectorClock = {};
  for (const key of Array.from(keys).sort()) {
    merged[key] = Math.max(a[key] ?? 0, b[key] ?? 0);
  }
  return merged;
}

/** Compare causal ordering between two vector clocks. */
export function compareClocks(a: VectorClock, b: VectorClock): ClockRelation {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  let aLess = false;
  let bLess = false;

  for (const key of keys) {
    const va = a[key] ?? 0;
    const vb = b[key] ?? 0;
    if (va < vb) aLess = true;
    else if (va > vb) bLess = true;
  }

  if (!aLess && !bLess) return "equal";
  if (aLess && !bLess) return "happens_before";
  if (bLess && !aLess) return "happens_after";
  return "concurrent";
}

/**
 * Deterministic Last-Write-Wins tie-breaker for concurrent offline edits.
 * Mirrors backend SyncEngine ranking: (hlc_timestamp, device_id).
 */
export function resolveConcurrentLWW(
  local: { hlc_timestamp: number; device_id: string },
  remote: { hlc_timestamp: number; device_id: string }
): "local" | "remote" {
  if (local.hlc_timestamp !== remote.hlc_timestamp) {
    return local.hlc_timestamp > remote.hlc_timestamp ? "local" : "remote";
  }
  return local.device_id >= remote.device_id ? "local" : "remote";
}
