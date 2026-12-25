import type { ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { cn } from "../lib/cn";

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("h-4 w-4 animate-spin", className)} aria-hidden="true" />;
}

interface SwitchProps {
  id?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  label?: ReactNode;
  disabled?: boolean;
  title?: string;
  className?: string;
}

export function Switch({ id, checked, onChange, label, disabled, title, className }: SwitchProps) {
  return (
    <label
      htmlFor={id}
      title={title}
      className={cn(
        "inline-flex select-none items-center gap-2 text-xs",
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer",
        className,
      )}
    >
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative shrink-0 rounded-full border transition-colors duration-150",
          checked
            ? "border-zinc-300 bg-zinc-600"
            : "border-[#262930] bg-[#1C1E24]",
        )}
        style={{ height: "18px", width: "32px" }}
      >
        <span
          className={cn(
            "absolute top-1/2 block h-3 w-3 -translate-y-1/2 rounded-full transition-all duration-150",
            checked ? "left-[16px] bg-[#FAFAFA]" : "left-[2px] bg-zinc-500",
          )}
        />
      </button>
      {label ? <span className="text-zinc-300">{label}</span> : null}
    </label>
  );
}
