import { useEffect, useRef, useState } from "react";
import { LogOut, UserRound, X } from "lucide-react";
import type { SessionProfile } from "../lib/session";
import type { HealthResponse } from "../types";
import { Brand } from "./Brand";
import { EcosystemMarquee } from "./EcosystemMarquee";
import { LifecycleCycle } from "./LifecycleCycle";
import { SessionModal, type SessionModalMode } from "./SessionModal";

interface LandingProps {
  health: HealthResponse | null;
  healthState: "loading" | "online" | "offline";
  onLaunch: () => void;
  onTrySample: () => void;
  onRefreshHealth: () => void;
  session: SessionProfile | null;
  onSessionSubmit: (displayName: string) => void;
  onGuestSession: () => void;
  onSignOut: () => void;
}

type InfoModalId = "features" | "benchmark" | "docs" | "github";

const MODAL_META: Record<InfoModalId, { eyebrow: string; title: string }> = {
  features: { eyebrow: "Platform", title: "Grounding, validation, and sandbox verification" },
  benchmark: { eyebrow: "30-case evaluation", title: "Benchmark summary" },
  docs: { eyebrow: "Reference", title: "CLI and streaming API" },
  github: { eyebrow: "CI integration", title: "GitHub Actions" },
};

const BENCHMARK_ROWS = [
  ["Tensor Shape Mismatch", 6],
  ["Config / Environment", 6],
  ["Test Assertion", 6],
  ["CUDA / OOM", 5],
  ["Linux Permission / Path", 5],
  ["Dependency", 2],
] as const;

const FEATURE_ROWS = [
  {
    label: "Retrieval",
    title: "AST-Aware Hybrid RAG",
    detail:
      "AST-aware code chunks and runbooks are retrieved with dense and BM25 rankings fused by Reciprocal Rank Fusion.",
  },
  {
    label: "Patch safety",
    title: "Diff Validation",
    detail:
      "Generated patches are normalized into repository-relative unified diffs and validated before they are shown or applied.",
  },
  {
    label: "Verification",
    title: "Docker Sandbox",
    detail:
      "Optional verification runs in a fresh, network-isolated Docker sandbox with dropped capabilities, resource limits, and a timeout.",
  },
];

const DOCS_CLI = `tracepilot serve

tracepilot diagnose .\\failure.log --repo .\\path\\to\\repo

tracepilot diagnose .\\failure.log --repo . --json`;

const DOCS_API = `POST /api/v1/diagnose/stream
Authorization: Bearer $TRACEPILOT_API_AUTH_TOKEN
Accept: text/event-stream

{"raw_log":"...","repo_path":".","verify_in_sandbox":true}`;

const GITHUB_SNIPPET = `name: TracePilot CI diagnosis
on: [push, pull_request]
jobs:
  diagnose:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run TracePilot evaluation
        run: python eval/run_benchmark.py --mode live --output eval/results/live.json
        env:
          LLM_API_KEY: \${{ secrets.LLM_API_KEY }}`;

const CODE_BLOCK =
  "scrollbar-thin overflow-x-auto rounded-lg border border-[#262930] bg-[#111215] p-4 font-mono text-[11px] leading-relaxed text-zinc-300";
const MODAL_CARD = "rounded-lg border border-[#262930] bg-[#111215] p-4";

function InfoModal({ modal, onClose }: { modal: InfoModalId; onClose: () => void }) {
  const meta = MODAL_META[modal];
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="info-modal-title"
        className="w-full max-w-2xl overflow-hidden rounded-xl border border-[#262930] bg-[#16181D] text-left"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 border-b border-[#262930] px-5 py-4">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">{meta.eyebrow}</p>
            <h2 id="info-modal-title" className="mt-1 text-sm font-semibold text-white">{meta.title}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close info dialog"
            className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-[#1C1E24] hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="scrollbar-thin max-h-[65vh] overflow-y-auto p-5">
          {modal === "features" ? (
            <div className="space-y-3">
              {FEATURE_ROWS.map((row) => (
                <section key={row.title} className={MODAL_CARD}>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">{row.label}</p>
                  <h3 className="mt-1 text-sm font-medium text-[#FAFAFA]">{row.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">{row.detail}</p>
                </section>
              ))}
            </div>
          ) : null}

          {modal === "benchmark" ? (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className={MODAL_CARD}>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">Hybrid retrieval</p>
                  <p className="mt-1 text-sm font-medium text-[#FAFAFA]">93.3% Recall@5</p>
                </div>
                <div className={MODAL_CARD}>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">Triage classification</p>
                  <p className="mt-1 text-sm font-medium text-[#FAFAFA]">100% Category Accuracy</p>
                </div>
              </div>
              <div className="overflow-hidden rounded-lg border border-[#262930] bg-[#111215]">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#262930] font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 font-medium">Category</th>
                      <th scope="col" className="px-4 py-2.5 text-right font-medium">Cases</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#262930] text-zinc-300">
                    {BENCHMARK_ROWS.map(([category, cases]) => (
                      <tr key={category}>
                        <td className="px-4 py-2">{category}</td>
                        <td className="px-4 py-2 text-right font-mono text-zinc-400">{cases}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="border-t border-[#262930] font-mono text-[11px] text-zinc-400">
                    <tr>
                      <td className="px-4 py-2.5">Total</td>
                      <td className="px-4 py-2.5 text-right">30</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
              <p className="text-[11px] leading-relaxed text-zinc-500">
                Offline smoke baseline from the 30-case dataset. Live benchmark mode requires an LLM key; sandbox
                verification is optional and reported separately.
              </p>
            </div>
          ) : null}

          {modal === "docs" ? (
            <div className="space-y-4">
              <section>
                <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">CLI</p>
                <pre className={`${CODE_BLOCK} mt-1.5`}>{DOCS_CLI}</pre>
              </section>
              <section>
                <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">Streaming diagnosis</p>
                <pre className={`${CODE_BLOCK} mt-1.5`}>{DOCS_API}</pre>
                <p className="mt-2 text-[11px] leading-relaxed text-zinc-500">
                  The endpoint emits server-sent stage events followed by the final diagnosis JSON.
                </p>
              </section>
            </div>
          ) : null}

          {modal === "github" ? (
            <div className="space-y-4">
              <p className="text-xs leading-relaxed text-zinc-400">
                Run TracePilot in GitHub Actions with repository secrets. CI summary output can be appended to the
                workflow step summary and uploaded as an artifact.
              </p>
              <pre className={CODE_BLOCK}>{GITHUB_SNIPPET}</pre>
              <p className="text-[11px] leading-relaxed text-zinc-500">
                Optional PR or issue comments use a GitHub token with write permission. Fork pull requests do not
                receive repository secrets.
              </p>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function Landing({
  health,
  healthState,
  onLaunch,
  onTrySample,
  onRefreshHealth,
  session,
  onSessionSubmit,
  onGuestSession,
  onSignOut,
}: LandingProps) {
  const [modal, setModal] = useState<InfoModalId | null>(null);
  const [sessionModal, setSessionModal] = useState<SessionModalMode | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const profileRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        onTrySample();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onTrySample]);

  useEffect(() => {
    if (!modal) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setModal(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [modal]);

  useEffect(() => {
    if (!profileOpen) {
      return;
    }
    const onPointerDown = (event: MouseEvent) => {
      if (profileRef.current && !profileRef.current.contains(event.target as Node)) {
        setProfileOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setProfileOpen(false);
      }
    };
    window.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [profileOpen]);

  const statusDot =
    healthState === "online" ? "bg-emerald-400" : healthState === "loading" ? "bg-amber-400" : "bg-rose-400";
  const statusLabel = healthState === "online" ? "Live" : healthState === "loading" ? "Checking" : "Offline";
  const navLink = "text-sm text-zinc-400 transition-colors hover:text-white";

  return (
    <div
      className="scrollbar-thin h-full overflow-y-auto bg-[#111215] text-[#FAFAFA]"
      aria-label="TracePilot — Autonomous CI/CD & ML failure debugging agent"
    >
      <div className="relative flex min-h-full flex-col">
        <div aria-hidden="true" className="landing-grid pointer-events-none absolute inset-0" />

        <header className="sticky top-0 z-40 flex h-14 shrink-0 items-center border-b border-[#262930] bg-[#111215]/80 backdrop-blur-md">
          <div className="mx-auto flex h-full w-full max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
            <div className="flex min-w-0 items-center gap-7">
              <Brand />
              <nav aria-label="Product information" className="hidden items-center gap-5 md:flex">
                <button type="button" onClick={() => setModal("features")} className={navLink}>Features</button>
                <button type="button" onClick={() => setModal("benchmark")} className={navLink}>Benchmark</button>
                <button type="button" onClick={() => setModal("docs")} className={navLink}>Docs</button>
                <button type="button" onClick={() => setModal("github")} className={navLink}>GitHub</button>
              </nav>
            </div>

            <div className="flex shrink-0 items-center gap-2.5">
              <button
                type="button"
                onClick={onRefreshHealth}
                title={`TracePilot v${health?.version ?? "0.1.0"} — refresh /healthz`}
                aria-label={`TracePilot /healthz: ${statusLabel}`}
                className="inline-flex h-8 items-center gap-2 rounded-full border border-[#262930] bg-[#1C1E24] px-2.5 font-mono text-[11px] text-zinc-400 transition-colors hover:border-zinc-700 hover:text-zinc-200"
              >
                <span className={`h-1.5 w-1.5 rounded-full ${statusDot}`} aria-hidden="true" />
                <span className="hidden sm:inline">{statusLabel}</span>
              </button>

              {session ? (
                <div className="relative" ref={profileRef}>
                  <button
                    type="button"
                    onClick={() => setProfileOpen((open) => !open)}
                    title={session.displayName}
                    aria-label={`Account menu for ${session.displayName}`}
                    aria-haspopup="menu"
                    aria-expanded={profileOpen}
                    className="relative grid h-9 w-9 place-items-center rounded-full border border-[#262930] bg-[#1C1E24] text-zinc-300 transition-colors hover:border-zinc-600 hover:text-white"
                  >
                    <UserRound className="h-4 w-4" aria-hidden="true" />
                  </button>

                  {profileOpen ? (
                    <div
                      role="menu"
                      aria-label="Account menu"
                      className="animate-in fade-in slide-in-from-bottom-2 absolute right-0 top-11 z-50 w-56 overflow-hidden rounded-xl border border-[#262930] bg-[#16181D] text-left shadow-2xl"
                    >
                      <div className="border-b border-[#262930] px-4 py-3">
                        <p className="truncate text-xs font-medium text-[#FAFAFA]">{session.displayName}</p>
                        <p className="mt-1 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                          {session.kind === "guest" ? "Guest session" : "GitHub session"} · this tab
                        </p>
                      </div>
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setProfileOpen(false);
                          onSignOut();
                        }}
                        className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-xs text-zinc-300 transition-colors hover:bg-[#1C1E24] hover:text-white"
                      >
                        <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                        Sign out
                      </button>
                    </div>
                  ) : null}
                </div>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => setSessionModal("login")}
                    className="inline-flex h-8 items-center rounded-full px-2.5 text-sm text-zinc-400 transition-colors hover:text-white"
                  >
                    Log in
                  </button>
                  <button
                    type="button"
                    onClick={() => setSessionModal("signup")}
                    className="inline-flex h-8 items-center justify-center rounded-full bg-[#FAFAFA] px-4 text-xs font-semibold text-[#111215] transition-colors hover:bg-zinc-200"
                  >
                    Sign up
                  </button>
                </>
              )}
            </div>
          </div>
        </header>

        <main className="relative z-10 flex-1">
          <section className="max-w-4xl mx-auto pt-24 pb-16 text-center px-6">
            <p
              className="animate-linear-reveal inline-flex items-center rounded-full border border-[#2A2C32] bg-[#16171B] px-3 py-1 font-mono text-[11px] uppercase tracking-[0.14em] text-zinc-400"
              style={{ animationDelay: "0ms" }}
            >
              AUTOMATED CI &amp; PYTORCH DEBUGGER
            </p>
            <h1
              className="animate-linear-reveal font-editorial mt-6 text-5xl sm:text-7xl md:text-[80px] font-normal tracking-[-0.03em] leading-[1.03] bg-gradient-to-b from-white via-zinc-100 to-zinc-400 bg-clip-text text-transparent"
              style={{ animationDelay: "110ms" }}
            >
              Debug CI failures faster.
            </h1>
            <p
              className="animate-linear-reveal mt-6 text-base sm:text-lg text-zinc-400 max-w-2xl mx-auto"
              style={{ animationDelay: "220ms" }}
            >
              Paste a stack trace. Get grounded root-cause analysis and a verified unified diff.
            </p>
            <div
              className="animate-linear-reveal mt-9 flex items-center justify-center gap-3.5"
              style={{ animationDelay: "320ms" }}
            >
              <button
                type="button"
                onClick={onLaunch}
                title="Launch Console"
                className="inline-flex items-center justify-center bg-white text-black hover:bg-zinc-200 font-medium px-6 py-3 rounded-full text-sm transition-colors"
              >
                Open Console →
              </button>
              <button
                type="button"
                onClick={onTrySample}
                title="Try 1-Click Sample Failure"
                aria-label="Try 1-Click Sample Failure"
                className="flex items-center justify-center gap-2 bg-[#16171B] text-zinc-200 border border-[#2A2C32] hover:bg-[#1E2026] px-6 py-3 rounded-full text-sm transition-colors"
              >
                Try Sample
                <kbd className="rounded border border-[#2A2C32] bg-[#0D0E11] px-1.5 py-0.5 font-mono text-[10px] font-normal text-zinc-400">
                  Ctrl+S
                </kbd>
              </button>
            </div>
          </section>

          <EcosystemMarquee />

          <LifecycleCycle />
        </main>

        <footer className="relative z-10 mx-auto max-w-5xl px-6 py-10 text-center">
          <div className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 font-mono text-xs text-zinc-500">
            <span>93.3% Recall@5</span>
            <span aria-hidden="true">·</span>
            <span>100% Category Accuracy</span>
            <span aria-hidden="true">·</span>
            <span>Docker Isolated Sandbox</span>
            <span aria-hidden="true">·</span>
            <span>AST-Aware Retrieval</span>
            <span aria-hidden="true">·</span>
            <span>CI/CD Automated</span>
          </div>
        </footer>
      </div>

      {modal ? <InfoModal modal={modal} onClose={() => setModal(null)} /> : null}
      {sessionModal ? (
        <SessionModal
          key={sessionModal}
          mode={sessionModal}
          onClose={() => setSessionModal(null)}
          onSubmit={(displayName) => {
            onSessionSubmit(displayName);
            setSessionModal(null);
          }}
          onGuest={() => {
            onGuestSession();
            setSessionModal(null);
          }}
        />
      ) : null}
    </div>
  );
}
