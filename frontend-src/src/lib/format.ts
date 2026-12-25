import type { FailureCategory, SandboxStatus } from "../types";

export const CATEGORY_ORDER: FailureCategory[] = [
  "cuda_oom",
  "tensor_shape_mismatch",
  "dependency",
  "config_env",
  "test_assertion",
  "linux_permission_path",
  "unknown",
];

export const CATEGORY_LABELS: Record<FailureCategory, string> = {
  dependency: "Dependency",
  cuda_oom: "CUDA / OOM",
  tensor_shape_mismatch: "Tensor Shape Mismatch",
  config_env: "Config / Environment",
  test_assertion: "Test Assertion",
  linux_permission_path: "Linux Permission / Path",
  unknown: "Unknown",
};

export const CATEGORY_STYLES: Record<FailureCategory, string> = {
  dependency: "border-zinc-500/30 bg-zinc-500/10 text-zinc-200",
  cuda_oom: "border-rose-400/30 bg-rose-500/10 text-rose-200",
  tensor_shape_mismatch: "border-amber-400/30 bg-amber-500/10 text-amber-200",
  config_env: "border-zinc-500/30 bg-zinc-500/10 text-zinc-200",
  test_assertion: "border-zinc-500/30 bg-zinc-500/10 text-zinc-200",
  linux_permission_path: "border-amber-400/30 bg-amber-500/10 text-amber-200",
  unknown: "border-[#262930] bg-[#1C1E24] text-zinc-300",
};

export const CATEGORY_DOT_STYLES: Record<FailureCategory, string> = {
  dependency: "bg-zinc-400",
  cuda_oom: "bg-rose-400",
  tensor_shape_mismatch: "bg-amber-400",
  config_env: "bg-zinc-400",
  test_assertion: "bg-zinc-400",
  linux_permission_path: "bg-amber-400",
  unknown: "bg-zinc-500",
};

export const SANDBOX_LABELS: Record<SandboxStatus, string> = {
  passed: "PASSED",
  failed: "FAILED",
  skipped: "SKIPPED",
  error: "ERROR",
};

export const SANDBOX_STYLES: Record<SandboxStatus, string> = {
  passed: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200",
  failed: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  skipped: "border-[#262930] bg-[#1C1E24] text-zinc-300",
  error: "border-amber-500/40 bg-amber-500/10 text-amber-200",
};

export function categoryLabel(category: string): string {
  return CATEGORY_LABELS[category as FailureCategory] ?? CATEGORY_LABELS.unknown;
}

export function categoryStyle(category: string): string {
  return CATEGORY_STYLES[category as FailureCategory] ?? CATEGORY_STYLES.unknown;
}

export function categoryDotStyle(category: string): string {
  return CATEGORY_DOT_STYLES[category as FailureCategory] ?? CATEGORY_DOT_STYLES.unknown;
}

export function formatPercent(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  return `${Math.round(Math.min(1, Math.max(0, value)) * 100)}%`;
}

export function formatDurationSeconds(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  if (seconds < 1) {
    return `${Math.round(seconds * 1000)} ms`;
  }
  return `${seconds.toFixed(2)} s`;
}

export function formatLatency(milliseconds: number | null | undefined): string {
  if (typeof milliseconds !== "number" || !Number.isFinite(milliseconds) || milliseconds < 0) {
    return "—";
  }
  if (milliseconds < 1000) {
    return `${Math.round(milliseconds)} ms`;
  }
  return `${(milliseconds / 1000).toFixed(2)} s`;
}

export function formatElapsed(milliseconds: number): string {
  return `${(Math.max(0, milliseconds) / 1000).toFixed(1)}s`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function safeHttpUrl(value: string | null | undefined): string | null {
  if (typeof value !== "string" || !value.trim()) {
    return null;
  }
  try {
    const parsed = new URL(value.trim());
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

export function basename(path: string): string {
  const normalized = path.replace(/\\/g, "/");
  const index = normalized.lastIndexOf("/");
  return index >= 0 ? normalized.slice(index + 1) : normalized;
}

export function lineRangeLabel(startLine: number, endLine: number): string {
  if (!Number.isFinite(startLine) || !Number.isFinite(endLine)) {
    return "L?";
  }
  if (startLine === endLine) {
    return `L${startLine}`;
  }
  return `L${startLine}-${endLine}`;
}
