import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { BookOpen, FileCode2, Info, Layers, X } from "lucide-react";
import type { RetrievedReference } from "../types";
import { cn } from "../lib/cn";
import { basename, lineRangeLabel } from "../lib/format";

interface CitationsProps {
  references: RetrievedReference[];
}

type ReferenceWithContent = RetrievedReference & { content?: unknown };

function rankText(label: string, value: number | null): string {
  return value === null ? `${label} —` : `${label} #${value}`;
}

export function Citations({ references }: CitationsProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

  useEffect(() => {
    setSelectedIndex(null);
  }, [references]);

  useEffect(() => {
    if (selectedIndex === null) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSelectedIndex(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedIndex]);

  const selected = selectedIndex !== null ? references[selectedIndex] : null;
  const selectedContent =
    selected && typeof (selected as ReferenceWithContent).content === "string"
      ? ((selected as ReferenceWithContent).content as string)
      : "";

  return (
    <>
      <section
        aria-labelledby="citations-heading"
        className="animate-in fade-in slide-in-from-bottom-2 duration-300 flex flex-wrap items-center gap-2 rounded-xl border border-[#262930]/70 bg-[#16181D] px-4 py-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] transition-colors hover:border-zinc-500"
      >
        <div className="mr-1 flex items-center gap-2">
          <Layers className="h-3.5 w-3.5 text-zinc-400" />
          <h3
            id="citations-heading"
            className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[#8E8E93]"
          >
            Citations
          </h3>
          <span className="rounded border border-[#323640] bg-[#22252C] px-1.5 py-0.5 font-mono text-[10px] text-zinc-200">
            {references.length}
          </span>
        </div>

        {references.length === 0 ? (
          <p className="text-[11px] text-zinc-500">
            No repository or runbook citations were returned for this diagnosis.
          </p>
        ) : (
          references.map((reference, index) => {
            const isRunbook = reference.source_type === "runbook";
            const active = selectedIndex === index;
            const chipLabel = isRunbook ? reference.path : basename(reference.path);
            return (
              <button
                key={`${reference.path}-${reference.start_line}-${index}`}
                type="button"
                onClick={() => setSelectedIndex(index)}
                aria-haspopup="dialog"
                aria-label={`Open citation ${reference.path}:${lineRangeLabel(reference.start_line, reference.end_line)}`}
                title={`${reference.path}:${lineRangeLabel(reference.start_line, reference.end_line)}`}
                className={cn(
                  "inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-[10px] transition-colors",
                  isRunbook
                    ? "border-[#323640] bg-[#1C1E24] text-zinc-200 hover:border-zinc-500"
                    : "border-[#262930] bg-[#1C1E24] text-zinc-300 hover:border-zinc-500",
                  active && "ring-1 ring-zinc-500",
                )}
              >
                {isRunbook ? (
                  <BookOpen className="h-3 w-3 shrink-0" />
                ) : (
                  <FileCode2 className="h-3 w-3 shrink-0" />
                )}
                <span className="max-w-[180px] truncate">{chipLabel}</span>
                {!isRunbook ? (
                  <span className="shrink-0 text-zinc-400/70">
                    :{lineRangeLabel(reference.start_line, reference.end_line)}
                  </span>
                ) : null}
              </button>
            );
          })
        )}
      </section>

      {selected
        ? createPortal(
            <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
              <button
                type="button"
                aria-label="Close citation details"
                className="absolute inset-0 cursor-default bg-black/60"
                onClick={() => setSelectedIndex(null)}
              />
              <div
                role="dialog"
                aria-modal="true"
                aria-labelledby="citation-dialog-title"
                className="animate-in fade-in slide-in-from-bottom-2 duration-300 relative w-full max-w-xl overflow-hidden rounded-xl border border-[#262930] bg-[#16181D] shadow-2xl"
              >
                <div className="flex items-start justify-between gap-3 border-b border-[#262930] px-4 py-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span
                        className={cn(
                          "rounded border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider",
                          selected.source_type === "runbook"
                            ? "border-[#323640] bg-[#22252C] text-zinc-200"
                            : "border-[#262930] bg-[#1C1E24] text-zinc-300",
                        )}
                      >
                        {selected.source_type}
                      </span>
                      <h3
                        id="citation-dialog-title"
                        className="truncate font-mono text-xs text-zinc-200"
                        title={selected.path}
                      >
                        {selected.path}
                      </h3>
                    </div>
                    <p className="mt-1 font-mono text-[10px] text-zinc-500">
                      {lineRangeLabel(selected.start_line, selected.end_line)}
                      {selected.symbol ? ` · symbol: ${selected.symbol}` : ""}
                      {selected.kind ? ` · kind: ${selected.kind}` : ""}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedIndex(null)}
                    aria-label="Close citation details"
                    className="rounded p-1 text-zinc-500 hover:bg-[#22252C] hover:text-zinc-200"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                <div className="grid grid-cols-3 gap-2 border-b border-[#262930]/70 px-4 py-3 font-mono text-[10px] text-zinc-500">
                  <span className="rounded-md border border-[#262930]/70 bg-[#0D0E11]/50 px-2 py-1.5">
                    RRF {selected.rrf_score.toFixed(5)}
                  </span>
                  <span className="rounded-md border border-[#262930]/70 bg-[#0D0E11]/50 px-2 py-1.5">
                    {rankText("dense", selected.dense_rank)}
                  </span>
                  <span className="rounded-md border border-[#262930]/70 bg-[#0D0E11]/50 px-2 py-1.5">
                    {rankText("BM25", selected.bm25_rank)}
                  </span>
                </div>

                {selectedContent ? (
                  <pre className="scrollbar-thin max-h-72 overflow-auto whitespace-pre-wrap break-words p-4 font-mono text-[11px] leading-relaxed text-zinc-300">
                    {selectedContent}
                  </pre>
                ) : (
                  <div className="flex items-start gap-2 p-4 text-[11px] leading-relaxed text-zinc-500">
                    <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500" />
                    <span>
                      Retrieved snippet content is not included in the current diagnosis API response.
                      This citation identifies the exact{" "}
                      {selected.source_type === "runbook" ? "runbook" : "source"} region that grounded
                      the analysis.
                    </span>
                  </div>
                )}
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
