from typing import Any, TypedDict


class CandidateDocument(TypedDict, total=False):
    source_type: str
    source_id: str | None
    source_url: str
    source_title: str
    raw_text: str
    clean_text: str | None
    query_id: int | None
    author_hint: str | None
    company_hint: str | None
    published_at: str | None
    crawler_engine: str
    engagement_count: int
    ground_truth_buyer: bool | None


class ResearchAgentState(TypedDict, total=False):
    """Explicit state machine for the LangGraph Research Agent.

    Strictly separated from Qualification & Scoring:
    Research Agent only discovers, reads, filters worth-reading content,
    and emits Raw Signals within strict budget & attempt guardrails.
    """

    product_profile: dict[str, Any]
    mode: str  # live_apis | crawl_urls | manual_batch | benchmark_100
    sources: list[str]
    connector_config: dict[str, Any]
    seed_urls: list[str]
    manual_signals: list[dict[str, Any]]
    use_browser_fallback: bool

    # Guardrails
    max_pages: int
    max_cost_usd: float
    max_attempts: int
    pages_scanned: int
    estimated_cost_usd: float
    attempts_used: int
    budget_exhausted: bool
    stop_reason: str | None

    # Intermediate & output state
    selected_queries: list[dict[str, Any]]
    planned_queries: list[str]
    fetched_documents: list[CandidateDocument]
    raw_signals_to_emit: list[CandidateDocument]
    query_pages_delta: dict[int, int]
    trace: list[dict[str, Any]]
