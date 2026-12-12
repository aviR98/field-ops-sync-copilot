const LABEL_OVERRIDES: Record<string, string> = {
  auto_approved: "Auto-Approved",
  needs_review: "Needs Review",
  not_extracted: "Not Extracted",
  approved: "Approved",
  rejected: "Rejected",
  quarantined: "Quarantined",
  replayed: "Replayed",
  pending: "Pending",
  retry_scheduled: "Retry Scheduled",
  synced: "Synced",
  failed: "Failed",
  equipment_failure: "Equipment Failure",
  inventory_shrinkage: "Inventory Shrinkage",
  safety_hazard: "Safety Hazard",
  compliance_gap: "Compliance Gap",
  routine_audit: "Routine Audit",
  field_tech: "Field Technician",
  ops_manager: "Ops Manager",
  admin: "Admin",
  closed: "Closed",
  open: "Open",
  half_open: "Half-Open",
  heuristic: "Offline Heuristic",
  ollama: "Ollama (Local LLM)",
  openai: "OpenAI-Compatible",
};

export function formatStatusLabel(value: string): string {
  if (value in LABEL_OVERRIDES) {
    return LABEL_OVERRIDES[value];
  }
  return value
    .split("_")
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

export function formatInr(amount: number | null): string {
  if (amount === null || Number.isNaN(amount)) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(amount);
}

export function formatTimestamp(isoString: string | null): string {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return isoString;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(parsed);
}
