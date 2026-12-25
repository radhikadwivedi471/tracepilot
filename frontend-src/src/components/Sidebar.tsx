import { useEffect } from "react";
import { History, Trash2, X } from "lucide-react";
import type { FailureCategory, HistoryRecord } from "../types";
import { CATEGORY_ORDER, categoryDotStyle, categoryLabel, formatDate, formatLatency } from "../lib/format";
import { cn } from "../lib/cn";

interface HistoryDrawerProps {
  open: boolean;
  onClose: () => void;
  history: HistoryRecord[];
  filter: "all" | FailureCategory;
  onFilterChange: (value: "all" | FailureCategory) => void;
  selectedId: string | null;
  onSelect: (record: HistoryRecord) => void;
  onClearHistory: () => void;
}

export function HistoryDrawer({
  open,
  onClose,
  history,
  filter,
  onFilterChange,
  selectedId,
  onSelect,
  onClearHistory,
}: HistoryDrawerProps) {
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

  const filtered = filter === "all" ? history : history.filter((item) => item.category === filter);

  return (
    <div className="fixed inset-0 z-50">
      <button
        type="button"
        aria-label="Close session history"
        className="absolute inset-0 cursor-default bg-black/60"
        onClick={onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Session history"
        className="animate-in fade-in absolute inset-y-0 right-0 flex w-full max-w-sm flex-col border-l border-[#262930] bg-[#16181D]"
      >
        <div className="flex items-center justify-between border-b border-[#262930] px-4 py-3.5">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-zinc-400" />
            <h2 className="text-sm font-semibold text-[#FAFAFA]">Session history</h2>
            <span className="rounded border border-[#323640] bg-[#22252C] px-1.5 py-0.5 font-mono text-[10px] text-zinc-200">
              {history.length}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            title="Close history"
            aria-label="Close history"
            className="rounded p-1 text-zinc-500 hover:bg-[#1C1E24] hover:text-zinc-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="border-b border-[#262930] px-4 py-3">
          <label
            htmlFor="category-filter"
            className="mb-1 block text-[10px] font-medium uppercase tracking-wider text-zinc-500"
          >
            Filter by category
          </label>
          <select
            id="category-filter"
            value={filter}
            onChange={(event) => onFilterChange(event.target.value as "all" | FailureCategory)}
            className="w-full rounded-md border border-[#262930] bg-[#0D0E11] px-2.5 py-2 text-xs text-zinc-200 transition-colors focus:border-zinc-500 focus:outline-none"
          >
            <option value="all">All categories</option>
            {CATEGORY_ORDER.map((category) => (
              <option key={category} value={category}>
                {categoryLabel(category)}
              </option>
            ))}
          </select>
        </div>

        <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto p-3">
          {filtered.length === 0 ? (
            <div className="px-3 py-10 text-center">
              <History className="mx-auto h-5 w-5 text-zinc-700" />
              <p className="mt-2 text-xs leading-relaxed text-zinc-500">
                {history.length === 0
                  ? "No diagnoses yet in this session. Run a diagnosis to see it here."
                  : "No sessions match this category filter."}
              </p>
            </div>
          ) : (
            <ul className="space-y-1.5">
              {filtered.map((record) => {
                const active = selectedId === record.id;
                return (
                  <li key={record.id}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelect(record);
                        onClose();
                      }}
                      className={cn(
                        "w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
                        active
                          ? "border-[#323640] bg-[#22252C]"
                          : "border-transparent hover:border-[#262930] hover:bg-[#1C1E24]",
                      )}
                    >
                      <div className="flex items-center gap-1.5">
                        <span
                          className={cn("h-1.5 w-1.5 shrink-0 rounded-full", categoryDotStyle(record.category))}
                          aria-hidden="true"
                        />
                        <span className="truncate text-xs font-medium text-zinc-200">
                          {categoryLabel(record.category)}
                        </span>
                        {record.status === "healthy" ? (
                          <span className="ml-auto shrink-0 rounded border border-emerald-500/30 bg-emerald-500/10 px-1 py-0.5 text-[9px] font-medium text-emerald-300">
                            healthy
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-[#8E8E93]">
                        {record.summary || "No summary"}
                      </p>
                      <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[9px] text-zinc-500">
                        <span className="truncate">{record.repository}</span>
                        <span className="shrink-0">{formatDate(record.createdAt)}</span>
                      </div>
                      {record.status !== "healthy" ? (
                        <p className="mt-0.5 font-mono text-[9px] text-zinc-600">
                          {Math.round(record.confidence * 100)}% · {formatLatency(record.latencyMs)}
                        </p>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="border-t border-[#262930] p-3">
          <button
            type="button"
            onClick={onClearHistory}
            disabled={history.length === 0}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-[#262930] bg-[#1C1E24] px-2 py-2 text-[11px] text-zinc-400 hover:border-rose-400/30 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear session history
          </button>
        </div>
      </aside>
    </div>
  );
}
