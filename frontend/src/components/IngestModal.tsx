import { X } from "lucide-react";
import { Button } from "./ui/Button.tsx";

interface IngestModalProps {
  open: boolean;
  draft: string;
  onDraftChange: (val: string) => void;
  onSelectPreset: (preset: "hitl" | "routine" | "drift") => void;
  onSend: () => void;
  onClose: () => void;
}

export function IngestModal({
  open,
  draft,
  onDraftChange,
  onSelectPreset,
  onSend,
  onClose,
}: IngestModalProps) {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/35 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="Ingest Test Event"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-2xl rounded-xl border border-zinc-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-200/80 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">Ingest Test Event</h2>
            <p className="text-xs text-zinc-500">
              Send a mobile audit payload through <span className="font-mono">POST /ingest</span>.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-zinc-200/80 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 cursor-pointer"
          >
            <X className="h-4 w-4" strokeWidth={1.5} />
          </button>
        </div>

        <div className="space-y-3 p-5">
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" onClick={() => onSelectPreset("hitl")}>
              Preset: High-Value + PII
            </Button>
            <Button variant="secondary" size="sm" onClick={() => onSelectPreset("routine")}>
              Preset: Routine Audit
            </Button>
            <Button variant="secondary" size="sm" onClick={() => onSelectPreset("drift")}>
              Preset: Schema Drift (202)
            </Button>
          </div>

          <textarea
            aria-label="Test event JSON payload"
            spellCheck={false}
            value={draft}
            onChange={(e) => onDraftChange(e.target.value)}
            className="min-h-[220px] w-full rounded-lg border border-zinc-200/90 bg-zinc-950 p-3 font-mono text-xs leading-relaxed text-zinc-100 outline-none focus:border-zinc-900"
          />
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-zinc-200/80 bg-zinc-50/70 px-5 py-3">
          <Button variant="secondary" size="md" onClick={onClose}>
            Close
          </Button>
          <Button variant="primary" size="md" onClick={onSend}>
            Send Event
          </Button>
        </div>
      </div>
    </div>
  );
}
