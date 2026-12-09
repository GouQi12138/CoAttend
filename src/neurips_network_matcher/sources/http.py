from __future__ import annotations

import time
import urllib.request
from typing import Any

import httpx

_TRANSIENT_ERRORS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.RemoteProtocolError,
)


def detect_system_proxies() -> dict[str, str]:
    """Return active env/OS proxies with any credentials redacted."""
    raw = urllib.request.getproxies()
    redacted: dict[str, str] = {}
    for scheme, url in raw.items():
        if not url:
            continue
        if "@" in url and "://" in url:
            prefix, rest = url.split("://", 1)
            _, host_part = rest.rsplit("@", 1)
            redacted[scheme] = f"{prefix}://***@{host_part}"
        else:
            redacted[scheme] = url
    return redacted


def build_http_client(
    *,
    timeout: float | httpx.Timeout = 30.0,
    proxy: str | None = None,
    follow_redirects: bool = True,
    headers: dict[str, str] | None = None,
) -> httpx.Client:
    """Create an httpx.Client that always honors env/OS proxies unless overridden.

    Avoids passing a custom `transport=` (which disables httpx's `trust_env` proxy discovery).
    """
    return httpx.Client(
        timeout=timeout,
        proxy=proxy,
        trust_env=True,
        follow_redirects=follow_redirects,
        headers=headers,
    )


def format_network_error(url: str, exc: Exception, *, proxy: str | None = None) -> str:
    msg = str(exc)
    is_dns = "getaddrinfo" in msg.lower() or "11001" in msg or "name or service not known" in msg
    if is_dns:
        proxies = {"explicit": proxy} if proxy else detect_system_proxies()
        proxy_note = f"active proxies={proxies}" if proxies else "no HTTP/HTTPS proxy detected"
        return (
            f"DNS lookup failed for {url} ({exc}). "
            f"[{proxy_note}] Check your network/VPN/DNS, or pass --proxy http://<host>:<port> "
            f"(or set HTTPS_PROXY)."
        )
    return f"Network error requesting {url}: {exc}"


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    attempts: int = 3,
    backoff: float = 1.0,
    proxy: str | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Send an HTTP request with retry/backoff for transient DNS, TLS, and timeout errors."""
    last_exc: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            return client.request(method, url, **kwargs)
        except _TRANSIENT_ERRORS as exc:
            last_exc = exc
            if attempt < attempts:
                time.sleep(backoff * attempt)
                continue
            raise ConnectionError(format_network_error(url, exc, proxy=proxy)) from exc
    assert last_exc is not None
    raise ConnectionError(format_network_error(url, last_exc, proxy=proxy)) from last_exc
