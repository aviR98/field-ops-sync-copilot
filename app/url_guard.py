"""SSRF-safe outbound URL validation for ERP webhooks and external endpoints."""

import ipaddress
import os
import socket
from urllib.parse import urlsplit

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
