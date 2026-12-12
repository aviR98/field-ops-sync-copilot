"""Tenant-isolated hybrid retrieval combining BM25 lexical and dense semantic RRF."""

import hashlib
import math
import re
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ExtractedInsight, ProcessedEvent
from app.services.pii_redactor import redact_pii

EMBEDDING_DIM = 128
RRF_K = 60

TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
IDENTIFIER_PATTERN = re.compile(r"\b(?:sku|part|item)-[a-z0-9-]{3,16}\b", flags=re.IGNORECASE)

# Domain synonym clusters map conceptually related field-ops vocabulary onto shared concepts.
SEMANTIC_CONCEPTS: dict[str, tuple[str, ...]] = {
    "concept_cooling": (
        "cooling",
        "freezer",
        "compressor",
        "chiller",
        "refrigeration",
        "cold",
        "temp",
        "temperature",
        "thaw",
    ),
    "concept_failure": (
        "broken",
        "failed",
        "failure",
        "malfunction",
        "down",
        "outage",
        "fault",
        "error",
        "stopped",
        "offline",
        "defect",
        "kharab",
    ),
    "concept_shrinkage": (
        "missing",
        "shortage",
        "shrinkage",
        "lost",
        "stolen",
        "damaged",
        "variance",
        "spoilage",
        "write-off",
        "discrepancy",
    ),
    "concept_safety": (
        "safety",
        "hazard",
        "fire",
        "smoke",
        "spark",
        "leak",
        "spill",
        "electrical",
        "injury",
        "ehs",
    ),
    "concept_hardware": (
        "scanner",
        "barcode",
        "cradle",
        "printer",
        "thermal",
        "zebra",
        "forklift",
        "battery",
        "handheld",
        "conveyor",
    ),
    "concept_compliance": (
        "compliance",
        "audit",
        "seal",
        "certification",
        "fda",
        "fssai",
        "osha",
        "calibration",
        "sla",
    ),
}


class HybridSearchHit(BaseModel):
    """Ranked hybrid search result scoped to a single tenant."""

    event_id: int
    tenant_id: str
    idempotency_key: str
    site_code: str
    device_id: str
    lexical_score: float = Field(ge=0.0)
    semantic_score: float = Field(ge=0.0)
    rrf_score: float = Field(ge=0.0)
    redacted_snippet: str


def _tokenize(text: str) -> list[str]:
    """Extract lowercase tokens preserving hyphenated SKUs and site codes."""
    tokens = TOKEN_PATTERN.findall(text.lower())
    expanded: list[str] = []
    generic_prefixes = {"sku", "part", "item", "evt"}
    for tok in tokens:
        expanded.append(tok)
        if "-" in tok:
            expanded.extend(
                part for part in tok.split("-") if len(part) >= 2 and part not in generic_prefixes
            )
    return expanded


def _hash_into_bucket(feature: str, weight: float, vec: list[float]) -> None:
    """Deterministically project a feature into the fixed-width embedding vector."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    raw_int = int.from_bytes(digest, "little")
    bucket = raw_int % EMBEDDING_DIM
    sign = 1.0 if ((raw_int >> 8) & 1) == 0 else -1.0
    vec[bucket] += sign * weight


def embed_text(text: str) -> list[float]:
    """Compute a deterministic L2-normalized 128-dim semantic + subword embedding."""
    vec = [0.0] * EMBEDDING_DIM
    tokens = _tokenize(text)
    if not tokens:
        return vec

    token_set = set(tokens)
    for tok in tokens:
        _hash_into_bucket(f"w:{tok}", 1.0, vec)
        if len(tok) >= 4 and not any(ch.isdigit() for ch in tok):
            for idx in range(len(tok) - 2):
                _hash_into_bucket(f"g3:{tok[idx : idx + 3]}", 0.3, vec)

    for concept_name, terms in SEMANTIC_CONCEPTS.items():
        if any(term in token_set for term in terms):
            _hash_into_bucket(f"c:{concept_name}", 2.0, vec)

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        return [v / norm for v in vec]
    return vec


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Return clamped cosine similarity in [0.0, 1.0] for L2-normalized vectors."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    return max(0.0, min(1.0, dot))


def _build_searchable_text(
    event: ProcessedEvent,
    insight: ExtractedInsight | None,
) -> tuple[str, str]:
    """Return (full_searchable_text, redacted_snippet) guaranteeing zero PII exposure."""
    redacted_notes = (
        insight.redacted_notes
        if insight is not None
        else redact_pii(event.raw_notes).redacted_text
    )
    parts: list[str] = [event.site_code, event.device_id, redacted_notes]

    payload_dict: dict[str, Any] = event.payload if isinstance(event.payload, dict) else {}
    for key in ("sku", "sku_code", "part_number", "category"):
        val = payload_dict.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())

    if insight is not None and isinstance(insight.structured_data, dict):
        cat = insight.structured_data.get("incident_category")
        if isinstance(cat, str):
            parts.append(cat.replace("_", " "))
        skus = insight.structured_data.get("sku_codes")
        if isinstance(skus, list):
            parts.extend(str(s) for s in skus)
        action = insight.structured_data.get("recommended_action")
        if isinstance(action, str):
            parts.append(action)

    snippet = redacted_notes[:200] if redacted_notes else f"{event.site_code} ({event.device_id})"
    return " ".join(parts), snippet


def hybrid_search(
    db: Session,
    tenant_id: str,
    query: str,
    site_code: str | None = None,
    limit: int = 10,
) -> list[HybridSearchHit]:
    """Run tenant-isolated BM25 lexical + semantic cosine search fused with RRF."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return []

    stmt = (
        select(ProcessedEvent, ExtractedInsight)
        .outerjoin(ExtractedInsight, ExtractedInsight.event_id == ProcessedEvent.id)
        .where(ProcessedEvent.tenant_id == tenant_id)
    )
    if site_code is not None:
        stmt = stmt.where(ProcessedEvent.site_code == site_code)

    rows = db.execute(stmt).all()
    if not rows:
        return []

    query_tokens = _tokenize(cleaned_query)
    query_identifiers = {m.lower() for m in IDENTIFIER_PATTERN.findall(cleaned_query)}
    query_vec = embed_text(cleaned_query)

    docs: list[tuple[ProcessedEvent, str, str, list[str], Counter[str]]] = []
    doc_freq: Counter[str] = Counter()

    for event, insight in rows:
        search_text, snippet = _build_searchable_text(event, insight)
        doc_tokens = _tokenize(search_text)
        tf = Counter(doc_tokens)
        for unique_tok in tf:
            doc_freq[unique_tok] += 1
        docs.append((event, search_text, snippet, doc_tokens, tf))

    num_docs = len(docs)
    avg_len = sum(len(d[3]) for d in docs) / max(num_docs, 1)
    k1 = 1.5
    b = 0.75

    scored: list[dict[str, Any]] = []
    for event, search_text, snippet, doc_tokens, tf in docs:
        doc_len = len(doc_tokens)
        lex_score = 0.0
        for q_tok in query_tokens:
            freq = tf.get(q_tok, 0)
            if freq == 0:
                continue
            df = doc_freq.get(q_tok, 0)
            idf = math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))
            denom = freq + k1 * (1.0 - b + b * (doc_len / max(avg_len, 1.0)))
            lex_score += idf * ((freq * (k1 + 1.0)) / max(denom, 1e-9))

        search_lower = search_text.lower()
        for ident in query_identifiers:
            if ident in search_lower:
                lex_score += 5.0
        if event.site_code.lower() in cleaned_query.lower():
            lex_score += 3.0

        sem_score = cosine_similarity(query_vec, embed_text(search_text))
        scored.append(
            {
                "event": event,
                "snippet": snippet,
                "lexical_score": round(lex_score, 6),
                "semantic_score": round(sem_score, 6),
            }
        )

    lexical_ranked = sorted(
        (item for item in scored if item["lexical_score"] > 0.0),
        key=lambda item: item["lexical_score"],
        reverse=True,
    )
    semantic_ranked = sorted(
        (item for item in scored if item["semantic_score"] > 0.05),
        key=lambda item: item["semantic_score"],
        reverse=True,
    )

    lex_ranks = {item["event"].id: rank for rank, item in enumerate(lexical_ranked, start=1)}
    sem_ranks = {item["event"].id: rank for rank, item in enumerate(semantic_ranked, start=1)}

    hits: list[HybridSearchHit] = []
    for item in scored:
        ev = item["event"]
        rrf = 0.0
        if ev.id in lex_ranks:
            rrf += 1.0 / (RRF_K + lex_ranks[ev.id])
        if ev.id in sem_ranks:
            rrf += 1.0 / (RRF_K + sem_ranks[ev.id])

        if rrf <= 0.0:
            continue

        hits.append(
            HybridSearchHit(
                event_id=ev.id,
                tenant_id=ev.tenant_id,
                idempotency_key=ev.idempotency_key,
                site_code=ev.site_code,
                device_id=ev.device_id,
                lexical_score=item["lexical_score"],
                semantic_score=item["semantic_score"],
                rrf_score=round(rrf, 6),
                redacted_snippet=item["snippet"],
            )
        )

    hits.sort(
        key=lambda h: (h.rrf_score, h.lexical_score, h.semantic_score),
        reverse=True,
    )
    return hits[:limit]
