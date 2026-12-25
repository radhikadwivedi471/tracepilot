import { useEffect, useState } from "react";
import { FileText, Search, ShieldCheck, Terminal } from "lucide-react";
import { cn } from "../lib/cn";

const STAGE_MS = 3500;
const CLICK_MS = 800;

const TABS = [
  { id: "share", label: "01. Share the Crash", icon: FileText },
  { id: "root-cause", label: "02. Find the Root Cause", icon: Search },
  { id: "verified-fix", label: "03. Get a Verified Fix", icon: ShieldCheck },
] as const;

const STAGE_POINTS = [
  { x: 68, y: 24 },
  { x: 42, y: 56 },
  { x: 74, y: 76 },
] as const;

const CRASH_TRACEBACK = `Traceback (most recent call last):
  File "mnist/main.py", line 42, in train
    output = model(data)
  File "mnist/main.py", line 25, in forward
    x = self.fc1(x)`;

const CRASH_ERROR =
  "RuntimeError: mat1 and mat2 shapes cannot be multiplied (64x1024 and 9216x128)";

function PointerCursor({
  x,
  y,
  clicking,
}: {
  x: number;
  y: number;
  clicking: boolean;
}) {
  return (
    <div
      aria-hidden="true"
      className="tour-cursor pointer-events-none absolute z-20 transition-all duration-700 ease-in-out"
      style={{ left: `${x}%`, top: `${y}%` }}
    >
      <div className="relative -translate-x-[3px] -translate-y-[2px]">
        <svg
          viewBox="0 0 24 28"
          fill="none"
          className={cn(
            "h-6 w-6 drop-shadow-[0_2px_6px_rgba(0,0,0,0.65)] transition-transform duration-150 ease-out",
            clicking ? "scale-90" : "scale-100",
          )}
        >
          <path
            d="M4 2.5 4 21.5 9.4 16.4 13.3 25 16.3 23.6 12.4 15 20 14.6 4 2.5Z"
            fill="#FAFAFA"
            stroke="#0D0E11"
            strokeWidth="1.8"
            strokeLinejoin="round"
          />
        </svg>
        {clicking ? (
          <span className="tour-ripple pointer-events-none absolute left-1/2 top-1/2 h-7 w-7 -translate-x-1/2 -translate-y-1/2 rounded-full border border-white/70" />
        ) : null}
      </div>
    </div>
  );
}

export function LifecycleCycle() {
  const [activeIndex, setActiveIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [clicking, setClicking] = useState(false);
  const [settled, setSettled] = useState(false);
  const [runId, setRunId] = useState(0);
  const [entered, setEntered] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setEntered(true), 80);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!playing) {
      return;
    }
    setClicking(false);
    setSettled(false);
    const pressTimer = window.setTimeout(() => setClicking(true), CLICK_MS);
    const releaseTimer = window.setTimeout(() => {
      setClicking(false);
      setSettled(true);
    }, CLICK_MS + 220);
    const advanceTimer = window.setTimeout(() => {
      setClicking(false);
      setSettled(false);
      setActiveIndex((index) => (index + 1) % TABS.length);
      setRunId((value) => value + 1);
    }, STAGE_MS);
    return () => {
      window.clearTimeout(pressTimer);
      window.clearTimeout(releaseTimer);
      window.clearTimeout(advanceTimer);
    };
  }, [activeIndex, playing, runId]);

  const handleTab = (index: number) => {
    if (index === activeIndex) {
      if (playing) {
        setPlaying(false);
        setClicking(false);
        return;
      }
      setPlaying(true);
      setClicking(false);
      setSettled(false);
      setRunId((value) => value + 1);
      return;
    }
    setActiveIndex(index);
    setPlaying(false);
    setClicking(false);
    setSettled(true);
    setRunId((value) => value + 1);
  };

  const point = entered ? STAGE_POINTS[activeIndex] : { x: 22, y: 82 };
  const activeTab = TABS[activeIndex];
  const pressed = clicking && (activeIndex === 0 || activeIndex === 2);
  const rootLineHot = activeIndex === 1;

  return (
    <section aria-labelledby="lifecycle-heading" className="mx-auto my-16 max-w-5xl px-6">
      <h2 id="lifecycle-heading" className="sr-only">
        TracePilot animated product tour
      </h2>

      <div
        id="tour-window"
        role="tabpanel"
        aria-labelledby={`tour-tab-${activeTab.id}`}
        className="animate-linear-reveal relative overflow-hidden rounded-xl border border-[#262930] bg-[#16181D]"
        style={{ animationDelay: "440ms" }}
      >
        <div className="flex h-9 items-center gap-2 border-b border-[#262930] bg-[#1C1E24] px-4">
          <span className="h-2.5 w-2.5 rounded-full bg-zinc-700" aria-hidden="true" />
          <span className="h-2.5 w-2.5 rounded-full bg-zinc-700" aria-hidden="true" />
          <span className="h-2.5 w-2.5 rounded-full bg-zinc-700" aria-hidden="true" />
          <span className="ml-1 truncate font-mono text-[11px] text-zinc-500">
            tracepilot / workspace / pytorch-examples
          </span>
        </div>

        <div className="grid min-h-[340px] grid-cols-12">
          <aside className="col-span-3 hidden flex-col border-r border-[#262930] bg-[#111215] p-3.5 text-xs sm:flex">
            <p className="px-2 pb-3 font-mono text-[10px] uppercase tracking-wider text-zinc-600">
              TracePilot Project
            </p>
            <nav
              role="tablist"
              aria-label="TracePilot product tour stages"
              aria-orientation="vertical"
              className="space-y-1"
            >
              {TABS.map((tab, index) => {
                const Icon = tab.icon;
                const active = index === activeIndex;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    id={`tour-tab-${tab.id}`}
                    aria-selected={active}
                    aria-controls="tour-window"
                    title={
                      active
                        ? playing
                          ? "Pause auto tour"
                          : "Resume auto tour"
                        : `Switch to ${tab.label}`
                    }
                    onClick={() => handleTab(index)}
                    className={cn(
                      "flex w-full items-center gap-2 rounded-md border px-2.5 py-2 text-left transition-colors duration-300",
                      active
                        ? "border-[#323640] bg-[#22252C] text-zinc-100"
                        : "border-transparent text-zinc-500 hover:border-[#262930] hover:bg-white/[0.03] hover:text-zinc-300",
                    )}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span className="min-w-0 leading-tight">{tab.label}</span>
                  </button>
                );
              })}
            </nav>
            <p
              aria-live="polite"
              className="mt-auto flex items-start gap-1.5 px-2 pt-4 font-mono text-[10px] leading-relaxed text-zinc-600"
            >
              <span
                aria-hidden="true"
                className={cn(
                  "mt-1 h-1.5 w-1.5 shrink-0 rounded-full transition-colors",
                  playing ? "bg-emerald-400" : "bg-zinc-600",
                )}
              />
              {playing ? "Auto tour" : "Paused · click active step to resume"}
            </p>
          </aside>

          <div className="relative col-span-12 min-h-[340px] p-6 sm:col-span-9">
            {activeIndex === 0 ? (
              <div key="share" className="animate-in fade-in flex h-full min-h-[292px] flex-col">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 min-w-0 flex-1 items-center gap-2 rounded-md border border-[#262930] bg-[#0D0E11] px-3 font-mono text-[11px] text-zinc-500 sm:w-[58%] sm:flex-none">
                    <Terminal className="h-3.5 w-3.5 shrink-0 text-zinc-500" aria-hidden="true" />
                    <span className="truncate">
                      {settled ? "mnist/main.py · failure.log" : "Paste Crash Log"}
                    </span>
                  </div>
                  <div
                    className={cn(
                      "inline-flex h-9 shrink-0 items-center rounded-md bg-[#FAFAFA] px-3.5 text-xs font-medium text-[#0D0E11] transition-transform duration-150",
                      pressed ? "scale-95" : "scale-100",
                    )}
                  >
                    Run Diagnosis
                  </div>
                </div>

                <div className="mt-4 flex-1 overflow-hidden rounded-lg border border-[#262930] bg-[#0D0E11]">
                  {settled ? (
                    <div key="crash-populated" className="animate-in fade-in">
                      <div className="flex items-center justify-between border-b border-[#262930] px-3 py-2 font-mono text-[10px] text-zinc-500">
                        <span>mnist/main.py</span>
                        <span className="text-rose-300">traceback</span>
                      </div>
                      <pre className="scrollbar-thin overflow-x-auto whitespace-pre p-3 font-mono text-[11px] leading-6 text-zinc-300">
                        {CRASH_TRACEBACK}
                      </pre>
                      <div className="mx-3 mb-3 rounded-md border border-rose-500/20 bg-rose-500/10 px-3 py-2 font-mono text-[11px] leading-relaxed text-rose-300">
                        {CRASH_ERROR}
                      </div>
                    </div>
                  ) : (
                    <div className="flex h-full min-h-[168px] items-center justify-center px-4 py-8 text-center font-mono text-[11px] text-zinc-600">
                      Waiting for crash log input...
                    </div>
                  )}
                </div>
              </div>
            ) : null}

            {activeIndex === 1 ? (
              <div key="root-cause" className="animate-in fade-in flex h-full min-h-[292px] flex-col">
                <div className="flex items-center justify-end gap-3">
                  <span
                    className={cn(
                      "inline-flex shrink-0 items-center rounded-full border border-amber-400/25 bg-amber-400/10 px-2.5 py-1 font-mono text-[10px] text-amber-200 transition-all duration-300",
                      settled ? "translate-y-0 opacity-100" : "-translate-y-1 opacity-0",
                    )}
                  >
                    Tensor Shape Mismatch · 99% Confidence
                  </span>
                </div>

                <div className="mt-4 overflow-hidden rounded-lg border border-[#262930] bg-[#0D0E11] font-mono text-[11px]">
                  <div className="flex items-center justify-between border-b border-[#262930] bg-[#0D0E11] px-3 py-2 text-[10px] text-zinc-500">
                    <span>mnist/main.py:L25</span>
                    <span className="text-emerald-300">2 citations</span>
                  </div>
                  <div className="py-1">
                    <div className="flex items-center gap-3 px-3 leading-6">
                      <span className="w-5 shrink-0 select-none text-right text-[10px] text-zinc-600">21</span>
                      <code className="scrollbar-thin flex-1 overflow-x-auto whitespace-pre text-zinc-400">
                        class Net(nn.Module):
                      </code>
                    </div>
                    <div className="flex items-center gap-3 px-3 leading-6">
                      <span className="w-5 shrink-0 select-none text-right text-[10px] text-zinc-600">22</span>
                      <code className="scrollbar-thin flex-1 overflow-x-auto whitespace-pre text-zinc-400">
                        {"    def __init__(self):"}
                      </code>
                    </div>
                    <div className="flex items-center gap-3 px-3 leading-6">
                      <span className="w-5 shrink-0 select-none text-right text-[10px] text-zinc-600">23</span>
                      <code className="scrollbar-thin flex-1 overflow-x-auto whitespace-pre text-zinc-400">
                        {"        super().__init__()"}
                      </code>
                    </div>
                    <div className="flex items-center gap-3 px-3 leading-6">
                      <span className="w-5 shrink-0 select-none text-right text-[10px] text-zinc-600">24</span>
                      <code className="scrollbar-thin flex-1 overflow-x-auto whitespace-pre text-zinc-400">
                        {"        self.pool = nn.MaxPool2d(2)"}
                      </code>
                    </div>
                    <div
                      className={cn(
                        "relative flex items-center gap-3 px-3 leading-6 transition-colors duration-300",
                        rootLineHot ? "bg-amber-400/10" : "bg-transparent",
                      )}
                    >
                      <span
                        aria-hidden="true"
                        className={cn(
                          "absolute inset-y-0 left-0 w-0.5 bg-amber-300 transition-opacity duration-300",
                          rootLineHot ? "opacity-100" : "opacity-0",
                        )}
                      />
                      <span className="w-5 shrink-0 select-none text-right text-[10px] text-zinc-500">25</span>
                      <code
                        className={cn(
                          "scrollbar-thin relative flex-1 overflow-x-auto whitespace-pre transition-colors duration-300",
                          rootLineHot ? "text-amber-200" : "text-zinc-400",
                        )}
                      >
                        {"        self.fc1 = nn.Linear(9216, 128)"}
                      </code>
                      {rootLineHot ? (
                        <span
                          aria-hidden="true"
                          className="tour-scan pointer-events-none absolute inset-y-0 left-0 w-1/3 bg-gradient-to-r from-transparent via-white/10 to-transparent"
                        />
                      ) : null}
                    </div>
                    <div className="flex items-center gap-3 px-3 leading-6">
                      <span className="w-5 shrink-0 select-none text-right text-[10px] text-zinc-600">26</span>
                      <code className="scrollbar-thin flex-1 overflow-x-auto whitespace-pre text-zinc-400">
                        {"        self.fc2 = nn.Linear(128, 10)"}
                      </code>
                    </div>
                  </div>
                </div>

                <p
                  className={cn(
                    "mt-3 text-[11px] leading-relaxed text-zinc-500 transition-opacity duration-300",
                    settled ? "opacity-100" : "opacity-0",
                  )}
                >
                  Feature map is 9216-wide while the classifier expects a 1024-wide input on{" "}
                  <span className="font-mono text-zinc-300">mnist/main.py:L25</span>.
                </p>
              </div>
            ) : null}

            {activeIndex === 2 ? (
              <div key="verified-fix" className="animate-in fade-in flex h-full min-h-[292px] flex-col">
                <div className="flex items-center justify-end gap-3">
                  <span
                    className={cn(
                      "inline-flex shrink-0 items-center gap-1.5 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-1 font-mono text-[10px] text-emerald-300 transition-all duration-300",
                      settled ? "translate-y-0 opacity-100" : "-translate-y-1 opacity-0",
                    )}
                  >
                    ✓ Sandbox Passed
                  </span>
                </div>

                <div
                  className={cn(
                    "mt-4 overflow-hidden rounded-lg border border-[#262930] bg-[#0D0E11] font-mono text-[11px] transition-opacity duration-300",
                    settled ? "opacity-100" : "opacity-75",
                  )}
                >
                  <div className="flex items-center justify-between border-b border-[#262930] bg-[#0D0E11] px-3 py-2 text-[10px] text-zinc-500">
                    <span>mnist/main.py · patch</span>
                    <span className={cn("transition-colors", settled ? "text-emerald-300" : "text-zinc-600")}>
                      {settled ? "verified" : "pending"}
                    </span>
                  </div>
                  <div className="space-y-1 p-3 leading-6">
                    <div className="text-zinc-500">--- a/mnist/main.py</div>
                    <div className="text-zinc-500">+++ b/mnist/main.py</div>
                    <div className="scrollbar-thin overflow-x-auto whitespace-pre rounded bg-rose-500/10 px-2 text-rose-300">
                      {"-         self.fc1 = nn.Linear(9216, 128)"}
                    </div>
                    <div
                      className={cn(
                        "scrollbar-thin overflow-x-auto whitespace-pre rounded bg-emerald-500/10 px-2 text-emerald-300 transition-opacity duration-300",
                        settled ? "opacity-100" : "opacity-40",
                      )}
                    >
                      {"+         self.fc1 = nn.Linear(1024, 128)"}
                    </div>
                  </div>
                </div>

                <div className="mt-4 flex items-center justify-end gap-3 pr-1">
                  <div
                    className={cn(
                      "inline-flex h-9 shrink-0 items-center justify-center rounded-md px-5 text-xs font-medium transition-all duration-150",
                      settled
                        ? "border border-emerald-500/25 bg-emerald-500/15 text-emerald-300"
                        : "bg-[#FAFAFA] text-[#0D0E11]",
                      pressed ? "scale-95" : "scale-100",
                    )}
                  >
                    {settled ? "Patch Applied ✓" : "Apply Verified Patch"}
                  </div>
                </div>
              </div>
            ) : null}

            <PointerCursor x={point.x} y={point.y} clicking={clicking} />
          </div>
        </div>
      </div>
    </section>
  );
}
