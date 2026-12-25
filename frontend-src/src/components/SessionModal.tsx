import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { ShieldCheck, UserRound, X } from "lucide-react";

export type SessionModalMode = "login" | "signup";

interface SessionModalProps {
  mode: SessionModalMode;
  onClose: () => void;
  onSubmit: (displayName: string) => void;
  onGuest: () => void;
}

function GitHubMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
      fill="currentColor"
      className={className}
    >
      <path d="M12 .5C5.73.5.5 5.73.5 12a11.5 11.5 0 0 0 7.86 10.92c.58.1.79-.25.79-.56v-2.18c-3.2.7-3.88-1.36-3.88-1.36-.53-1.34-1.29-1.7-1.29-1.7-1.05-.72.08-.71.08-.71 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.71 1.26 3.37.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.79 0c2.2-1.49 3.17-1.18 3.17-1.18.64 1.59.24 2.76.12 3.05.74.81 1.19 1.83 1.19 3.09 0 4.42-2.7 5.39-5.26 5.68.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 23.5 12C23.5 5.73 18.27.5 12 .5Z" />
    </svg>
  );
}

export function SessionModal({ mode, onClose, onSubmit, onGuest }: SessionModalProps) {
  const [displayName, setDisplayName] = useState("");

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = displayName.trim() || "GitHub User";
    onSubmit(name.slice(0, 48));
  };

  const isLogin = mode === "login";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="session-modal-title"
        className="w-full max-w-sm overflow-hidden rounded-xl border border-[#262930] bg-[#16181D] text-left"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 border-b border-[#262930] px-5 py-4">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
              {isLogin ? "Welcome back" : "New session"}
            </p>
            <h2 id="session-modal-title" className="mt-1 text-sm font-semibold text-[#FAFAFA]">
              {isLogin ? "Log in to TracePilot" : "Sign up for TracePilot"}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close session dialog"
            className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-[#1C1E24] hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} noValidate className="space-y-4 p-5">
          <p className="text-xs leading-relaxed text-zinc-500">
            One click starts a local browser session. Pick the GitHub handle shown on your avatar.
          </p>

          <label className="block space-y-1.5">
            <span className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
              <UserRound className="h-3.5 w-3.5 text-zinc-500" aria-hidden="true" />
              GitHub handle
            </span>
            <input
              type="text"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              maxLength={48}
              autoFocus
              autoComplete="off"
              spellCheck={false}
              placeholder="e.g. @alex-dev"
              className="h-10 w-full rounded-md border border-[#262930] bg-[#0D0E11] px-3 font-mono text-xs text-[#FAFAFA] placeholder:text-zinc-600 focus:border-zinc-500 focus:outline-none"
            />
          </label>

          <button
            type="submit"
            className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-full bg-[#FAFAFA] px-4 text-xs font-semibold text-[#0D0E11] transition-colors hover:bg-zinc-200"
          >
            <GitHubMark className="h-4 w-4" />
            Continue with GitHub
          </button>

          <p className="flex items-start gap-1.5 text-[10px] leading-relaxed text-zinc-600">
            <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0 text-zinc-500" aria-hidden="true" />
            Your handle stays in tab-local browser storage for this session. No token or password is
            requested here.
          </p>

          <button
            type="button"
            onClick={onGuest}
            className="inline-flex h-8 w-full items-center justify-center rounded-full text-[11px] text-zinc-500 transition-colors hover:text-zinc-300"
          >
            Continue as guest
          </button>
        </form>
      </div>
    </div>
  );
}
