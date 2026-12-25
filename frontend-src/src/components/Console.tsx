import { useEffect, useState } from "react";
import { AlertTriangle, Check, FileText, KeyRound, Lock, ShieldCheck, Sparkles } from "lucide-react";
import { ApiError, diagnoseStream, indexRepository } from "../lib/api";
import { clearHistory, loadHistory, saveHistory } from "../lib/history";
import { SAMPLE_REPO_PATH, SAMPLE_SCENARIOS, type SampleScenario } from "../lib/sample";
import { cn } from "../lib/cn";
import type {
  DiagnosisRequest,
  DiagnosisResponse,
  FailureCategory,
  HealthResponse,
  HistoryRecord,
  IndexRequest,
  StageEvent,
  StageTimings,
} from "../types";
import { CommandBar, type IndexState } from "./CommandBar";
import { HealthyCard } from "./HealthyCard";
import { LogPane } from "./LogPane";
import { PipelineStepper } from "./PipelineStepper";
import { ResultView, type GithubReportForm } from "./ResultView";
import { HistoryDrawer } from "./Sidebar";
import { Spinner } from "./ui";

interface UiError {
  message: string;
  code: string;
  requestId: string | null;
  status: number | null;
}

interface ConsoleProps {
  health: HealthResponse | null;
  healthState: "loading" | "online" | "offline";
  onRefreshHealth: () => void;
  onBack: () => void;
  preloadSample: boolean;
  authToken: string;
  onAuthTokenChange: (value: string) => void;
}

type ConsoleStep = "log" | "root" | "patch";

function ConsoleErrorBanner({
  error,
  onOpenSettings,
  onDismiss,
}: {
  error: UiError;
  onOpenSettings: () => void;
  onDismiss: () => void;
}) {
  return (
    <section className="animate-in fade-in slide-in-from-bottom-2 duration-300 rounded-xl border border-rose-500/35 bg-rose-500/[0.06] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" />
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-rose-100">Request failed</h3>
          <p className="mt-1 break-words text-xs leading-relaxed text-rose-100/75">{error.message}</p>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10px] text-rose-200/50">
            <span>code: {error.code}</span>
            {error.requestId ? <span>request: {error.requestId}</span> : null}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {error.status === 401 ? (
              <button
                type="button"
                onClick={onOpenSettings}
                className="inline-flex items-center gap-1.5 rounded-md border border-rose-400/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] font-medium text-rose-100 hover:bg-rose-500/20"
              >
                <KeyRound className="h-3.5 w-3.5" />
                Enter API token
              </button>
            ) : null}
            <button
              type="button"
              onClick={onDismiss}
              className="rounded-md border border-rose-400/25 bg-rose-400/10 px-2.5 py-1.5 text-[11px] text-rose-200 hover:bg-rose-400/20"
            >
              Dismiss
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

function toUiError(error: unknown): UiError {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      code: error.code,
      requestId: error.requestId,
      status: error.status,
    };
  }
  return {
    message: error instanceof Error ? error.message : "Unexpected error",
    code: "unexpected_error",
    requestId: null,
    status: null,
  };
}

function isHealthyResponse(data: DiagnosisResponse): boolean {
  return Boolean(
    data.healthy ||
      data.status === "healthy" ||
      data.command_result?.status === "passed" ||
      data.command_result?.exit_code === 0,
  );
}

function parseRepoSource(value: string): { githubUrl: string | null; localPath: string } {
  const trimmed = value.trim();
  if (!trimmed) {
    return { githubUrl: null, localPath: "" };
  }
  const isGithub = /^(?:https?:\/\/)?(?:www\.)?github\.com\/[^/\s]+\/[^/\s]+/i.test(trimmed);
  if (!isGithub) {
    return { githubUrl: null, localPath: trimmed };
  }
  return {
    githubUrl: /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`,
    localPath: ".",
  };
}

export function Console({
  health,
  healthState,
  onRefreshHealth,
  onBack,
  preloadSample,
  authToken,
  onAuthTokenChange,
}: ConsoleProps) {
  const initialScenario = preloadSample ? SAMPLE_SCENARIOS[0] : null;
  const [repoInput, setRepoInput] = useState(preloadSample ? SAMPLE_REPO_PATH : ".");
  const [rawLog, setRawLog] = useState(initialScenario?.log ?? "");
  const [stderr, setStderr] = useState("");
  const [showStderr, setShowStderr] = useState(false);
  const [fileName, setFileName] = useState(initialScenario?.fileName ?? "");
  const [fileSize, setFileSize] = useState(initialScenario?.log.length ?? 0);
  const [testCommand, setTestCommand] = useState("");
  const [verifyInSandbox, setVerifyInSandbox] = useState(false);
  const [verifyCommand, setVerifyCommand] = useState(preloadSample ? "pytest -q" : "");
  const [github, setGithub] = useState<GithubReportForm>({
    postComment: false,
    repository: "",
    prNumber: "",
    issueNumber: "",
  });
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<HistoryRecord[]>(() => loadHistory());
  const [historyFilter, setHistoryFilter] = useState<"all" | FailureCategory>("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeScenarioId, setActiveScenarioId] = useState<string | null>(
    initialScenario?.id ?? null,
  );
  const [activeStep, setActiveStep] = useState<ConsoleStep>("log");
  const [indexState, setIndexState] = useState<IndexState>({ status: "idle", message: "" });
  const [loading, setLoading] = useState(false);
  const [indexing, setIndexing] = useState(false);
  const [result, setResult] = useState<DiagnosisResponse | null>(null);
  const [stageEvent, setStageEvent] = useState<StageEvent | null>(null);
  const [stageTimings, setStageTimings] = useState<StageTimings>({});
  const [error, setError] = useState<UiError | null>(null);

  const applyScenario = (scenario: SampleScenario) => {
    setRepoInput(SAMPLE_REPO_PATH);
    setRawLog(scenario.log);
    setStderr("");
    setShowStderr(false);
    setFileName(scenario.fileName);
    setFileSize(scenario.log.length);
    setTestCommand("");
    setVerifyInSandbox(false);
    setVerifyCommand("pytest -q");
    setError(null);
    setResult(null);
    setSelectedId(null);
    setStageEvent(null);
    setStageTimings({});
    setActiveScenarioId(scenario.id);
    setActiveStep("log");
  };

  const quickLoadScenario = (id: SampleScenario["id"]) => {
    const scenario = SAMPLE_SCENARIOS.find((item) => item.id === id);
    if (scenario) {
      applyScenario(scenario);
    }
  };

  const resetWorkspace = () => {
    setRepoInput(".");
    setRawLog("");
    setStderr("");
    setShowStderr(false);
    setFileName("");
    setFileSize(0);
    setTestCommand("");
    setVerifyInSandbox(false);
    setVerifyCommand("");
    setError(null);
    setResult(null);
    setSelectedId(null);
    setStageEvent(null);
    setStageTimings({});
    setActiveScenarioId(null);
    setActiveStep("log");
  };

  const loadSample = () => {
    applyScenario(SAMPLE_SCENARIOS[0]);
  };

  useEffect(() => {
    if (preloadSample) {
      loadSample();
    } else {
      resetWorkspace();
    }
    // Console intentionally resets only when the landing entry mode changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preloadSample]);

  const fail = (message: string): null => {
    setError({ message, code: "validation_error", requestId: null, status: null });
    return null;
  };

  const buildPayload = (): DiagnosisRequest | null => {
    const source = parseRepoSource(repoInput);
    if (!source.githubUrl && !source.localPath) {
      return fail("Enter a local repository path or GitHub URL before diagnosing.");
    }

    const command = testCommand.trim();
    if (!rawLog.trim() && !command) {
      return fail("Paste or upload a failure log, or enter an auto-capture test command.");
    }
    if (command && /[\r\n]/.test(command)) {
      return fail("The auto-capture test command must be a single line.");
    }
    if (verifyInSandbox && !verifyCommand.trim()) {
      return fail("Enter a verification command to use Docker sandbox verification.");
    }
    if (verifyInSandbox && /[\r\n]/.test(verifyCommand)) {
      return fail("The verification command must be a single line.");
    }

    const payload: DiagnosisRequest = {
      raw_log: rawLog,
      repo_path: source.githubUrl ? "." : source.localPath,
      verify_in_sandbox: verifyInSandbox,
    };
    if (source.githubUrl) {
      payload.github_url = source.githubUrl;
    }
    if (rawLog.trim() && stderr.trim()) {
      payload.stderr = stderr;
    }
    if (!rawLog.trim() && command) {
      payload.test_command = command;
    }
    if (verifyInSandbox) {
      payload.verify_command = verifyCommand.trim();
    }

    if (github.postComment) {
      const repository = github.repository.trim();
      if (!repository) {
        return fail("Enter a GitHub repository in owner/name form to post a comment.");
      }
      const repoMatch = /^([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)$/.exec(repository);
      if (
        !repoMatch ||
        repoMatch[1] === "." ||
        repoMatch[1] === ".." ||
        repoMatch[2] === "." ||
        repoMatch[2] === ".."
      ) {
        return fail("GitHub repository must use owner/name form.");
      }
      const prRaw = github.prNumber.trim();
      const issueRaw = github.issueNumber.trim();
      if (!prRaw && !issueRaw) {
        return fail("Enter either a pull request number or an issue number for GitHub reporting.");
      }
      if (prRaw && issueRaw) {
        return fail("Specify only one of a pull request number or an issue number.");
      }
      const rawNumber = prRaw || issueRaw;
      if (!/^\d+$/.test(rawNumber) || Number(rawNumber) < 1) {
        return fail("GitHub PR and issue numbers must be positive whole numbers.");
      }
      payload.post_comment = true;
      payload.repository = repository;
      if (prRaw) {
        payload.pr_number = Number(prRaw);
      } else {
        payload.issue_number = Number(issueRaw);
      }
    }

    return payload;
  };

  const runDiagnosis = async () => {
    if (loading) {
      return;
    }
    const payload = buildPayload();
    if (!payload) {
      return;
    }

    setActiveStep("root");
    setLoading(true);
    setError(null);
    setResult(null);
    setSelectedId(null);
    setStageEvent(null);
    setStageTimings({});

    const requestStartedAt = performance.now();
    const observedStages: Array<{ stage: StageEvent["stage"]; elapsed_ms: number }> = [];

    try {
      const data = await diagnoseStream(payload, authToken, (event) => {
        observedStages.push({ stage: event.stage, elapsed_ms: event.elapsed_ms });
        setStageEvent(event);
      });
      const completedAt = Math.max(
        performance.now() - requestStartedAt,
        ...observedStages.map((item) => item.elapsed_ms),
      );
      const timings: StageTimings = {};
      observedStages.forEach((item, index) => {
        const nextElapsed = observedStages[index + 1]?.elapsed_ms;
        const endElapsed = nextElapsed ?? completedAt;
        timings[item.stage] = Math.max(
          0,
          Math.round((endElapsed - item.elapsed_ms) * 100) / 100,
        );
      });
      setStageTimings(timings);
      setResult(data);
      const repositoryLabel = data.repository || payload.github_url || payload.repo_path || ".";
      const record: HistoryRecord = {
        id: `${data.request_id || "req"}-${Date.now()}`,
        createdAt: data.created_at || new Date().toISOString(),
        repository: repositoryLabel,
        category: data.category,
        status: data.status,
        summary: data.summary,
        confidence: data.category_confidence,
        latencyMs: data.latency_ms,
        response: data,
        stageTimings: timings,
      };
      setHistory((previous) => {
        const next = [record, ...previous].slice(0, 8);
        saveHistory(next);
        return next;
      });
      setSelectedId(record.id);
      setHistoryFilter("all");
    } catch (caught) {
      const uiError = toUiError(caught);
      setError(uiError);
      if (uiError.status === 401) {
        setSettingsOpen(true);
      }
    } finally {
      setLoading(false);
      setStageEvent(null);
    }
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        void runDiagnosis();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const handleIndex = async () => {
    if (indexing || loading) {
      return;
    }
    const source = parseRepoSource(repoInput);
    if (!source.githubUrl && !source.localPath) {
      setIndexState({
        status: "error",
        message: "Enter a local repository path or GitHub URL before indexing.",
      });
      return;
    }

    const payload: IndexRequest = {
      repo_path: source.githubUrl ? "." : source.localPath,
      include_runbooks: true,
    };
    if (source.githubUrl) {
      payload.github_url = source.githubUrl;
    }

    setIndexing(true);
    setIndexState({
      status: "running",
      message: source.githubUrl
        ? "Cloning GitHub repository and indexing…"
        : "Indexing repository and refreshing retrieval context…",
    });
    try {
      const response = await indexRepository(payload, authToken);
      setIndexState({
        status: "success",
        message: `Indexed ${response.files_indexed} files into ${response.code_chunks} code chunks and ${response.runbook_chunks} runbook chunks in ${Number(response.duration_seconds || 0).toFixed(2)}s.`,
      });
    } catch (caught) {
      const uiError = toUiError(caught);
      setIndexState({ status: "error", message: uiError.message });
      if (uiError.status === 401) {
        setSettingsOpen(true);
      }
    } finally {
      setIndexing(false);
    }
  };

  const handleSelectHistory = (record: HistoryRecord) => {
    setResult(record.response);
    setStageEvent(null);
    setStageTimings(record.stageTimings ?? {});
    setSelectedId(record.id);
    setError(null);
    setLoading(false);
    setActiveStep("root");
    setHistoryOpen(false);
  };

  const handleClearHistory = () => {
    clearHistory();
    setHistory([]);
    setSelectedId(null);
  };

  const handleDismissError = () => {
    setError(null);
    if (activeStep === "root" && !result && !loading) {
      setActiveStep("log");
    }
  };

  const healthy = result ? isHealthyResponse(result) : false;
  const hasLog = rawLog.trim().length > 0 || testCommand.trim().length > 0;
  const healthDot =
    healthState === "online"
      ? "bg-emerald-400"
      : healthState === "loading"
        ? "bg-amber-400"
        : "bg-rose-400";
  const healthLabel =
    healthState === "online" ? "online" : healthState === "loading" ? "checking" : "offline";
  const healthTone =
    healthState === "online"
      ? "text-emerald-300/80"
      : healthState === "loading"
        ? "text-amber-300/80"
        : "text-rose-300/80";
  const secondaryAction =
    "inline-flex items-center justify-center rounded-full border border-[#262930] bg-[#16181D] px-3.5 py-1.5 text-xs font-medium text-zinc-300 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] transition-colors hover:border-zinc-500 hover:bg-[#22252C] hover:text-white";
  const primaryAction =
    "inline-flex items-center justify-center rounded-full border border-[#FAFAFA] bg-[#FAFAFA] px-3.5 py-1.5 text-xs font-semibold text-[#111215] shadow-[0_0_20px_rgba(255,255,255,0.10)] transition-colors hover:bg-zinc-200";
  const steps: Array<{
    id: ConsoleStep;
    label: string;
    icon: typeof FileText;
    enabled: boolean;
  }> = [
    { id: "log", label: "01. Failure Logs", icon: FileText, enabled: true },
    {
      id: "root",
      label: "02. Root Cause & Citations",
      icon: Sparkles,
      enabled: Boolean(result) || loading || Boolean(error),
    },
    {
      id: "patch",
      label: "03. Patch & Verification",
      icon: ShieldCheck,
      enabled: Boolean(result) && !loading,
    },
  ];

  const errorBanner = error ? (
    <ConsoleErrorBanner
      error={error}
      onOpenSettings={() => setSettingsOpen(true)}
      onDismiss={handleDismissError}
    />
  ) : null;

  const logPane = (
    <LogPane
      rawLog={rawLog}
      onRawLogChange={(value) => {
        setRawLog(value);
        setActiveScenarioId(null);
        setError(null);
      }}
      stderr={stderr}
      onStderrChange={setStderr}
      showStderr={showStderr}
      onShowStderrChange={setShowStderr}
      fileName={fileName}
      fileSize={fileSize}
      onFileLoaded={(name, size, text) => {
        setFileName(name);
        setFileSize(size);
        setRawLog(text);
        setActiveScenarioId(null);
        setError(null);
      }}
      onQuickLoadSample={quickLoadScenario}
      onClearLog={() => {
        setRawLog("");
        setFileName("");
        setFileSize(0);
        setActiveScenarioId(null);
      }}
      testCommand={testCommand}
      onTestCommandChange={setTestCommand}
      verifyInSandbox={verifyInSandbox}
      onVerifyInSandboxChange={setVerifyInSandbox}
      verifyCommand={verifyCommand}
      onVerifyCommandChange={setVerifyCommand}
      sandboxConfigured={health ? health.sandbox_enabled : null}
      activeScenarioId={activeScenarioId}
      errorBanner={errorBanner}
    />
  );

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[#111215] text-[#F8FAFC]">
      <CommandBar
        health={health}
        healthState={healthState}
        onRefreshHealth={onRefreshHealth}
        onBack={onBack}
        repoInput={repoInput}
        onRepoInputChange={(value) => {
          setRepoInput(value);
          setActiveScenarioId(null);
        }}
        onLoadSample={loadSample}
        onRun={() => void runDiagnosis()}
        loading={loading}
        historyCount={history.length}
        onOpenHistory={() => setHistoryOpen(true)}
        settingsOpen={settingsOpen}
        onSettingsOpenChange={setSettingsOpen}
        authToken={authToken}
        onAuthTokenChange={onAuthTokenChange}
        onIndex={() => void handleIndex()}
        indexing={indexing}
        indexState={indexState}
      />

      <div className="flex min-h-0 flex-1">
        <aside className="flex w-60 shrink-0 flex-col border-r border-[#262930] bg-[#16181D] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
          <div className="px-4 pb-3 pt-5">
            <p className="font-mono text-[11px] uppercase tracking-wider text-zinc-500">
              TRACEPILOT WORKSPACE
            </p>
            <nav aria-label="Workspace steps" className="mt-3 space-y-1">
              {steps.map((step) => {
                const Icon = step.icon;
                const active = activeStep === step.id;
                const done =
                  step.id === "log"
                    ? hasLog
                    : step.id === "root"
                      ? Boolean(result)
                      : Boolean(result) && !loading;
                const showSpinner = step.id === "root" && loading;
                return (
                  <button
                    key={step.id}
                    type="button"
                    onClick={() => {
                      if (step.enabled) {
                        setActiveStep(step.id);
                      }
                    }}
                    disabled={!step.enabled}
                    aria-current={active ? "step" : undefined}
                    className={cn(
                      "group relative flex w-full items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors",
                      active
                        ? "border-[#323640] bg-[#22252C] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]"
                        : step.enabled
                          ? "border-transparent text-zinc-400 hover:border-[#262930] hover:bg-[#22252C]/60 hover:text-zinc-100"
                          : "cursor-not-allowed border-transparent text-zinc-600",
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className={cn(
                        "absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full bg-emerald-500 transition-opacity",
                        active ? "opacity-100" : "opacity-0",
                      )}
                    />
                    <span
                      className={cn(
                        "grid h-7 w-7 shrink-0 place-items-center rounded-md border transition-colors",
                        active
                          ? "border-[#3A3F4A] bg-[#2A2E37] text-zinc-100"
                          : "border-[#262930] bg-[#0D0E11] text-zinc-500 group-hover:border-[#3A3F4A] group-hover:text-zinc-200",
                      )}
                    >
                      <Icon className="h-3.5 w-3.5" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-xs font-medium">{step.label}</span>
                    </span>
                    {step.id === "log" ? (
                      hasLog ? (
                        <span
                          className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400"
                          aria-hidden="true"
                        />
                      ) : null
                    ) : showSpinner ? (
                      <Spinner className="h-3.5 w-3.5 shrink-0 text-zinc-300" />
                    ) : done ? (
                      <Check className="h-3.5 w-3.5 shrink-0 text-emerald-400" aria-hidden="true" />
                    ) : !step.enabled ? (
                      <Lock className="h-3 w-3 shrink-0 text-zinc-700" aria-hidden="true" />
                    ) : null}
                  </button>
                );
              })}
            </nav>
          </div>

          <div className="mt-auto border-t border-[#262930] p-3.5">
            <button
              type="button"
              onClick={onRefreshHealth}
              title="Refresh /healthz status"
              className="w-full rounded-lg border border-[#262930] bg-[#0D0E11]/80 p-3 text-left shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] transition-colors hover:border-zinc-500"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-zinc-400">
                  <span className={cn("h-1.5 w-1.5 rounded-full", healthDot)} aria-hidden="true" />
                  /healthz
                </span>
                <span className={cn("font-mono text-[10px]", healthTone)}>{healthLabel}</span>
              </div>
              <div className="mt-2 flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[10px] text-zinc-500">
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  Docker sandbox
                </span>
                <span
                  className={cn(
                    "font-mono text-[10px]",
                    health
                      ? health.sandbox_enabled
                        ? "text-emerald-300/80"
                        : "text-zinc-500"
                      : "text-zinc-600",
                  )}
                >
                  {health ? (health.sandbox_enabled ? "enabled" : "disabled") : "—"}
                </span>
              </div>
            </button>
          </div>
        </aside>

        <main className="min-w-0 flex-1 overflow-y-auto">
          {activeStep === "log" ? logPane : null}

          {activeStep === "root" && loading ? (
            <section className="mx-auto w-full max-w-4xl p-6">
              <div className="mb-5">
                <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                  STAGE 02 · ROOT CAUSE &amp; CITATIONS
                </p>
                <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#FAFAFA]">
                  Investigating the failure
                </h1>
                <p className="mt-1.5 text-xs leading-relaxed text-[#8E8E93]">
                  Streaming live pipeline progress from clone and index through Hybrid RAG retrieval.
                </p>
              </div>
              <PipelineStepper stage={stageEvent?.stage ?? null} message={stageEvent?.message} />
            </section>
          ) : null}

          {activeStep === "root" && !loading && error ? (
            <section className="mx-auto w-full max-w-4xl p-6">
              <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                    STAGE 02 · ROOT CAUSE &amp; CITATIONS
                  </p>
                  <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#FAFAFA]">
                    Diagnosis failed
                  </h1>
                </div>
                <button
                  type="button"
                  onClick={() => setActiveStep("log")}
                  className={secondaryAction}
                >
                  {"← Edit Log"}
                </button>
              </div>
              {errorBanner}
              <p className="mt-4 text-[11px] leading-relaxed text-zinc-500">
                Fix the request and press <span className="text-zinc-200">Run Diagnosis</span> again
                {healthState === "offline" ? " — the TracePilot service looks unreachable." : "."}
              </p>
            </section>
          ) : null}

          {activeStep === "root" && !loading && !error && result ? (
            healthy ? (
              <section className="mx-auto w-full max-w-4xl space-y-5 p-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => setActiveStep("log")}
                    className={secondaryAction}
                  >
                    {"← Edit Log"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveStep("patch")}
                    className={primaryAction}
                  >
                    {"View Fix Patch →"}
                  </button>
                </div>
                <header>
                  <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                    STAGE 02 · ROOT CAUSE &amp; CITATIONS
                  </p>
                  <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#FAFAFA]">
                    All checks passed
                  </h1>
                </header>
                <HealthyCard key={selectedId ?? result.request_id} data={result} />
              </section>
            ) : (
              <ResultView
                key={selectedId ?? result.request_id}
                view="root"
                result={result}
                stageTimings={stageTimings}
                github={github}
                onGithubChange={setGithub}
                onRun={() => void runDiagnosis()}
                loading={loading}
                onEditLog={() => setActiveStep("log")}
                onViewPatch={() => setActiveStep("patch")}
                onViewRoot={() => setActiveStep("root")}
              />
            )
          ) : null}

          {activeStep === "patch" && !loading && result ? (
            healthy ? (
              <section className="mx-auto w-full max-w-5xl space-y-5 p-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => setActiveStep("root")}
                    className={secondaryAction}
                  >
                    {"← Root Cause & Citations"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveStep("log")}
                    className={secondaryAction}
                  >
                    {"Edit Log"}
                  </button>
                </div>
                <header>
                  <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                    STAGE 03 · PATCH &amp; VERIFICATION
                  </p>
                  <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#FAFAFA]">
                    No patch required
                  </h1>
                  <p className="mt-1.5 text-xs leading-relaxed text-[#8E8E93]">
                    All checks passed — there is no failing diff to generate or verify.
                  </p>
                </header>
                <HealthyCard key={selectedId ?? result.request_id} data={result} />
              </section>
            ) : (
              <ResultView
                key={selectedId ?? result.request_id}
                view="patch"
                result={result}
                stageTimings={stageTimings}
                github={github}
                onGithubChange={setGithub}
                onRun={() => void runDiagnosis()}
                loading={loading}
                onEditLog={() => setActiveStep("log")}
                onViewPatch={() => setActiveStep("patch")}
                onViewRoot={() => setActiveStep("root")}
              />
            )
          ) : null}
        </main>
      </div>

      <HistoryDrawer
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        history={history}
        filter={historyFilter}
        onFilterChange={setHistoryFilter}
        selectedId={selectedId}
        onSelect={handleSelectHistory}
        onClearHistory={handleClearHistory}
      />
    </div>
  );
}
