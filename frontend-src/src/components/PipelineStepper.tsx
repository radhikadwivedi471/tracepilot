import { useEffect, useState } from "react";
import { Check, Loader2 } from "lucide-react";
import type { DiagnosisStage } from "../types";
import { cn } from "../lib/cn";
import { formatElapsed } from "../lib/format";

const STEPS = [
  { title: "Ingest & Index", detail: "Indexing repository & runbooks..." },
  { title: "Hybrid RAG Retrieval", detail: "Searching relevant code (Hybrid RAG)..." },
  { title: "Agentic Triage & RCA", detail: "Analyzing root cause & writing patch..." },
  { title: "Patch & Sandbox Verify", detail: "Validating diff & sandbox check..." },
];

const STAGE_STEP: Record<DiagnosisStage, number> = {
  cloning: 0,
  indexing: 0,
  retrieving: 1,
  analyzing: 2,
  verifying: 3,
  reporting: STEPS.length,
};

const STAGE_MESSAGES: Record<DiagnosisStage, string> = {
  cloning: "Cloning repo...",
  indexing: "AST indexing...",
  retrieving: "Hybrid RAG search...",
  analyzing: "Synthesizing patch...",
  verifying: "Validating patch & sandbox check...",
  reporting: "Reporting results...",
};

interface PipelineStepperProps {
  stage?: DiagnosisStage | null;
  message?: string;
}

export function PipelineStepper({ stage = null, message = "" }: PipelineStepperProps) {
  const [elapsedMs, setElapsedMs] = useState(0);
  const step = stage ? STAGE_STEP[stage] : 0;
  const liveMessage =
    message.trim() || (stage ? STAGE_MESSAGES[stage] : STEPS[0].detail);

  useEffect(() => {
    const startedAt = performance.now();
    const tick = window.setInterval(() => {
      setElapsedMs(performance.now() - startedAt);
    }, 100);
    return () => {
      window.clearInterval(tick);
    };
  }, []);

  return (
    <section className="animate-in fade-in slide-in-from-bottom-2 duration-300 rounded-xl border border-[#262930] bg-[#16181D] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Loader2 className="h-4 w-4 animate-spin text-zinc-300" />
          <h3 className="text-sm font-semibold text-[#FAFAFA]">
            {step >= STEPS.length ? "Finalizing report" : "Investigating the failure"}
          </h3>
        </div>
        <span
          id="elapsed-timer"
          role="timer"
          aria-live="off"
          className="rounded-md border border-[#262930] bg-[#0D0E11] px-2 py-0.5 font-mono text-[11px] text-zinc-300"
        >
          {formatElapsed(elapsedMs)}
        </span>
      </div>

      <ol id="pipeline-stepper" className="space-y-2.5" aria-label="Live diagnosis pipeline">
        {STEPS.map((item, index) => {
          const done = index < step;
          const active = index === step;
          const detail = active ? liveMessage : item.detail;
          return (
            <li
              key={item.title}
              data-step={index}
              data-active={active ? "true" : "false"}
              className={cn(
                "flex items-start gap-3 rounded-lg border px-3 py-2 transition-all duration-300",
                active
                  ? "border-[#323640] bg-[#22252C]"
                  : done
                    ? "border-emerald-500/25 bg-emerald-500/[0.04]"
                    : "border-transparent bg-transparent opacity-55",
              )}
            >
              <span
                className={cn(
                  "mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full border text-[10px] font-semibold",
                  done
                    ? "border-emerald-400/40 bg-emerald-400/15 text-emerald-300"
                    : active
                      ? "border-[#3A3F4A] bg-[#2A2E37] text-zinc-100"
                      : "border-[#262930] text-zinc-500",
                )}
                aria-hidden="true"
              >
                {done ? <Check className="h-3 w-3" /> : index + 1}
              </span>
              <div className="min-w-0">
                <p
                  className={cn(
                    "text-xs font-semibold",
                    active ? "text-[#FAFAFA]" : done ? "text-zinc-300" : "text-zinc-500",
                  )}
                >
                  {item.title}
                </p>
                <p
                  className="mt-0.5 text-[11px] leading-relaxed text-zinc-500"
                  aria-live={active ? "polite" : "off"}
                >
                  {detail}
                </p>
                {active ? (
                  <div className="mt-1.5 h-0.5 overflow-hidden rounded-full bg-[#262930]">
                    <div className="shimmer-text h-full w-full animate-pulse bg-zinc-400/70" />
                  </div>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
      {step >= STEPS.length ? (
        <p className="mt-3 text-[11px] text-zinc-500" aria-live="polite">
          {liveMessage}
        </p>
      ) : null}
    </section>
  );
}
