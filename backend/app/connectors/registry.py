"""Central Source Connector Registry."""

from __future__ import annotations

from typing import Any

from app.connectors.base import SOURCE_STRENGTH_POLICY, BaseSourceConnector
from app.connectors.discussions import (
    GitHubIssuesConnector,
    HackerNewsConnector,
    RedditConnector,
    StackExchangeConnector,
)
from app.connectors.hiring import GreenhouseJobsConnector, LeverJobsConnector
from app.connectors.public_sources import (
    CommonCrawlConnector,
    GDELTNewsConnector,
    OpenStreetMapConnector,
    SECEdgarConnector,
    TEDEuropaConnector,
    USASpendingConnector,
)

SOURCE_REGISTRY: dict[str, BaseSourceConnector] = {
    # Discussions & Needs (Strong)
    "hackernews": HackerNewsConnector(),
    "reddit": RedditConnector(),
    "stackexchange": StackExchangeConnector(),
    "github": GitHubIssuesConnector(),
    # Hiring & Expansion (Medium-Strong)
    "greenhouse": GreenhouseJobsConnector(),
    "lever": LeverJobsConnector(),
    # Tenders & RFPs (Very Strong)
    "usaspending": USASpendingConnector(),
    "ted_europa": TEDEuropaConnector(),
    # News, Funding & Filings (Medium)
    "gdelt": GDELTNewsConnector(),
    "sec_edgar": SECEdgarConnector(),
    # Directories & Web Index (Weak — Context/Enrichment Only)
    "common_crawl": CommonCrawlConnector(),
    "openstreetmap": OpenStreetMapConnector(),
}

# Mapping for source types to commercial signal-strength tiers
SOURCE_TYPE_STRENGTH_MAP: dict[str, str] = {
    "ted_europa": "very_strong",
    "rfp": "very_strong",
    "usaspending": "medium",  # Past awards are commercial context, not open RFPs
    "hackernews": "strong",
    "reddit": "strong",
    "stackexchange": "strong",
    "github": "strong",
    "forum": "strong",
    "review": "strong",
    "manual": "strong",
    "greenhouse": "medium_to_strong",
    "lever": "medium_to_strong",
    "job_post": "medium_to_strong",
    "gdelt": "medium",
    "sec_edgar": "medium",
    "common_crawl": "weak",
    "openstreetmap": "weak",
    "directory": "weak",
    "web_crawl": "strong",
}


def get_connector(source_id: str) -> BaseSourceConnector | None:
    return SOURCE_REGISTRY.get(source_id)


def get_source_strength_tier(source_type: str) -> str:
    return SOURCE_TYPE_STRENGTH_MAP.get((source_type or "").lower(), "medium")


def list_connectors_metadata() -> list[dict[str, Any]]:
    from app.config import get_settings

    settings = get_settings()
    out = []
    for conn in SOURCE_REGISTRY.values():
        m = conn.meta
        policy = SOURCE_STRENGTH_POLICY[m.strength_tier]
        auth_ready = True
        runtime_status = "READY"
        if m.id == "reddit" and not (settings.reddit_client_id and settings.reddit_client_secret):
            auth_ready = False
            runtime_status = "AUTH_REQUIRED"
        out.append(
            {
                "id": m.id,
                "name": m.name,
                "name_ar": m.name_ar,
                "category": m.category,
                "strength_tier": m.strength_tier,
                "strength_label_ar": policy["label_ar"],
                "single_signal_intent_cap": policy["single_signal_intent_cap"],
                "cost": m.cost,
                "description_ar": m.description_ar,
                "docs_url": m.docs_url,
                "default_enabled": m.default_enabled,
                "requires_auth": m.requires_auth,
                "auth_configured": auth_ready,
                "runtime_status": runtime_status,
            }
        )
    return out
