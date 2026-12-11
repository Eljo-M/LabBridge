/**
 * WCAG 2.1 AA/AAA accessibility utilities for LabBridge:
 * - ARIA live region politeness routing for Socratic voice turns & sync alerts.
 * - STEM symbol normalization for screen readers & Web Speech API.
 * - WCAG 2.1 relative luminance & contrast ratio verification (>= 7.0 AAA).
 */

export type AriaPoliteness = "polite" | "assertive";

export interface AriaLiveMessage {
  politeness: AriaPoliteness;
  text: string;
}

export function buildTurnAnnouncement(params: {
  hintLevel: number;
  stepAdvanced: boolean;
  sessionCompleted: boolean;
  speechText: string;
}): AriaLiveMessage {
  if (params.sessionCompleted) {
    return {
      politeness: "polite",
      text: `Lab complete. ${params.speechText}`,
    };
  }
  const prefix = params.stepAdvanced
    ? "Checkpoint mastered. Moving to next step."
    : `Socratic hint level ${params.hintLevel}.`;
  return {
    politeness: "polite",
    text: `${prefix} ${params.speechText}`,
  };
}

export function buildConnectivityAnnouncement(
  isOnline: boolean,
  pendingCount: number
): AriaLiveMessage {
  if (!isOnline) {
    return {
      politeness: "assertive",
      text: `Offline mode active. ${pendingCount} lab updates queued locally and will sync automatically when campus Wi-Fi returns.`,
    };
  }
  return {
    politeness: "polite",
    text:
      pendingCount > 0
        ? `Connection restored. Syncing ${pendingCount} queued lab updates.`
        : "Connected to LabBridge. All lab progress is synced.",
  };
}

export function normalizeStemForScreenReader(text: string): string {
  return text
    .replace(/(\d+(?:\.\d+)?)\s*k(?:ohm|Ω)\b/gi, "$1 kilo-ohms")
    .replace(/(\d+(?:\.\d+)?)\s*k\b/g, "$1 kilo-ohms")
    .replace(/(\d+(?:\.\d+)?)\s*[uµ]F\b/g, "$1 microfarads")
    .replace(/(\d+(?:\.\d+)?)\s*mA\b/g, "$1 milliamps")
    .replace(/(\d+(?:\.\d+)?)\s*V\b/g, "$1 volts")
    .replace(/\bKVL\b/g, "Kirchhoff's Voltage Law")
    .replace(/\bKCL\b/g, "Kirchhoff's Current Law");
}

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "").trim();
  const num = parseInt(clean, 16);
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

function channelLuminance(c: number): number {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
}

/** Compute WCAG 2.1 contrast ratio between two #RRGGBB hex colors. */
export function contrastRatio(fgHex: string, bgHex: string): number {
  const [r1, g1, b1] = hexToRgb(fgHex);
  const [r2, g2, b2] = hexToRgb(bgHex);
  const l1 =
    0.2126 * channelLuminance(r1) +
    0.7152 * channelLuminance(g1) +
    0.0722 * channelLuminance(b1);
  const l2 =
    0.2126 * channelLuminance(r2) +
    0.7152 * channelLuminance(g2) +
    0.0722 * channelLuminance(b2);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return Number(((lighter + 0.05) / (darker + 0.05)).toFixed(2));
}

export const KEYBOARD_SHORTCUTS = [
  { combo: "Alt+1", action: "Request next Socratic hint" },
  { combo: "Alt+2", action: "Repeat last tutor voice turn" },
  { combo: "Alt+3", action: "Toggle WCAG AAA high-contrast theme" },
  { combo: "Escape", action: "Stop active speech playback" },
] as const;
