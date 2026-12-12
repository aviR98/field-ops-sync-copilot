import { ReactNode } from "react";

export function renderHighlightedEvidence(text: string, spans: string[]): ReactNode {
  const validSpans = spans.filter((s) => s.length > 0 && text.includes(s));
  if (validSpans.length === 0) return text;
  const primary = validSpans[0];
  const idx = text.indexOf(primary);
  if (idx === -1) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="rounded bg-amber-100 px-1 py-0.5 font-medium text-amber-950">
        {primary}
      </mark>
      {text.slice(idx + primary.length)}
    </>
  );
}
