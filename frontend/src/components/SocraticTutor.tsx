import React, { useEffect, useRef, useState } from "react";
import type { SessionState, TurnResponse } from "../types/labbridge";
import {
  buildTurnAnnouncement,
  KEYBOARD_SHORTCUTS,
  normalizeStemForScreenReader,
} from "../lib/a11y";

interface SocraticTutorProps {
  session: SessionState;
  turns: TurnResponse[];
  isOnline: boolean;
  pendingSyncCount: number;
  highContrast: boolean;
  onToggleHighContrast: () => void;
  onSubmitTurn: (message: string, requestHint: boolean) => Promise<void>;
}

export const SocraticTutor: React.FC<SocraticTutorProps> = ({
  session,
  turns,
  isOnline,
  pendingSyncCount,
  highContrast,
  onToggleHighContrast,
  onSubmitTurn,
}) => {
  const [input, setInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [politeAnnouncement, setPoliteAnnouncement] = useState("");
  const [assertiveAnnouncement, setAssertiveAnnouncement] = useState("");
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const lastTurn = turns.length > 0 ? turns[turns.length - 1] : null;

  const speakText = (text: string) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(
      normalizeStemForScreenReader(text)
    );
    utterance.rate = 1.0;
    window.speechSynthesis.speak(utterance);
  };

  useEffect(() => {
    if (!lastTurn) return;
    const msg = buildTurnAnnouncement({
      hintLevel: lastTurn.hint_level,
      stepAdvanced: lastTurn.step_advanced,
      sessionCompleted: lastTurn.session_completed,
      speechText: lastTurn.speech_text,
    });
    setPoliteAnnouncement(msg.text);
    if (session.voice_enabled) {
      speakText(lastTurn.speech_text);
    }
  }, [lastTurn, session.voice_enabled]);

  useEffect(() => {
    if (!isOnline) {
      setAssertiveAnnouncement(
        `Offline mode active. ${pendingSyncCount} updates queued locally.`
      );
    } else {
      setAssertiveAnnouncement("");
    }
  }, [isOnline, pendingSyncCount]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      } else if (e.altKey && e.key === "1") {
        e.preventDefault();
        void handleSubmit(true);
      } else if (e.altKey && e.key === "2" && lastTurn) {
        e.preventDefault();
        speakText(lastTurn.speech_text);
      } else if (e.altKey && e.key === "3") {
        e.preventDefault();
        onToggleHighContrast();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  });

  const handleSubmit = async (requestHint: boolean) => {
    const trimmed = input.trim();
    if (!trimmed && !requestHint) {
      setAssertiveAnnouncement("Please enter your reasoning or press Request Hint.");
      inputRef.current?.focus();
      return;
    }
    setSubmitting(true);
    try {
      await onSubmitTurn(
        trimmed || "I need a Socratic hint for the current checkpoint.",
        requestHint
      );
      setInput("");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      id="main-tutor-panel"
      aria-labelledby="tutor-heading"
      className="tutor-panel"
    >
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {politeAnnouncement}
      </div>
      <div className="sr-only" role="alert" aria-live="assertive" aria-atomic="true">
        {assertiveAnnouncement}
      </div>

      <header className="tutor-header">
        <h2 id="tutor-heading">Socratic Lab Tutor — {session.lab_id}</h2>
        <div className="status-badges" aria-label="Session status">
          <span className="badge">Phase: {session.phase}</span>
          <span className="badge">Hint Level: {session.current_hint_level} / 3</span>
          <span className="badge">Privacy: {session.privacy_mode}</span>
          <span className="badge" data-online={String(isOnline)}>
            {isOnline ? "Online" : `Offline (${pendingSyncCount} queued)`}
          </span>
        </div>
      </header>

      <ol
        className="transcript-list"
        aria-label="Socratic tutoring conversation transcript"
      >
        {turns.map((turn) => (
          <li key={turn.turn_id} className="turn-card">
            <div className="turn-meta">
              <span>Step: {turn.step_id}</span>
              <span>Hint L{turn.hint_level}</span>
              <span>Provider: {turn.provider_used}</span>
              {turn.guardrail_triggered && (
                <span className="guardrail-tag">Answer Guardrail Active</span>
              )}
            </div>
            <p className="turn-body">{turn.tutor_message}</p>
            <button
              type="button"
              className="secondary-btn"
              onClick={() => speakText(turn.speech_text)}
              aria-label={`Read aloud tutor response for step ${turn.step_id}`}
            >
              Read Aloud (Alt+2)
            </button>
          </li>
        ))}
      </ol>

      <form
        className="turn-form"
        onSubmit={(e) => {
          e.preventDefault();
          void handleSubmit(false);
        }}
      >
        <label htmlFor="student-reasoning-input">
          Explain your next step or circuit measurement
        </label>
        <textarea
          id="student-reasoning-input"
          ref={inputRef}
          rows={3}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Example: R1 and R2 are in series so the same current flows through both..."
          aria-describedby="keyboard-help"
        />
        <div className="form-actions">
          <button type="submit" disabled={submitting} className="primary-btn">
            {submitting ? "Checking reasoning..." : "Submit Reasoning"}
          </button>
          <button
            type="button"
            disabled={submitting}
            className="secondary-btn"
            onClick={() => void handleSubmit(true)}
          >
            Request Next Hint (Alt+1)
          </button>
          <button
            type="button"
            className="secondary-btn"
            aria-pressed={highContrast}
            onClick={onToggleHighContrast}
          >
            {highContrast ? "High Contrast: ON (Alt+3)" : "High Contrast: OFF (Alt+3)"}
          </button>
        </div>
        <p id="keyboard-help" className="shortcut-hint">
          Shortcuts:{" "}
          {KEYBOARD_SHORTCUTS.map((s) => `${s.combo} ${s.action}`).join(" · ")}
        </p>
      </form>
    </section>
  );
};
