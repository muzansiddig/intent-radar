"""Discussion & Customer Needs Connectors (Strong Intent Tier):
- Hacker News (Algolia Search API)
- Reddit (OAuth2 API — explicitly reports AUTH_REQUIRED when credentials unavailable)
- Stack Exchange API (api.stackexchange.com)
- GitHub REST Search API (Issues, rate-limit aware, bot-filtered, deduplicated)
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from app.agents.state import CandidateDocument
from app.config import get_settings
from app.connectors.base import (
    BaseSourceConnector,
    ConnectorMeta,
    ConnectorResult,
    read_bounded_response,
)

settings = get_settings()


class HackerNewsConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="hackernews",
        name="Hacker News (Algolia API)",
        name_ar="هاكر نيوز (Hacker News)",
        category="discussions",
        strength_tier="strong",
        cost="مجاني",
        description_ar="طلبات توصيات الأدوات، البحث عن بدائل، ومشاكل الشركات التقنية",
        docs_url="https://hn.algolia.com/api",
        default_enabled=True,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        last_status: int | None = None
        last_error: str | None = None
        per_q = max(3, max_items // max(1, len(queries[:3])))
        recency_days = int((extra_config or {}).get("recency_days", 60))
        cutoff_ts = int(time.time()) - max(1, recency_days) * 86400

        async with httpx.AsyncClient(timeout=10.0) as client:
            for query in queries[:3]:
                url = (
                    f"https://hn.algolia.com/api/v1/search_by_date"
                    f"?query={quote_plus(query)}&tags=(story,comment,ask_hn)"
                    f"&numericFilters=created_at_i>{cutoff_ts}&hitsPerPage={per_q}"
                )
                try:
                    status, _, body = await read_bounded_response(
                        client, "GET", url, max_bytes=settings.max_external_response_bytes
                    )
                    last_status = status
                    if status == 429:
                        return ConnectorResult(
                            source_id=self.meta.id,
                            status="RATE_LIMITED",
                            docs=docs,
                            http_status=429,
                            latency_ms=(time.perf_counter() - t0) * 1000,
                            error="Hacker News Algolia API returned HTTP 429",
                        )
                    if status != 200:
                        last_error = f"HTTP {status} from HN Algolia"
                        continue
                    data = json.loads(body.decode("utf-8", errors="ignore"))
                    for hit in data.get("hits", []):
                        title = hit.get("title") or hit.get("story_title") or ""
                        body_txt = hit.get("story_text") or hit.get("comment_text") or ""
                        clean_body = (
                            BeautifulSoup(body_txt, "html.parser").get_text(" ", strip=True)
                            if body_txt
                            else ""
                        )
                        combined = f"{title}\n{clean_body}".strip()
                        if len(combined) < 25:
                            continue
                        obj_id = hit.get("objectID", "")
                        src_url = hit.get("url") or f"https://news.ycombinator.com/item?id={obj_id}"
                        if src_url in seen_urls:
                            continue
                        seen_urls.add(src_url)
                        created = (hit.get("created_at") or "")[:10] or None
                        docs.append(
                            CandidateDocument(
                                source_type="hackernews",
                                source_id=f"hn:{obj_id}" if obj_id else None,
                                source_url=src_url,
                                source_title=title[:450],
                                raw_text=combined[:5000],
                                clean_text=combined[:5000],
                                author_hint=hit.get("author"),
                                published_at=created,
                                crawler_engine="connector_hackernews",
                                engagement_count=int(hit.get("points") or hit.get("num_comments") or 0),
                            )
                        )
                        if len(docs) >= max_items:
                            break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                if len(docs) >= max_items:
                    break

        elapsed = (time.perf_counter() - t0) * 1000
        if last_status == 200:
            return ConnectorResult(
                source_id=self.meta.id,
                status="LIVE_VERIFIED",
                docs=docs,
                http_status=200,
                latency_ms=elapsed,
                error=last_error if not docs else None,
            )
        return ConnectorResult(
            source_id=self.meta.id,
            status="FAILED",
            docs=docs,
            http_status=last_status,
            latency_ms=elapsed,
            error=last_error or "Unable to reach Hacker News API",
        )


class RedditConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="reddit",
        name="Reddit API (OAuth2)",
        name_ar="ريديت (Reddit — يتطلب OAuth2)",
        category="discussions",
        strength_tier="strong",
        cost="يتطلب مفتاح OAuth2",
        description_ar="نقاشات المستخدمين وطلبات البدائل عبر oauth.reddit.com (الطلبات بدون مصادقة محجوبة بـ HTTP 403)",
        docs_url="https://www.reddit.com/dev/api/",
        default_enabled=False,
        requires_auth=True,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        if not (settings.reddit_client_id and settings.reddit_client_secret):
            return ConnectorResult(
                source_id=self.meta.id,
                status="AUTH_REQUIRED",
                docs=[],
                http_status=401,
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=(
                    "Reddit OAuth2 credentials (REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET) are not configured. "
                    "Unauthenticated reddit.com/search.json is blocked with HTTP 403."
                ),
            )

        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        headers = {"User-Agent": settings.user_agent}
        try:
            async with httpx.AsyncClient(headers=headers, timeout=10.0) as client:
                token_resp = await client.post(
                    "https://www.reddit.com/api/v1/access_token",
                    auth=(settings.reddit_client_id, settings.reddit_client_secret),
                    data={"grant_type": "client_credentials"},
                )
                if token_resp.status_code != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="AUTH_REQUIRED",
                        docs=[],
                        http_status=token_resp.status_code,
                        latency_ms=(time.perf_counter() - t0) * 1000,
                        error=f"Reddit OAuth2 token exchange failed with HTTP {token_resp.status_code}",
                    )
                access_token = token_resp.json().get("access_token")
                if not access_token:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="AUTH_REQUIRED",
                        docs=[],
                        http_status=401,
                        latency_ms=(time.perf_counter() - t0) * 1000,
                        error="Reddit OAuth2 response missing access_token",
                    )

                auth_headers = {
                    "Authorization": f"Bearer {access_token}",
                    "User-Agent": settings.user_agent,
                }
                per_q = max(3, max_items // max(1, len(queries[:3])))
                last_status: int | None = None
                rl_rem: str | None = None
                for query in queries[:3]:
                    url = f"https://oauth.reddit.com/search?q={quote_plus(query)}&sort=new&limit={per_q}"
                    status, r_headers, body = await read_bounded_response(
                        client,
                        "GET",
                        url,
                        headers=auth_headers,
                        max_bytes=settings.max_external_response_bytes,
                    )
                    last_status = status
                    rl_rem = r_headers.get("x-ratelimit-remaining")
                    if status == 429:
                        return ConnectorResult(
                            source_id=self.meta.id,
                            status="RATE_LIMITED",
                            docs=docs,
                            http_status=429,
                            latency_ms=(time.perf_counter() - t0) * 1000,
                            rate_limit_remaining=rl_rem,
                            error="Reddit API rate limit exceeded (HTTP 429)",
                        )
                    if status != 200:
                        continue
                    data = json.loads(body.decode("utf-8", errors="ignore"))
                    for item in data.get("data", {}).get("children", []):
                        d = item.get("data", {})
                        title = d.get("title") or ""
                        selftext = d.get("selftext") or ""
                        combined = f"{title}\n{selftext}".strip()
                        if len(combined) < 25:
                            continue
                        permalink = d.get("permalink") or ""
                        src_url = f"https://www.reddit.com{permalink}" if permalink else d.get("url", "")
                        if not src_url or src_url in seen_urls:
                            continue
                        seen_urls.add(src_url)
                        created_utc = d.get("created_utc")
                        pub_date = (
                            datetime.fromtimestamp(created_utc, tz=timezone.utc).date().isoformat()
                            if created_utc
                            else None
                        )
                        docs.append(
                            CandidateDocument(
                                source_type="reddit",
                                source_url=src_url,
                                source_title=title[:450],
                                raw_text=combined[:5000],
                                author_hint=d.get("author"),
                                published_at=pub_date,
                                crawler_engine="connector_reddit",
                                engagement_count=int((d.get("ups") or 0) + (d.get("num_comments") or 0)),
                            )
                        )
                        if len(docs) >= max_items:
                            break
                    if len(docs) >= max_items:
                        break

                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED" if last_status == 200 else "FAILED",
                    docs=docs,
                    http_status=last_status,
                    latency_ms=(time.perf_counter() - t0) * 1000,
                    rate_limit_remaining=rl_rem,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                docs=docs,
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )


class StackExchangeConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="stackexchange",
        name="Stack Exchange API",
        name_ar="ستاك إكستشينج (Stack Exchange)",
        category="discussions",
        strength_tier="strong",
        cost="مجاني",
        description_ar="أسئلة المستخدمين والمشاكل التقنية والبحث عن أدوات برمجية بديلة",
        docs_url="https://api.stackexchange.com/",
        default_enabled=True,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        site = (extra_config or {}).get("stackexchange_site", "softwarerecs")
        per_q = max(3, max_items // max(1, len(queries[:2])))
        recency_days = int((extra_config or {}).get("recency_days", 90))
        fromdate = int(time.time()) - max(1, recency_days) * 86400
        last_status: int | None = None
        last_error: str | None = None
        quota_rem: str | None = None

        async with httpx.AsyncClient(timeout=10.0) as client:
            for query in queries[:2]:
                url = (
                    f"https://api.stackexchange.com/2.3/search/advanced"
                    f"?order=desc&sort=creation&fromdate={fromdate}&q={quote_plus(query)}&site={quote_plus(site)}"
                    f"&pagesize={per_q}&filter=withbody"
                )
                try:
                    status, _, body = await read_bounded_response(
                        client, "GET", url, max_bytes=settings.max_external_response_bytes
                    )
                    last_status = status
                    if status == 429:
                        return ConnectorResult(
                            source_id=self.meta.id,
                            status="RATE_LIMITED",
                            docs=docs,
                            http_status=429,
                            latency_ms=(time.perf_counter() - t0) * 1000,
                            error="Stack Exchange API rate limit exceeded (HTTP 429)",
                        )
                    if status != 200:
                        last_error = f"HTTP {status} from Stack Exchange API"
                        continue
                    data = json.loads(body.decode("utf-8", errors="ignore"))
                    if data.get("quota_remaining") is not None:
                        quota_rem = str(data.get("quota_remaining"))
                    for item in data.get("items", []):
                        title = item.get("title") or ""
                        body_html = item.get("body") or ""
                        clean_body = BeautifulSoup(body_html, "html.parser").get_text(" ", strip=True)
                        combined = f"{title}\n{clean_body}".strip()
                        link = item.get("link", "")
                        if len(combined) < 25 or not link or link in seen_urls:
                            continue
                        seen_urls.add(link)
                        created = item.get("creation_date")
                        pub_date = (
                            datetime.fromtimestamp(created, tz=timezone.utc).date().isoformat()
                            if created
                            else None
                        )
                        owner = (item.get("owner") or {}).get("display_name")
                        q_id = item.get("question_id")
                        docs.append(
                            CandidateDocument(
                                source_type="stackexchange",
                                source_id=f"se:{q_id}" if q_id is not None else None,
                                source_url=link,
                                source_title=title[:450],
                                raw_text=combined[:5000],
                                clean_text=combined[:5000],
                                author_hint=owner,
                                published_at=pub_date,
                                crawler_engine="connector_stackexchange",
                                engagement_count=int((item.get("score") or 0) + (item.get("answer_count") or 0)),
                            )
                        )
                        if len(docs) >= max_items:
                            break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                if len(docs) >= max_items:
                    break

        return ConnectorResult(
            source_id=self.meta.id,
            status="LIVE_VERIFIED" if last_status == 200 else "FAILED",
            docs=docs,
            http_status=last_status,
            latency_ms=(time.perf_counter() - t0) * 1000,
            rate_limit_remaining=quota_rem,
            error=last_error if last_status != 200 else None,
        )


class GitHubIssuesConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="github",
        name="GitHub REST API (Issues)",
        name_ar="جيت هاب (GitHub Issues)",
        category="discussions",
        strength_tier="strong",
        cost="مجاني (10/دقيقة بدون توكن)",
        description_ar="مشاكل وشكاوى المستخدمين وطلبات التكامل والبحث عن بدائل في المستودعات",
        docs_url="https://docs.github.com/en/rest/search",
        default_enabled=True,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": settings.user_agent,
        }
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"

        per_q = max(3, max_items // max(1, len(queries[:2])))
        last_status: int | None = None
        last_error: str | None = None
        rl_rem: str | None = None

        async with httpx.AsyncClient(headers=headers, timeout=10.0) as client:
            for query in queries[:2]:
                q = f"{query} is:issue state:open"
                url = f"https://api.github.com/search/issues?q={quote_plus(q)}&sort=created&order=desc&per_page={per_q}"
                try:
                    status, r_headers, body = await read_bounded_response(
                        client, "GET", url, max_bytes=settings.max_external_response_bytes
                    )
                    last_status = status
                    rl_rem = r_headers.get("x-ratelimit-remaining")
                    if status in (403, 429) and rl_rem == "0":
                        return ConnectorResult(
                            source_id=self.meta.id,
                            status="RATE_LIMITED",
                            docs=docs,
                            http_status=status,
                            latency_ms=(time.perf_counter() - t0) * 1000,
                            rate_limit_remaining="0",
                            error="GitHub Search API rate limit exceeded (configure GITHUB_TOKEN for 30 req/min)",
                        )
                    if status != 200:
                        last_error = f"HTTP {status} from GitHub Search API"
                        continue
                    data = json.loads(body.decode("utf-8", errors="ignore"))
                    for item in data.get("items", []):
                        user = (item.get("user") or {}).get("login") or ""
                        if user.lower().endswith("[bot]") or "github-actions" in user.lower():
                            continue
                        html_url = item.get("html_url", "")
                        if not html_url or html_url in seen_urls:
                            continue
                        title = item.get("title") or ""
                        body_txt = (item.get("body") or "")[:3000]
                        combined = f"{title}\n{body_txt}".strip()
                        if len(combined) < 25:
                            continue
                        seen_urls.add(html_url)
                        created = (item.get("created_at") or "")[:10] or None
                        gh_id = item.get("id")
                        docs.append(
                            CandidateDocument(
                                source_type="github",
                                source_id=f"gh:{gh_id}" if gh_id is not None else None,
                                source_url=html_url,
                                source_title=title[:450],
                                raw_text=combined[:5000],
                                clean_text=combined[:5000],
                                author_hint=user,
                                published_at=created,
                                crawler_engine="connector_github",
                                engagement_count=int(item.get("comments") or 0),
                            )
                        )
                        if len(docs) >= max_items:
                            break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                if len(docs) >= max_items:
                    break

        return ConnectorResult(
            source_id=self.meta.id,
            status="LIVE_VERIFIED" if last_status == 200 else "FAILED",
            docs=docs,
            http_status=last_status,
            latency_ms=(time.perf_counter() - t0) * 1000,
            rate_limit_remaining=rl_rem,
            error=last_error if last_status != 200 else None,
        )
