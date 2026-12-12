"""Tenant-isolated hybrid retrieval endpoint."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import HybridSearchResponse
from app.security import OperatorContext, get_operator_context
from app.services.hybrid_search import hybrid_search

router = APIRouter(tags=["search"])


@router.get("/search", response_model=HybridSearchResponse)
def search_events(
    q: str = Query(..., min_length=1, description="Search query (SKUs, site codes, or concepts)."),
    site_code: str | None = Query(default=None, description="Optional site_code filter."),
    limit: int = Query(default=10, ge=1, le=100),
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> HybridSearchResponse:
    """Run tenant-isolated hybrid BM25 lexical + semantic vector search with RRF."""
    hits = hybrid_search(
        db=db,
        tenant_id=context.tenant_id,
        query=q,
        site_code=site_code,
        limit=limit,
    )
    return HybridSearchResponse(
        query=q,
        tenant_id=context.tenant_id,
        total=len(hits),
        hits=hits,
    )
