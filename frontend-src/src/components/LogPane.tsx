import { useMemo, useRef, useState } from "react";
import type { ChangeEvent, ReactNode, UIEvent } from "react";
import {
  ChevronDown,
  Eye,
  EyeOff,
  FileCode2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
} from "lucide-react";
import { cn } from "../lib/cn";
import { formatBytes } from "../lib/format";
import type { SampleScenario } from "../lib/sample";
import { Switch } from "./ui";

const QUICK_LOADS: Array<{ id: SampleScenario["id"]; label: string; dot: string }> = [
  { id: "cuda-oom", label: "CUDA OOM", dot: "bg-rose-400" },
  { id: "shape-mismatch", label: "Shape Mismatch", dot: "bg-amber-400" },
  { id: "config-import", label: "Import Error", dot: "bg-emerald-400" },
];

const TOKEN_RE =
  /(File "[^"]+"|[\w./\\-]+\.(?:py|pyi|tsx?|jsx?|json|ya?ml|toml|md|txt|log|cpp|cc|h):\d+(?::\d+)?|\b(?:[A-Z][A-Za-z0-9_]*(?:Error|Exception)|FAILED|ERROR|Fatal|Traceback|OutOfMemoryError)\b)/g;

function isErrorLine(line: string): boolean {
  return /\b(?:Error|Exception|FAILED|ERROR|Fatal|Traceback|OutOfMemoryError)\b/.test(line);
}

function isSeparatorLine(line: string): boolean {
  return /^[=\-_]{3,}/.test(line.trim());
}

function isFrameLine(line: string): boolean {
  return /^\s*(?:File "|at\s+|[\w./\\-]+\.\w+:\d+)/.test(line);
}

function highlightLine(line: string, index: number): ReactNode {
  const baseClass = isSeparatorLine(line)
    ? "text-zinc-600"
    : isErrorLine(line)
      ? "text-rose-200"
      : isFrameLine(line)
        ? "text-zinc-300"
        : "text-zinc-300";

  if (line === "") {
    return (
      <div key={index} className="h-6">
        {" "}
      </div>
    );
  }

  const tokens: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  TOKEN_RE.lastIndex = 0;
  while ((match = TOKEN_RE.exec(line)) !== null) {
    if (match.index > lastIndex) {
      tokens.push(line.slice(lastIndex, match.index));
    }
    const token = match[0];
    const isPath = token.startsWith("File ") || /:\d+/.test(token);
    tokens.push(
      <span
        key={`${match.index}-${token.length}`}
        className={isPath ? "text-amber-200" : "font-semibold text-rose-300"}
      >
        {token}
      </span>,
    );
    lastIndex = match.index + token.length;
  }
  if (lastIndex < line.length) {
    tokens.push(line.slice(lastIndex));
  }

  return (
    <div key={index} className={cn("h-6 whitespace-pre", baseClass)}>
      {tokens.length > 0 ? tokens : " "}
    </div>
  );
}

interface LogEditorProps {
  value: string;
  onChange: (value: string) => void;
}

function LogEditor({ value, onChange }: LogEditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const preRef = useRef<HTMLPreElement>(null);
  const gutterRef = useRef<HTMLDivElement>(null);
  const lines = useMemo(() => value.split("\n"), [value]);
  const highlighted = useMemo(() => lines.map((line, index) => highlightLine(line, index)), [lines]);

  const syncScroll = (event: UIEvent<HTMLTextAreaElement>) => {
    const target = event.currentTarget;
    if (preRef.current) {
      preRef.current.scrollTop = target.scrollTop;
      preRef.current.scrollLeft = target.scrollLeft;
    }
    if (gutterRef.current) {
      gutterRef.current.scrollTop = target.scrollTop;
    }
  };

  return (
    <div className="relative flex min-h-0 flex-1 overflow-hidden">
      <div
        ref={gutterRef}
        aria-hidden="true"
        className="w-11 shrink-0 select-none overflow-hidden border-r border-[#262930]/70 bg-[#0D0E11] py-3 pr-2.5 text-right font-mono text-[11px] leading-6 text-zinc-600"
      >
        {lines.map((_, index) => (
          <div key={index} className="h-6">
            {index + 1}
          </div>
        ))}
      </div>
      <div className="relative min-w-0 flex-1">
        <pre
          ref={preRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 select-none overflow-hidden whitespace-pre p-3 font-mono text-[13px] leading-6"
        >
          {highlighted}
        </pre>
        <textarea
          ref={textareaRef}
          id="log-input"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onScroll={syncScroll}
          wrap="off"
          spellCheck={false}
          placeholder="Paste a failure log, or let auto-capture run…"
          aria-label="Failure log"
          className="scrollbar-thin absolute inset-0 h-full w-full resize-none whitespace-pre bg-transparent p-3 font-mono text-[13px] leading-6 text-transparent caret-[#FAFAFA] placeholder:text-zinc-600 focus:outline-none"
        />
      </div>
    </div>
  );
}

interface LogPaneProps {
  rawLog: string;
  onRawLogChange: (value: string) => void;
  stderr: string;
  onStderrChange: (value: string) => void;
  showStderr: boolean;
  onShowStderrChange: (value: boolean) => void;
  fileName: string;
  fileSize: number;
  onFileLoaded: (name: string, size: number, text: string) => void;
  onQuickLoadSample: (id: SampleScenario["id"]) => void;
  onClearLog: () => void;
  testCommand: string;
  onTestCommandChange: (value: string) => void;
  verifyInSandbox: boolean;
  onVerifyInSandboxChange: (value: boolean) => void;
  verifyCommand: string;
  onVerifyCommandChange: (value: string) => void;
  sandboxConfigured: boolean | null;
  activeScenarioId?: string | null;
  errorBanner?: ReactNode;
}

export function LogPane({
  rawLog,
  onRawLogChange,
  stderr,
  onStderrChange,
  showStderr,
  onShowStderrChange,
  fileName,
  fileSize,
  onFileLoaded,
  onQuickLoadSample,
  onClearLog,
  testCommand,
  onTestCommandChange,
  verifyInSandbox,
  onVerifyInSandboxChange,
  verifyCommand,
  onVerifyCommandChange,
  sandboxConfigured,
  activeScenarioId = null,
  errorBanner = null,
}: LogPaneProps) {
  const [uploadError, setUploadError] = useState("");
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) {
      return;
    }
    try {
      const text = await file.text();
      setUploadError("");
      onFileLoaded(file.name, file.size, text);
    } catch {
      setUploadError("Could not read that file. Choose a plain-text .log or .txt file.");
    }
  };

  const modeHint = rawLog.trim()
    ? "Pasted log will be diagnosed · test command skipped"
    : testCommand.trim()
      ? "failure.log is empty · test command will auto-run"
      : "Paste a log or enter a test command";

  return (
    <section className="mx-auto max-w-4xl p-6" aria-label="1. Failure Logs">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
            STAGE 01 · FAILURE LOGS
          </p>
          <span className="hidden h-4 w-px bg-[#262930] sm:block" aria-hidden="true" />

          <div
            role="group"
            aria-label="Quick-fill sample failures"
            className="flex flex-wrap items-center gap-2"
          >
            <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-zinc-500">
              <Sparkles className="h-3 w-3 text-zinc-500" aria-hidden="true" />
              QUICK FILL
            </span>
            {QUICK_LOADS.map((item) => {
              const active = activeScenarioId === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setUploadError("");
                    onQuickLoadSample(item.id);
                  }}
                  aria-pressed={active}
                  title={`Quick-fill ${item.label} sample failure`}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-[10px] transition-colors",
                    active
                      ? "border-[#323640] bg-[#22252C] text-white"
                      : "border-[#262930] bg-[#1C1E24] text-zinc-300 hover:border-zinc-500 hover:bg-[#22252C] hover:text-white",
                  )}
                >
                  <span className={cn("h-1.5 w-1.5 rounded-full", item.dot)} aria-hidden="true" />
                  {item.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center gap-2">
          {fileName ? (
            <span className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-[#262930] bg-[#16181D] px-3 py-1.5 font-mono text-[10px] text-zinc-300 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
              <FileCode2 className="h-3.5 w-3.5 shrink-0 text-zinc-400" aria-hidden="true" />
              <span className="max-w-[180px] truncate">{fileName}</span>
              <span className="text-zinc-500">{formatBytes(fileSize)}</span>
            </span>
          ) : null}
          <label
            htmlFor="log-file"
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[#262930] bg-[#16181D] px-2.5 py-1.5 text-[10px] text-zinc-300 transition-colors hover:border-zinc-500 hover:bg-[#22252C] hover:text-white"
          >
            <Upload className="h-3 w-3" aria-hidden="true" />
            Upload
          </label>
          <input
            id="log-file"
            type="file"
            accept=".log,.txt,.out,.err,text/plain"
            className="hidden"
            onChange={(event) => void handleFile(event)}
          />
          <button
            type="button"
            onClick={() => {
              onClearLog();
              setUploadError("");
            }}
            title="Clear failure log"
            aria-label="Clear failure log"
            className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-[#262930] bg-[#16181D] text-zinc-400 transition-colors hover:border-rose-400/40 hover:bg-rose-500/10 hover:text-rose-200"
          >
            <Trash2 className="h-3 w-3" />
          </button>
        </div>
      </div>

      {errorBanner ? <div className="mt-4">{errorBanner}</div> : null}

      <div className="mt-4 overflow-hidden rounded-xl border border-[#262930] bg-[#0D0E11] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] transition-colors focus-within:border-zinc-500 focus-within:shadow-[0_0_0_3px_rgba(255,255,255,0.06)]">
        {uploadError ? (
          <p className="animate-in fade-in slide-in-from-bottom-2 duration-300 border-b border-rose-500/20 bg-rose-500/[0.07] px-4 py-1.5 text-[11px] text-rose-200">
            {uploadError}
          </p>
        ) : null}

        <div className="log-surface flex h-[460px] min-h-[340px] flex-col overflow-hidden">
          <LogEditor value={rawLog} onChange={onRawLogChange} />
        </div>
      </div>

      <div className="mt-5 overflow-hidden rounded-xl border border-[#262930] bg-[#16181D] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
        <button
          type="button"
          id="advanced-options-toggle"
          onClick={() => setAdvancedOpen((open) => !open)}
          aria-expanded={advancedOpen}
          className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-[#22252C]/40"
        >
          <span className="flex items-center gap-2 text-[11px] font-medium text-[#8E8E93]">
            <SlidersHorizontal className="h-3.5 w-3.5 text-zinc-400" />
            Advanced Options
          </span>
          <span className="flex items-center gap-2">
            <span className="flex items-center gap-1.5">
              {showStderr ? (
                <span className="rounded border border-amber-400/25 bg-amber-400/10 px-1.5 py-0.5 font-mono text-[9px] text-amber-200">
                  stderr
                </span>
              ) : null}
              {testCommand.trim() ? (
                <span className="rounded border border-zinc-700 bg-[#0D0E11] px-1.5 py-0.5 font-mono text-[9px] text-zinc-400">
                  auto-capture
                </span>
              ) : null}
              {verifyInSandbox ? (
                <span className="rounded border border-emerald-400/25 bg-emerald-400/10 px-1.5 py-0.5 font-mono text-[9px] text-emerald-200">
                  sandbox
                </span>
              ) : null}
            </span>
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 text-zinc-500 transition-transform",
                advancedOpen && "rotate-180",
              )}
            />
          </span>
        </button>

        {advancedOpen ? (
          <div className="animate-in fade-in slide-in-from-bottom-2 duration-300 space-y-4 border-t border-[#262930] p-4">
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-[#8E8E93]">
                  Optional stderr
                </span>
                <button
                  type="button"
                  id="stderr-toggle"
                  onClick={() => onShowStderrChange(!showStderr)}
                  aria-pressed={showStderr}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-[10px] transition-colors",
                    showStderr
                      ? "border-amber-400/40 bg-amber-400/10 text-amber-200"
                      : "border-[#262930] bg-[#0D0E11] text-zinc-400 hover:border-zinc-500 hover:text-zinc-100",
                  )}
                >
                  {showStderr ? <Eye className="h-3 w-3" /> : <EyeOff className="h-3 w-3" />}
                  {showStderr ? "Hide stderr" : "Add stderr"}
                </button>
              </div>
              {showStderr ? (
                <textarea
                  id="stderr-input"
                  value={stderr}
                  onChange={(event) => onStderrChange(event.target.value)}
                  rows={4}
                  spellCheck={false}
                  placeholder="Additional stderr output, if any…"
                  className="scrollbar-thin block w-full resize-none rounded-lg border border-[#262930] bg-[#0D0E11] px-3 py-2 font-mono text-[11px] leading-6 text-zinc-200 placeholder:text-zinc-600 focus:border-zinc-500 focus:outline-none"
                />
              ) : null}
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#8E8E93]">
                  <Terminal className="h-3.5 w-3.5 text-zinc-400" />
                  Auto-capture command
                </span>
                <span className="truncate font-mono text-[9px] text-zinc-600">{modeHint}</span>
              </div>
              <div className="flex items-center gap-2 rounded-md border border-[#262930] bg-[#0D0E11] px-3 py-2 transition-colors focus-within:border-zinc-500">
                <span className="select-none font-mono text-xs text-zinc-400">$</span>
                <input
                  id="test-command-input"
                  type="text"
                  value={testCommand}
                  onChange={(event) => onTestCommandChange(event.target.value)}
                  placeholder="pytest -q"
                  autoComplete="off"
                  spellCheck={false}
                  aria-label="Auto-capture test command"
                  className="min-w-0 flex-1 bg-transparent font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 focus:outline-none"
                />
              </div>
            </div>

            <div className="space-y-2.5 rounded-lg border border-[#262930]/70 bg-[#0D0E11]/60 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#8E8E93]">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-300/90" />
                  Docker Sandbox
                </span>
                <Switch
                  id="sandbox-toggle"
                  checked={verifyInSandbox}
                  onChange={onVerifyInSandboxChange}
                  label="verify_in_sandbox"
                />
              </div>
              {verifyInSandbox ? (
                <div className="flex items-center gap-1.5 rounded-md border border-[#262930] bg-[#0D0E11] px-2.5 py-1.5 focus-within:border-zinc-500">
                  <span className="select-none font-mono text-[11px] text-zinc-500">verify_command</span>
                  <input
                    id="verify-command"
                    type="text"
                    value={verifyCommand}
                    onChange={(event) => onVerifyCommandChange(event.target.value)}
                    placeholder="pytest -q tests/test_model.py"
                    autoComplete="off"
                    spellCheck={false}
                    aria-label="Sandbox verification command"
                    className="min-w-0 flex-1 bg-transparent font-mono text-[11px] text-[#FAFAFA] placeholder:text-zinc-600 focus:outline-none"
                  />
                </div>
              ) : null}
              {verifyInSandbox && sandboxConfigured === false ? (
                <p className="text-[10px] leading-relaxed text-amber-300/80">
                  Docker sandbox verification is disabled on the server
                  (TRACEPILOT_SANDBOX_ENABLED=false).
                </p>
              ) : null}
              <p className="text-[10px] leading-relaxed text-zinc-600">
                Auto-capture runs the single-line command as argv when the log is empty. A passing run
                returns an emerald healthy report.
              </p>
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
