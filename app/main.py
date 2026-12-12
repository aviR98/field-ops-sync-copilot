"""FastAPI application factory assembling routers, CORS, and DB lifespan."""

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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
from app.security import is_production_env

_MAX_STANDARD_BODY_BYTES = 131_072
_MAX_BATCH_BODY_BYTES = 1_048_576


class BodySizeLimitMiddleware:
    """Reject oversized HTTP request payloads before buffering into application memory."""

    def __init__(self, app_asgi: ASGIApp) -> None:
        self.app = app_asgi

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        max_bytes = (
            _MAX_BATCH_BODY_BYTES if path == "/ingest/batch" else _MAX_STANDARD_BODY_BYTES
        )

        for key, value in scope.get("headers", []):
            if key.lower() == b"content-length":
                try:
                    if int(value.decode("ascii")) > max_bytes:
                        resp = JSONResponse(
                            status_code=413,
                            content={"detail": f"Request body exceeds {max_bytes} byte limit"},
                        )
                        await resp(scope, receive, send)
                        return
                except ValueError:
                    resp = JSONResponse(
                        status_code=400,
                        content={"detail": "Invalid Content-Length"},
                    )
                    await resp(scope, receive, send)
                    return

        seen_bytes = 0

        async def _limited_receive() -> Message:
            nonlocal seen_bytes
            message = await receive()
            if message["type"] == "http.request":
                seen_bytes += len(message.get("body", b""))
                if seen_bytes > max_bytes:
                    raise _PayloadTooLargeError(max_bytes)
            return message

        try:
            await self.app(scope, _limited_receive, send)
        except _PayloadTooLargeError as exc:
            resp = JSONResponse(
                status_code=413,
                content={"detail": f"Request body exceeds {exc.max_bytes} byte limit"},
            )
            await resp(scope, receive, send)


class _PayloadTooLargeError(Exception):
    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes
        super().__init__(f"Payload exceeds {max_bytes} bytes")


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


@app.middleware("http")
async def add_security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Attach standard defensive HTTP security headers to all API responses."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(), microphone=(), camera=()",
    )
    response.headers.setdefault("Cache-Control", "no-store")
    if is_production_env() or request.url.scheme == "https":
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response


_raw_cors = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in _raw_cors.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-API-Key",
        "X-Tenant-ID",
        "X-Operator-Role",
        "X-Operator-ID",
    ],
)
app.add_middleware(BodySizeLimitMiddleware)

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
