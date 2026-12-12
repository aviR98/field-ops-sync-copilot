"""FastAPI application factory assembling routers, CORS, and DB lifespan."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    audit,
    auth,
    erp_sync,
    extraction,
    ingest,
    quarantine,
    search,
    system,
    tenants,
)
from app.api.ingest import IdempotencyConflictError
from app.db import get_db, init_db


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database tables on startup unless tests override get_db."""
    if get_db not in fastapi_app.dependency_overrides:
        init_db()
    yield


app = FastAPI(
    title="Field Ops & Legacy ERP Sync Copilot",
    description="Idempotent ingestion, dead-letter quarantine, PII-safe AI extraction, hybrid RAG",
    version="0.5.0",
    lifespan=lifespan,
)

_raw_cors = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in _raw_cors.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(IdempotencyConflictError)
async def handle_idempotency_conflict(
    _request: Request,
    exc: IdempotencyConflictError,
) -> JSONResponse:
    """Return HTTP 409 Conflict when an idempotency_key is reused with a mutated payload."""
    return JSONResponse(
        status_code=409,
        content={
            "status": "idempotency_conflict",
            "idempotency_key": exc.idempotency_key,
            "detail": str(exc),
        },
    )


app.include_router(system.router)
app.include_router(auth.router)
app.include_router(tenants.router)
app.include_router(ingest.router)
app.include_router(quarantine.router)
app.include_router(extraction.router)
app.include_router(erp_sync.router)
app.include_router(search.router)
app.include_router(audit.router)
