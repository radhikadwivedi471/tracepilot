import { useMemo, useState } from "react";
import ReactDiffViewer, { type ReactDiffViewerStylesOverride } from "react-diff-viewer-continued";
import {
  Check,
  Code2,
  Columns2,
  Copy,
  Download,
  FileCode2,
  FileDiff,
  Rows2,
  Terminal,
  TriangleAlert,
} from "lucide-react";
import { parseUnifiedDiff } from "../lib/diff";
import { cn } from "../lib/cn";

const MONO_FONT = '"JetBrains Mono Variable", "JetBrains Mono", ui-monospace, monospace';
const APPLY_COMMAND = "git apply tracepilot-fix.patch";

const diffStyles: ReactDiffViewerStylesOverride = {
  variables: {
    dark: {
      diffViewerBackground: "#0D0E11",
      diffViewerColor: "#fafafa",
      diffViewerTitleBackground: "#1C1E24",
      diffViewerTitleColor: "#fafafa",
      diffViewerTitleBorderColor: "#262930",
      addedBackground: "rgba(16, 185, 129, 0.1)",
      addedColor: "#a7f3d0",
      removedBackground: "rgba(244, 63, 94, 0.1)",
      removedColor: "#fecdd3",
      changedBackground: "rgba(255, 255, 255, 0.05)",
      wordAddedBackground: "rgba(16, 185, 129, 0.24)",
      wordRemovedBackground: "rgba(244, 63, 94, 0.24)",
      addedGutterBackground: "rgba(16, 185, 129, 0.14)",
      removedGutterBackground: "rgba(244, 63, 94, 0.14)",
      gutterBackground: "#16181D",
      gutterBackgroundDark: "#16181D",
      highlightBackground: "rgba(255, 255, 255, 0.05)",
      highlightGutterBackground: "rgba(255, 255, 255, 0.08)",
      codeFoldGutterBackground: "#16181D",
      codeFoldBackground: "#1C1E24",
      emptyLineBackground: "#0D0E11",
      gutterColor: "#8e8e93",
      addedGutterColor: "#6ee7b7",
      removedGutterColor: "#fda4af",
      codeFoldContentColor: "#8e8e93",
    },
  },
  contentText: {
    fontFamily: MONO_FONT,
    fontSize: "12px",
    lineHeight: "20px",
    whiteSpace: "pre",
  },
  lineNumber: {
    fontFamily: MONO_FONT,
    fontSize: "11px",
  },
  gutter: {
    fontFamily: MONO_FONT,
  },
  diffContainer: {
    fontFamily: MONO_FONT,
  },
};

function RawDiff({ patch, splitView }: { patch: string; splitView: boolean }) {
  const lines = patch.replace(/\r\n/g, "\n").split("\n");
  return (
    <div className="border-t border-[#262930] bg-[#0D0E11]">
      <div className="flex items-center gap-1.5 border-b border-[#262930]/70 px-3 py-1.5 text-[10px] text-amber-300/80">
        <TriangleAlert className="h-3 w-3" />
        Raw diff fallback · {splitView ? "split" : "unified"} view unavailable for malformed hunks
      </div>
      <pre className="diff-raw scrollbar-thin max-h-[680px] overflow-auto">
        {lines.map((line, index) => {
          const added = line.startsWith("+") && !line.startsWith("+++");
          const removed = line.startsWith("-") && !line.startsWith("---");
          const header = line.startsWith("@@") || line.startsWith("diff --git");
          return (
            <span
              key={index}
              className={cn(
                "block px-2",
                added && "bg-emerald-500/10 text-emerald-200",
                removed && "bg-rose-500/10 text-rose-200",
                header && "bg-white/[0.05] text-zinc-400",
                !added && !removed && !header && "text-[#8E8E93]",
              )}
            >
              {line || " "}
            </span>
          );
        })}
      </pre>
    </div>
  );
}

export function DiffView({ patch }: { patch: string | null | undefined }) {
  const patchText = typeof patch === "string" ? patch : "";
  const parsed = useMemo(() => parseUnifiedDiff(patchText), [patchText]);
  const [splitView, setSplitView] = useState(false);
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const [applyCopyState, setApplyCopyState] = useState<"idle" | "copied" | "failed">("idle");

  if (!patchText.trim()) {
    return (
      <div
        id="patch-viewer"
        className="rounded-xl border border-dashed border-[#262930] bg-[#0D0E11] p-8 text-center"
      >
        <FileDiff className="mx-auto h-8 w-8 text-zinc-600" />
        <p className="mt-3 text-sm font-medium text-zinc-300">No patch generated</p>
        <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-zinc-500">
          No safe automated patch was generated for this diagnosis. Review the remediation steps and
          apply the fix manually.
        </p>
      </div>
    );
  }

  const copyText = async (text: string): Promise<boolean> => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(area);
        if (!ok) {
          throw new Error("copy failed");
        }
      }
      return true;
    } catch {
      return false;
    }
  };

  const handleCopy = async () => {
    const copied = await copyText(patchText);
    setCopyState(copied ? "copied" : "failed");
    window.setTimeout(() => setCopyState("idle"), copied ? 1600 : 2000);
  };

  const handleCopyApplyCommand = async () => {
    const copied = await copyText(APPLY_COMMAND);
    setApplyCopyState(copied ? "copied" : "failed");
    window.setTimeout(() => setApplyCopyState("idle"), copied ? 1600 : 2000);
  };

  const handleDownload = () => {
    const blob = new Blob([patchText], { type: "text/x-diff;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "tracepilot-fix.patch";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const totalHunks = parsed ? parsed.reduce((total, file) => total + file.hunks, 0) : 0;

  return (
    <div id="patch-viewer" className="overflow-hidden rounded-xl border border-[#262930] bg-[#0D0E11] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#262930] bg-[#16181D] px-3 py-2">
        <div className="flex items-center gap-2">
          <Code2 className="h-4 w-4 text-zinc-400" />
          <span className="text-xs font-semibold text-zinc-200">Proposed patch</span>
          <span className="rounded border border-[#323640] bg-[#22252C] px-1.5 py-0.5 font-mono text-[10px] text-zinc-200">
            {parsed ? `${parsed.length} file${parsed.length === 1 ? "" : "s"} · ${totalHunks} hunk${totalHunks === 1 ? "" : "s"}` : "raw diff"}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <div className="mr-1 flex items-center rounded-md border border-[#262930] bg-[#0D0E11] p-0.5">
            <button
              type="button"
              onClick={() => setSplitView(true)}
              aria-pressed={splitView}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2 py-1 text-[10px] font-medium transition-colors",
                splitView ? "bg-[#22252C] text-white" : "text-zinc-500 hover:text-zinc-200",
              )}
            >
              <Columns2 className="h-3 w-3" />
              Split
            </button>
            <button
              type="button"
              onClick={() => setSplitView(false)}
              aria-pressed={!splitView}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2 py-1 text-[10px] font-medium transition-colors",
                !splitView ? "bg-[#22252C] text-white" : "text-zinc-500 hover:text-zinc-200",
              )}
            >
              <Rows2 className="h-3 w-3" />
              Unified
            </button>
          </div>
          <button
            type="button"
            id="copy-patch"
            onClick={() => void handleCopy()}
            title={copyState === "copied" ? "Copied" : copyState === "failed" ? "Copy failed" : "Copy patch"}
            aria-label="Copy patch"
            className={cn(
              "inline-flex h-8 w-8 items-center justify-center rounded-md border bg-[#1C1E24] transition-colors",
              copyState === "copied"
                ? "border-emerald-400/35 text-emerald-300"
                : copyState === "failed"
                  ? "border-rose-400/35 text-rose-300"
                  : "border-[#262930] text-zinc-300 hover:border-zinc-500 hover:text-white",
            )}
          >
            {copyState === "copied" ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
          </button>
          <button
            type="button"
            id="copy-apply-command"
            onClick={() => void handleCopyApplyCommand()}
            title={
              applyCopyState === "copied"
                ? "Copied git apply command"
                : applyCopyState === "failed"
                  ? "Copy failed"
                  : "Copy git apply command"
            }
            aria-label="Copy git apply command"
            className={cn(
              "inline-flex h-8 items-center gap-1.5 rounded-md border bg-[#1C1E24] px-2 font-mono text-[10px] transition-colors",
              applyCopyState === "copied"
                ? "border-emerald-400/35 text-emerald-300"
                : applyCopyState === "failed"
                  ? "border-rose-400/35 text-rose-300"
                  : "border-[#262930] text-zinc-300 hover:border-zinc-500 hover:text-white",
            )}
          >
            {applyCopyState === "copied" ? (
              <Check className="h-3.5 w-3.5" />
            ) : (
              <Terminal className="h-3.5 w-3.5" />
            )}
            <span>
              {applyCopyState === "copied"
                ? "Copied"
                : applyCopyState === "failed"
                  ? "Copy failed"
                  : "Copy git apply command"}
            </span>
          </button>
          <button
            type="button"
            id="download-patch"
            onClick={handleDownload}
            title="Download .patch"
            aria-label="Download .patch"
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[#262930] bg-[#1C1E24] px-2.5 text-[10px] font-medium text-zinc-300 transition-colors hover:border-zinc-500 hover:text-white"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Download .patch</span>
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-b border-[#262930] bg-[#0D0E11] px-3 py-2 font-mono text-[10px] text-zinc-500">
        <Terminal className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
        <span className="text-zinc-300">{APPLY_COMMAND}</span>
      </div>

      {parsed ? (
        <div className="diff-viewer-shell scrollbar-thin max-h-[680px] overflow-x-auto overflow-y-auto">
          {parsed.map((file, index) => (
            <section key={`${file.newPath || file.oldPath}-${index}`} className="border-b border-[#262930] last:border-b-0">
              <div className="flex items-center gap-2 border-b border-[#262930]/70 bg-[#1C1E24] px-3 py-1.5 font-mono text-[11px] text-zinc-300">
                <FileCode2 className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                <span className="truncate">{file.newPath || file.oldPath || "patch"}</span>
                <span className="ml-auto shrink-0 rounded border border-amber-400/25 bg-amber-500/10 px-1.5 py-0.5 text-[9px] uppercase tracking-wider text-amber-200">
                  {file.isNew ? "new" : file.isDeleted ? "deleted" : "modified"}
                </span>
              </div>
              <ReactDiffViewer
                oldValue={file.oldText}
                newValue={file.newText}
                splitView={splitView}
                useDarkTheme
                disableWorker
                hideSummary
                showDiffOnly={false}
                styles={diffStyles}
              />
            </section>
          ))}
        </div>
      ) : (
        <RawDiff patch={patchText} splitView={splitView} />
      )}
    </div>
  );
}
