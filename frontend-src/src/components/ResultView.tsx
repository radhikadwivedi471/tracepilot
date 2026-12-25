import { useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  CircleAlert,
  Code2,
  Copy,
  ExternalLink,
  FileCode2,
  GitBranch,
  ListChecks,
  Send,
  ShieldCheck,
  Terminal,
  Timer,
} from "lucide-react";
import type { DiagnosisResponse, StageTimings } from "../types";
import {
  SANDBOX_LABELS,
  SANDBOX_STYLES,
  categoryLabel,
  categoryStyle,
  formatDate,
  formatDurationSeconds,
  formatElapsed,
  formatLatency,
  formatPercent,
  safeHttpUrl,
} from "../lib/format";
import { cn } from "../lib/cn";
import { Citations } from "./Citations";
import { DiffView } from "./DiffView";
import { MarkdownReport } from "./MarkdownReport";
import { Spinner, Switch } from "./ui";

export interface GithubReportForm {
  postComment: boolean;
  repository: string;
  prNumber: string;
  issueNumber: string;
}

interface ResultViewProps {
  view: "root" | "patch";
  result: DiagnosisResponse;
  stageTimings?: StageTimings;
  github: GithubReportForm;
  onGithubChange: (next: GithubReportForm) => void;
  onRun: () => void;
  loading: boolean;
  onEditLog: () => void;
  onViewPatch: () => void;
  onViewRoot: () => void;
}

type ResultTab = "diff" | "remediation" | "report" | "github" | "raw";

const TABS: { id: ResultTab; label: string; icon: typeof Code2 }[] = [
  { id: "diff", label: "Unified Diff", icon: Code2 },
  { id: "remediation", label: "Remediation & Report", icon: ListChecks },
  { id: "report", label: "Markdown Report", icon: BookOpen },
  { id: "github", label: "GitHub", icon: GitBranch },
  { id: "raw", label: "Raw JSON", icon: Terminal },
];

function ResultBadges({ result }: { result: DiagnosisResponse }) {
  const sandboxStatus = result.verification?.status ?? "skipped";
  return (
    <>
      <span
        id="category-badge"
        className={cn(
          "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold",
          categoryStyle(result.category),
        )}
      >
        <span className="h-1.5 w-1.5 rounded-full bg-current opacity-80" aria-hidden="true" />
        {categoryLabel(result.category)}
      </span>
      <span
        id="category-confidence-pill"
        className="rounded-full border border-[#323640] bg-[#22252C] px-2.5 py-1 font-mono text-[10px] text-zinc-200"
      >
        Confidence {formatPercent(result.category_confidence)}
      </span>
      <span
        id="root-confidence-pill"
        className="rounded-full border border-[#262930] bg-[#0D0E11] px-2.5 py-1 font-mono text-[10px] text-zinc-400"
      >
        Root {formatPercent(result.root_cause_confidence)}
      </span>
      <span
        id="sandbox-badge"
        title={result.verification?.reason ?? "Docker sandbox verification status"}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[10px] font-semibold tracking-wider",
          SANDBOX_STYLES[sandboxStatus],
        )}
      >
        <ShieldCheck className="h-3.5 w-3.5" />
        {SANDBOX_LABELS[sandboxStatus]}
      </span>
    </>
  );
}

function ResultMeta({ result }: { result: DiagnosisResponse }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10px] text-zinc-500">
      <span>request {result.request_id || "unknown"}</span>
      <span className="text-zinc-700">·</span>
      <span>{formatDate(result.created_at)}</span>
      {result.model ? (
        <>
          <span className="text-zinc-700">·</span>
          <span>{result.model}</span>
        </>
      ) : null}
      <span className="text-zinc-700">·</span>
      <span className="inline-flex items-center gap-1">
        <Timer className="h-3 w-3" />
        {formatLatency(result.latency_ms)}
      </span>
    </div>
  );
}

function StageLatencyBreakdown({ stageTimings }: { stageTimings?: StageTimings }) {
  const stageLatency = [
    {
      key: "index",
      label: "Index",
      ms: (stageTimings?.cloning ?? 0) + (stageTimings?.indexing ?? 0),
      swatch: "bg-zinc-500",
      bar: "bg-zinc-500/70",
    },
    {
      key: "rag",
      label: "RAG",
      ms: stageTimings?.retrieving ?? 0,
      swatch: "bg-zinc-400",
      bar: "bg-zinc-400/70",
    },
    {
      key: "llm",
      label: "LLM",
      ms: stageTimings?.analyzing ?? 0,
      swatch: "bg-amber-400",
      bar: "bg-amber-400/70",
    },
    {
      key: "verify",
      label: "Verify",
      ms: stageTimings?.verifying ?? 0,
      swatch: "bg-emerald-400",
      bar: "bg-emerald-400/70",
    },
    {
      key: "report",
      label: "Report",
      ms: stageTimings?.reporting ?? 0,
      swatch: "bg-amber-300",
      bar: "bg-amber-300/70",
    },
  ].filter((item) => item.ms > 0);

  const total = stageLatency.reduce((sum, item) => sum + item.ms, 0);
  if (stageLatency.length === 0 || total === 0) {
    return null;
  }

  return (
    <div
      id="stage-latency-breakdown"
      aria-label="Stage latency breakdown"
      className="mt-3 rounded-lg border border-[#262930]/70 bg-[#0D0E11]/70 px-3 py-2"
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[10px] text-[#8E8E93]">
        <span className="inline-flex items-center gap-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-300/80">
          <Timer className="h-3 w-3 text-amber-300" />
          Stage latency
        </span>
        {stageLatency.map((item, index) => (
          <span key={item.key} className="inline-flex items-center gap-1.5">
            {index > 0 ? (
              <span className="text-zinc-700" aria-hidden="true">
                ·
              </span>
            ) : null}
            <span className={cn("h-1.5 w-1.5 rounded-full", item.swatch)} aria-hidden="true" />
            <span>
              {item.label} <span className="text-zinc-200">{formatElapsed(item.ms)}</span>
            </span>
          </span>
        ))}
      </div>
      <div className="mt-1.5 flex h-1 overflow-hidden rounded-full bg-[#262930]" aria-hidden="true">
        {stageLatency.map((item) => (
          <span
            key={item.key}
            className={cn("h-full", item.bar)}
            style={{ width: `${(item.ms / total) * 100}%` }}
          />
        ))}
      </div>
    </div>
  );
}

function AffectedFilesSection({ result }: { result: DiagnosisResponse }) {
  const affectedFiles = Array.isArray(result.affected_files) ? result.affected_files : [];
  if (affectedFiles.length === 0) {
    return null;
  }
  return (
    <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
          Affected files
        </h3>
        <span className="rounded border border-[#323640] bg-[#22252C] px-1.5 py-0.5 font-mono text-[10px] text-zinc-200">
          {affectedFiles.length}
        </span>
      </div>
      <ul className="space-y-2">
        {affectedFiles.map((file, index) => (
          <li
            key={`${file.path}-${index}`}
            className="rounded-lg border border-[#262930]/70 bg-[#0D0E11] p-3"
          >
            <div className="flex items-center gap-2">
              <FileCode2 className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
              <span className="truncate font-mono text-[11px] text-zinc-200">{file.path}</span>
              <span className="ml-auto shrink-0 font-mono text-[10px] text-zinc-500">
                {file.lines.length > 0 ? `L${file.lines.slice(0, 6).join(", L")}` : ""}
              </span>
            </div>
            {file.reason ? (
              <p className="mt-1.5 text-[11px] leading-relaxed text-[#8E8E93]">{file.reason}</p>
            ) : null}
            {file.symbols.length > 0 ? (
              <div className="mt-2 flex flex-wrap gap-1">
                {file.symbols.map((symbol) => (
                  <span
                    key={symbol}
                    className="rounded border border-[#262930] bg-[#0D0E11] px-1.5 py-0.5 font-mono text-[10px] text-[#8E8E93]"
                  >
                    {symbol}
                  </span>
                ))}
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ResultView({
  view,
  result,
  stageTimings,
  github,
  onGithubChange,
  onRun,
  loading,
  onEditLog,
  onViewPatch,
  onViewRoot,
}: ResultViewProps) {
  const [activeTab, setActiveTab] = useState<ResultTab>("diff");
  const [copyReportState, setCopyReportState] = useState<"idle" | "copied" | "failed">("idle");

  const commentUrl = safeHttpUrl(result.comment_url);
  const reportText = result.report_markdown ?? "";
  const references = Array.isArray(result.references) ? result.references : [];
  const remediationSteps = Array.isArray(result.remediation_steps) ? result.remediation_steps : [];
  const warnings = Array.isArray(result.warnings) ? result.warnings : [];

  const copyReport = async () => {
    if (!reportText) {
      return;
    }
    try {
      await navigator.clipboard.writeText(reportText);
      setCopyReportState("copied");
      window.setTimeout(() => setCopyReportState("idle"), 1600);
    } catch {
      setCopyReportState("failed");
      window.setTimeout(() => setCopyReportState("idle"), 2000);
    }
  };

  const topBarButton =
    "inline-flex items-center justify-center rounded-full border border-[#262930] bg-[#16181D] px-3.5 py-1.5 text-xs font-medium text-zinc-300 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] transition-colors hover:border-zinc-500 hover:bg-[#22252C] hover:text-white";
  const topBarPrimary =
    "inline-flex items-center justify-center rounded-full border border-[#FAFAFA] bg-[#FAFAFA] px-3.5 py-1.5 text-xs font-semibold text-[#111215] shadow-[0_0_20px_rgba(255,255,255,0.10)] transition-colors hover:bg-zinc-200";

  if (view === "root") {
    return (
      <div
        id="diagnosis-content"
        className="animate-in fade-in slide-in-from-bottom-2 duration-300 mx-auto w-full max-w-4xl space-y-5 p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button type="button" onClick={onEditLog} className={topBarButton}>
            {"← Edit Log"}
          </button>
          <button type="button" onClick={onViewPatch} className={topBarPrimary}>
            {"View Fix Patch →"}
          </button>
        </div>

        <header>
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
            STAGE 02 · ROOT CAUSE &amp; CITATIONS
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#FAFAFA]">
            Root cause &amp; citations
          </h1>
        </header>

        <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
          <div className="flex flex-wrap items-center gap-2">
            <ResultBadges result={result} />
          </div>

          <p className="mt-4 text-base font-medium leading-relaxed text-[#FAFAFA]">
            {result.summary}
          </p>
          <p className="mt-2 text-sm leading-relaxed text-[#8E8E93]">{result.root_cause}</p>
          {result.explanation ? (
            <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-[#8E8E93]">
              {result.explanation}
            </p>
          ) : null}

          <div className="mt-3">
            <ResultMeta result={result} />
          </div>

          <StageLatencyBreakdown stageTimings={stageTimings} />

          {warnings.length > 0 ? (
            <div className="mt-3 space-y-1 rounded-lg border border-amber-500/25 bg-amber-500/[0.05] px-3 py-2 text-[11px] leading-relaxed text-amber-100/80">
              <div className="flex items-center gap-1.5 font-medium text-amber-200">
                <AlertTriangle className="h-3.5 w-3.5" />
                Warnings
              </div>
              {warnings.map((warning, index) => (
                <p key={index}>• {warning}</p>
              ))}
            </div>
          ) : null}
        </section>

        <AffectedFilesSection result={result} />
        <Citations references={references} />
      </div>
    );
  }

  return (
    <div
      id="diagnosis-content"
      className="animate-in fade-in slide-in-from-bottom-2 duration-300 mx-auto w-full max-w-5xl space-y-5 p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={onViewRoot} className={topBarButton}>
          {"← Root Cause & Citations"}
        </button>
        <button type="button" onClick={onEditLog} className={topBarButton}>
          {"Edit Log"}
        </button>
      </div>

      <header>
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
          STAGE 03 · PATCH &amp; VERIFICATION
        </p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#FAFAFA]">
          Patch &amp; verification
        </h1>
      </header>

      <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
        <div className="flex flex-wrap items-center gap-2">
          <ResultBadges result={result} />
        </div>
        <p className="mt-3 text-sm leading-relaxed text-[#FAFAFA]">{result.summary}</p>
        <div className="mt-2">
          <ResultMeta result={result} />
        </div>
        <StageLatencyBreakdown stageTimings={stageTimings} />
      </section>

      <div>
        <div className="mb-4 flex items-center gap-1 overflow-x-auto border-b border-[#262930]">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                aria-pressed={active}
                className={cn(
                  "inline-flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium transition-colors",
                  active
                    ? "border-zinc-200 text-white"
                    : "border-transparent text-zinc-500 hover:text-zinc-200",
                )}
              >
                <Icon className={cn("h-3.5 w-3.5", active && "text-zinc-200")} />
                {tab.label}
              </button>
            );
          })}
        </div>

        {activeTab === "diff" ? <DiffView patch={result.patch} /> : null}

        {activeTab === "remediation" ? (
          <div className="animate-in fade-in slide-in-from-bottom-2 duration-300 space-y-5">
            <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
              <h3 className="text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
                Root cause
              </h3>
              <p className="mt-2 text-sm font-medium leading-relaxed text-[#FAFAFA]">
                {result.root_cause || "—"}
              </p>
              <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-[#8E8E93]">
                {result.explanation || "No additional explanation was returned."}
              </p>
            </section>

            <AffectedFilesSection result={result} />

            <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
              <h3 className="text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
                Remediation steps
              </h3>
              {remediationSteps.length === 0 ? (
                <p className="mt-2 text-xs text-zinc-500">No remediation steps were returned.</p>
              ) : (
                <ol className="mt-3 space-y-2.5">
                  {remediationSteps.map((step, index) => (
                    <li key={index} className="flex gap-3">
                      <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full border border-[#323640] bg-[#22252C] font-mono text-[10px] font-semibold text-zinc-200">
                        {index + 1}
                      </span>
                      <p className="text-xs leading-relaxed text-zinc-300">{step}</p>
                    </li>
                  ))}
                </ol>
              )}
            </section>

            {result.verification ? (
              <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-300/80" />
                    Sandbox verification
                  </h3>
                  <span
                    className={cn(
                      "rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold",
                      SANDBOX_STYLES[result.verification.status],
                    )}
                  >
                    {SANDBOX_LABELS[result.verification.status]}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 font-mono text-[10px] text-[#8E8E93] sm:grid-cols-4">
                  <span>exit: {result.verification.exit_code ?? "—"}</span>
                  <span>container: {result.verification.container_exit_code ?? "—"}</span>
                  <span>duration: {formatDurationSeconds(result.verification.duration_seconds)}</span>
                  <span>timed out: {result.verification.timed_out ? "yes" : "no"}</span>
                </div>
                {result.verification.reason ? (
                  <p className="mt-2 text-[11px] leading-relaxed text-[#8E8E93]">
                    {result.verification.reason}
                  </p>
                ) : null}
                {result.verification.command ? (
                  <p className="mt-2 font-mono text-[11px] text-zinc-300">
                    $ {result.verification.command}
                  </p>
                ) : null}
                {result.verification.stdout ? (
                  <details className="mt-2 rounded-lg border border-[#262930] bg-[#0D0E11]/60">
                    <summary className="cursor-pointer px-3 py-2 text-[11px] text-zinc-300">stdout</summary>
                    <pre className="scrollbar-thin max-h-48 overflow-auto border-t border-[#262930] p-3 font-mono text-[11px] text-[#8E8E93]">
                      {result.verification.stdout}
                    </pre>
                  </details>
                ) : null}
                {result.verification.stderr ? (
                  <details className="mt-2 rounded-lg border border-[#262930] bg-[#0D0E11]/60">
                    <summary className="cursor-pointer px-3 py-2 text-[11px] text-zinc-300">stderr</summary>
                    <pre className="scrollbar-thin max-h-48 overflow-auto border-t border-[#262930] p-3 font-mono text-[11px] text-amber-200/75">
                      {result.verification.stderr}
                    </pre>
                  </details>
                ) : null}
              </section>
            ) : null}
          </div>
        ) : null}

        {activeTab === "report" ? (
          <section className="animate-in fade-in slide-in-from-bottom-2 duration-300 rounded-xl border border-[#262930] bg-[#16181D] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
            <div className="flex items-center justify-between gap-2 border-b border-[#262930] px-5 py-3">
              <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
                <BookOpen className="h-3.5 w-3.5 text-zinc-400" />
                Markdown report
              </h3>
              <button
                type="button"
                onClick={() => void copyReport()}
                disabled={!reportText}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#262930] bg-[#0D0E11] px-2.5 py-1.5 text-[11px] text-zinc-300 transition-colors hover:border-zinc-500 hover:text-white disabled:opacity-50"
              >
                {copyReportState === "copied" ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-300" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
                {copyReportState === "copied"
                  ? "Copied"
                  : copyReportState === "failed"
                    ? "Copy failed"
                    : "Copy Markdown"}
              </button>
            </div>
            <div id="report-markdown" className="scrollbar-thin max-h-[680px] overflow-auto p-5">
              {reportText ? (
                <MarkdownReport markdown={reportText} />
              ) : (
                <p className="text-xs text-zinc-500">No Markdown report was generated.</p>
              )}
            </div>
          </section>
        ) : null}

        {activeTab === "github" ? (
          <div className="animate-in fade-in slide-in-from-bottom-2 duration-300 space-y-5">
            {result.comment_posted || commentUrl ? (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/[0.07] px-3 py-2 text-xs text-emerald-200">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>
                  {result.comment_posted ? "GitHub comment posted." : "GitHub report available."}
                </span>
                {commentUrl ? (
                  <a
                    href={commentUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="ml-auto inline-flex items-center gap-1 font-medium text-emerald-100 underline underline-offset-2"
                  >
                    Open comment
                    <ExternalLink className="h-3 w-3" />
                  </a>
                ) : null}
              </div>
            ) : null}

            <section className="rounded-xl border border-[#262930] bg-[#16181D] p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
              <div className="mb-3 flex items-center gap-2">
                <GitBranch className="h-4 w-4 text-zinc-400" />
                <h3 className="text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
                  GitHub PR / Issue comment
                </h3>
              </div>
              <Switch
                id="post-comment"
                checked={github.postComment}
                onChange={(checked) => onGithubChange({ ...github, postComment: checked })}
                label="Post the report to a GitHub PR or issue on the next run"
              />
              {github.postComment ? (
                <div className="mt-4 space-y-3">
                  <div>
                    <label htmlFor="repository-input" className="mb-1 block text-[11px] text-[#8E8E93]">
                      Repository <span className="text-zinc-600">owner/name</span>
                    </label>
                    <input
                      id="repository-input"
                      type="text"
                      value={github.repository}
                      onChange={(event) => onGithubChange({ ...github, repository: event.target.value })}
                      placeholder="octocat/example-repo"
                      autoComplete="off"
                      spellCheck={false}
                      className="w-full rounded-md border border-[#262930] bg-[#0D0E11] px-3 py-2 font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 transition-colors focus:border-zinc-500 focus:outline-none"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="pr-input" className="mb-1 block text-[11px] text-[#8E8E93]">
                        Pull request number
                      </label>
                      <input
                        id="pr-input"
                        type="number"
                        min={1}
                        step={1}
                        inputMode="numeric"
                        value={github.prNumber}
                        onChange={(event) => onGithubChange({ ...github, prNumber: event.target.value })}
                        placeholder="e.g. 42"
                        className="w-full rounded-md border border-[#262930] bg-[#0D0E11] px-3 py-2 font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 transition-colors focus:border-zinc-500 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="issue-input" className="mb-1 block text-[11px] text-[#8E8E93]">
                        Issue number
                      </label>
                      <input
                        id="issue-input"
                        type="number"
                        min={1}
                        step={1}
                        inputMode="numeric"
                        value={github.issueNumber}
                        onChange={(event) => onGithubChange({ ...github, issueNumber: event.target.value })}
                        placeholder="e.g. 17"
                        className="w-full rounded-md border border-[#262930] bg-[#0D0E11] px-3 py-2 font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 transition-colors focus:border-zinc-500 focus:outline-none"
                      />
                    </div>
                  </div>
                  <p className="text-[11px] leading-relaxed text-zinc-500">
                    GitHub reporting happens inside the diagnosis request. Provide exactly one PR or issue
                    number, then run diagnosis to post the generated report.
                  </p>
                  {!commentUrl && !result.comment_posted ? (
                    <p className="flex items-center gap-1.5 text-[11px] text-zinc-500">
                      <CircleAlert className="h-3.5 w-3.5" />
                      This result was generated before GitHub posting was enabled. Use “Run Diagnosis &amp;
                      Post Comment”.
                    </p>
                  ) : null}
                  <button
                    type="button"
                    onClick={onRun}
                    disabled={loading}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#FAFAFA] bg-[#FAFAFA] px-3 py-1.5 text-xs font-medium text-[#111215] hover:bg-zinc-200 disabled:opacity-50"
                  >
                    {loading ? <Spinner className="h-3.5 w-3.5" /> : <Send className="h-3.5 w-3.5" />}
                    Run Diagnosis &amp; Post Comment
                  </button>
                </div>
              ) : (
                <p className="mt-2 text-[11px] leading-relaxed text-zinc-500">
                  Disabled. Enable to attach the generated Markdown report to a PR or issue.
                </p>
              )}
            </section>
          </div>
        ) : null}

        {activeTab === "raw" ? (
          <section className="animate-in fade-in slide-in-from-bottom-2 duration-300 rounded-xl border border-[#262930] bg-[#16181D] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
            <div className="border-b border-[#262930] px-5 py-3">
              <h3 className="text-xs font-semibold uppercase tracking-[0.12em] text-zinc-300">
                Raw API response
              </h3>
            </div>
            <pre className="scrollbar-thin max-h-[680px] overflow-auto p-5 font-mono text-[10px] leading-relaxed text-[#8E8E93]">
              {JSON.stringify(result, null, 2)}
            </pre>
          </section>
        ) : null}
      </div>
    </div>
  );
}
