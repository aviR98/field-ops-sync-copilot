import { HTMLAttributes } from "react";
import { cn } from "../../lib/utils.ts";

export type BadgeTone = "neutral" | "emerald" | "amber" | "rose" | "indigo";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-zinc-100 text-zinc-700 border-zinc-200/80",
  emerald: "bg-emerald-50 text-emerald-700 border-emerald-200/80",
  amber: "bg-amber-50 text-amber-700 border-amber-200/80",
  rose: "bg-rose-50 text-rose-700 border-rose-200/80",
  indigo: "bg-indigo-50 text-indigo-700 border-indigo-200/80",
};

export function statusToTone(status: string): BadgeTone {
  switch (status) {
    case "auto_approved":
    case "approved":
    case "synced":
    case "closed":
    case "active":
    case "low":
      return "emerald";
    case "needs_review":
    case "quarantined":
    case "pending":
    case "retry_scheduled":
    case "half_open":
    case "high":
    case "medium":
      return "amber";
    case "rejected":
    case "failed":
    case "critical":
    case "open":
    case "revoked":
      return "rose";
    case "replayed":
      return "indigo";
    default:
      return "neutral";
  }
}

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
}

export function Badge({ tone = "neutral", className, children, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap",
        TONE_CLASSES[tone],
        className
      )}
      {...props}
    >
      {children}
    </span>
  );
}
