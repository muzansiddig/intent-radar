"""Selective Data Enrichment Engine.

Core Philosophy: Qualify First, Enrich Later.
- Strictly refuses to run unless lead.enrichment_status == "approved".
- Never fabricates missing contact details or firmographics; unverified fields remain None.
- Extracts real public metadata from verified evidence trails and (when a valid public domain exists)
  checks public website title/meta/contact links respectfully.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from bs4 import BeautifulSoup

from app.config import get_settings
from app.models import QualifiedLead, SignalAssessment
from app.security import ResponseTooLargeError, UnsafeURLError, safe_sync_http_get, validate_public_http_url

settings = get_settings()

ENRICHMENT_ESTIMATED_COST_USD = 0.025


def _extract_observed_firmographics(assessments: list[SignalAssessment]) -> dict[str, Any]:
    """Consolidate only facts actually observed in verified signals — zero hallucination."""
    competitors_used: set[str] = set()
    industries: set[str] = set()
    roles: set[str] = set()
    company_sizes: set[str] = set()
    sources: set[str] = set()
    public_emails: set[str] = set()

    for a in assessments:
        meta = a.extracted_signals or {}
        competitors_used.update(meta.get("competitor_hits", []))
        industries.update(meta.get("industry_hits", []))
        roles.update(meta.get("role_hits", []))
        company_sizes.update(meta.get("size_hits", []))
        if meta.get("source_type"):
            sources.add(meta["source_type"])
        for email in re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", a.evidence_quote or ""):
            public_emails.add(email.lower())

    return {
        "observed_competitor_stack": sorted(competitors_used),
        "observed_industries": sorted(industries),
        "observed_buyer_roles": sorted(roles),
        "observed_company_size_hints": sorted(company_sizes),
        "evidence_sources": sorted(sources),
        "public_contact_emails": sorted(public_emails),
    }


def _probe_public_domain(domain: str) -> dict[str, Any] | None:
    """SSRF-safe inspection of public homepage metadata if a real company domain is present."""
    if not domain or domain.endswith(".example") or "example.com" in domain:
        return None
    url = f"https://{domain.strip().lower()}"
    try:
        validate_public_http_url(url, resolve_dns=True)
        status, final_url, _, body = safe_sync_http_get(
            url,
            headers={"User-Agent": settings.user_agent},
            timeout=6.0,
            max_bytes=1_000_000,
        )
        if status >= 400:
            return None
        soup = BeautifulSoup(body.decode("utf-8", errors="ignore"), "html.parser")
        title = soup.title.string.strip()[:200] if soup.title and soup.title.string else None
        desc_tag = soup.find("meta", attrs={"name": "description"})
        description = desc_tag.get("content", "").strip()[:300] if desc_tag else None
        contact_links = []
        for a_tag in soup.find_all("a", href=True):
            href = str(a_tag["href"]).strip()
            if href.lower().startswith(("javascript:", "data:", "vbscript:")):
                continue
            if any(k in href.lower() for k in ("contact", "linkedin.com/company", "about", "mailto:")):
                contact_links.append(href)
                if len(contact_links) >= 5:
                    break
        return {
            "website_reachable": True,
            "website_url": final_url,
            "site_title": title,
            "site_description": description,
            "public_links": contact_links,
        }
    except (UnsafeURLError, ResponseTooLargeError):
        return {"website_reachable": False, "blocked_reason": "ssrf_or_size_guard"}
    except Exception:
        return {"website_reachable": False, "website_url": url}


def enrich_qualified_lead(
    lead: QualifiedLead,
    assessments: list[SignalAssessment],
    allow_live_domain_probe: bool = False,
) -> dict[str, Any]:
    """Perform selective enrichment ONLY for approved leads."""
    if lead.enrichment_status not in ("approved", "enriched"):
        raise ValueError(
            f"Active Qualification Guardrail: Lead #{lead.id} has enrichment_status="
            f"'{lead.enrichment_status}'. Enrichment is strictly blocked until approved."
        )

    observed = _extract_observed_firmographics(assessments)
    domain_profile = (
        _probe_public_domain(lead.entity_domain)
        if (allow_live_domain_probe and lead.entity_domain)
        else None
    )

    enrichment_payload = {
        "enriched_at": datetime.now(timezone.utc).isoformat(),
        "entity": lead.entity,
        "entity_domain": lead.entity_domain,
        "entity_type": lead.entity_type,
        "verified_signal_count": len(assessments),
        **observed,
        "domain_verification": domain_profile,
        "recommended_outreach_angle": _build_outreach_angle(lead, observed),
        "data_integrity_note": "Strictly observed public/evidence fields only; missing fields are omitted (never fabricated).",
    }

    lead.enrichment_data = enrichment_payload
    lead.enrichment_status = "enriched"
    lead.estimated_cost_usd = round((lead.estimated_cost_usd or 0.0) + ENRICHMENT_ESTIMATED_COST_USD, 4)
    return enrichment_payload


def _build_outreach_angle(lead: QualifiedLead, observed: dict[str, Any]) -> str:
    comps = observed.get("observed_competitor_stack") or []
    if lead.intent_type == "switching_intent" and comps:
        return f"Lead with seamless migration from {', '.join(comps)} and direct TCO/feature comparison."
    if lead.intent_type == "pricing_comparison":
        return "Share transparent pricing tiers, ROI calculator, and competitive benchmark."
    if lead.intent_type == "recommendation_request":
        return "Provide relevant customer case study matching their stated team size and problem."
    if lead.intent_type == "explicit_need":
        return "Offer fast implementation timeline and tailored product walkthrough."
    return "Reference the exact observed pain point with a low-friction diagnostic conversation."
