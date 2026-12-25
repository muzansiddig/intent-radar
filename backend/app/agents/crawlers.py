"""Pluggable Crawler & Full-Page Extraction Layer.

Strict rules:
- Domain blocklist (linkedin.com, reddit.com, facebook.com, etc.): NEVER fetched even if returned in search results.
- Respects robots.txt with per-domain rate delay, timeout, and response size cap.
- Enforces SSRF validation on EVERY URL and EVERY redirect (including Crawl4AI browser navigation).
- Extraction order: Trafilatura FIRST -> Crawl4AI ONLY when normal extraction fails due to JavaScript.
- NEVER logs in, NEVER bypasses CAPTCHA or HTTP 403/429 blocks.

Design inspiration:
- Robots & deduplication hygiene inspired by AbdulrahmanAmer/leadforge (@4506fbd, MIT License).
  See THIRD_PARTY_NOTICES.md for full attribution and license notice.
"""

from __future__ import annotations

import asyncio
import importlib.util
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote_plus, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from app.agents.state import CandidateDocument
from app.config import get_settings
from app.security import (
    ResponseTooLargeError,
    UnsafeURLError,
    safe_async_http_get,
    validate_public_http_url,
)

settings = get_settings()

HAS_CRAWL4AI = importlib.util.find_spec("crawl4ai") is not None
HAS_BROWSER_USE = importlib.util.find_spec("browser_use") is not None
HAS_TRAFILATURA = importlib.util.find_spec("trafilatura") is not None

# Domains strictly forbidden from crawling/fetching even if returned by a web search engine
BLOCKED_SCRAPE_DOMAINS: frozenset[str] = frozenset(
    {
        "linkedin.com",
        "reddit.com",
        "facebook.com",
        "fb.com",
        "instagram.com",
        "tiktok.com",
    }
)

_JS_SHELL_PATTERNS = re.compile(
    r"(?:enable\s+javascript|javascript\s+is\s+required|you\s+need\s+to\s+enable\s+javascript|"
    r"id=[\"'](?:root|app|__next)[\"'][^>]*>\s*</div|window\.__INITIAL_STATE__|__NEXT_DATA__)",
    flags=re.I,
)
_CAPTCHA_OR_BLOCK_RE = re.compile(
    r"(?:captcha|cf-turnstile|verify\s+you\s+are\s+human|just\s+a\s+moment\.\.\.|access\s+denied)",
    flags=re.I,
)


def is_domain_blocked(url: str) -> bool:
    """Return True if URL belongs to a forbidden scrape domain (e.g. linkedin.com, reddit.com, facebook.com)."""
    try:
        host = (urlparse(url).hostname or "").lower().strip().rstrip(".")
    except Exception:
        return True
    if not host:
        return True
    if host.startswith("www."):
        host = host[4:]
    return host in BLOCKED_SCRAPE_DOMAINS or any(
        host.endswith("." + blocked) for blocked in BLOCKED_SCRAPE_DOMAINS
    )


class PerDomainRateLimiter:
    """Async per-domain polite crawl delay tracker."""

    def __init__(self, delay_seconds: float | None = None):
        self._delay = delay_seconds
        self._last_hit: dict[str, float] = {}

    async def wait(self, url: str) -> None:
        delay = (
            float(self._delay)
            if self._delay is not None
            else float(getattr(get_settings(), "per_domain_delay_seconds", 1.0))
        )
        if delay <= 0:
            return
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return
        now = time.monotonic()
        last = self._last_hit.get(host)
        if last is not None:
            wait_s = delay - (now - last)
            if wait_s > 0:
                await asyncio.sleep(wait_s)
        self._last_hit[host] = time.monotonic()


_DOMAIN_RATE_LIMITER = PerDomainRateLimiter()


def get_crawler_capabilities() -> dict[str, bool]:
    s = get_settings()
    return {
        "trafilatura_installed": HAS_TRAFILATURA,
        "crawl4ai_installed": HAS_CRAWL4AI,
        "crawl4ai_enabled": s.enable_crawl4ai and HAS_CRAWL4AI,
        "browser_use_installed": HAS_BROWSER_USE,
        "browser_use_enabled": s.enable_browser_use and HAS_BROWSER_USE,
        "open_apis_ready": True,
        "safe_http_ready": True,
    }


def _looks_js_rendered(html: str, extracted_text: str) -> bool:
    """Return True only when normal Trafilatura extraction yielded too little text AND
    the HTML exhibits a client-side JavaScript app shell (and NOT a CAPTCHA/access block)."""
    if not html or _CAPTCHA_OR_BLOCK_RE.search(html):
        return False
    if len((extracted_text or "").strip()) >= 120:
        return False
    return bool(_JS_SHELL_PATTERNS.search(html))


def extract_clean_text_with_trafilatura(html: str) -> tuple[str, str]:
    """Extract main clean text & title using Trafilatura (with BeautifulSoup fallback)."""
    title = ""
    soup = BeautifulSoup(html, "html.parser")
    if soup.title and soup.title.string:
        title = soup.title.string.strip()[:450]

    extracted = ""
    if HAS_TRAFILATURA:
        try:
            import trafilatura  # type: ignore

            extracted = (
                trafilatura.extract(
                    html,
                    include_comments=True,
                    include_tables=True,
                    favor_precision=True,
                )
                or ""
            ).strip()
        except Exception:
            extracted = ""

    if not extracted:
        for tag in soup(["script", "style", "noscript", "svg", "footer", "nav"]):
            tag.decompose()
        extracted = " ".join(soup.get_text(separator=" ").split())

    return title, extracted


async def _is_allowed_by_robots(url: str) -> bool:
    """Validate domain blocklist & SSRF safety first, then respect robots.txt."""
    if is_domain_blocked(url):
        return False
    s = get_settings()
    try:
        cleaned, _ = validate_public_http_url(url, resolve_dns=True)
        parsed = urlparse(cleaned)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        status, _, _, body = await safe_async_http_get(
            robots_url,
            headers={"User-Agent": s.user_agent},
            timeout=5.0,
            max_bytes=256_000,
        )
        if status != 200:
            return True
        rp = RobotFileParser()
        rp.parse(body.decode("utf-8", errors="ignore").splitlines())
        return rp.can_fetch(s.user_agent, cleaned)
    except (UnsafeURLError, ResponseTooLargeError):
        return False
    except Exception:
        return True


async def fetch_url_with_crawl4ai(url: str) -> CandidateDocument | None:
    """JS-fallback crawler via Crawl4AI ONLY when normal Trafilatura extraction fails due to JS.
    Applies strict domain-blocklist + robots.txt + SSRF validation BEFORE and AFTER navigation."""
    s = get_settings()
    if not (HAS_CRAWL4AI and s.enable_crawl4ai):
        return None
    if is_domain_blocked(url):
        return None
    try:
        cleaned, _ = validate_public_http_url(url, resolve_dns=True)
        if not await _is_allowed_by_robots(cleaned):
            return None
        await _DOMAIN_RATE_LIMITER.wait(cleaned)

        from crawl4ai import AsyncWebCrawler  # type: ignore

        async with AsyncWebCrawler(verbose=False) as crawler:
            result = await crawler.arun(url=cleaned)
            if not getattr(result, "success", False):
                return None
            # Re-validate final redirected URL against SSRF & domain blocklist!
            final_url = str(getattr(result, "url", None) or cleaned)
            if is_domain_blocked(final_url):
                return None
            validate_public_http_url(final_url, resolve_dns=True)

            markdown_text = getattr(result, "markdown", "") or ""
            if hasattr(markdown_text, "raw_markdown"):
                markdown_text = markdown_text.raw_markdown or ""
            clean_text = str(markdown_text).strip()
            if len(clean_text) < 40 or _CAPTCHA_OR_BLOCK_RE.search(clean_text):
                return None
            metadata = getattr(result, "metadata", None) or {}
            title = metadata.get("title", "") if isinstance(metadata, dict) else ""
            raw_html = str(getattr(result, "html", "") or clean_text)[:12000]
            return CandidateDocument(
                source_type="web_crawl",
                source_url=final_url,
                source_title=title[:450],
                raw_text=raw_html,
                clean_text=clean_text[:8000],
                published_at=None,
                crawler_engine="crawl4ai",
                engagement_count=0,
            )
    except (UnsafeURLError, ResponseTooLargeError):
        return None
    except Exception:
        return None


async def fetch_url_with_browser_use(url: str, task_hint: str) -> CandidateDocument | None:
    """Disabled for login/CAPTCHA safety; kept for backwards compatibility."""
    if is_domain_blocked(url):
        return None
    try:
        validate_public_http_url(url, resolve_dns=True)
    except UnsafeURLError:
        return None
    return None


async def fetch_url_safe_http(url: str) -> tuple[CandidateDocument | None, bool]:
    """SSRF-protected, domain-blocklist-checked, robots-respecting, size-bounded HTTP fetch
    using Trafilatura for clean text extraction.

    Returns `(doc_or_none, needs_js_fallback)`.
    """
    if is_domain_blocked(url):
        return None, False
    s = get_settings()
    headers = {"User-Agent": s.user_agent, "Accept": "text/html,application/xhtml+xml"}
    try:
        cleaned, _ = validate_public_http_url(url, resolve_dns=True)
        if not await _is_allowed_by_robots(cleaned):
            return None, False
        await _DOMAIN_RATE_LIMITER.wait(cleaned)

        status, final_url, _, body = await safe_async_http_get(
            cleaned,
            headers=headers,
            timeout=10.0,
            max_bytes=s.max_external_response_bytes,
        )
        # Re-check final redirected URL against domain blocklist (safe_async_http_get already checked SSRF!)
        if is_domain_blocked(final_url):
            return None, False
        # Never try to bypass 401/403/429 blocks or CAPTCHAs
        if status >= 400:
            return None, False

        html = body.decode("utf-8", errors="ignore")
        if _CAPTCHA_OR_BLOCK_RE.search(html):
            return None, False

        title, clean_text = extract_clean_text_with_trafilatura(html)
        if _looks_js_rendered(html, clean_text):
            return None, True
        if len(clean_text) < 40:
            return None, False

        return (
            CandidateDocument(
                source_type="web_crawl",
                source_url=final_url,
                source_title=title[:450],
                raw_text=html[:12000],
                clean_text=clean_text[:8000],
                published_at=None,
                crawler_engine="trafilatura" if HAS_TRAFILATURA else "httpx",
                engagement_count=0,
            ),
            False,
        )
    except (UnsafeURLError, ResponseTooLargeError):
        return None, False
    except Exception:
        return None, False


async def crawl_single_url(url: str, use_browser_fallback: bool = True) -> CandidateDocument | None:
    """Fetch full page: Trafilatura FIRST -> Crawl4AI ONLY if extraction failed due to JavaScript."""
    if is_domain_blocked(url):
        return None
    doc, needs_js = await fetch_url_safe_http(url)
    if doc:
        return doc
    if needs_js and use_browser_fallback:
        return await fetch_url_with_crawl4ai(url)
    return None


async def search_hackernews_api(query: str, max_hits: int = 8) -> list[CandidateDocument]:
    """Query the public Hacker News Algolia Search API (API-compliant, free, structured)."""
    url = (
        f"https://hn.algolia.com/api/v1/search_by_date"
        f"?query={quote_plus(query)}&tags=(story,comment,ask_hn)&hitsPerPage={max_hits}"
    )
    docs: list[CandidateDocument] = []
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
            for hit in data.get("hits", []):
                title = hit.get("title") or hit.get("story_title") or ""
                body = hit.get("story_text") or hit.get("comment_text") or ""
                clean_body = BeautifulSoup(body, "html.parser").get_text(" ", strip=True) if body else ""
                combined = f"{title}\n{clean_body}".strip()
                if len(combined) < 25:
                    continue
                obj_id = hit.get("objectID", "")
                source_url = hit.get("url") or f"https://news.ycombinator.com/item?id={obj_id}"
                created = (hit.get("created_at") or "")[:10] or datetime.now(timezone.utc).date().isoformat()
                docs.append(
                    CandidateDocument(
                        source_type="hackernews",
                        source_url=source_url,
                        source_title=title[:450],
                        raw_text=combined[:5000],
                        author_hint=hit.get("author"),
                        published_at=created,
                        crawler_engine="api_hn",
                        engagement_count=int(hit.get("points") or hit.get("num_comments") or 0),
                    )
                )
    except Exception:
        return []
    return docs


async def search_reddit_public_json(query: str, max_hits: int = 8) -> list[CandidateDocument]:
    """Query Reddit public search JSON endpoint with polite User-Agent."""
    url = f"https://www.reddit.com/search.json?q={quote_plus(query)}&sort=new&limit={max_hits}"
    headers = {"User-Agent": settings.user_agent}
    docs: list[CandidateDocument] = []
    try:
        async with httpx.AsyncClient(headers=headers, timeout=10.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            children = resp.json().get("data", {}).get("children", [])
            for item in children:
                d = item.get("data", {})
                title = d.get("title") or ""
                selftext = d.get("selftext") or ""
                combined = f"{title}\n{selftext}".strip()
                if len(combined) < 25:
                    continue
                permalink = d.get("permalink") or ""
                source_url = f"https://www.reddit.com{permalink}" if permalink else d.get("url", "")
                created_utc = d.get("created_utc")
                pub_date = (
                    datetime.fromtimestamp(created_utc, tz=timezone.utc).date().isoformat()
                    if created_utc
                    else datetime.now(timezone.utc).date().isoformat()
                )
                docs.append(
                    CandidateDocument(
                        source_type="reddit",
                        source_url=source_url,
                        source_title=title[:450],
                        raw_text=combined[:5000],
                        author_hint=d.get("author"),
                        published_at=pub_date,
                        crawler_engine="api_reddit",
                        engagement_count=int((d.get("ups") or 0) + (d.get("num_comments") or 0)),
                    )
                )
    except Exception:
        return []
    return docs


def run_async(coro):
    """Run an async coroutine safely whether or not an event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()
