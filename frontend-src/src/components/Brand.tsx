import { cn } from "../lib/cn";

interface BrandProps {
  size?: "sm" | "md";
  className?: string;
}

export function Brand({ size = "md", className }: BrandProps) {
  const iconSize = size === "sm" ? "h-5 w-5" : "h-6 w-6";
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <svg
        viewBox="0 0 24 24"
        aria-hidden="true"
        focusable="false"
        className={cn("shrink-0 text-[#FAFAFA]", iconSize)}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="miter"
      >
        <path d="M12 2.5 21 7.5v9L12 21.5 3 16.5v-9L12 2.5Z" />
        <path d="M12 6.25 17.75 9.5v5L12 17.75 6.25 14.5v-5L12 6.25Z" />
        <path d="M3 7.5 12 12.5l9-5" />
        <path d="M12 12.5v9" />
      </svg>
      <span className="text-[15px] font-semibold tracking-tight text-[#FAFAFA]">TracePilot</span>
    </span>
  );
}
