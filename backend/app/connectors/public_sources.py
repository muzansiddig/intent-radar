"""Public Tenders, Corporate Events, Filings, & Open Web Context Connectors:
- USAspending.gov API (real /award/{generated_internal_id} URLs, sorted newest-first, verbatim descriptions only)
- TED Europa API (recent date filter, English-preferred title, clean buyer-name unwrapping, verbatim fields only)
- GDELT 2.0 Doc API (strict 5.2s pacing + 429 retry/status reporting)
- SEC EDGAR EFTS API (avoids bare ticker collisions, excludes competitor self-filings, verbatim metadata only)
- Common Crawl CDX API (dynamic latest index from collinfo.json + meaningful domain query + 504 retry)
- OpenStreetMap Nominatim API (strict 1.1s pacing, commercial business query, honest published_at=None)
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote_plus

import httpx

from app.agents.state import CandidateDocument
from app.config import get_settings
from app.connectors.base import (
    BaseSourceConnector,
    ConnectorMeta,
    ConnectorResult,
    read_bounded_response,
)

settings = get_settings()

# Module-level polite pacing timestamps for rate-limited public APIs
_LAST_GDELT_TS: float = 0.0
_LAST_OSM_TS: float = 0.0
_CACHED_CC_INDEX: str | None = None


def _unwrap_ted_field(val: Any, prefer_lang: str = "eng") -> str:
    """Safely unwrap TED Europa v3 multilingual dict/list fields without Python list repr."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        return _unwrap_ted_field(val[0], prefer_lang) if val else ""
    if isinstance(val, dict):
        if prefer_lang in val:
            return _unwrap_ted_field(val[prefer_lang], prefer_lang)
        for v in val.values():
            unwrapped = _unwrap_ted_field(v, prefer_lang)
            if unwrapped:
                return unwrapped
    return str(val).strip()


class USASpendingConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="usaspending",
        name="USAspending.gov API",
        name_ar="عقود USAspending.gov الحكومية",
        category="rfp_tender",
        strength_tier="medium",  # Past awards are commercial events, NOT open RFPs!
        cost="مجاني",
        description_ar="العقود والمشتريات الحكومية الأمريكية الحديثة (بإحالة مباشرة لصفحة العقد بدون نصوص مصطنعة)",
        docs_url="https://api.usaspending.gov/",
        default_enabled=False,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        raw_kws = product_profile.get("intent_keywords") or queries or ["customer relationship management"]
        # Expand ambiguous 3-letter "CRM" acronym to avoid food ("CRM, HEAVY") & cyber risk false hits
        keywords = []
        for k in raw_kws[:3]:
            if k.strip().lower() == "crm":
                keywords.append("customer relationship management")
            else:
                keywords.append(k)

        end_date = datetime.now(timezone.utc).date()
        start_date = end_date - timedelta(days=90)
        payload = {
            "fields": [
                "Award ID",
                "Recipient Name",
                "Description",
                "Award Amount",
                "Start Date",
                "Awarding Agency",
                "generated_internal_id",
            ],
            "filters": {
                "keywords": keywords,
                "time_period": [
                    {"start_date": start_date.isoformat(), "end_date": end_date.isoformat()}
                ],
                "award_type_codes": ["A", "B", "C", "D"],
            },
            "sort": "Start Date",
            "order": "desc",
            "limit": min(max_items, 10),
            "page": 1,
        }
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                status, _, body = await read_bounded_response(
                    client,
                    "POST",
                    "https://api.usaspending.gov/api/v2/search/spending_by_award/",
                    json_body=payload,
                    headers={"Accept": "application/json"},
                    max_bytes=settings.max_external_response_bytes,
                )
                elapsed = (time.perf_counter() - t0) * 1000
                if status == 429:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="RATE_LIMITED",
                        http_status=429,
                        latency_ms=elapsed,
                        error="USAspending API rate limit exceeded",
                    )
                if status != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="FAILED",
                        http_status=status,
                        latency_ms=elapsed,
                        error=f"USAspending returned HTTP {status}",
                    )
                data = json.loads(body.decode("utf-8", errors="ignore"))
                for row in data.get("results", []):
                    recipient = str(row.get("Recipient Name") or "").strip()
                    desc = str(row.get("Description") or "").strip()
                    gen_id = str(row.get("generated_internal_id") or "").strip()
                    award_id = str(row.get("Award ID") or "").strip()
                    agency = str(row.get("Awarding Agency") or "").strip()
                    start_dt = (str(row.get("Start Date") or "")[:10]) or None
                    permalink = (
                        f"https://www.usaspending.gov/award/{quote_plus(gen_id)}"
                        if gen_id
                        else f"https://www.usaspending.gov/search/?award={quote_plus(award_id)}"
                    )
                    if not desc or permalink in seen_urls:
                        continue
                    seen_urls.add(permalink)
                    # Verbatim fields ONLY — zero fabricated RFP/need wording!
                    verbatim_text = f"Agency: {agency} | Recipient: {recipient} | Description: {desc}"
                    docs.append(
                        CandidateDocument(
                            source_type="usaspending",
                            source_url=permalink,
                            source_title=f"{recipient} — {desc[:120]}"[:450],
                            raw_text=verbatim_text[:4500],
                            company_hint=recipient.title() if recipient else None,
                            published_at=start_dt,
                            crawler_engine="connector_usaspending",
                            engagement_count=0,
                        )
                    )
                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED",
                    docs=docs,
                    http_status=200,
                    latency_ms=elapsed,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )


class TEDEuropaConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="ted_europa",
        name="TED Europa Tenders API",
        name_ar="مناقصات أوروبا (TED Europa)",
        category="rfp_tender",
        strength_tier="very_strong",
        cost="مجاني",
        description_ar="المناقصات الرسمية الأوروبية الحديثة (مع تصفية زمنية حديثة وتنظيف أسماء الجهات)",
        docs_url="https://ted.europa.eu/",
        default_enabled=False,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        raw_kw = (product_profile.get("intent_keywords") or queries or ["CRM"])[0]
        start_ymd = (datetime.now(timezone.utc).date() - timedelta(days=60)).strftime("%Y%m%d")
        # Filter to recent notices (PD >= 60 days ago) so we never pull 2016 notices
        payload = {
            "query": f'FT~"{raw_kw}" AND PD>={start_ymd}',
            "fields": ["ND", "TI", "PD", "buyer-name"],
            "limit": min(max_items, 10),
        }
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                status, _, body = await read_bounded_response(
                    client,
                    "POST",
                    "https://api.ted.europa.eu/v3/notices/search",
                    json_body=payload,
                    headers={"Accept": "application/json"},
                    max_bytes=settings.max_external_response_bytes,
                )
                elapsed = (time.perf_counter() - t0) * 1000
                if status == 429:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="RATE_LIMITED",
                        http_status=429,
                        latency_ms=elapsed,
                        error="TED Europa API rate limit exceeded",
                    )
                if status != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="FAILED",
                        http_status=status,
                        latency_ms=elapsed,
                        error=f"TED Europa returned HTTP {status}: {body.decode('utf-8', errors='ignore')[:200]}",
                    )
                data = json.loads(body.decode("utf-8", errors="ignore"))
                for notice in data.get("notices", []):
                    nd = str(notice.get("ND") or "").strip()
                    title = _unwrap_ted_field(notice.get("TI"), prefer_lang="eng")
                    buyer = _unwrap_ted_field(notice.get("buyer-name"), prefer_lang="eng") or "European Public Buyer"
                    pub_date = str(notice.get("PD") or "")[:10] or None
                    notice_url = f"https://ted.europa.eu/en/notice/-/detail/{nd}"
                    if not nd or notice_url in seen_urls:
                        continue
                    seen_urls.add(notice_url)
                    # Verbatim tender notice metadata ONLY — zero fabricated purchase sentences
                    verbatim = f"EU Procurement Notice {nd} | Contracting Authority: {buyer} | Title: {title}"
                    docs.append(
                        CandidateDocument(
                            source_type="ted_europa",
                            source_url=notice_url,
                            source_title=f"EU Tender ({nd}): {title}"[:450],
                            raw_text=verbatim[:4500],
                            company_hint=buyer[:200],
                            published_at=pub_date,
                            crawler_engine="connector_ted_europa",
                            engagement_count=0,
                        )
                    )
                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED",
                    docs=docs,
                    http_status=200,
                    latency_ms=elapsed,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )


class GDELTNewsConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="gdelt",
        name="GDELT 2.0 Global Events API",
        name_ar="أخبار وأحداث الشركات (GDELT)",
        category="news_funding",
        strength_tier="medium",
        cost="مجاني (طلب كل 5 ثوانٍ)",
        description_ar="رصد أخبار التوسع والتمويل والشراكات مع احترام حد 1 طلب كل 5 ثوانٍ",
        docs_url="https://www.gdeltproject.org/",
        default_enabled=False,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        global _LAST_GDELT_TS
        t0 = time.perf_counter()
        kw = (product_profile.get("intent_keywords") or queries or ["CRM"])[0]
        q = f'"{kw}" (funding OR expansion OR migration OR contract OR RFP)'
        url = (
            f"https://api.gdeltproject.org/api/v2/doc/doc"
            f"?query={quote_plus(q)}&mode=ArtList&maxrecords={min(max_items, 10)}&format=json&sort=DateDesc"
        )
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                status = None
                body = b""
                for attempt in range(2):
                    wait_needed = 5.5 - (time.monotonic() - _LAST_GDELT_TS)
                    if _LAST_GDELT_TS > 0 and wait_needed > 0:
                        await asyncio.sleep(wait_needed)
                    _LAST_GDELT_TS = time.monotonic()
                    status, _, body = await read_bounded_response(
                        client, "GET", url, max_bytes=1_000_000
                    )
                    if status == 429 and attempt == 0:
                        await asyncio.sleep(5.5)
                        continue
                    break

                elapsed = (time.perf_counter() - t0) * 1000
                if status == 429:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="RATE_LIMITED",
                        http_status=429,
                        latency_ms=elapsed,
                        error="GDELT enforced 1 req / 5s rate limit (HTTP 429)",
                    )
                if status != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="FAILED",
                        http_status=status,
                        latency_ms=elapsed,
                        error=f"GDELT returned HTTP {status}",
                    )
                data = json.loads(body.decode("utf-8", errors="ignore"))
                for art in data.get("articles", []):
                    title = (art.get("title") or "").strip()
                    src_url = (art.get("url") or "").strip()
                    domain = (art.get("domain") or "").strip()
                    seendate = art.get("seendate") or ""
                    pub_date = (
                        f"{seendate[0:4]}-{seendate[4:6]}-{seendate[6:8]}"
                        if len(seendate) >= 8
                        else None
                    )
                    if not title or not src_url or src_url in seen_urls:
                        continue
                    seen_urls.add(src_url)
                    docs.append(
                        CandidateDocument(
                            source_type="gdelt",
                            source_url=src_url,
                            source_title=title[:450],
                            raw_text=f"{title} (source domain: {domain})",
                            author_hint=domain or None,
                            published_at=pub_date,
                            crawler_engine="connector_gdelt",
                            engagement_count=0,
                        )
                    )
                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED",
                    docs=docs,
                    http_status=200,
                    latency_ms=elapsed,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )


class SECEdgarConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="sec_edgar",
        name="SEC EDGAR Full-Text Search API",
        name_ar="إفصاحات الشركات الأمريكية (SEC EDGAR)",
        category="news_funding",
        strength_tier="medium",
        cost="مجاني",
        description_ar="إفصاحات الشركات الأمريكية ونماذج التمويل Form D (مع استبعاد الإفصاحات الذاتية للمنافسين)",
        docs_url="https://www.sec.gov/edgar/sec-api-documentation",
        default_enabled=False,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        raw_kw = (product_profile.get("intent_keywords") or queries or ["customer relationship management"])[0]
        # Avoid bare ticker "CRM" colliding with Salesforce's own ticker (CRM)
        search_q = (
            '"customer relationship management"'
            if raw_kw.strip().lower() == "crm"
            else f'"{raw_kw}"'
        )
        competitors = [c.lower() for c in (product_profile.get("competitors") or []) if len(c.strip()) >= 3]
        end_date = datetime.now(timezone.utc).date()
        start_date = end_date - timedelta(days=45)
        url = (
            f"https://efts.sec.gov/LATEST/search-index"
            f"?q={quote_plus(search_q)}&dateRange=custom&startdt={start_date.isoformat()}&enddt={end_date.isoformat()}"
            f"&forms=8-K,D,10-Q"
        )
        headers = {
            "User-Agent": "IntentRadarResearch/1.0 (contact@intentradar.local)",
            "Accept": "application/json",
        }
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        try:
            async with httpx.AsyncClient(headers=headers, timeout=12.0) as client:
                status, _, body = await read_bounded_response(
                    client, "GET", url, max_bytes=settings.max_external_response_bytes
                )
                elapsed = (time.perf_counter() - t0) * 1000
                if status == 429:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="RATE_LIMITED",
                        http_status=429,
                        latency_ms=elapsed,
                        error="SEC EDGAR rate limit exceeded (max 10 req/s)",
                    )
                if status != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="FAILED",
                        http_status=status,
                        latency_ms=elapsed,
                        error=f"SEC EDGAR returned HTTP {status}",
                    )
                data = json.loads(body.decode("utf-8", errors="ignore"))
                for h in data.get("hits", {}).get("hits", []):
                    src = h.get("_source", {})
                    names = src.get("display_names") or []
                    if not names:
                        continue
                    company = str(names[0]).split("(CIK")[0].strip()
                    if any(comp in company.lower() for comp in competitors):
                        continue
                    form = str(src.get("form") or "Filing")
                    file_date = (str(src.get("file_date") or "")[:10]) or None
                    adsh = str(src.get("adsh") or "").replace("-", "")
                    ciks = src.get("ciks") or [""]
                    cik = str(ciks[0]).lstrip("0") if ciks else ""
                    filing_url = (
                        f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh}/"
                        if cik and adsh
                        else "https://www.sec.gov/edgar/search/"
                    )
                    if filing_url in seen_urls:
                        continue
                    seen_urls.add(filing_url)
                    form_desc = str(src.get("file_description") or form)
                    # Verbatim SEC metadata ONLY — no fabricated operational transition claims
                    verbatim = f"SEC Form {form} ({form_desc}) filed by {company} on {file_date or 'unknown date'}; full-text match: {search_q}."
                    docs.append(
                        CandidateDocument(
                            source_type="sec_edgar",
                            source_url=filing_url,
                            source_title=f"SEC Form {form}: {company}"[:450],
                            raw_text=verbatim[:4500],
                            company_hint=company[:200],
                            published_at=file_date,
                            crawler_engine="connector_sec_edgar",
                            engagement_count=0,
                        )
                    )
                    if len(docs) >= max_items:
                        break
                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED",
                    docs=docs,
                    http_status=200,
                    latency_ms=elapsed,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )


class CommonCrawlConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="common_crawl",
        name="Common Crawl CDX Index",
        name_ar="أرشيف الويب (Common Crawl)",
        category="directories_web",
        strength_tier="weak",
        cost="مجاني",
        description_ar="فهرس صفحات الويب العامة (يُجلب أحدث فهرس تلقائياً من collinfo.json — للإثراء والسياق فقط)",
        docs_url="https://commoncrawl.org/",
        default_enabled=False,
    )

    async def _resolve_latest_index(self, client: httpx.AsyncClient) -> str:
        global _CACHED_CC_INDEX
        if _CACHED_CC_INDEX:
            return _CACHED_CC_INDEX
        try:
            st, _, body = await read_bounded_response(
                client, "GET", "https://index.commoncrawl.org/collinfo.json", max_bytes=512_000
            )
            if st == 200:
                cols = json.loads(body.decode("utf-8", errors="ignore"))
                if isinstance(cols, list) and cols and cols[0].get("id"):
                    _CACHED_CC_INDEX = f"{cols[0]['id']}-index"
                    return _CACHED_CC_INDEX
        except Exception:
            pass
        return "CC-MAIN-2025-51-index"

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 6,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        t0 = time.perf_counter()
        # Use targeted domain pattern instead of *.com/pricing* (which returns 0--0.com/robots.txt)
        pattern = (extra_config or {}).get("common_crawl_pattern")
        if not pattern:
            comps = product_profile.get("competitors") or []
            comp_slug = "".join(ch for ch in (comps[0].lower() if comps else "hubspot") if ch.isalnum())
            pattern = f"*.{comp_slug}.com/pricing*" if comp_slug else "*.hubspot.com/pricing*"

        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        try:
            async with httpx.AsyncClient(timeout=14.0) as client:
                idx_name = await self._resolve_latest_index(client)
                url = (
                    f"https://index.commoncrawl.org/{idx_name}"
                    f"?url={quote_plus(pattern)}&output=json&limit={min(max_items, 8)}&filter=status:200"
                )
                status = None
                body = b""
                last_exc: Exception | None = None
                for attempt in range(2):
                    try:
                        status, _, body = await read_bounded_response(
                            client, "GET", url, max_bytes=1_000_000
                        )
                        last_exc = None
                        if status in (503, 504) and attempt == 0:
                            await asyncio.sleep(2.0)
                            continue
                        break
                    except (httpx.RemoteProtocolError, httpx.ReadTimeout) as exc:
                        last_exc = exc
                        if attempt == 0:
                            await asyncio.sleep(2.0)
                            continue
                        raise
                if last_exc is not None:
                    raise last_exc

                elapsed = (time.perf_counter() - t0) * 1000
                if status == 429:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="RATE_LIMITED",
                        http_status=429,
                        latency_ms=elapsed,
                        error="Common Crawl CDX rate limit exceeded",
                    )
                if status != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="FAILED",
                        http_status=status,
                        latency_ms=elapsed,
                        error=f"Common Crawl CDX ({idx_name}) returned HTTP {status}",
                    )

                for line in body.decode("utf-8", errors="ignore").splitlines():
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    page_url = (rec.get("url") or "").strip()
                    if not page_url or page_url.endswith("/robots.txt") or page_url in seen_urls:
                        continue
                    seen_urls.add(page_url)
                    ts = rec.get("timestamp") or ""
                    pub_date = f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else None
                    docs.append(
                        CandidateDocument(
                            source_type="common_crawl",
                            source_url=page_url,
                            source_title=f"Common Crawl ({idx_name}): {page_url[:100]}",
                            raw_text=f"Archived web URL in {idx_name}: {page_url} (HTTP {rec.get('status')}).",
                            published_at=pub_date,
                            crawler_engine="connector_common_crawl",
                            engagement_count=0,
                        )
                    )
                    if len(docs) >= max_items:
                        break
                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED",
                    docs=docs,
                    http_status=200,
                    latency_ms=elapsed,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )


class OpenStreetMapConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="openstreetmap",
        name="OpenStreetMap (Nominatim)",
        name_ar="أدلة المنشآت (OpenStreetMap)",
        category="directories_web",
        strength_tier="weak",
        cost="مجاني (1 طلب/ثانية)",
        description_ar="دليل المنشآت التجارية للتحقق الجغرافي والإثراء (بدون تاريخ حدث مختلق وبحد 1 طلب/ثانية)",
        docs_url="https://www.openstreetmap.org/",
        default_enabled=False,
    )

    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 6,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        global _LAST_OSM_TS
        t0 = time.perf_counter()
        raw_q = (extra_config or {}).get("osm_query")
        if not raw_q:
            # Never search raw "SaaS" (matches Swiss/German villages named "Saas"!)
            ind_list = [
                ind for ind in (product_profile.get("target_industries") or [])
                if ind.strip().lower() not in ("saas", "b2b", "ai", "tech")
            ]
            raw_q = f"{ind_list[0]} office" if ind_list else "software company office"

        wait_needed = 1.1 - (time.monotonic() - _LAST_OSM_TS)
        if _LAST_OSM_TS > 0 and wait_needed > 0:
            await asyncio.sleep(wait_needed)
        _LAST_OSM_TS = time.monotonic()

        url = f"https://nominatim.openstreetmap.org/search?q={quote_plus(raw_q)}&format=json&limit={min(max_items, 8)}"
        headers = {"User-Agent": settings.user_agent}
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        non_business_classes = {"boundary", "place", "natural", "waterway", "highway", "railway"}

        try:
            async with httpx.AsyncClient(headers=headers, timeout=10.0) as client:
                status, _, body = await read_bounded_response(
                    client, "GET", url, max_bytes=1_000_000
                )
                elapsed = (time.perf_counter() - t0) * 1000
                if status == 429:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="RATE_LIMITED",
                        http_status=429,
                        latency_ms=elapsed,
                        error="Nominatim rate limit exceeded (max 1 req/s)",
                    )
                if status != 200:
                    return ConnectorResult(
                        source_id=self.meta.id,
                        status="FAILED",
                        http_status=status,
                        latency_ms=elapsed,
                        error=f"OpenStreetMap Nominatim returned HTTP {status}",
                    )
                places = json.loads(body.decode("utf-8", errors="ignore"))
                for place in places:
                    if (place.get("class") or "").lower() in non_business_classes:
                        continue
                    name = (place.get("name") or place.get("display_name", "").split(",")[0]).strip()
                    osm_id = place.get("osm_id", "")
                    osm_type = place.get("osm_type", "node")
                    osm_url = f"https://www.openstreetmap.org/{osm_type}/{osm_id}"
                    if not name or osm_url in seen_urls:
                        continue
                    seen_urls.add(osm_url)
                    # Honest published_at=None: static geographic listings have no event date!
                    docs.append(
                        CandidateDocument(
                            source_type="openstreetmap",
                            source_url=osm_url,
                            source_title=f"OSM Entity: {name}",
                            raw_text=f"OpenStreetMap listing: {place.get('display_name')}",
                            company_hint=name[:200],
                            published_at=None,
                            crawler_engine="connector_openstreetmap",
                            engagement_count=0,
                        )
                    )
                return ConnectorResult(
                    source_id=self.meta.id,
                    status="LIVE_VERIFIED",
                    docs=docs,
                    http_status=200,
                    latency_ms=elapsed,
                )
        except Exception as exc:
            return ConnectorResult(
                source_id=self.meta.id,
                status="FAILED",
                latency_ms=(time.perf_counter() - t0) * 1000,
                error=f"{type(exc).__name__}: {exc}",
            )
