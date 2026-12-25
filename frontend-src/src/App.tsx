import { useCallback, useEffect, useState } from "react";
import { fetchHealth } from "./lib/api";
import {
  clearSessionProfile,
  loadSessionProfile,
  saveSessionProfile,
} from "./lib/history";
import { GUEST_DISPLAY_NAME, type SessionProfile } from "./lib/session";
import type { HealthResponse } from "./types";
import { Console } from "./components/Console";
import { Landing } from "./components/Landing";

type View = "landing" | "console";
type HealthState = "loading" | "online" | "offline";

function viewFromHash(): View {
  return window.location.hash.replace(/^#/, "") === "console" ? "console" : "landing";
}

export default function App() {
  const [view, setView] = useState<View>(viewFromHash);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthState, setHealthState] = useState<HealthState>("loading");
  const [preloadSample, setPreloadSample] = useState(false);
  const [session, setSession] = useState<SessionProfile | null>(() => loadSessionProfile());
  const [authToken, setAuthToken] = useState("");

  const refreshHealth = useCallback(async (showLoading = false) => {
    if (showLoading) {
      setHealthState("loading");
    }
    try {
      const next = await fetchHealth();
      setHealth(next);
      setHealthState("online");
    } catch {
      setHealthState("offline");
    }
  }, []);

  useEffect(() => {
    void refreshHealth(true);
    const timer = window.setInterval(() => {
      void refreshHealth(false);
    }, 30000);
    return () => window.clearInterval(timer);
  }, [refreshHealth]);

  useEffect(() => {
    const onHashChange = () => {
      const next = viewFromHash();
      setView(next);
      if (next === "landing") {
        setPreloadSample(false);
      }
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const openConsole = useCallback((sample: boolean) => {
    setPreloadSample(sample);
    setView("console");
    if (window.location.hash !== "#console") {
      window.location.hash = "console";
    }
  }, []);

  const backToOverview = useCallback(() => {
    setPreloadSample(false);
    setView("landing");
    if (window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, []);

  const handleSessionSubmit = useCallback((displayName: string) => {
    const profile: SessionProfile = { displayName, kind: "member" };
    saveSessionProfile(profile);
    setSession(profile);
    setAuthToken("");
  }, []);

  const handleGuestSession = useCallback(() => {
    const profile: SessionProfile = { displayName: GUEST_DISPLAY_NAME, kind: "guest" };
    saveSessionProfile(profile);
    setSession(profile);
    setAuthToken("");
  }, []);

  const handleSignOut = useCallback(() => {
    clearSessionProfile();
    setSession(null);
    setAuthToken("");
  }, []);

  if (view === "console") {
    return (
      <Console
        health={health}
        healthState={healthState}
        onRefreshHealth={() => void refreshHealth(true)}
        onBack={backToOverview}
        preloadSample={preloadSample}
        authToken={authToken}
        onAuthTokenChange={setAuthToken}
      />
    );
  }

  return (
    <Landing
      health={health}
      healthState={healthState}
      onLaunch={() => openConsole(false)}
      onTrySample={() => openConsole(true)}
      onRefreshHealth={() => void refreshHealth(true)}
      session={session}
      onSessionSubmit={handleSessionSubmit}
      onGuestSession={handleGuestSession}
      onSignOut={handleSignOut}
    />
  );
}
