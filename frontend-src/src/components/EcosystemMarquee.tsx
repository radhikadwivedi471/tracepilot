import type { ReactNode } from "react";

interface StackItem {
  id: string;
  label: string;
  color: string;
  icon: ReactNode;
}

function StackIcon({ id }: { id: string }) {
  const common = {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
    focusable: false,
    className: "h-5 w-5 shrink-0",
  };

  switch (id) {
    case "pytorch":
      return (
        <svg {...common}>
          <path d="M12 3c2.2 2.6 3.4 4.5 3.4 6.2A3.4 3.4 0 0 1 12 12.6a3.4 3.4 0 0 1-3.4-3.4C8.6 7.5 9.8 5.6 12 3Z" />
          <path d="M12 12.6c3.8 0 6.6 2.2 6.6 4.6A4.6 4.6 0 0 1 14 21h-4a4.6 4.6 0 0 1-4.6-3.8c0-2.4 2.8-4.6 6.6-4.6Z" />
        </svg>
      );
    case "cuda":
      return (
        <svg {...common}>
          <rect x="7" y="7" width="10" height="10" rx="2" />
          <path d="M9 2v5M15 2v5M9 17v5M15 17v5M2 9h5M2 15h5M17 9h5M17 15h5" />
          <path d="M10 12h4M12 10v4" />
        </svg>
      );
    case "github-actions":
      return (
        <svg {...common}>
          <circle cx="6" cy="12" r="2.5" />
          <circle cx="18" cy="6" r="2.5" />
          <circle cx="18" cy="18" r="2.5" />
          <path d="M8.5 12h3.5a3 3 0 0 0 3-3V8.5M8.5 12H12a3 3 0 0 1 3 3v1.5" />
        </svg>
      );
    case "docker":
      return (
        <svg {...common}>
          <rect x="4" y="10" width="4" height="4" rx="0.5" />
          <rect x="9" y="10" width="4" height="4" rx="0.5" />
          <rect x="14" y="10" width="4" height="4" rx="0.5" />
          <rect x="9" y="5" width="4" height="4" rx="0.5" />
          <path d="M3 14h18l-1.5 4.5H6.5L3 14Z" />
        </svg>
      );
    case "fastapi":
      return (
        <svg {...common}>
          <path d="M13 2 5 13.5h6L10 22l8-11.5h-6L13 2Z" />
        </svg>
      );
    case "chromadb":
      return (
        <svg {...common}>
          <ellipse cx="12" cy="5" rx="7" ry="3" />
          <path d="M5 5v5c0 1.7 3.1 3 7 3s7-1.3 7-3V5" />
          <path d="M5 10v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5" />
          <path d="M5 15v4c0 1.7 3.1 3 7 3s7-1.3 7-3v-4" />
        </svg>
      );
    case "pytest":
      return (
        <svg {...common}>
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="m7 9 2.5 2L7 13M12.5 14H17" />
        </svg>
      );
    case "python-ast":
      return (
        <svg {...common}>
          <path d="M12 7v4M6.5 16v-2.5h11V16M12 11v3" />
          <circle cx="12" cy="5" r="2" />
          <rect x="4" y="16" width="5" height="4" rx="1" stroke="#FFD43B" />
          <rect x="15" y="16" width="5" height="4" rx="1" stroke="#FFD43B" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <path d="M4 6h7l3 3h6M4 18h7l3-3h6" />
          <path d="M17 6v3M17 15v3" />
        </svg>
      );
  }
}

const STACK_ITEMS: StackItem[] = [
  { id: "pytorch", label: "PyTorch", color: "#EE4C2C", icon: <StackIcon id="pytorch" /> },
  { id: "cuda", label: "CUDA", color: "#76B900", icon: <StackIcon id="cuda" /> },
  {
    id: "github-actions",
    label: "GitHub Actions",
    color: "#2088FF",
    icon: <StackIcon id="github-actions" />,
  },
  { id: "docker", label: "Docker", color: "#2496ED", icon: <StackIcon id="docker" /> },
  { id: "fastapi", label: "FastAPI", color: "#009688", icon: <StackIcon id="fastapi" /> },
  { id: "chromadb", label: "ChromaDB", color: "#F59E0B", icon: <StackIcon id="chromadb" /> },
  { id: "pytest", label: "pytest", color: "#0A9EDC", icon: <StackIcon id="pytest" /> },
  {
    id: "python-ast",
    label: "Python AST",
    color: "#3776AB",
    icon: <StackIcon id="python-ast" />,
  },
];

function MarqueeGroup({ duplicate = false }: { duplicate?: boolean }) {
  return (
    <div
      className="flex shrink-0 items-center"
      aria-hidden={duplicate ? "true" : undefined}
    >
      {STACK_ITEMS.map((item) => (
        <div
          key={item.id}
          className="flex select-none items-center gap-2.5 whitespace-nowrap px-7 text-sm font-medium text-zinc-300"
        >
          <span className="inline-flex shrink-0 items-center justify-center" style={{ color: item.color }}>
            {item.icon}
          </span>
          <span>{item.label}</span>
        </div>
      ))}
    </div>
  );
}

export function EcosystemMarquee() {
  return (
    <div
      role="region"
      aria-label="Built for modern ML and CI/CD stacks"
      className="relative z-10 mt-16 w-full border-y border-[#262930]/70 bg-[#16181D] py-4"
    >
      <p className="sr-only">BUILT FOR MODERN ML &amp; CI/CD STACKS</p>
      <div className="ecosystem-marquee relative overflow-hidden">
        <div className="ecosystem-marquee-track flex w-max">
          <MarqueeGroup />
          <MarqueeGroup duplicate />
        </div>
      </div>
    </div>
  );
}
