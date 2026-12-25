import { useEffect, useState } from "react";
import { Check, KeyRound, RefreshCw, Settings, X } from "lucide-react";
import type { HealthResponse } from "../types";
import { cn } from "../lib/cn";

interface SettingsPopoverProps {
  open: boolean;
  onClose: () => void;
  health: HealthResponse | null;
  healthState: "loading" | "online" | "offline";
  onRefreshHealth: () => void;
  token: string;
  onSave: (token: string) => void;
}

function ConfigRow({ label, ok }: { label: string; ok: boolean }) {
  return (
    <div className="flex items-center justify-between text-[11px]">
      <span className="text-[#8E8E93]">{label}</span>
      <span className={ok ? "text-emerald-300" : "text-zinc-500"}>{ok ? "configured" : "not set"}</span>
    </div>
  );
}

export function SettingsPopover({
  open,
  onClose,
  health,
  healthState,
  onRefreshHealth,
  token,
  onSave,
}: SettingsPopoverProps) {
  const [draft, setDraft] = useState(token);

  useEffect(() => {
    if (open) {
      setDraft(token);
    }
  }, [open, token]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  const statusDot =
    healthState === "online"
      ? "bg-emerald-400"
      : healthState === "loading"
        ? "bg-amber-400"
        : "bg-rose-400";
  const statusLabel =
    healthState === "online" ? "online" : healthState === "loading" ? "checking" : "offline";

  return (
    <>
      <button
        type="button"
        aria-label="Close settings popover"
        className="fixed inset-0 z-40 cursor-default"
        onClick={onClose}
      />
      <div className="scrollbar-thin absolute right-0 top-[calc(100%+8px)] z-50 max-h-[calc(100vh-5rem)] w-96 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-xl border border-[#262930] bg-[#16181D] p-4 shadow-2xl">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Settings className="h-4 w-4 text-zinc-400" />
            <h3 className="text-sm font-semibold text-[#FAFAFA]">Settings &amp; Status</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="rounded p-1 text-zinc-500 hover:bg-[#1C1E24] hover:text-zinc-200"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        <div className="space-y-3 border-b border-[#262930] pb-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs text-zinc-200">
              <span className={cn("h-1.5 w-1.5 rounded-full", statusDot)} aria-hidden="true" />
              API {statusLabel}
            </div>
            <button
              type="button"
              onClick={onRefreshHealth}
              title="Refresh service health"
              className="inline-flex items-center gap-1.5 rounded-md border border-[#262930] bg-[#1C1E24] px-2 py-1 text-[10px] text-zinc-400 transition-colors hover:border-zinc-500 hover:text-white"
            >
              <RefreshCw className="h-3 w-3" />
              Refresh
            </button>
          </div>

          {health ? (
            <>
              <p className="font-mono text-[10px] text-zinc-500">
                {health.app} · v{health.version}
              </p>
              <div className="space-y-1.5 rounded-lg border border-[#262930]/70 bg-[#0D0E11]/60 p-3">
                <ConfigRow label="LLM provider" ok={health.llm_configured} />
                <ConfigRow label="GitHub reporting" ok={health.github_configured} />
                <ConfigRow label="Docker sandbox" ok={health.sandbox_enabled} />
                <ConfigRow label="API bearer auth" ok={health.auth_enabled} />
              </div>
            </>
          ) : (
            <p className="text-[11px] text-zinc-500">Service details are not available yet.</p>
          )}
        </div>

        <div className="space-y-2.5 pt-4">
          <div className="flex items-center gap-2">
            <KeyRound className="h-3.5 w-3.5 text-zinc-400" />
            <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[#8E8E93]">
              API authentication
            </h4>
          </div>
          <label htmlFor="api-token" className="block text-[11px] font-medium text-[#8E8E93]">
            Bearer token
          </label>
          <input
            id="api-token"
            type="password"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Enter API token"
            autoComplete="off"
            spellCheck={false}
            className="w-full rounded-md border border-[#262930] bg-[#0D0E11] px-3 py-2 font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 transition-colors focus:border-zinc-500 focus:outline-none"
          />
          <p className="text-[11px] leading-relaxed text-zinc-500">
            Held in memory for this tab only. The UI never writes it to browser storage or cookies.
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                onSave(draft.trim());
                onClose();
              }}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-md border border-[#FAFAFA] bg-[#FAFAFA] px-3 py-2 text-xs font-medium text-[#111215] hover:bg-zinc-200"
            >
              <Check className="h-3.5 w-3.5" />
              Save token
            </button>
            <button
              type="button"
              onClick={() => {
                onSave("");
                setDraft("");
              }}
              className="rounded-md border border-[#262930] bg-[#1C1E24] px-3 py-2 text-xs text-zinc-300 hover:border-zinc-500"
            >
              Clear
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
