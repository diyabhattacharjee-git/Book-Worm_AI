"""Book covers, fetched from the few image hosts the catalogue uses and cached by the CDN and the browser.

Why a proxy: covers load from our own origin (no third-party requests from readers' browsers, no mixed
content), the CDN caches each cover once for everyone, and a missing cover becomes a clean 404 that the
page replaces with its designed placeholder.

What keeps it from being an open proxy (SSRF):
* only https URLs on an exact allowlist of image hosts, on the default port, without credentials;
* redirects are followed by hand, and every hop must pass the same checks;
* every host must resolve to public addresses only (no loopback, private, link-local or reserved ranges);
* only real images are returned (checked by their first bytes, and served as the type those bytes show),
  at most MAX_BYTES, within a short timeout.
The endpoint needs no login and touches no database, so a cover never costs a database connection."""

from __future__ import annotations

import ipaddress
import logging
import socket

import httpx
from fastapi import APIRouter, Depends, Query, Response

from app.core.ratelimit import rate_limit
from app.integrations.http import USER_AGENT

logger = logging.getLogger("bookworm.covers")
router = APIRouter(tags=["covers"])

ALLOWED_HOSTS = frozenset({"covers.openlibrary.org", "archive.org", "books.google.com", "books.googleusercontent.com"})
# Open Library serves covers by redirecting to an Internet Archive mirror such as ia800100.us.archive.org.
ALLOWED_HOST_SUFFIXES = (".us.archive.org",)
MAX_URL_LENGTH = 600
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 4
TIMEOUT = httpx.Timeout(6.0, connect=3.0)
# Open Library answers "no cover" with a tiny 1x1 GIF; Google with a small "image not available" picture.
MIN_REAL_COVER_BYTES = 1_000
CACHE_FOUND = "public, max-age=86400, s-maxage=2592000, stale-while-revalidate=604800"
CACHE_MISSING = "public, max-age=3600, s-maxage=86400"


def allowed_url(raw: str) -> httpx.URL | None:
    """The URL to fetch, upgraded to https, or None if it isn't a cover host we serve."""
    if not raw or len(raw) > MAX_URL_LENGTH:
        return None
    try:
        url = httpx.URL(raw)
    except (httpx.InvalidURL, TypeError, ValueError):
        return None
    host = (url.host or "").lower().rstrip(".")
    if url.scheme not in ("http", "https") or url.userinfo or not host:
        return None
    if url.port not in (None, 80, 443) or (url.port == 80 and url.scheme != "http") or (url.port == 443 and url.scheme != "https"):
        return None
    if host not in ALLOWED_HOSTS and not host.endswith(ALLOWED_HOST_SUFFIXES):
        return None
    return url.copy_with(scheme="https", host=host, port=None)  # these hosts all serve https


def resolves_publicly(host: str) -> bool:
    """True only when every address the name resolves to is a public one."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return False
    addresses = {info[4][0] for info in infos}
    if not addresses:
        return False
    for a in addresses:
        try:
            ip = ipaddress.ip_address(a.split("%", 1)[0])
        except ValueError:
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def sniff_image(body: bytes) -> str | None:
    """The image type the bytes really are, or None."""
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    return None


def fetch_cover(raw_url: str, *, http: httpx.Client | None = None) -> tuple[bytes, str] | None:
    """The cover's bytes and type, or None when it can't (or mustn't) be fetched."""
    url = allowed_url(raw_url)
    own = http is None
    http = http or httpx.Client(timeout=TIMEOUT, follow_redirects=False, headers={"User-Agent": USER_AGENT})
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if url is None or not resolves_publicly(url.host):
                return None
            with http.stream("GET", url) as r:
                if r.is_redirect:
                    location = r.headers.get("location")
                    url = allowed_url(str(url.join(location))) if location else None
                    continue
                if r.status_code != 200:
                    return None
                declared = r.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > MAX_BYTES:
                    return None
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        return None
            kind = sniff_image(bytes(body[:16]))
            if kind is None or len(body) < MIN_REAL_COVER_BYTES:
                return None
            return bytes(body), kind
        return None  # too many redirects
    except httpx.HTTPError as exc:
        logger.info("cover fetch failed", extra={"data": {"host": url.host if url else None, "error": type(exc).__name__}})
        return None
    finally:
        if own:
            http.close()


@router.get("/covers", dependencies=[Depends(rate_limit("covers", 300, 60))], include_in_schema=False)
def cover(url: str = Query(..., max_length=MAX_URL_LENGTH)):
    if allowed_url(url) is None:
        return Response(status_code=400, content=b"Unsupported cover URL", media_type="text/plain",
                        headers={"Cache-Control": "public, max-age=86400"})
    found = fetch_cover(url)
    if found is None:
        return Response(status_code=404, content=b"No cover", media_type="text/plain", headers={"Cache-Control": CACHE_MISSING})
    body, kind = found
    return Response(content=body, media_type=kind, headers={
        "Cache-Control": CACHE_FOUND,
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cross-Origin-Resource-Policy": "same-site",  # same origin in production; a sibling port in development
    })
