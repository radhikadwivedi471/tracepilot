import type { HistoryRecord } from "../types";
import type { SessionProfile } from "./session";

const STORAGE_KEY = "tracepilot.history.v1";
const PROFILE_KEY = "tracepilot.session-profile.v1";
const MAX_RECORDS = 8;

function isHistoryRecord(value: unknown): value is HistoryRecord {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Partial<HistoryRecord>;
  return (
    typeof candidate.id === "string" &&
    typeof candidate.createdAt === "string" &&
    typeof candidate.category === "string" &&
    typeof candidate.summary === "string" &&
    typeof candidate.response === "object" &&
    candidate.response !== null
  );
}

export function loadHistory(): HistoryRecord[] {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(isHistoryRecord).slice(0, MAX_RECORDS);
  } catch {
    return [];
  }
}

export function saveHistory(records: HistoryRecord[]): void {
  let next = records.slice(0, MAX_RECORDS);
  while (next.length > 0) {
    try {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      return;
    } catch {
      next = next.slice(0, -1);
    }
  }
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Session storage may be unavailable in hardened browser contexts.
  }
}

export function clearHistory(): void {
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Ignore unavailable storage.
  }
}

function isSessionProfile(value: unknown): value is SessionProfile {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Partial<SessionProfile>;
  return (
    typeof candidate.displayName === "string" &&
    candidate.displayName.trim().length > 0 &&
    (candidate.kind === "member" || candidate.kind === "guest")
  );
}

export function loadSessionProfile(): SessionProfile | null {
  try {
    const raw = window.sessionStorage.getItem(PROFILE_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    return isSessionProfile(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function saveSessionProfile(profile: SessionProfile): void {
  try {
    window.sessionStorage.setItem(PROFILE_KEY, JSON.stringify(profile));
  } catch {
    // Ignore unavailable storage.
  }
}

export function clearSessionProfile(): void {
  try {
    window.sessionStorage.removeItem(PROFILE_KEY);
  } catch {
    // Ignore unavailable storage.
  }
}
