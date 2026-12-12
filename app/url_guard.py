"""SSRF-safe outbound URL validation for ERP webhooks and external endpoints."""

import ipaddress
import os
import socket
from urllib.parse import unquote, urlsplit

_BLOCKED_HOSTNAMES: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
    }
)
_BLOCKED_SUFFIXES: tuple[str, ...] = (".localhost", ".local", ".internal", ".localdomain")


def _is_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only when an IP address is globally routable and not private/metadata."""
    return bool(
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def validate_safe_webhook_url(raw_url: str, *, resolve_dns: bool = True) -> str:
    """Validate that an outbound webhook URL targets a safe, public HTTPS endpoint."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Webhook URL cannot be empty")

    parsed = urlsplit(cleaned)
    allow_http = os.getenv("ALLOW_INSECURE_WEBHOOKS", "").strip().lower() == "true"
    allowed_schemes = ("https", "http") if allow_http else ("https",)
    if parsed.scheme.lower() not in allowed_schemes:
        raise ValueError("Webhook URL must use https://")

    if parsed.username or parsed.password:
        raise ValueError("Webhook URL must not include embedded credentials")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("Webhook URL must include a valid hostname")

    raw_allowlist = os.getenv("ERP_WEBHOOK_ALLOWED_HOSTS", "").strip()
    allowed_hosts = {h.strip().lower() for h in raw_allowlist.split(",") if h.strip()}
    if allowed_hosts and hostname not in allowed_hosts:
        raise ValueError(f"Webhook host '{hostname}' is not in ERP_WEBHOOK_ALLOWED_HOSTS")

    if not allowed_hosts or hostname not in allowed_hosts:
        if hostname in _BLOCKED_HOSTNAMES or any(
            hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES
        ):
            raise ValueError(f"Webhook host '{hostname}' is a restricted internal hostname")

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if not _is_public_ip(ip_literal):
            raise ValueError("Webhook URL cannot target loopback, private, or link-local IPs")
        return cleaned

    # Reject single-label hostnames (e.g. 'postgres', 'redis', 'api') unless explicitly allowlisted.
    if "." not in hostname and hostname not in allowed_hosts:
        raise ValueError("Webhook URL cannot target internal single-label service hostnames")

    if not resolve_dns:
        return cleaned

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if hostname in allowed_hosts:
            return cleaned
        raise ValueError(f"Webhook host '{hostname}' could not be resolved safely") from exc

    resolved_ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for entry in addr_info:
        sockaddr = entry[4]
        if not sockaddr:
            continue
        ip_str = str(sockaddr[0]).split("%")[0]
        resolved_ips.append(ipaddress.ip_address(ip_str))

    if not resolved_ips or any(not _is_public_ip(ip_obj) for ip_obj in resolved_ips):
        raise ValueError("Webhook host resolves to a non-public or restricted IP address")

    return cleaned


_SAFE_SQL_IDENT_RE = None


def validate_sql_identifier(identifier: str) -> str:
    """Strictly allowlist SQL table/column identifiers against injection."""
    import re

    global _SAFE_SQL_IDENT_RE
    if _SAFE_SQL_IDENT_RE is None:
        _SAFE_SQL_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
    cleaned = identifier.strip()
    if not _SAFE_SQL_IDENT_RE.match(cleaned):
        raise ValueError(
            "SQL table name must start with a letter/underscore and contain only [a-zA-Z0-9_]"
        )
    return cleaned


def validate_safe_postgres_dsn(raw_dsn: str, *, resolve_dns: bool = True) -> str:
    """Validate an outbound customer DB DSN (SSRF checks on Postgres; SQLite only in non-prod)."""
    cleaned = raw_dsn.strip()
    if not cleaned:
        raise ValueError("Target database DSN cannot be empty")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()

    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    is_prod = app_env in ("prod", "production", "staging")

    if scheme == "sqlite":
        allow_sqlite_sink = os.getenv("ALLOW_SQLITE_SINK", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        if is_prod or not allow_sqlite_sink:
            raise ValueError(
                "SQLite target DSN is disabled unless ALLOW_SQLITE_SINK=true in non-production"
            )
        db_path = unquote(parsed.path or "")
        if ".." in db_path.split("/") or not db_path.endswith((".db", ".sqlite", ".sqlite3")):
            raise ValueError("SQLite target DSN must reference a safe .db/.sqlite file path")
        return cleaned

    if not scheme.startswith("postgres"):
        raise ValueError("Target DSN must use postgresql:// or postgresql+psycopg://")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("Postgres DSN must include a valid hostname")

    raw_allowlist = os.getenv("ERP_WEBHOOK_ALLOWED_HOSTS", "").strip()
    allowed_hosts = {h.strip().lower() for h in raw_allowlist.split(",") if h.strip()}

    if hostname not in allowed_hosts:
        if hostname in _BLOCKED_HOSTNAMES or any(
            hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES
        ):
            raise ValueError(f"Postgres host '{hostname}' is a restricted internal hostname")
        if "." not in hostname:
            raise ValueError("Postgres host cannot target internal single-label hostnames")

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if not _is_public_ip(ip_literal):
            raise ValueError("Postgres DSN cannot target loopback, private, or link-local IPs")
        return cleaned

    if not resolve_dns or hostname in allowed_hosts:
        return cleaned

    port = parsed.port or 5432
    try:
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Postgres host '{hostname}' could not be resolved safely") from exc

    for entry in addr_info:
        sockaddr = entry[4]
        if not sockaddr:
            continue
        ip_str = str(sockaddr[0]).split("%")[0]
        if not _is_public_ip(ipaddress.ip_address(ip_str)):
            raise ValueError("Postgres host resolves to a restricted non-public IP")

    return cleaned


def mask_dsn(raw_dsn: str | None) -> str | None:
    """Redact embedded passwords when serializing stored target DSNs for API responses."""
    if not raw_dsn:
        return None
    if raw_dsn.startswith("sqlite"):
        return raw_dsn
    parsed = urlsplit(raw_dsn)
    host_part = parsed.hostname or ""
    if parsed.port:
        host_part = f"{host_part}:{parsed.port}"
    user_part = f"{parsed.username}:***@" if parsed.username else ""
    query_part = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme}://{user_part}{host_part}{parsed.path}{query_part}"


def mask_signing_secret(secret: str | None) -> str:
    """Mask webhook HMAC signing secrets for standard read/config responses."""
    if not secret:
        return ""
    if len(secret) <= 10:
        return "••••••••"
    return f"{secret[:6]}••••••••{secret[-4:]}"
