import React, { useEffect, useMemo, useState } from "react";
import { SocraticTutor } from "./components/SocraticTutor";
import { OfflineSyncQueue } from "./lib/offlineQueue";
import type {
  LabSummary,
  SessionState,
  SyncBatchResponse,
  TurnResponse,
} from "./types/labbridge";
import "./styles/high-contrast.css";

const DEVICE_ID = "web-student-browser";

export const App: React.FC = () => {
  const [labs, setLabs] = useState<LabSummary[]>([]);
  const [session, setSession] = useState<SessionState | null>(null);
  const [turns, setTurns] = useState<TurnResponse[]>([]);
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const [pendingSyncCount, setPendingSyncCount] = useState(0);
  const [highContrast, setHighContrast] = useState(true);

  const queue = useMemo(() => new OfflineSyncQueue({ deviceId: DEVICE_ID }), []);

  useEffect(() => {
    document.documentElement.dataset.theme = highContrast ? "aaa-high-contrast" : "standard";
  }, [highContrast]);

  useEffect(() => {
    const syncNow = async () => {
      const report = await queue.flush(async (deviceId, events) => {
        const res = await fetch("/api/v1/sync/batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: deviceId, events }),
        });
        if (!res.ok) throw new Error(`Sync HTTP ${res.status}`);
        return (await res.json()) as SyncBatchResponse;
      });
      setPendingSyncCount(report.remaining);
    };

    const onOnline = () => {
      setIsOnline(true);
      void syncNow();
    };
    const onOffline = () => setIsOnline(false);

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [queue]);

  useEffect(() => {
    void fetch("/api/v1/labs")
      .then((r) => (r.ok ? r.json() : []))
      .then((data: LabSummary[]) => setLabs(data))
      .catch(() => setLabs([]));
  }, []);

  const startLab = async (labId: string) => {
    const res = await fetch("/api/v1/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        lab_id: labId,
        device_id: DEVICE_ID,
        privacy_mode: "sovereign",
        voice_enabled: true,
      }),
    });
    if (res.ok) {
      const created = (await res.json()) as SessionState;
      setSession(created);
      setTurns([]);
    }
  };

  const handleTurn = async (message: string, requestHint: boolean) => {
    if (!session) return;
    if (!isOnline) {
      await queue.enqueue({
        event_id: `evt_${Date.now()}_${Math.random().toString(16).slice(2, 8)}`,
        session_id: session.session_id,
        entity_type: "turn_draft",
        entity_key: `draft_${session.current_step_index}`,
        payload: { message, requestHint },
      });
      setPendingSyncCount(await queue.pendingCount());
      return;
    }

    const res = await fetch(`/api/v1/sessions/${session.session_id}/turn`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, request_hint: requestHint, device_id: DEVICE_ID }),
    });
    if (res.ok) {
      const turn = (await res.json()) as TurnResponse;
      setTurns((prev) => [...prev, turn]);
      setSession((prev) =>
        prev
          ? {
              ...prev,
              phase: turn.phase,
              current_hint_level: turn.hint_level,
            }
          : prev
      );
    }
  };

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to main lab workspace
      </a>

      <header className="app-header">
        <h1>LabBridge</h1>
        <p>Offline-First, Voice-Guided Accessible STEM Lab Companion</p>
      </header>

      <nav aria-label="Available STEM Labs" className="lab-nav">
        <ul>
          {labs.map((lab) => (
            <li key={lab.lab_id}>
              <button
                type="button"
                className="secondary-btn"
                onClick={() => void startLab(lab.lab_id)}
              >
                {lab.course}: {lab.title}
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <main id="main-content" tabIndex={-1}>
        {session ? (
          <SocraticTutor
            session={session}
            turns={turns}
            isOnline={isOnline}
            pendingSyncCount={pendingSyncCount}
            highContrast={highContrast}
            onToggleHighContrast={() => setHighContrast((v) => !v)}
            onSubmitTurn={handleTurn}
          />
        ) : (
          <p>Select an ESE 123 or C/Python debugging lab above to start a guided Socratic session.</p>
        )}
      </main>
    </div>
  );
};

export default App;
