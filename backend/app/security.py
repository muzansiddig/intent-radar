"""Security controls: SSRF & DNS-rebinding defense, URL validation,
bounded external HTTP fetching, and CSV formula-injection neutralization."""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

ALLOWED_URL_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")

DEFAULT_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB cap prevents memory DoS
DEFAULT_MAX_REDIRECTS = 3

CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
SCRIPT_TAG_RE = re.compile(r"<\s*script[^>]*>.*?<\s*/\s*script\s*>", flags=re.I | re.S)


class UnsafeURLError(ValueError):
    """Raised when a URL fails scheme, hostname, or SSRF IP validation."""


class ResponseTooLargeError(ValueError):
    """Raised when an external HTTP response exceeds max_bytes."""


def validate_url_scheme_and_format(url: str) -> str:
    """Strictly validate that a URL is well-formed HTTP(S) with no executable scheme
    or embedded userinfo credentials."""
    if not isinstance(url, str):
        raise UnsafeURLError("URL must be a string")
    cleaned = url.strip()
    if not cleaned or any(ord(ch) < 32 for ch in cleaned):
        raise UnsafeURLError("URL contains invalid control characters or is empty")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_URL_SCHEMES:
        raise UnsafeURLError(
            f"Disallowed URL scheme '{scheme or 'missing'}': only http and https are permitted"
        )
    if not parsed.hostname:
        raise UnsafeURLError("URL is missing a valid hostname")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with embedded credentials are not permitted")
    return cleaned


def is_ip_public(ip_str: str) -> bool:
    """Return True ONLY if ip_str is a globally routable public IPv4 or IPv6 address."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    # Unwrap IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1 or ::ffff:169.254.169.254)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return False

    if isinstance(addr, ipaddress.IPv4Address) and addr in CGNAT_NETWORK:
        return False

    return bool(addr.is_global)


def validate_public_http_url(url: str, resolve_dns: bool = True) -> tuple[str, list[str]]:
    """Validate URL scheme, hostname, and (when resolve_dns=True) every resolved DNS IP.

    Returns `(cleaned_url, resolved_public_ips)`.
    Raises `UnsafeURLError` on any private/loopback/link-local/multicast/reserved target
    or DNS resolution failure.
    """
    cleaned = validate_url_scheme_and_format(url)
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower().rstrip(".")

    if host in BLOCKED_HOSTNAMES or any(host.endswith(suf) for suf in BLOCKED_HOST_SUFFIXES):
        raise UnsafeURLError(f"Blocked internal/local hostname: {host}")

    # Check literal IP address first (do NOT wrap UnsafeURLError inside except ValueError!)
    is_literal_ip = False
    try:
        ipaddress.ip_address(host)
        is_literal_ip = True
    except ValueError:
        is_literal_ip = False

    if is_literal_ip:
        if not is_ip_public(host):
            raise UnsafeURLError(f"Blocked non-public IP address: {host}")
        return cleaned, [host]

    if not resolve_dns:
        return cleaned, []

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"DNS resolution failed for host '{host}': {exc}") from exc

    resolved_ips: list[str] = []
    for info in infos:
        ip_val = str(info[4][0]).split("%")[0]  # strip IPv6 zone index if present
        if not is_ip_public(ip_val):
            raise UnsafeURLError(
                f"DNS for '{host}' resolved to non-public IP '{ip_val}' (SSRF blocked)"
            )
        if ip_val not in resolved_ips:
            resolved_ips.append(ip_val)

    if not resolved_ips:
        raise UnsafeURLError(f"No public IP addresses resolved for host '{host}'")

    return cleaned, resolved_ips


def _build_pinned_url_and_headers(
    url: str, pinned_ip: str, headers: dict[str, str] | None
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """Defend against DNS rebinding by connecting directly to the validated IP while
    preserving the original Host header and TLS SNI hostname."""
    parsed = urlparse(url)
    host = parsed.hostname or ""
    netloc_ip = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    if parsed.port:
        netloc = f"{netloc_ip}:{parsed.port}"
        host_header = f"{host}:{parsed.port}"
    else:
        netloc = netloc_ip
        host_header = host
    pinned_url = parsed._replace(netloc=netloc).geturl()
    req_headers = dict(headers or {})
    req_headers["Host"] = host_header
    extensions: dict[str, Any] = {}
    if parsed.scheme.lower() == "https":
        extensions["sni_hostname"] = host
    return pinned_url, req_headers, extensions


async def safe_async_http_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
    max_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    pin_dns: bool = True,
) -> tuple[int, str, dict[str, str], bytes]:
    """SSRF-safe, DNS-rebinding-resistant, redirect-validating, size-bounded async HTTP GET.

    Returns `(status_code, final_url, headers_dict, body_bytes)`.
    """
    current_url = url
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for _ in range(max_redirects + 1):
            cleaned, ips = validate_public_http_url(current_url, resolve_dns=True)
            req_url = cleaned
            req_headers = dict(headers or {})
            extensions: dict[str, Any] = {}
            if pin_dns and ips:
                req_url, req_headers, extensions = _build_pinned_url_and_headers(
                    cleaned, ips[0], headers
                )

            async with client.stream("GET", req_url, headers=req_headers, extensions=extensions) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        return resp.status_code, cleaned, dict(resp.headers), b""
                    current_url = urljoin(cleaned, location)
                    continue

                cl = resp.headers.get("content-length")
                if cl and cl.isdigit() and int(cl) > max_bytes:
                    raise ResponseTooLargeError(
                        f"Response Content-Length {cl} exceeds {max_bytes} byte limit"
                    )

                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise ResponseTooLargeError(
                            f"Streaming response exceeded {max_bytes} byte limit"
                        )
                return resp.status_code, cleaned, dict(resp.headers), bytes(buf)

    raise UnsafeURLError(f"Exceeded maximum redirects ({max_redirects})")


def safe_sync_http_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
    max_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    pin_dns: bool = True,
) -> tuple[int, str, dict[str, str], bytes]:
    """SSRF-safe, DNS-rebinding-resistant, redirect-validating, size-bounded sync HTTP GET."""
    current_url = url
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(max_redirects + 1):
            cleaned, ips = validate_public_http_url(current_url, resolve_dns=True)
            req_url = cleaned
            req_headers = dict(headers or {})
            extensions: dict[str, Any] = {}
            if pin_dns and ips:
                req_url, req_headers, extensions = _build_pinned_url_and_headers(
                    cleaned, ips[0], headers
                )

            with client.stream("GET", req_url, headers=req_headers, extensions=extensions) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        return resp.status_code, cleaned, dict(resp.headers), b""
                    current_url = urljoin(cleaned, location)
                    continue

                cl = resp.headers.get("content-length")
                if cl and cl.isdigit() and int(cl) > max_bytes:
                    raise ResponseTooLargeError(
                        f"Response Content-Length {cl} exceeds {max_bytes} byte limit"
                    )

                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise ResponseTooLargeError(
                            f"Streaming response exceeded {max_bytes} byte limit"
                        )
                return resp.status_code, cleaned, dict(resp.headers), bytes(buf)

    raise UnsafeURLError(f"Exceeded maximum redirects ({max_redirects})")


def neutralize_csv_cell(value: Any) -> str:
    """Prevent CSV Formula Injection (CWE-1236) in Excel / Google Sheets exports."""
    if value is None:
        return ""
    s = str(value).replace("\x00", "")
    stripped = s.lstrip(" ")
    if stripped and stripped[0] in CSV_FORMULA_PREFIXES:
        return "'" + s
    return s


def strip_dangerous_markup(text: str) -> str:
    """Remove <script> blocks from untrusted ingested text while preserving evidence."""
    if not text:
        return ""
    return SCRIPT_TAG_RE.sub("", text)
