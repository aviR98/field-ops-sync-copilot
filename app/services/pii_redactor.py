"""Deterministic pre-LLM PII scrubbing for field operations notes."""

import re
from typing import Any

from pydantic import BaseModel, Field

EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
)
AADHAAR_PATTERN = re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")
PAN_PATTERN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
IPV4_PATTERN = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"
)
SECRET_TOKEN_PATTERN = re.compile(
    r"\b(?:fops_live_[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{16,}|"
    r"ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"
)
CARD_CANDIDATE_PATTERN = re.compile(r"\b(?:\d[ -]*?){13,16}\b")

# Matches international (+91-98..., +1 (415) 555-0199) and 10-digit mobile/landline formats
# while avoiding 5-digit SKUs (SKU-90210) or currency amounts (Rs 55,000).
PHONE_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"\+\d{1,3}[\s.-]?(?:\(\d{2,4}\)|\d{2,5})(?:[\s.-]?\d{2,5}){1,3}"
    r"|"
    r"(?:\(\d{3}\)\s*\d{3}[\s.-]?\d{4})"
    r"|"
    r"(?<!SKU-)(?<!#)(?<![₹$])\b(?:0?\d{10}|[6-9]\d{4}[\s.-]?\d{5})\b"
    r")"
)

# Matches explicit named person references such as "mgr Priya Nair", "contact Rahul",
# "signed off by Deepa K.", "operator: Vikram Rao", or "supervisor Amit Verma".
PERSON_PATTERN = re.compile(
    r"\b(?P<prefix>(?:mgr|manager|contact|supervisor|operator|technician|tech|"
    r"emergency\s+lead|lead|reported\s+by|assigned\s+to|signed\s+off\s+by|escalated\s+to|"
    r"confirmed\s+by|verified\s+by|approved\s+by)"
    r"(?:\s*:\s*|\s+))"
    r"(?P<name>[A-Z][a-z]{1,20}(?:\s+(?:[A-Z][a-z]{1,20}|[A-Z]\.))?)\b",
    flags=re.IGNORECASE,
)

# Matches unprefixed Title-Case full names paired with human action verbs.
CONTEXT_PERSON_PATTERN = re.compile(
    r"\b(?P<name>[A-Z][a-z]{2,18}\s+[A-Z][a-z]{2,18})"
    r"(?=\s+(?:called|reported|confirmed|verified|signed|flagged|approved|inspected|asked|notified)\b)"
)

NON_PERSON_TOKENS: frozenset[str] = frozenset(
    {
        "asap",
        "immediately",
        "team",
        "desk",
        "support",
        "erp",
        "ops",
        "warehouse",
        "store",
        "bay",
        "dock",
        "zone",
        "station",
        "line",
        "unit",
        "floor",
        "shift",
        "today",
        "tomorrow",
        "urgent",
        "critical",
        "routine",
        "safety",
        "cold",
        "storage",
        "freezer",
        "scanner",
        "printer",
        "forklift",
        "conveyor",
        "barcode",
        "pallet",
        "compliance",
        "audit",
        "seal",
        "shortage",
        "on",
        "at",
        "via",
        "for",
    }
)


def _passes_luhn(digits: str) -> bool:
    """Validate 13-16 digit sequence with Luhn checksum to avoid false positives."""
    if not (13 <= len(digits) <= 16) or not digits.isdigit():
        return False
    total = 0
    reverse = digits[::-1]
    for idx, ch in enumerate(reverse):
        val = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


class RedactionResult(BaseModel):
    """Structured outcome of pre-LLM PII redaction."""

    redacted_text: str
    redaction_count: int = Field(ge=0)
    entity_types_found: list[str] = Field(default_factory=list)


def redact_pii(text: str) -> RedactionResult:
    """Scrub emails, phones, gov IDs, payment cards, tokens, IPs, and person names."""
    if not text:
        return RedactionResult(redacted_text="", redaction_count=0, entity_types_found=[])

    redacted = text
    total_count = 0
    entity_types: list[str] = []

    redacted, secret_hits = SECRET_TOKEN_PATTERN.subn("[REDACTED_SECRET]", redacted)
    if secret_hits > 0:
        total_count += secret_hits
        entity_types.append("SECRET")

    redacted, email_hits = EMAIL_PATTERN.subn("[REDACTED_EMAIL]", redacted)
    if email_hits > 0:
        total_count += email_hits
        entity_types.append("EMAIL")

    redacted, aadhaar_hits = AADHAAR_PATTERN.subn("[REDACTED_GOV_ID]", redacted)
    if aadhaar_hits > 0:
        total_count += aadhaar_hits
        entity_types.append("GOV_ID")

    redacted, pan_hits = PAN_PATTERN.subn("[REDACTED_GOV_ID]", redacted)
    if pan_hits > 0:
        total_count += pan_hits
        if "GOV_ID" not in entity_types:
            entity_types.append("GOV_ID")

    card_hits = 0

    def _replace_card(match: re.Match[str]) -> str:
        nonlocal card_hits
        raw = match.group(0)
        digits = "".join(ch for ch in raw if ch.isdigit())
        if _passes_luhn(digits):
            card_hits += 1
            return "[REDACTED_CARD]"
        return raw

    redacted = CARD_CANDIDATE_PATTERN.sub(_replace_card, redacted)
    if card_hits > 0:
        total_count += card_hits
        entity_types.append("CARD")

    redacted, ip_hits = IPV4_PATTERN.subn("[REDACTED_IP]", redacted)
    if ip_hits > 0:
        total_count += ip_hits
        entity_types.append("IP")

    redacted, phone_hits = PHONE_PATTERN.subn("[REDACTED_PHONE]", redacted)
    if phone_hits > 0:
        total_count += phone_hits
        entity_types.append("PHONE")

    person_hits = 0

    def _replace_person(match: re.Match[str]) -> str:
        nonlocal person_hits
        prefix = match.group("prefix")
        candidate = match.group("name")
        words = [part.rstrip(".").lower() for part in candidate.split()]
        if not words or any(word in NON_PERSON_TOKENS for word in words):
            return match.group(0)
        # Require at least one capitalized word in the original text for person names.
        if not any(part[0].isupper() for part in candidate.split() if part):
            return match.group(0)
        person_hits += 1
        return f"{prefix}[REDACTED_PERSON]"

    redacted = PERSON_PATTERN.sub(_replace_person, redacted)

    def _replace_context_person(match: re.Match[str]) -> str:
        nonlocal person_hits
        candidate = match.group("name")
        words = [part.lower() for part in candidate.split()]
        if any(word in NON_PERSON_TOKENS for word in words):
            return candidate
        person_hits += 1
        return "[REDACTED_PERSON]"

    redacted = CONTEXT_PERSON_PATTERN.sub(_replace_context_person, redacted)
    if person_hits > 0:
        total_count += person_hits
        entity_types.append("PERSON")

    return RedactionResult(
        redacted_text=redacted,
        redaction_count=total_count,
        entity_types_found=entity_types,
    )


def redact_json_values(value: Any) -> Any:
    """Recursively scrub PII inside arbitrary JSON dictionaries and lists."""
    if isinstance(value, str):
        return redact_pii(value).redacted_text
    if isinstance(value, list):
        return [redact_json_values(item) for item in value]
    if isinstance(value, dict):
        return {k: redact_json_values(v) for k, v in value.items()}
    return value
