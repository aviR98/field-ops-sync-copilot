import { AlertOctagon, RotateCcw, Wand2 } from "lucide-react";
import { QuarantinedEventRecord } from "../api.ts";
import { formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { Badge } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { Drawer } from "./ui/Drawer.tsx";

interface QuarantineDrawerProps {
  item: QuarantinedEventRecord | null;
  draftJson: string;
  onDraftChange: (value: string) => void;
  onSuggestFix: (quarantineId: number) => void;
  onReplay: (quarantineId: number) => void;
  onClose: () => void;
}

export function QuarantineDrawer({
  item,
  draftJson,
  onDraftChange,
  onSuggestFix,
  onReplay,
  onClose,
}: QuarantineDrawerProps) {
  return (
    <Drawer
      open={item !== null}
      onClose={onClose}
      title={item ? `Quarantine #${item.id}` : "Quarantine Inspector"}
      subtitle={item ? `${item.source_hint ?? "unknown source"} · ${formatTimestamp(item.created_at)}` : undefined}
      headerExtra={
        item && <Badge tone="amber">{formatStatusLabel(item.status)}</Badge>
      }
      footer={
        item && (
          <>
            <Button variant="secondary" onClick={() => onSuggestFix(item.id)}>
              <Wand2 className="h-3.5 w-3.5" strokeWidth={1.5} />
              <span>Insert Missing Fields</span>
            </Button>
            <Button variant="primary" onClick={() => onReplay(item.id)}>
              <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.5} />
              <span>Patch &amp; Replay</span>
            </Button>
          </>
        )
      }
    >
      {item && (
        <div className="space-y-4">
          <div className="flex items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50/90 p-3 text-xs text-rose-800">
            <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" strokeWidth={1.75} />
            <div>
              <div className="font-semibold">Schema Validation Failure</div>
              <div className="mt-0.5 font-mono text-[11px]">{item.error_reason}</div>
            </div>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor={`quarantine-json-${item.id}`}
              className="block text-[11px] font-medium uppercase tracking-wider text-zinc-500"
            >
              Editable JSON Payload
            </label>
            <p className="text-xs text-zinc-500">
              Patch missing required keys or click <strong>Insert Missing Fields</strong>, then
              replay into verified events.
            </p>
            <textarea
              id={`quarantine-json-${item.id}`}
              aria-label={`Quarantine JSON ${item.id}`}
              spellCheck={false}
              value={draftJson}
              onChange={(e) => onDraftChange(e.target.value)}
              className="min-h-[260px] w-full rounded-lg border border-zinc-200/90 bg-zinc-950 p-3 font-mono text-xs leading-relaxed text-zinc-100 outline-none focus:border-zinc-900"
            />
          </div>
        </div>
      )}
    </Drawer>
  );
}
