import { Check, Copy } from "lucide-react";
import { MouseEvent, useEffect, useState } from "react";
import { cn } from "../../lib/utils.ts";

interface CopyButtonProps {
  value: string;
  label?: string;
  className?: string;
}

export function CopyButton({ value, label = "Copy", className }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(timer);
  }, [copied]);

  async function handleCopy(e: MouseEvent<HTMLButtonElement>) {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <button
      type="button"
      onClick={(e) => void handleCopy(e)}
      title={copied ? "Copied" : `${label}: ${value}`}
      aria-label={copied ? "Copied" : `${label} ${value}`}
      className={cn(
        "inline-flex h-6 w-6 items-center justify-center rounded border border-transparent text-zinc-400 transition-colors hover:border-zinc-200 hover:bg-zinc-100 hover:text-zinc-700 cursor-pointer",
        copied && "text-emerald-600 hover:text-emerald-600",
        className
      )}
    >
      {copied ? <Check className="h-3.5 w-3.5" strokeWidth={1.75} /> : <Copy className="h-3.5 w-3.5" strokeWidth={1.5} />}
    </button>
  );
}
