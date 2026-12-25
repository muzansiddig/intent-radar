from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProductProfile(Base):
    __tablename__ = "product_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(120), default="B2B SaaS")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    problem_solved: Mapped[str] = mapped_column(Text, nullable=False)
    target_industries: Mapped[list] = mapped_column(JSON, default=list)
    target_company_sizes: Mapped[list] = mapped_column(JSON, default=list)
    target_roles: Mapped[list] = mapped_column(JSON, default=list)
    competitors: Mapped[list] = mapped_column(JSON, default=list)
    intent_keywords: Mapped[list] = mapped_column(JSON, default=list)
    negative_keywords: Mapped[list] = mapped_column(JSON, default=list)
    high_priority_threshold: Mapped[float] = mapped_column(Float, default=70.0)
    high_fit_threshold: Mapped[float] = mapped_column(Float, default=60.0)
    verify_threshold: Mapped[float] = mapped_column(Float, default=55.0)
    recency_window_days: Mapped[int] = mapped_column(Integer, default=45)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    runs: Mapped[list["DiscoveryRun"]] = relationship(back_populates="product")
    leads: Mapped[list["QualifiedLead"]] = relationship(back_populates="product")


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product_profiles.id"), index=True)
    mode: Mapped[str] = mapped_column(String(50), nullable=False)  # live_apis | crawl_urls | manual_batch | benchmark_100
    status: Mapped[str] = mapped_column(String(30), default="running")  # running | completed | stopped_budget | failed
    sources_requested: Mapped[list] = mapped_column(JSON, default=list)
    max_pages: Mapped[int] = mapped_column(Integer, default=20)
    pages_scanned: Mapped[int] = mapped_column(Integer, default=0)
    max_cost_usd: Mapped[float] = mapped_column(Float, default=0.50)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    raw_signals_found: Mapped[int] = mapped_column(Integer, default=0)
    verified_signals: Mapped[int] = mapped_column(Integer, default=0)
    rejected_signals: Mapped[int] = mapped_column(Integer, default=0)
    revisit_signals: Mapped[int] = mapped_column(Integer, default=0)
    qualified_leads_created: Mapped[int] = mapped_column(Integer, default=0)
    deduplicated_merges: Mapped[int] = mapped_column(Integer, default=0)
    enriched_leads: Mapped[int] = mapped_column(Integer, default=0)
    benchmark_metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    agent_trace: Mapped[list] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    product: Mapped["ProductProfile"] = relationship(back_populates="runs")
    raw_signals: Mapped[list["RawSignal"]] = relationship(back_populates="run")


class RawSignal(Base):
    """Emitted strictly by the Research Agent. Never directly inserted as a QualifiedLead."""

    __tablename__ = "raw_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("discovery_runs.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product_profiles.id"), index=True)
    source_type: Mapped[str] = mapped_column(String(50), default="web")
    source_id: Mapped[str | None] = mapped_column(String(250), nullable=True, index=True)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    normalized_url: Mapped[str | None] = mapped_column(String(1000), nullable=True, index=True)
    source_title: Mapped[str] = mapped_column(String(500), default="")
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    clean_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    author_hint: Mapped[str | None] = mapped_column(String(250), nullable=True, index=True)
    company_hint: Mapped[str | None] = mapped_column(String(250), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    crawler_engine: Mapped[str] = mapped_column(String(50), default="httpx")
    engagement_count: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    query_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_queries.id"), nullable=True, index=True
    )
    stage: Mapped[str] = mapped_column(String(24), default="raw", index=True)  # raw | filtered | judged | lead
    stage_rejection_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    text_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ground_truth_buyer: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    run: Mapped["DiscoveryRun"] = relationship(back_populates="raw_signals")
    assessment: Mapped["SignalAssessment | None"] = relationship(
        back_populates="raw_signal", uselist=False
    )


class SignalAssessment(Base):
    """Output of the separated Qualification & Evidence Verification Agent."""

    __tablename__ = "signal_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    raw_signal_id: Mapped[int] = mapped_column(
        ForeignKey("raw_signals.id"), unique=True, index=True
    )
    entity_name: Mapped[str] = mapped_column(String(250), nullable=False)
    entity_domain: Mapped[str | None] = mapped_column(String(250), nullable=True)
    entity_type: Mapped[str] = mapped_column(String(40), default="unknown")  # company | individual | unknown
    signal_summary: Mapped[str] = mapped_column(String(500), nullable=False)
    intent_type: Mapped[str] = mapped_column(String(60), nullable=False)
    content_category: Mapped[str] = mapped_column(String(60), nullable=False)
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    evidence_date: Mapped[str] = mapped_column(String(30), nullable=False)
    recency_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_recent: Mapped[bool] = mapped_column(Boolean, default=True)
    verification_status: Mapped[str] = mapped_column(String(30), nullable=False)  # verified | rejected | revisit
    rejection_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(40), default="local_nlp")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    extracted_signals: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    raw_signal: Mapped["RawSignal"] = relationship(back_populates="assessment")


class QualifiedLead(Base):
    """Qualified Buyer Database — strictly governed by the Scoring Engine & Active Qualification."""

    __tablename__ = "qualified_leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product_profiles.id"), index=True)
    entity: Mapped[str] = mapped_column(String(250), nullable=False)
    normalized_entity: Mapped[str] = mapped_column(String(250), index=True)
    entity_domain: Mapped[str | None] = mapped_column(String(250), nullable=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(40), default="unknown")

    # Primary evidence snapshot (matches strict JSON spec)
    signal: Mapped[str] = mapped_column(String(500), nullable=False)
    intent_type: Mapped[str] = mapped_column(String(60), nullable=False)
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    evidence_date: Mapped[str] = mapped_column(String(30), nullable=False)

    # Separated Scores (NEVER collapsed into one opaque number)
    intent_score: Mapped[float] = mapped_column(Float, nullable=False)
    fit_score: Mapped[float] = mapped_column(Float, nullable=False)
    purchase_probability: Mapped[float] = mapped_column(Float, nullable=False)
    priority_score: Mapped[float] = mapped_column(Float, nullable=False)
    intent_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    fit_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    scoring_model_version: Mapped[str] = mapped_column(String(60), default="heuristic_v1")

    # Active Qualification & Selective Enrichment state
    priority_tier: Mapped[str] = mapped_column(String(30), nullable=False)  # high_priority | needs_verification | low_priority
    verification_status: Mapped[str] = mapped_column(String(30), default="verified")  # verified | revisit | rejected
    enrichment_status: Mapped[str] = mapped_column(String(30), default="not_eligible")  # not_eligible | pending_verification | approved | enriched
    enrichment_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    signal_count: Mapped[int] = mapped_column(Integer, default=1)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)

    # Feedback & ground truth
    latest_outcome: Mapped[str] = mapped_column(String(40), default="uncontacted")
    ground_truth_buyer: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    product: Mapped["ProductProfile"] = relationship(back_populates="leads")
    signal_links: Mapped[list["LeadSignalLink"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )
    feedback_events: Mapped[list["SalesFeedback"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )


class LeadSignalLink(Base):
    __tablename__ = "lead_signal_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("qualified_leads.id"), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("signal_assessments.id"), index=True)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    lead: Mapped["QualifiedLead"] = relationship(back_populates="signal_links")
    assessment: Mapped["SignalAssessment"] = relationship()


class SalesFeedback(Base):
    __tablename__ = "sales_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("qualified_leads.id"), index=True)
    outcome: Mapped[str] = mapped_column(String(40), nullable=False)
    # contacted | responded | interested | requested_demo | requested_quotation | purchased | rejected | not_qualified
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    deal_value_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    lead: Mapped["QualifiedLead"] = relationship(back_populates="feedback_events")


class ModelRun(Base):
    __tablename__ = "model_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    model_version: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(60), nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    positive_count: Mapped[int] = mapped_column(Integer, nullable=False)
    precision_at_5: Mapped[float] = mapped_column(Float, default=0.0)
    precision_at_10: Mapped[float] = mapped_column(Float, default=0.0)
    brier_score: Mapped[float] = mapped_column(Float, default=0.0)
    roc_auc: Mapped[float | None] = mapped_column(Float, nullable=True)
    feature_importances: Mapped[dict] = mapped_column(JSON, default=dict)
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SearchQuery(Base):
    """Product-generated search query with Beta(1 + correct, 1 + wrong) Thompson sampling state.
    Updated STRICTLY from human user feedback (never from LLM self-judgments)."""

    __tablename__ = "search_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product_profiles.id"), index=True)
    query_text: Mapped[str] = mapped_column(String(400), nullable=False)
    query_type: Mapped[str] = mapped_column(String(40), nullable=False)  # alternative | complaint | recommendation | tender
    language: Mapped[str] = mapped_column(String(20), default="en")  # en | ar_msa | ar_eg | ar_gulf | ar_sd
    alpha_correct: Mapped[int] = mapped_column(Integer, default=0)
    beta_wrong: Mapped[int] = mapped_column(Integer, default=0)
    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    accepted_leads: Mapped[int] = mapped_column(Integer, default=0)
    pages_since_last_accept: Mapped[int] = mapped_column(Integer, default=0)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    pause_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    checkpoint_cursor: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BackgroundJob(Base):
    """Database-backed job queue bridging Vercel API -> local/VPS Python Worker.
    Claimed atomically so two concurrent workers can NEVER execute the same job."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("product_profiles.id"), nullable=True, index=True)
    job_type: Mapped[str] = mapped_column(String(40), default="discovery")  # discovery | retention_cleanup
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)  # queued | running | completed | failed | cancelled
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    claimed_by: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_run_id: Mapped[int | None] = mapped_column(ForeignKey("discovery_runs.id"), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    progress_log: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CostLedger(Base):
    """Daily operational budget ledger (queries, pages, and LLM USD cost)."""

    __tablename__ = "cost_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("product_profiles.id"), nullable=True, index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    operation: Mapped[str] = mapped_column(String(40), nullable=False)  # search_query | page_fetch | llm_judge
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    units: Mapped[int] = mapped_column(Integer, default=1)
    recorded_date: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD (UTC)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WorkerHeartbeat(Base):
    """Tracks background worker liveness and daily schedule configuration."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), default="idle")  # idle | running | stopped
    current_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    schedule_interval_hours: Mapped[int] = mapped_column(Integer, default=24)
    last_scheduled_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class SuggestedDomain(Base):
    """New external domains discovered via web search that yielded accepted signals.
    Always proposed to the user for explicit approval before becoming a permanent source."""

    __tablename__ = "suggested_domains"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product_profiles.id"), index=True)
    domain: Mapped[str] = mapped_column(String(250), nullable=False, index=True)
    sample_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    hits_count: Mapped[int] = mapped_column(Integer, default=1)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="suggested", index=True)  # suggested | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
