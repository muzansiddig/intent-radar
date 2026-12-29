"""Pluggable SearchProvider Interface:
- Primary: SearXNG (separate local/Docker service, unmodified, NOT exposed to internet)
- Optional Fallback: Official Web Search API (e.g., Brave Search API / compatible JSON API)
- Bounded retries with exponential backoff; single-provider failure never halts other providers.

Design inspiration:
- SearchProvider abstraction inspired by pluggedspace/ProspectFinder (@e323705, Apache-2.0).
  See THIRD_PARTY_NOTICES.md for full attribution and license notice.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.security import UnsafeURLError, validate_url_scheme_and_format


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str = ""
    source: str = "web_search"
    source_id: str | None = None
    published_at: str | None = None
    author: str | None = None


@dataclass
class SearchProviderResult:
    provider_name: str
    hits: list[SearchHit] = field(default_factory=list)
    error: str | None = None
    ok: bool = True


class SearchProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def search(self, query: str, max_results: int = 10) -> SearchProviderResult:
        raise NotImplementedError


class SearXNGSearchProvider(SearchProvider):
    """Queries an unmodified local/Docker SearXNG JSON API with bounded exponential backoff."""

    name = "searxng"

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 8.0,
        max_retries: int = 2,
    ):
        s = get_settings()
        self.base_url = (base_url or s.searxng_base_url).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    async def search(
        self,
        query: str,
        max_results: int = 10,
        time_range: str | None = "month",
    ) -> SearchProviderResult:
        s = get_settings()
        if not s.searxng_enabled or not self.base_url:
            return SearchProviderResult(provider_name=self.name, ok=False, error="SearXNG disabled")

        endpoint = f"{self.base_url}/search"
        params: dict[str, str] = {"q": query, "format": "json", "safesearch": "0"}
        if time_range in ("day", "week", "month", "year"):
            params["time_range"] = time_range
        last_err: str | None = None

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                    resp = await client.get(
                        endpoint,
                        params=params,
                        headers={"User-Agent": s.user_agent, "Accept": "application/json"},
                    )
                if resp.status_code == 200:
                    data = resp.json()
                    hits: list[SearchHit] = []
                    for item in data.get("results", []):
                        raw_url = str(item.get("url") or "").strip()
                        try:
                            clean_url = validate_url_scheme_and_format(raw_url)
                        except UnsafeURLError:
                            continue
                        hits.append(
                            SearchHit(
                                title=str(item.get("title") or "").strip()[:450],
                                url=clean_url,
                                snippet=str(item.get("content") or "").strip()[:600],
                                source="searxng",
                                source_id=f"sx:{hash(clean_url) & 0xFFFFFFFF:x}",
                                published_at=item.get("publishedDate"),
                            )
                        )
                        if len(hits) >= max_results:
                            break
                    return SearchProviderResult(provider_name=self.name, hits=hits, ok=True)
                last_err = f"HTTP {resp.status_code}"
            except Exception as exc:
                last_err = str(exc)[:200]

            if attempt < self.max_retries:
                await asyncio.sleep(0.5 * (2**attempt))

        return SearchProviderResult(provider_name=self.name, ok=False, error=last_err)


class OfficialWebSearchProvider(SearchProvider):
    """Optional official web search API fallback (e.g. Brave Search API).
    Never uses hardcoded keys — reads from environment variables only."""

    name = "official_web_search"

    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 8.0,
        max_retries: int = 2,
    ):
        s = get_settings()
        self.api_url = (api_url if api_url is not None else s.fallback_search_api_url).strip()
        self.api_key = (api_key if api_key is not None else s.fallback_search_api_key).strip()
        self.timeout = timeout
        self.max_retries = max_retries

    @property
    def is_configured(self) -> bool:
        return bool(self.api_url and self.api_key)

    async def search(self, query: str, max_results: int = 10) -> SearchProviderResult:
        if not self.is_configured:
            return SearchProviderResult(
                provider_name=self.name, ok=False, error="Fallback search API not configured"
            )

        s = get_settings()
        last_err: str | None = None
        headers = {
            "User-Agent": s.user_agent,
            "Accept": "application/json",
            "X-Subscription-Token": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
        }

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                    resp = await client.get(
                        self.api_url,
                        params={"q": query, "count": max_results},
                        headers=headers,
                    )
                if resp.status_code == 200:
                    data = resp.json()
                    # Supports Brave Search (`web.results`) or generic `results` JSON lists
                    raw_items = (
                        data.get("web", {}).get("results")
                        if isinstance(data.get("web"), dict)
                        else data.get("results", [])
                    ) or []
                    hits: list[SearchHit] = []
                    for item in raw_items:
                        raw_url = str(item.get("url") or item.get("link") or "").strip()
                        try:
                            clean_url = validate_url_scheme_and_format(raw_url)
                        except UnsafeURLError:
                            continue
                        hits.append(
                            SearchHit(
                                title=str(item.get("title") or "").strip()[:450],
                                url=clean_url,
                                snippet=str(item.get("description") or item.get("snippet") or "").strip()[:600],
                                source="official_web_search",
                                source_id=f"ws:{hash(clean_url) & 0xFFFFFFFF:x}",
                                published_at=item.get("page_age") or item.get("published_at"),
                            )
                        )
                        if len(hits) >= max_results:
                            break
                    return SearchProviderResult(provider_name=self.name, hits=hits, ok=True)
                last_err = f"HTTP {resp.status_code}"
            except Exception as exc:
                last_err = str(exc)[:200]

            if attempt < self.max_retries:
                await asyncio.sleep(0.5 * (2**attempt))

        return SearchProviderResult(provider_name=self.name, ok=False, error=last_err)


class SearchProviderChain:
    """Executes primary SearchProvider (SearXNG) and falls back cleanly to optional
    official web search API if primary fails — isolating provider failures."""

    def __init__(
        self,
        primary: SearchProvider | None = None,
        fallback: SearchProvider | None = None,
    ):
        self.primary = primary or SearXNGSearchProvider()
        self.fallback = fallback if fallback is not None else OfficialWebSearchProvider()

    async def search(self, query: str, max_results: int = 10) -> tuple[list[SearchHit], list[dict[str, Any]]]:
        trace: list[dict[str, Any]] = []
        res_primary = await self.primary.search(query, max_results=max_results)
        trace.append(
            {
                "provider": res_primary.provider_name,
                "ok": res_primary.ok,
                "hits": len(res_primary.hits),
                "error": res_primary.error,
            }
        )
        if res_primary.ok and res_primary.hits:
            return res_primary.hits, trace

        if self.fallback is not None:
            res_fb = await self.fallback.search(query, max_results=max_results)
            trace.append(
                {
                    "provider": res_fb.provider_name,
                    "ok": res_fb.ok,
                    "hits": len(res_fb.hits),
                    "error": res_fb.error,
                }
            )
            if res_fb.ok:
                return res_fb.hits, trace

        return res_primary.hits, trace
