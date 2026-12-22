"""Hiring & Business Expansion Connectors (Medium-to-Strong Tier):
- Greenhouse Job Board Public API (lightweight title-first index fetch -> <200KB instead of 5.8MB!)
- Lever Postings Public API (active public boards + exact 404 error reporting)

Strict Rules:
- Filter ONLY for tool-ownership / capability roles (RevOps, Sales Ops, CRM Admin, IT/Systems)
  rather than generic Account Executive sales-rep ads.
- Cap items per company board evenly so one giant board never starves other companies.
- Enforce strict streaming response size limits (max_bytes).
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any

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

DEFAULT_GREENHOUSE_BOARDS = ["stripe", "datadog", "figma", "airtable", "cloudflare"]
# Verified active public Lever boards with bounded pagination (?limit=30)
DEFAULT_LEVER_COMPANIES = ["lever", "zoox", "wealthsimple"]

CAPABILITY_TITLE_RE = re.compile(
    r"\b(?:revops|revenue\s+operations|sales\s+ops|sales\s+operations|crm|business\s+systems|gtm\s+systems|enterprise\s+systems|procurement|salesforce|hubspot|data\s+engineering)\b",
    flags=re.I,
)


class GreenhouseJobsConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="greenhouse",
        name="Greenhouse Job Board API",
        name_ar="وظائف Greenhouse (توسع الشركات)",
        category="hiring_expansion",
        strength_tier="medium_to_strong",
        cost="مجاني",
        description_ar="إعلانات وظائف RevOps و CRM والأنظمة لاكتشاف التوسع التقني (مع سقف استجابة آمن)",
        docs_url="https://developers.greenhouse.io/job-board.html",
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
        boards = (extra_config or {}).get("greenhouse_boards") or DEFAULT_GREENHOUSE_BOARDS
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        per_board_cap = max(2, max_items // max(1, len(boards[:5])))
        ok_boards = 0
        errors: list[str] = []
        last_status: int | None = None

        async with httpx.AsyncClient(headers={"User-Agent": settings.user_agent}, timeout=10.0) as client:
            for board in boards[:5]:
                # Step 1: Fetch lightweight listing WITHOUT ?content=true to avoid 5+ MB payloads
                list_url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
                try:
                    status, _, body = await read_bounded_response(
                        client, "GET", list_url, max_bytes=settings.max_external_response_bytes
                    )
                    last_status = status
                    if status == 429:
                        return ConnectorResult(
                            source_id=self.meta.id,
                            status="RATE_LIMITED",
                            docs=docs,
                            http_status=429,
                            latency_ms=(time.perf_counter() - t0) * 1000,
                            error=f"Greenhouse rate limited on board '{board}'",
                        )
                    if status != 200:
                        errors.append(f"{board}: HTTP {status}")
                        continue
                    ok_boards += 1
                    jobs = json.loads(body.decode("utf-8", errors="ignore")).get("jobs", [])

                    # Step 2: Filter titles for stack-ownership / capability roles ONLY
                    matched_jobs = [j for j in jobs if CAPABILITY_TITLE_RE.search(j.get("title") or "")]
                    board_added = 0
                    for job in matched_jobs[:per_board_cap]:
                        job_id = job.get("id")
                        title = job.get("title") or ""
                        abs_url = job.get("absolute_url") or f"https://boards.greenhouse.io/{board}/jobs/{job_id}"
                        if abs_url in seen_urls:
                            continue

                        # Fetch single job description (small <100KB payload)
                        detail_text = ""
                        if job_id:
                            d_url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}"
                            try:
                                d_st, _, d_body = await read_bounded_response(
                                    client, "GET", d_url, max_bytes=512_000
                                )
                                if d_st == 200:
                                    d_json = json.loads(d_body.decode("utf-8", errors="ignore"))
                                    html_c = d_json.get("content") or ""
                                    detail_text = BeautifulSoup(html_c, "html.parser").get_text(" ", strip=True)
                            except Exception:
                                pass

                        seen_urls.add(abs_url)
                        updated = (job.get("updated_at") or "")[:10] or None
                        company_name = board.replace("-", " ").title()
                        raw_body = detail_text[:2500] if detail_text else title
                        docs.append(
                            CandidateDocument(
                                source_type="greenhouse",
                                source_url=abs_url,
                                source_title=f"{company_name} — {title}"[:450],
                                raw_text=raw_body,
                                company_hint=company_name,
                                published_at=updated,
                                crawler_engine="connector_greenhouse",
                                engagement_count=0,
                            )
                        )
                        board_added += 1
                        if len(docs) >= max_items:
                            break
                except Exception as exc:
                    errors.append(f"{board}: {type(exc).__name__}")
                if len(docs) >= max_items:
                    break

        elapsed = (time.perf_counter() - t0) * 1000
        if ok_boards > 0:
            return ConnectorResult(
                source_id=self.meta.id,
                status="LIVE_VERIFIED" if not errors else "PARTIALLY_WORKING",
                docs=docs,
                http_status=200,
                latency_ms=elapsed,
                error="; ".join(errors) if errors else None,
            )
        return ConnectorResult(
            source_id=self.meta.id,
            status="FAILED",
            docs=[],
            http_status=last_status,
            latency_ms=elapsed,
            error="; ".join(errors) or "No Greenhouse boards responded",
        )


class LeverJobsConnector(BaseSourceConnector):
    meta = ConnectorMeta(
        id="lever",
        name="Lever Postings API",
        name_ar="وظائف Lever (التوظيف والتوسع)",
        category="hiring_expansion",
        strength_tier="medium_to_strong",
        cost="مجاني",
        description_ar="واجهات التوظيف العامة للشركات لاكتشاف وظائف الأنظمة والعمليات والتوسع",
        docs_url="https://github.com/lever/postings-api",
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
        companies = (extra_config or {}).get("lever_companies") or DEFAULT_LEVER_COMPANIES
        docs: list[CandidateDocument] = []
        seen_urls: set[str] = set()
        per_company_cap = max(2, max_items // max(1, len(companies[:5])))
        ok_boards = 0
        errors: list[str] = []
        last_status: int | None = None

        async with httpx.AsyncClient(headers={"User-Agent": settings.user_agent}, timeout=10.0) as client:
            for slug in companies[:5]:
                url = f"https://api.lever.co/v0/postings/{slug}?mode=json&limit=30"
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
                            error=f"Lever rate limited on '{slug}'",
                        )
                    if status != 200:
                        errors.append(f"{slug}: HTTP {status}")
                        continue
                    postings = json.loads(body.decode("utf-8", errors="ignore"))
                    if not isinstance(postings, list):
                        errors.append(f"{slug}: unexpected non-list response")
                        continue
                    ok_boards += 1
                    added_here = 0
                    for job in postings:
                        title = job.get("text") or ""
                        desc = job.get("descriptionPlain") or ""
                        if not CAPABILITY_TITLE_RE.search(f"{title}\n{desc[:400]}"):
                            continue
                        hosted_url = job.get("hostedUrl") or f"https://jobs.lever.co/{slug}"
                        if hosted_url in seen_urls:
                            continue
                        seen_urls.add(hosted_url)
                        created_ms = job.get("createdAt")
                        pub_date = (
                            datetime.fromtimestamp(created_ms / 1000.0, tz=timezone.utc).date().isoformat()
                            if created_ms
                            else None
                        )
                        company_name = slug.replace("-", " ").title()
                        docs.append(
                            CandidateDocument(
                                source_type="lever",
                                source_url=hosted_url,
                                source_title=f"{company_name} — {title}"[:450],
                                raw_text=(desc or title)[:2500],
                                company_hint=company_name,
                                published_at=pub_date,
                                crawler_engine="connector_lever",
                                engagement_count=0,
                            )
                        )
                        added_here += 1
                        if added_here >= per_company_cap or len(docs) >= max_items:
                            break
                except Exception as exc:
                    errors.append(f"{slug}: {type(exc).__name__}")
                if len(docs) >= max_items:
                    break

        elapsed = (time.perf_counter() - t0) * 1000
        if ok_boards > 0:
            return ConnectorResult(
                source_id=self.meta.id,
                status="LIVE_VERIFIED" if not errors else "PARTIALLY_WORKING",
                docs=docs,
                http_status=200,
                latency_ms=elapsed,
                error="; ".join(errors) if errors else None,
            )
        return ConnectorResult(
            source_id=self.meta.id,
            status="FAILED",
            docs=[],
            http_status=last_status,
            latency_ms=elapsed,
            error="; ".join(errors) or "All configured Lever boards failed",
        )
