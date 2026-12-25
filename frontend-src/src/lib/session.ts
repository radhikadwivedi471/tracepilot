export type SessionKind = "member" | "guest";

export interface SessionProfile {
  displayName: string;
  kind: SessionKind;
}

export const GUEST_DISPLAY_NAME = "Guest";
