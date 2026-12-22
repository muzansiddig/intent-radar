"""Base Source Connector interface, structured ConnectorResult telemetry,
and signal-strength hierarchy.

Architectural Rule:
- Never treat all sources equally!
- Never silently swallow HTTP errors, timeouts, 429 rate limits, or auth failures!
- Every connector returns a structured ConnectorResult with explicit status.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.agents.state import CandidateDocument
from app.security import ResponseTooLargeError

SOURCE_STRENGTH_POLICY: dict[str, dict[str, Any]] = {
    "very_strong": {
        "label_ar": "قوية جداً (مناقصات / طلب عروض)",
        "label_en": "Very Strong (RFP / Tenders)",
        "single_signal_intent_cap": 98.0,
        "multiplier": 1.08,
    },
    "strong": {
        "label_ar": "قوية (نقاشات / توصيات / شكاوى / مقارنة)",
        "label_en": "Strong (Discussions / Recommendations / Switching)",
        "single_signal_intent_cap": 95.0,
        "multiplier": 1.0,
    },
    "medium_to_strong": {
        "label_ar": "متوسطة إلى قوية (توسع وتوظيف مرتبط بالاحتياج)",
        "label_en": "Medium-Strong (Hiring & Expansion)",
        "single_signal_intent_cap": 76.0,
        "multiplier": 0.88,
    },
    "medium": {
        "label_ar": "متوسطة (تمويل / إفصاحات / أحداث تجارية)",
        "label_en": "Medium (Funding / SEC Filings / Market Events)",
        "single_signal_intent_cap": 70.0,
        "multiplier": 0.80,
    },
    "weak": {
        "label_ar": "ضعيفة (دليل أعمال / وجود عام — للإثراء فقط)",
        "label_en": "Weak (Directory / Web Index — Context Only)",
        "single_signal_intent_cap": 52.0,
        "multiplier": 0.62,
    },
}


@dataclass(frozen=True)
class ConnectorMeta:
    id: str
    name: str
    name_ar: str
    category: str  # discussions | hiring_expansion | rfp_tender | news_funding | directories_web
    strength_tier: str  # very_strong | strong | medium_to_strong | medium | weak
    cost: str
    description_ar: str
    docs_url: str
    default_enabled: bool = False
    requires_auth: bool = False


@dataclass
class ConnectorResult:
    source_id: str
    status: str  # LIVE_VERIFIED | PARTIALLY_WORKING | AUTH_REQUIRED | RATE_LIMITED | FAILED
    docs: list[CandidateDocument] = field(default_factory=list)
    http_status: int | None = None
    latency_ms: float = 0.0
    error: str | None = None
    rate_limit_remaining: str | None = None

    def to_trace_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "status": self.status,
            "fetched_count": len(self.docs),
            "http_status": self.http_status,
            "latency_ms": round(self.latency_ms, 1),
            "rate_limit_remaining": self.rate_limit_remaining,
            "error": self.error,
        }


async def read_bounded_response(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    max_bytes: int = 2_000_000,
) -> tuple[int, dict[str, str], bytes]:
    """Stream an external API response with a strict memory cap (max_bytes)."""
    kwargs: dict[str, Any] = {}
    if headers:
        kwargs["headers"] = headers
    if json_body is not None:
        kwargs["json"] = json_body

    async with client.stream(method, url, **kwargs) as resp:
        cl = resp.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > max_bytes:
            raise ResponseTooLargeError(f"Response Content-Length {cl} exceeds {max_bytes} bytes")
        buf = bytearray()
        async for chunk in resp.aiter_bytes():
            buf.extend(chunk)
            if len(buf) > max_bytes:
                raise ResponseTooLargeError(f"Streaming response exceeded {max_bytes} bytes")
        return resp.status_code, dict(resp.headers), bytes(buf)


class BaseSourceConnector(ABC):
    meta: ConnectorMeta

    @abstractmethod
    async def fetch_with_status(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> ConnectorResult:
        """Fetch raw candidate documents and return structured ConnectorResult telemetry."""
        raise NotImplementedError

    async def fetch(
        self,
        queries: list[str],
        product_profile: dict[str, Any],
        max_items: int = 8,
        extra_config: dict[str, Any] | None = None,
    ) -> list[CandidateDocument]:
        """Backward-compatible wrapper returning candidate documents list."""
        res = await self.fetch_with_status(
            queries=queries,
            product_profile=product_profile,
            max_items=max_items,
            extra_config=extra_config,
        )
        return res.docs
