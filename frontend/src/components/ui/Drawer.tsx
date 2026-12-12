import { X } from "lucide-react";
import { ReactNode, useEffect } from "react";
import { cn } from "../../lib/utils.ts";

interface DrawerProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  headerExtra?: ReactNode;
  footer?: ReactNode;
  widthClass?: string;
  children: ReactNode;
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  headerExtra,
  footer,
  widthClass = "max-w-xl",
  children,
}: DrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-zinc-950/30 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className={cn(
          "flex h-full w-full flex-col border-l border-zinc-200 bg-white shadow-2xl",
          widthClass
        )}
      >
        <div className="flex items-start justify-between gap-4 border-b border-zinc-200/80 px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-sm font-semibold text-zinc-900">{title}</h2>
            {subtitle && (
              <p className="mt-0.5 truncate font-mono text-xs text-zinc-500">{subtitle}</p>
            )}
          </div>
          <div className="flex items-center gap-2">
            {headerExtra}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close drawer"
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-zinc-200/80 text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900 cursor-pointer"
            >
              <X className="h-4 w-4" strokeWidth={1.5} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>

        {footer && (
          <div className="flex items-center justify-end gap-2 border-t border-zinc-200/80 bg-zinc-50/70 px-5 py-3">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
