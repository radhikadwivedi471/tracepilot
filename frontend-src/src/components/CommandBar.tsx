import {
  ArrowLeft,
  GitBranch,
  HardDrive,
  History,
  Play,
  RefreshCw,
  Settings,
  Sparkles,
} from "lucide-react";
import type { HealthResponse } from "../types";
import { cn } from "../lib/cn";
import { Brand } from "./Brand";
import { SettingsPopover } from "./SettingsPopover";
import { Spinner } from "./ui";

export interface IndexState {
  status: "idle" | "running" | "success" | "error";
  message: string;
}

interface CommandBarProps {
  health: HealthResponse | null;
  healthState: "loading" | "online" | "offline";
  onRefreshHealth: () => void;
  onBack: () => void;
  repoInput: string;
  onRepoInputChange: (value: string) => void;
  onLoadSample: () => void;
  onRun: () => void;
  loading: boolean;
  historyCount: number;
  onOpenHistory: () => void;
  settingsOpen: boolean;
  onSettingsOpenChange: (open: boolean) => void;
  authToken: string;
  onAuthTokenChange: (value: string) => void;
  onIndex: () => void;
  indexing: boolean;
  indexState: IndexState;
}

export function CommandBar({
  health,
  healthState,
  onRefreshHealth,
  onBack,
  repoInput,
  onRepoInputChange,
  onLoadSample,
  onRun,
  loading,
  historyCount,
  onOpenHistory,
  settingsOpen,
  onSettingsOpenChange,
  authToken,
  onAuthTokenChange,
  onIndex,
  indexing,
  indexState,
}: CommandBarProps) {
  const looksLikeGithub = /github\.com/i.test(repoInput);
  const tokenSet = authToken.trim().length > 0;
  const indexDot =
    indexState.status === "success"
      ? "bg-emerald-400"
      : indexState.status === "error"
        ? "bg-rose-400"
        : indexState.status === "running"
          ? "bg-amber-400"
          : null;
  const subtleButton =
    "inline-flex h-9 items-center justify-center rounded-full border border-[#262930] bg-[#16181D]/80 text-zinc-400 transition-colors hover:border-zinc-500 hover:bg-[#22252C] hover:text-white";

  return (
    <header className="shrink-0 border-b border-[#262930] bg-[#111215]/90 backdrop-blur-xl">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2.5 sm:px-4">
        <button
          type="button"
          onClick={onBack}
          title="Back to Overview"
          aria-label="Back to Overview"
          className="inline-flex h-9 shrink-0 items-center gap-2 rounded-full px-2.5 text-zinc-300 transition-colors hover:bg-[#22252C] hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          <Brand size="sm" className="hidden md:flex" />
        </button>

        <div className="flex min-w-[220px] flex-1 basis-[260px] items-center gap-2 rounded-full border border-[#262930] bg-[#16181D]/80 pl-3 pr-1 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] transition-colors focus-within:border-zinc-500 focus-within:shadow-[0_0_0_3px_rgba(255,255,255,0.06)]">
          {looksLikeGithub ? (
            <GitBranch className="h-3.5 w-3.5 shrink-0 text-zinc-400" aria-hidden="true" />
          ) : (
            <HardDrive className="h-3.5 w-3.5 shrink-0 text-zinc-500" aria-hidden="true" />
          )}
          <input
            id="repo-input"
            type="text"
            value={repoInput}
            onChange={(event) => onRepoInputChange(event.target.value)}
            placeholder="Local path or GitHub URL"
            autoComplete="off"
            spellCheck={false}
            aria-label="Local repository path or GitHub URL"
            className="min-w-0 flex-1 bg-transparent py-2 font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 focus:outline-none"
          />
          <button
            type="button"
            id="index-button"
            onClick={onIndex}
            disabled={indexing || loading}
            title={indexState.message || "Index repository for retrieval"}
            className="relative inline-flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-full border border-[#262930] bg-[#0D0E11] px-3 text-[11px] font-medium text-zinc-200 transition-colors hover:border-zinc-500 hover:text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {indexing ? (
              <Spinner className="h-3 w-3" />
            ) : (
              <RefreshCw className="h-3 w-3" />
            )}
            {indexing ? "Indexing…" : "Index Repo"}
            {indexDot ? (
              <span
                className={cn("absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full", indexDot)}
                aria-hidden="true"
              />
            ) : null}
          </button>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          <button
            type="button"
            id="demo-button"
            onClick={onLoadSample}
            disabled={loading}
            title="Try 1-Click Sample Failure"
            aria-label="Try 1-Click Sample Failure"
            className={cn(subtleButton, "gap-1.5 px-3 text-xs font-medium text-zinc-200 disabled:opacity-50")}
          >
            <Sparkles className="h-3.5 w-3.5 text-zinc-400" />
            Sample
          </button>

          <button
            type="button"
            id="history-button"
            onClick={onOpenHistory}
            title="History"
            aria-label="Open session history"
            className={cn(subtleButton, "relative gap-1.5 px-3 text-xs font-medium")}
          >
            <History className="h-3.5 w-3.5" />
            History
            {historyCount > 0 ? (
              <span className="ml-0.5 rounded-full border border-[#323640] bg-[#22252C] px-1.5 py-0.5 font-mono text-[9px] font-semibold text-zinc-200">
                {historyCount}
              </span>
            ) : null}
          </button>

          <div className="relative">
            <button
              type="button"
              id="settings-button"
              onClick={() => onSettingsOpenChange(!settingsOpen)}
              aria-expanded={settingsOpen}
              title="Settings & Status"
              aria-label="Settings and status"
              className={cn(
                "relative inline-flex h-9 items-center justify-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
                settingsOpen
                  ? "border-[#323640] bg-[#22252C] text-white"
                  : "border-[#262930] bg-[#16181D]/80 text-zinc-400 hover:border-zinc-500 hover:bg-[#22252C] hover:text-white",
              )}
            >
              <Settings className="h-3.5 w-3.5" />
              Settings
              {tokenSet ? (
                <span
                  className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-emerald-400"
                  aria-hidden="true"
                />
              ) : null}
            </button>
            <SettingsPopover
              open={settingsOpen}
              onClose={() => onSettingsOpenChange(false)}
              health={health}
              healthState={healthState}
              onRefreshHealth={onRefreshHealth}
              token={authToken}
              onSave={onAuthTokenChange}
            />
          </div>

          <button
            type="button"
            id="analyze-button"
            onClick={onRun}
            disabled={loading}
            title="Run Diagnosis (Ctrl+Enter / Cmd+Enter)"
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-full border border-[#FAFAFA] bg-[#FAFAFA] px-4 text-xs font-semibold text-[#111215] transition-colors hover:bg-zinc-200 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading ? (
              <Spinner className="h-3.5 w-3.5 text-[#111215]" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            {loading ? "Diagnosing…" : "Run Diagnosis"}
          </button>
        </div>
      </div>

      {indexState.status !== "idle" ? (
        <p
          aria-live="polite"
          className={cn(
            "border-t border-[#262930]/70 px-4 py-1.5 font-mono text-[10px]",
            indexState.status === "success"
              ? "text-emerald-300/85"
              : indexState.status === "error"
                ? "text-rose-300/85"
                : "text-zinc-500",
          )}
        >
          {indexState.message}
        </p>
      ) : null}
    </header>
  );
}
