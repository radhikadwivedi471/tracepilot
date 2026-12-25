import { CheckCircle2, Clock, Terminal } from "lucide-react";
import type { DiagnosisResponse } from "../types";
import { formatDurationSeconds } from "../lib/format";

export function HealthyCard({ data }: { data: DiagnosisResponse }) {
  const command = data.command_result;
  const repository = data.repository || "Selected repository";
  const duration = formatDurationSeconds(command?.duration_seconds);
  const outputSummary = command?.output_summary?.trim() || "All checks passed with no error output.";
  const stdout = command?.stdout?.trim() ?? "";
  const stderr = command?.stderr?.trim() ?? "";

  return (
    <section
      id="healthy-card"
      role="status"
      aria-labelledby="healthy-heading"
      className="animate-in fade-in slide-in-from-bottom-2 duration-300 overflow-hidden rounded-xl border border-emerald-500/35 bg-[#16181D] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]"
    >
      <div className="border-b border-emerald-500/20 bg-emerald-500/[0.05] p-5">
        <div className="flex items-start gap-4">
          <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border border-emerald-400/40 bg-emerald-400/15 text-emerald-300">
            <CheckCircle2 className="h-6 w-6" />
          </div>
          <div className="min-w-0">
            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-emerald-300/80">
              Healthy run
            </p>
            <h2 id="healthy-heading" className="mt-1 text-lg font-semibold text-emerald-50">
              All Checks Passed — No Errors Found
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-emerald-100/70">
              TracePilot ran the test command and every check passed. There is no failure to
              diagnose.
            </p>
            <div className="mt-3 inline-flex items-center gap-2 rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-1 font-mono text-[11px] text-emerald-200">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Exit code {command?.exit_code ?? 0} · Passed
            </div>
          </div>
        </div>
      </div>

      <div className="space-y-4 p-5">
        <dl className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-emerald-500/15 bg-[#0D0E11]/50 p-3">
            <dt className="text-[10px] font-medium uppercase tracking-wider text-emerald-200/60">
              Repository
            </dt>
            <dd id="healthy-repository" className="mt-1 truncate font-mono text-xs text-[#FAFAFA]">
              {repository}
            </dd>
          </div>
          <div className="rounded-lg border border-emerald-500/15 bg-[#0D0E11]/50 p-3">
            <dt className="text-[10px] font-medium uppercase tracking-wider text-emerald-200/60">
              Executed command
            </dt>
            <dd id="healthy-command" className="mt-1 truncate font-mono text-xs text-[#FAFAFA]">
              {command?.command || "—"}
            </dd>
          </div>
          <div className="rounded-lg border border-emerald-500/15 bg-[#0D0E11]/50 p-3">
            <dt className="text-[10px] font-medium uppercase tracking-wider text-emerald-200/60">
              Execution duration
            </dt>
            <dd
              id="healthy-duration"
              className="mt-1 flex items-center gap-1.5 font-mono text-xs text-[#FAFAFA]"
            >
              <Clock className="h-3.5 w-3.5 text-emerald-300" />
              {duration}
            </dd>
          </div>
        </dl>

        <div className="rounded-lg border border-emerald-500/15 bg-[#0D0E11]/60 p-3">
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-emerald-200/70">
            <Terminal className="h-3.5 w-3.5" />
            Passed output summary
          </div>
          <pre
            id="healthy-output-summary"
            className="scrollbar-thin max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-emerald-100/80"
          >
            {outputSummary}
          </pre>
        </div>

        {stdout || stderr ? (
          <div className="space-y-2">
            {stdout ? (
              <details className="rounded-lg border border-[#262930] bg-[#0D0E11]/60">
                <summary className="cursor-pointer px-3 py-2 text-[11px] font-medium text-zinc-300">
                  Captured stdout
                </summary>
                <pre className="scrollbar-thin max-h-56 overflow-auto border-t border-[#262930] p-3 font-mono text-[11px] leading-relaxed text-[#8E8E93]">
                  {stdout}
                </pre>
              </details>
            ) : null}
            {stderr ? (
              <details className="rounded-lg border border-[#262930] bg-[#0D0E11]/60">
                <summary className="cursor-pointer px-3 py-2 text-[11px] font-medium text-zinc-300">
                  Captured stderr
                </summary>
                <pre className="scrollbar-thin max-h-56 overflow-auto border-t border-[#262930] p-3 font-mono text-[11px] leading-relaxed text-amber-200/80">
                  {stderr}
                </pre>
              </details>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
