from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from app.security import strip_dangerous_markup, validate_url_scheme_and_format


IntentType = Literal[
    "switching_intent",
    "explicit_need",
    "recommendation_request",
    "pricing_comparison",
    "competitor_trial",
    "problem_awareness",
    "commercial_interest",
    "hiring_expansion",
    "corporate_event",
    "none",
]

SalesOutcome = Literal[
    "contacted",
    "responded",
    "interested",
    "requested_demo",
    "requested_quotation",
    "purchased",
    "rejected",
    "not_qualified",
]


# ---------- Product Profile ----------
class ProductProfileCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    category: str = "B2B SaaS"
    description: str = Field(..., min_length=10)
    problem_solved: str = Field(..., min_length=5)
    target_industries: list[str] = Field(default_factory=list)
    target_company_sizes: list[str] = Field(default_factory=list)
    target_roles: list[str] = Field(default_factory=list)
    competitors: list[str] = Field(default_factory=list)
    intent_keywords: list[str] = Field(default_factory=list)
    negative_keywords: list[str] = Field(default_factory=list)
    high_priority_threshold: float = Field(default=80.0, ge=40.0, le=99.0)
    verify_threshold: float = Field(default=60.0, ge=20.0, le=95.0)
    recency_window_days: int = Field(default=45, ge=1, le=365)


class ProductProfileOut(ProductProfileCreate):
    id: int
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------- Manual Signal Ingest ----------
class ManualSignalInput(BaseModel):
    source_type: str = "manual"
    source_url: str = Field(..., min_length=8, max_length=1000)
    source_title: str = ""
    raw_text: str = Field(..., min_length=15)
    author_hint: str | None = None
    company_hint: str | None = None
    published_at: str | None = None  # ISO date string YYYY-MM-DD
    engagement_count: int = Field(default=0, ge=0)

    @field_validator("source_url")
    @classmethod
    def _validate_source_url(cls, v: str) -> str:
        return validate_url_scheme_and_format(v)

    @field_validator("source_title", "raw_text")
    @classmethod
    def _sanitize_text(cls, v: str) -> str:
        return strip_dangerous_markup(v)


class DiscoveryRunRequest(BaseModel):
    product_id: int
    mode: Literal["live_apis", "crawl_urls", "manual_batch", "benchmark_100"] = "benchmark_100"
    sources: list[str] = Field(default_factory=lambda: ["hackernews", "stackexchange", "github"])
    connector_config: dict[str, Any] = Field(default_factory=dict)
    urls: list[str] = Field(default_factory=list)
    manual_signals: list[ManualSignalInput] = Field(default_factory=list)
    max_pages: int | None = Field(default=None, ge=1, le=150)
    max_cost_usd: float = Field(default=0.50, ge=0.01, le=50.0)
    max_attempts: int = Field(default=3, ge=1, le=10)
    use_browser_fallback: bool = False
    auto_enrich_approved: bool = True

    @model_validator(mode="after")
    def _resolve_mode_defaults(self) -> "DiscoveryRunRequest":
        if self.max_pages is None:
            self.max_pages = 100 if self.mode == "benchmark_100" else 20
        return self

    @field_validator("urls")
    @classmethod
    def _validate_urls(cls, values: list[str]) -> list[str]:
        return [validate_url_scheme_and_format(u) for u in values]


class DiscoveryRunOut(BaseModel):
    id: int
    product_id: int
    mode: str
    status: str
    sources_requested: list[str]
    max_pages: int
    pages_scanned: int
    max_cost_usd: float
    estimated_cost_usd: float
    raw_signals_found: int
    verified_signals: int
    rejected_signals: int
    revisit_signals: int
    qualified_leads_created: int
    deduplicated_merges: int
    enriched_leads: int
    benchmark_metrics: dict[str, Any] | None = None
    agent_trace: list[dict[str, Any]] = Field(default_factory=list)
    started_at: datetime
    completed_at: datetime | None = None

    model_config = {"from_attributes": True}


# ---------- Strict Agent / Lead Contract (per spec) ----------
class QualifiedLeadContract(BaseModel):
    entity: str
    signal: str
    intent_type: str
    evidence_url: str
    evidence_date: str
    intent_score: int
    fit_score: int
    purchase_probability: float
    verification_status: str
    enrichment_status: str


class SignalAssessmentOut(BaseModel):
    id: int
    raw_signal_id: int
    entity_name: str
    entity_domain: str | None
    entity_type: str
    signal_summary: str
    intent_type: str
    content_category: str
    evidence_quote: str
    evidence_verified: bool
    evidence_url: str
    evidence_date: str
    recency_days: int | None
    is_recent: bool
    verification_status: str
    rejection_reason: str | None
    extraction_method: str
    confidence: float
    extracted_signals: dict[str, Any]

    model_config = {"from_attributes": True}


class SalesFeedbackCreate(BaseModel):
    outcome: SalesOutcome
    notes: str | None = None
    deal_value_usd: float | None = Field(default=None, ge=0)


class SalesFeedbackOut(BaseModel):
    id: int
    lead_id: int
    outcome: str
    notes: str | None
    deal_value_usd: float | None
    created_at: datetime

    model_config = {"from_attributes": True}


class QualifiedLeadOut(BaseModel):
    id: int
    product_id: int
    entity: str
    entity_domain: str | None
    entity_type: str
    signal: str
    intent_type: str
    evidence_quote: str
    evidence_url: str
    evidence_date: str
    intent_score: float
    fit_score: float
    purchase_probability: float
    priority_score: float
    intent_breakdown: dict[str, Any]
    fit_breakdown: dict[str, Any]
    scoring_model_version: str
    priority_tier: str
    verification_status: str
    enrichment_status: str
    enrichment_data: dict[str, Any] | None
    signal_count: int
    estimated_cost_usd: float
    latest_outcome: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class QualifiedLeadDetailOut(QualifiedLeadOut):
    assessments: list[SignalAssessmentOut] = Field(default_factory=list)
    feedback_events: list[SalesFeedbackOut] = Field(default_factory=list)
    strict_json: QualifiedLeadContract


class ModelRunOut(BaseModel):
    id: int
    model_version: str
    algorithm: str
    sample_count: int
    positive_count: int
    precision_at_5: float
    precision_at_10: float
    brier_score: float
    roc_auc: float | None
    feature_importances: dict[str, float]
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class AnalyticsSummaryOut(BaseModel):
    total_runs: int
    total_raw_signals: int
    verified_signals: int
    rejected_signals: int
    revisit_signals: int
    total_qualified_leads: int
    high_priority_leads: int
    needs_verification_leads: int
    low_priority_leads: int
    enriched_leads: int
    enrichment_saved_count: int
    total_cost_usd: float
    cost_per_qualified_lead: float
    precision_at_5: float | None
    precision_at_10: float | None
    precision_at_20: float | None
    lead_response_rate: float | None = None
    demo_request_rate: float | None = None
    conversion_rate: float | None
    false_positive_rate: float | None
    brier_score: float | None
    calibration_bins: list[dict[str, Any]]
    intent_distribution: dict[str, int]
    outcome_distribution: dict[str, int]
    active_model_version: str
    llm_provider_status: dict[str, Any]
