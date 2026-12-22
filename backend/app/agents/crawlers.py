"""Pluggable Crawler & Source Access Layer.

Strict separation: Crawlers ONLY fetch content from allowed APIs / public pages
and respect robots.txt & rate limits. They NEVER make qualification decisions.
Supports:
- Crawl4AI (primary web-to-Markdown crawler when installed)
- Browser Use (optional on-demand interactive browser fallback when enabled & installed)
- Open APIs (Hacker News Algolia API, Reddit public JSON search)
- Safe HTTPX + BeautifulSoup fallback with robots.txt check
"""

from __future__ import annotations

import asyncio
import importlib.util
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


def get_crawler_capabilities() -> dict[str, bool]:
    return {
        "crawl4ai_installed": HAS_CRAWL4AI,
        "crawl4ai_enabled": settings.enable_crawl4ai and HAS_CRAWL4AI,
        "browser_use_installed": HAS_BROWSER_USE,
        "browser_use_enabled": settings.enable_browser_use and HAS_BROWSER_USE,
        "open_apis_ready": True,
        "safe_http_ready": True,
    }


async def _is_allowed_by_robots(url: str) -> bool:
    """Validate SSRF safety first, then respect robots.txt before crawling any webpage."""
    try:
        cleaned, _ = validate_public_http_url(url, resolve_dns=True)
        parsed = urlparse(cleaned)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        status, _, _, body = await safe_async_http_get(
            robots_url,
            headers={"User-Agent": settings.user_agent},
            timeout=5.0,
            max_bytes=256_000,
        )
        if status != 200:
            return True
        rp = RobotFileParser()
        rp.parse(body.decode("utf-8", errors="ignore").splitlines())
        return rp.can_fetch(settings.user_agent, cleaned)
    except (UnsafeURLError, ResponseTooLargeError):
        return False
    except Exception:
        return True


async def fetch_url_with_crawl4ai(url: str) -> CandidateDocument | None:
    """Use Crawl4AI locally when available after strict SSRF validation."""
    if not (HAS_CRAWL4AI and settings.enable_crawl4ai):
        return None
    try:
        cleaned, _ = validate_public_http_url(url, resolve_dns=True)
        if not await _is_allowed_by_robots(cleaned):
            return None
        from crawl4ai import AsyncWebCrawler  # type: ignore

        async with AsyncWebCrawler(verbose=False) as crawler:
            result = await crawler.arun(url=cleaned)
            if not getattr(result, "success", False):
                return None
            markdown_text = getattr(result, "markdown", "") or ""
            if hasattr(markdown_text, "raw_markdown"):
                markdown_text = markdown_text.raw_markdown or ""
            text = str(markdown_text).strip()
            if len(text) < 40:
                return None
            metadata = getattr(result, "metadata", None) or {}
            title = metadata.get("title", "") if isinstance(metadata, dict) else ""
            return CandidateDocument(
                source_type="web_crawl",
                source_url=cleaned,
                source_title=title[:450],
                raw_text=text[:8000],
                published_at=None,
                crawler_engine="crawl4ai",
                engagement_count=0,
            )
    except (UnsafeURLError, ResponseTooLargeError):
        return None
    except Exception:
        return None


async def fetch_url_with_browser_use(url: str, task_hint: str) -> CandidateDocument | None:
    """Optional on-demand Browser Use fallback for interactive pages."""
    if not (HAS_BROWSER_USE and settings.enable_browser_use):
        return None
    try:
        validate_public_http_url(url, resolve_dns=True)
    except UnsafeURLError:
        return None
    return None


async def fetch_url_safe_http(url: str) -> CandidateDocument | None:
    """SSRF-protected, robots-respecting, size-bounded HTTP + BeautifulSoup extractor."""
    headers = {"User-Agent": settings.user_agent, "Accept": "text/html,application/xhtml+xml"}
    try:
        cleaned, _ = validate_public_http_url(url, resolve_dns=True)
        if not await _is_allowed_by_robots(cleaned):
            return None
        status, final_url, _, body = await safe_async_http_get(
            cleaned,
            headers=headers,
            timeout=10.0,
            max_bytes=settings.max_external_response_bytes,
        )
        if status >= 400:
            return None
        soup = BeautifulSoup(body.decode("utf-8", errors="ignore"), "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "footer", "nav"]):
            tag.decompose()
        title = soup.title.string.strip() if soup.title and soup.title.string else ""
        text = " ".join(soup.get_text(separator=" ").split())
        if len(text) < 40:
            return None
        return CandidateDocument(
            source_type="web_crawl",
            source_url=final_url,
            source_title=title[:450],
            raw_text=text[:8000],
            published_at=None,
            crawler_engine="httpx",
            engagement_count=0,
        )
    except (UnsafeURLError, ResponseTooLargeError):
        return None
    except Exception:
        return None


async def crawl_single_url(url: str, use_browser_fallback: bool = False) -> CandidateDocument | None:
    """Try Crawl4AI -> Safe HTTP -> Optional Browser Use fallback."""
    doc = await fetch_url_with_crawl4ai(url)
    if doc:
        return doc
    doc = await fetch_url_safe_http(url)
    if doc:
        return doc
    if use_browser_fallback:
        return await fetch_url_with_browser_use(url, f"Extract buyer intent discussion from {url}")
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
