import type {
  QueuedSyncItem,
  SyncBatchResponse,
  SyncEvent,
  VectorClock,
} from "../types/labbridge";
import { incrementClock, mergeClocks } from "./vectorClock";

export interface QueueStorageAdapter {
  getAll(): Promise<QueuedSyncItem[]>;
  put(item: QueuedSyncItem): Promise<void>;
  remove(eventId: string): Promise<void>;
  clear(): Promise<void>;
}

/** In-memory adapter used in unit tests and environments without IndexedDB. */
export class MemoryQueueStorage implements QueueStorageAdapter {
  private items = new Map<string, QueuedSyncItem>();

  async getAll(): Promise<QueuedSyncItem[]> {
    return Array.from(this.items.values()).sort(
      (a, b) => a.enqueued_at - b.enqueued_at
    );
  }

  async put(item: QueuedSyncItem): Promise<void> {
    this.items.set(item.event.event_id, item);
  }

  async remove(eventId: string): Promise<void> {
    this.items.delete(eventId);
  }

  async clear(): Promise<void> {
    this.items.clear();
  }
}

/** Browser IndexedDB persistence adapter for flaky campus Wi-Fi resilience. */
export class IndexedDBQueueStorage implements QueueStorageAdapter {
  private readonly dbName: string;
  private readonly storeName = "sync_queue";

  constructor(dbName = "labbridge_offline_v1") {
    this.dbName = dbName;
  }

  private openDb(): Promise<IDBDatabase> {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(this.dbName, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(this.storeName)) {
          db.createObjectStore(this.storeName, { keyPath: "event.event_id" });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async getAll(): Promise<QueuedSyncItem[]> {
    const db = await this.openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readonly");
      const req = tx.objectStore(this.storeName).getAll();
      req.onsuccess = () => {
        const rows = (req.result as QueuedSyncItem[]).sort(
          (a, b) => a.enqueued_at - b.enqueued_at
        );
        resolve(rows);
      };
      req.onerror = () => reject(req.error);
    });
  }

  async put(item: QueuedSyncItem): Promise<void> {
    const db = await this.openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readwrite");
      tx.objectStore(this.storeName).put(item);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  async remove(eventId: string): Promise<void> {
    const db = await this.openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readwrite");
      tx.objectStore(this.storeName).delete(eventId);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  async clear(): Promise<void> {
    const db = await this.openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readwrite");
      tx.objectStore(this.storeName).clear();
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }
}

export type BatchTransport = (
  deviceId: string,
  events: SyncEvent[]
) => Promise<SyncBatchResponse>;

export interface FlushReport {
  sent: number;
  acknowledged: number;
  conflicts: number;
  remaining: number;
  mergedClock: VectorClock;
  offlineError?: string;
}

/**
 * Offline-first sync queue with idempotent enqueueing, exponential backoff,
 * and vector-clock reconciliation against POST /api/v1/sync/batch.
 */
export class OfflineSyncQueue {
  private readonly deviceId: string;
  private readonly storage: QueueStorageAdapter;
  private readonly baseBackoffMs: number;
  private readonly maxBackoffMs: number;
  private localClock: VectorClock;

  constructor(options: {
    deviceId: string;
    storage?: QueueStorageAdapter;
    initialClock?: VectorClock;
    baseBackoffMs?: number;
    maxBackoffMs?: number;
  }) {
    this.deviceId = options.deviceId;
    this.storage =
      options.storage ??
      (typeof indexedDB !== "undefined"
        ? new IndexedDBQueueStorage()
        : new MemoryQueueStorage());
    this.localClock = { ...(options.initialClock ?? {}) };
    this.baseBackoffMs = options.baseBackoffMs ?? 1000;
    this.maxBackoffMs = options.maxBackoffMs ?? 30000;
  }

  getClock(): VectorClock {
    return { ...this.localClock };
  }

  async enqueue(
    partial: Omit<SyncEvent, "device_id" | "vector_clock" | "hlc_timestamp"> & {
      hlc_timestamp?: number;
    },
    nowMs = Date.now()
  ): Promise<SyncEvent> {
    const existing = await this.storage.getAll();
    const dup = existing.find((item) => item.event.event_id === partial.event_id);
    if (dup) {
      return dup.event;
    }

    this.localClock = incrementClock(this.localClock, this.deviceId);
    const event: SyncEvent = {
      ...partial,
      device_id: this.deviceId,
      vector_clock: { ...this.localClock },
      hlc_timestamp: partial.hlc_timestamp ?? nowMs,
    };

    await this.storage.put({
      event,
      attempts: 0,
      next_retry_at: nowMs,
      enqueued_at: nowMs,
    });
    return event;
  }

  async pendingCount(): Promise<number> {
    return (await this.storage.getAll()).length;
  }

  async flush(transport: BatchTransport, nowMs = Date.now()): Promise<FlushReport> {
    const allItems = await this.storage.getAll();
    const ready = allItems.filter((item) => item.next_retry_at <= nowMs);
    if (ready.length === 0) {
      return {
        sent: 0,
        acknowledged: 0,
        conflicts: 0,
        remaining: allItems.length,
        mergedClock: this.getClock(),
      };
    }

    try {
      const response = await transport(
        this.deviceId,
        ready.map((item) => item.event)
      );

      let acknowledged = 0;
      let conflicts = 0;

      for (const outcome of response.outcomes) {
        if (
          outcome.resolved_vector_clock &&
          Object.keys(outcome.resolved_vector_clock).length > 0
        ) {
          this.localClock = mergeClocks(
            this.localClock,
            outcome.resolved_vector_clock
          );
        }

        if (
          outcome.status === "applied" ||
          outcome.status === "already_applied" ||
          outcome.status === "conflict_resolved_server_wins" ||
          outcome.status === "conflict_resolved_client_wins"
        ) {
          await this.storage.remove(outcome.event_id);
          acknowledged += 1;
          if (
            outcome.status === "conflict_resolved_server_wins" ||
            outcome.status === "conflict_resolved_client_wins"
          ) {
            conflicts += 1;
          }
        }
      }

      const remaining = (await this.storage.getAll()).length;
      return {
        sent: ready.length,
        acknowledged,
        conflicts,
        remaining,
        mergedClock: this.getClock(),
      };
    } catch (err) {
      // Network offline or 5xx: schedule exponential backoff without dropping queued events.
      for (const item of ready) {
        const nextAttempts = item.attempts + 1;
        const delay = Math.min(
          this.maxBackoffMs,
          this.baseBackoffMs * Math.pow(2, nextAttempts - 1)
        );
        await this.storage.put({
          ...item,
          attempts: nextAttempts,
          next_retry_at: nowMs + delay,
        });
      }
      return {
        sent: ready.length,
        acknowledged: 0,
        conflicts: 0,
        remaining: allItems.length,
        mergedClock: this.getClock(),
        offlineError: err instanceof Error ? err.message : "Network unavailable",
      };
    }
  }
}
