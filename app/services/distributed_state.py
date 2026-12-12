"""Distributed state helpers (Redis RESP2 or Postgres fallback) for multi-worker limits."""

import json
import os
import socket
import ssl
import time
from urllib.parse import unquote, urlsplit

from sqlalchemy.orm import Session

from app.models import DistributedCircuitState, DistributedRateLimitBucket, utc_now


def _redis_config() -> tuple[str, int, str | None, bool, int] | None:
    """Parse REDIS_URL into (host, port, password, use_tls, db_index) if configured."""
    raw_url = os.getenv("REDIS_URL", "").strip()
    if not raw_url:
        return None
    parsed = urlsplit(raw_url)
    if parsed.scheme not in ("redis", "rediss") or not parsed.hostname:
        return None
    use_tls = parsed.scheme == "rediss"
    port = parsed.port or (6380 if use_tls else 6379)
    password = unquote(parsed.password) if parsed.password else None
    db_index = 0
    if parsed.path and parsed.path.strip("/").isdigit():
        db_index = int(parsed.path.strip("/"))
    return parsed.hostname, port, password, use_tls, db_index


def _encode_resp_command(*args: str) -> bytes:
    """Encode a Redis RESP2 array command."""
    parts = [f"*{len(args)}\r\n".encode("ascii")]
    for arg in args:
        raw = arg.encode("utf-8")
        parts.append(f"${len(raw)}\r\n".encode("ascii") + raw + b"\r\n")
    return b"".join(parts)


def _read_resp_line(sock: socket.socket) -> str:
    """Read a CRLF-terminated RESP2 line."""
    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError("Redis connection closed")
        buf.extend(chunk)
        if buf.endswith(b"\r\n"):
            return bytes(buf[:-2]).decode("utf-8", errors="replace")


def _read_resp_reply(sock: socket.socket) -> object:
    """Parse one RESP2 reply value (+status, :int, $bulk, -err)."""
    line = _read_resp_line(sock)
    if not line:
        raise ConnectionError("Empty RESP reply")
    prefix, body = line[0], line[1:]
    if prefix == "+":
        return body
    if prefix == "-":
        raise RuntimeError(f"Redis error: {body}")
    if prefix == ":":
        return int(body)
    if prefix == "$":
        length = int(body)
        if length == -1:
            return None
        data = bytearray()
        while len(data) < length + 2:
            chunk = sock.recv(length + 2 - len(data))
            if not chunk:
                raise ConnectionError("Truncated RESP bulk reply")
            data.extend(chunk)
        return bytes(data[:-2]).decode("utf-8", errors="replace")
    return body


def _redis_exec(*args: str) -> object:
    """Execute a single short-lived Redis RESP2 command (auth + select if needed)."""
    cfg = _redis_config()
    if cfg is None:
        raise RuntimeError("REDIS_URL not configured")
    host, port, password, use_tls, db_index = cfg
    raw_sock = socket.create_connection((host, port), timeout=1.5)
    sock: socket.socket = raw_sock
    if use_tls:
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(raw_sock, server_hostname=host)
    try:
        if password:
            sock.sendall(_encode_resp_command("AUTH", password))
            _read_resp_reply(sock)
        if db_index > 0:
            sock.sendall(_encode_resp_command("SELECT", str(db_index)))
            _read_resp_reply(sock)
        sock.sendall(_encode_resp_command(*args))
        return _read_resp_reply(sock)
    finally:
        sock.close()


def distributed_backend_mode() -> str:
    """Return active distributed state mode: 'redis', 'db', or 'memory'."""
    if _redis_config() is not None:
        return "redis"
    mode = os.getenv("DISTRIBUTED_STATE_BACKEND", "memory").strip().lower()
    if mode in ("db", "redis", "memory"):
        return mode
    return "memory"


def distributed_rate_limit_hit(
    bucket_key: str,
    window_seconds: int = 60,
    db: Session | None = None,
) -> int | None:
    """Increment distributed counter for bucket_key if Redis or DB backend is active."""
    mode = distributed_backend_mode()
    if mode == "redis":
        try:
            now_window = int(time.time()) // window_seconds
            rkey = f"fops:rl:{bucket_key}:{now_window}"
            count = _redis_exec("INCR", rkey)
            if isinstance(count, int) and count == 1:
                _redis_exec("EXPIRE", rkey, str(window_seconds + 5))
            return int(count) if isinstance(count, int) else None
        except Exception:
            return None

    if mode == "db" and db is not None:
        now_window = int(time.time()) // window_seconds
        row = db.get(DistributedRateLimitBucket, bucket_key)
        if row is None:
            row = DistributedRateLimitBucket(
                bucket_key=bucket_key,
                window_epoch=now_window,
                hit_count=1,
                updated_at=utc_now(),
            )
            db.add(row)
        elif row.window_epoch != now_window:
            row.window_epoch = now_window
            row.hit_count = 1
            row.updated_at = utc_now()
        else:
            row.hit_count += 1
            row.updated_at = utc_now()
        db.commit()
        return row.hit_count

    return None


def load_distributed_circuit(
    tenant_id: str,
    db: Session | None = None,
) -> tuple[int, float | None] | None:
    """Load shared circuit-breaker state for tenant_id from Redis or DB if enabled."""
    mode = distributed_backend_mode()
    if mode == "redis":
        try:
            raw = _redis_exec("GET", f"fops:cb:{tenant_id}")
            if not isinstance(raw, str) or not raw:
                return (0, None)
            data = json.loads(raw)
            return int(data.get("failures", 0)), data.get("opened_at")
        except Exception:
            return None

    if mode == "db" and db is not None:
        row = db.get(DistributedCircuitState, tenant_id)
        if row is None:
            return (0, None)
        return (row.consecutive_failures, row.opened_at_epoch)

    return None


def save_distributed_circuit(
    tenant_id: str,
    consecutive_failures: int,
    opened_at_epoch: float | None,
    db: Session | None = None,
) -> None:
    """Persist shared circuit-breaker state for tenant_id to Redis or DB if enabled."""
    mode = distributed_backend_mode()
    if mode == "redis":
        try:
            payload = json.dumps({"failures": consecutive_failures, "opened_at": opened_at_epoch})
            _redis_exec("SET", f"fops:cb:{tenant_id}", payload)
        except Exception:
            return
        return

    if mode == "db" and db is not None:
        row = db.get(DistributedCircuitState, tenant_id)
        if row is None:
            row = DistributedCircuitState(
                tenant_id=tenant_id,
                consecutive_failures=consecutive_failures,
                opened_at_epoch=opened_at_epoch,
                updated_at=utc_now(),
            )
            db.add(row)
        else:
            row.consecutive_failures = consecutive_failures
            row.opened_at_epoch = opened_at_epoch
            row.updated_at = utc_now()
        db.flush()
