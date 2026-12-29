from collections import Counter, defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.qualification_agent import get_active_llm_provider
from app.connectors.base import SOURCE_STRENGTH_POLICY
from app.connectors.registry import get_source_strength_tier
from app.database import get_db
from app.models import DiscoveryRun, LeadSignalLink, ModelRun, QualifiedLead, RawSignal, SignalAssessment
from app.schemas import AnalyticsSummaryOut
from app.scoring.ml_propensity import (
    NEGATIVE_OUTCOMES,
    POSITIVE_OUTCOMES,
    compute_calibration_bins,
    compute_precision_at_k,
)

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummaryOut)
def analytics_summary(
    product_id: int | None = None,
    include_benchmark: bool = False,
    db: Session = Depends(get_db),
):
    run_q = select(DiscoveryRun)
    raw_q = select(RawSignal)
    lead_q = select(QualifiedLead)

    if not include_benchmark:
        run_q = run_q.where(DiscoveryRun.mode != "benchmark_100")
        raw_q = raw_q.where(RawSignal.crawler_engine != "benchmark_suite")
        lead_q = lead_q.where(QualifiedLead.ground_truth_buyer.is_(None))

    if product_id is not None:
        run_q = run_q.where(DiscoveryRun.product_id == product_id)
        raw_q = raw_q.where(RawSignal.product_id == product_id)
        lead_q = lead_q.where(QualifiedLead.product_id == product_id)

    runs = db.execute(run_q).scalars().all()
    raws = db.execute(raw_q).scalars().all()
    leads = db.execute(lead_q).scalars().all()

    raw_ids = {r.id for r in raws}
    assessments = (
        db.execute(
            select(SignalAssessment).where(SignalAssessment.raw_signal_id.in_(raw_ids))
        ).scalars().all()
        if raw_ids
        else []
    )

    verified_signals = sum(1 for a in assessments if a.verification_status == "verified")
    rejected_signals = sum(1 for a in assessments if a.verification_status == "rejected")
    revisit_signals = sum(
        1 for a in assessments if a.verification_status in ("revisit", "needs_review")
    )

    high_priority = sum(1 for l in leads if l.priority_tier == "high_priority")
    needs_verification = sum(1 for l in leads if l.priority_tier == "needs_verification")
    low_priority = sum(1 for l in leads if l.priority_tier == "low_priority")
    enriched = sum(1 for l in leads if l.enrichment_status == "enriched")

    # How many candidates avoided wasteful enrichment thanks to Qualify-First?
    enrichment_saved = max(0, len(raws) - enriched)

    total_cost = round(sum(float(r.estimated_cost_usd or 0.0) for r in runs), 4)
    qualified_count = high_priority + needs_verification
    cost_per_qualified = round(total_cost / qualified_count, 4) if qualified_count > 0 else 0.0

    # Evaluation metrics STRICTLY from real SalesFeedback outcomes (never synthetic benchmark labels!)
    scored_labels: list[tuple[float, int]] = []
    purchased_count = 0
    responded_count = 0
    demo_count = 0
    contacted_or_decided = 0
    false_positives = 0
    total_neg_or_pos = 0

    for lead in leads:
        if lead.latest_outcome != "uncontacted":
            contacted_or_decided += 1
        if lead.latest_outcome in ("responded", "interested", "requested_demo", "requested_quotation", "purchased"):
            responded_count += 1
        if lead.latest_outcome in ("requested_demo", "requested_quotation", "purchased"):
            demo_count += 1
        if lead.latest_outcome == "purchased":
            purchased_count += 1

        label: int | None = None
        if lead.latest_outcome in POSITIVE_OUTCOMES:
            label = 1
        elif lead.latest_outcome in NEGATIVE_OUTCOMES:
            label = 0

        if label is not None:
            scored_labels.append((float(lead.purchase_probability), label))
            total_neg_or_pos += 1
            if label == 0 and lead.priority_tier == "high_priority":
                false_positives += 1

    p5 = compute_precision_at_k(scored_labels, 5)
    p10 = compute_precision_at_k(scored_labels, 10)
    p20 = compute_precision_at_k(scored_labels, 20)
    lead_response_rate = (
        round(responded_count / contacted_or_decided, 4)
        if contacted_or_decided > 0
        else None
    )
    demo_request_rate = (
        round(demo_count / contacted_or_decided, 4)
        if contacted_or_decided > 0
        else None
    )
    conversion_rate = (
        round(purchased_count / contacted_or_decided, 4)
        if contacted_or_decided > 0
        else None
    )
    fpr = round(false_positives / total_neg_or_pos, 4) if total_neg_or_pos > 0 else None

    brier: float | None = None
    if len(scored_labels) >= 4:
        brier = round(
            sum((p - y) ** 2 for p, y in scored_labels) / len(scored_labels),
            4,
        )

    calibration_bins = compute_calibration_bins(scored_labels, n_bins=5)

    intent_dist = dict(Counter(l.intent_type for l in leads))
    outcome_dist = dict(Counter(l.latest_outcome for l in leads))

    active_model = db.execute(
        select(ModelRun).where(ModelRun.is_active.is_(True)).order_by(ModelRun.created_at.desc())
    ).scalar_one_or_none()

    return AnalyticsSummaryOut(
        total_runs=len(runs),
        total_raw_signals=len(raws),
        verified_signals=verified_signals,
        rejected_signals=rejected_signals,
        revisit_signals=revisit_signals,
        total_qualified_leads=len(leads),
        high_priority_leads=high_priority,
        needs_verification_leads=needs_verification,
        low_priority_leads=low_priority,
        enriched_leads=enriched,
        enrichment_saved_count=enrichment_saved,
        total_cost_usd=total_cost,
        cost_per_qualified_lead=cost_per_qualified,
        precision_at_5=p5,
        precision_at_10=p10,
        precision_at_20=p20,
        lead_response_rate=lead_response_rate,
        demo_request_rate=demo_request_rate,
        conversion_rate=conversion_rate,
        false_positive_rate=fpr,
        brier_score=brier,
        calibration_bins=calibration_bins,
        intent_distribution=intent_dist,
        outcome_distribution=outcome_dist,
        active_model_version=active_model.model_version if active_model else "heuristic_v1",
        llm_provider_status=get_active_llm_provider(),
    )


@router.get("/sources")
def source_quality_scorecard(
    product_id: int | None = None,
    include_benchmark: bool = False,
    db: Session = Depends(get_db),
):
    """Measure each data source by quality & actual sales opportunity yield — NOT raw volume!

    Excludes synthetic benchmark_100 signals by default so live source quality metrics
    are never distorted by synthetic fixtures.
    """
    raw_q = select(RawSignal)
    run_q = select(DiscoveryRun)
    if not include_benchmark:
        raw_q = raw_q.where(RawSignal.crawler_engine != "benchmark_suite")
        run_q = run_q.where(DiscoveryRun.mode != "benchmark_100")
    if product_id is not None:
        raw_q = raw_q.where(RawSignal.product_id == product_id)
        run_q = run_q.where(DiscoveryRun.product_id == product_id)
    raws = db.execute(raw_q).scalars().all()
    runs = db.execute(run_q).scalars().all()

    # Count per-source connector errors from real DiscoveryRun traces
    source_errors: dict[str, int] = defaultdict(int)
    for run in runs:
        for ev in (run.agent_trace or []):
            statuses = (ev.get("meta") or {}).get("connector_statuses") or []
            for st in statuses:
                sid = str(st.get("source_id") or "").lower()
                if not sid:
                    continue
                if st.get("status") in ("FAILED", "RATE_LIMITED", "AUTH_REQUIRED") or st.get("error"):
                    source_errors[sid] += 1

    if not raws and not source_errors:
        return {
            "targets": {
                "valid_url_pct": 98.0,
                "classification_pct": 90.0,
                "deduplication_pct": 95.0,
                "dated_pct": 95.0,
                "qualification_pct": 80.0,
            },
            "sources": [],
        }

    raw_ids = [r.id for r in raws]
    assessments = (
        db.execute(
            select(SignalAssessment).where(SignalAssessment.raw_signal_id.in_(raw_ids))
        ).scalars().all()
        if raw_ids
        else []
    )
    assess_by_raw = {a.raw_signal_id: a for a in assessments}

    links = db.execute(select(LeadSignalLink)).scalars().all()
    lead_ids = {l.lead_id for l in links}
    leads_by_id = (
        {
            l.id: l
            for l in db.execute(select(QualifiedLead).where(QualifiedLead.id.in_(lead_ids))).scalars().all()
        }
        if lead_ids
        else {}
    )
    lead_by_assess = {l.assessment_id: leads_by_id.get(l.lead_id) for l in links}

    grouped: dict[str, list[RawSignal]] = defaultdict(list)
    for r in raws:
        grouped[(r.source_type or "unknown").lower()].append(r)
    for err_src in source_errors:
        grouped.setdefault(err_src, [])

    rows = []
    for src, items in grouped.items():
        n = len(items)
        valid_urls = sum(1 for r in items if (r.source_url or "").startswith(("http://", "https://")))
        dated = sum(1 for r in items if r.published_at is not None)
        unique_hashes = len({r.content_hash for r in items})

        verified_evidence = 0
        verified_buyers = 0
        rejected_buyers = 0
        needs_review_buyers = 0
        high_or_verify_leads: set[int] = set()
        sales_opportunities: set[int] = set()
        purchased_leads: set[int] = set()
        seen_leads_for_cost: set[int] = set()
        source_cost_usd = 0.0

        for r in items:
            a = assess_by_raw.get(r.id)
            if not a:
                continue
            if a.evidence_verified:
                verified_evidence += 1
            if a.verification_status == "rejected":
                rejected_buyers += 1
            elif a.verification_status in ("needs_review", "revisit"):
                needs_review_buyers += 1
            elif a.verification_status == "verified":
                verified_buyers += 1
                lead = lead_by_assess.get(a.id)
                if lead:
                    if lead.id not in seen_leads_for_cost:
                        seen_leads_for_cost.add(lead.id)
                        source_cost_usd += float(lead.estimated_cost_usd or 0.0)
                    if lead.priority_tier in ("high_priority", "needs_verification"):
                        high_or_verify_leads.add(lead.id)
                    if lead.latest_outcome in POSITIVE_OUTCOMES:
                        sales_opportunities.add(lead.id)
                    if lead.latest_outcome == "purchased":
                        purchased_leads.add(lead.id)

        tier = get_source_strength_tier(src)
        policy = SOURCE_STRENGTH_POLICY.get(tier, SOURCE_STRENGTH_POLICY["medium"])
        qual_rate = (
            round((len(high_or_verify_leads) / max(1, verified_buyers)) * 100.0, 1)
            if verified_buyers > 0
            else 0.0
        )
        correct_count = len(sales_opportunities)
        cost_per_correct = (
            round(source_cost_usd / correct_count, 4) if correct_count > 0 else None
        )

        rows.append(
            {
                "source_type": src,
                "strength_tier": tier,
                "strength_label_ar": policy["label_ar"],
                "raw_signals": n,
                "verified_signals": verified_buyers,
                "rejected_signals": rejected_buyers,
                "needs_review_signals": needs_review_buyers,
                "error_count": int(source_errors.get(src, 0)),
                "estimated_cost_usd": round(source_cost_usd, 4),
                "cost_per_correct_lead": cost_per_correct,
                "valid_url_pct": round((valid_urls / n) * 100.0, 1) if n > 0 else 0.0,
                "classification_pct": round((verified_evidence / n) * 100.0, 1) if n > 0 else 0.0,
                "deduplication_pct": round((unique_hashes / n) * 100.0, 1) if n > 0 else 0.0,
                "dated_pct": round((dated / n) * 100.0, 1) if n > 0 else 0.0,
                "qualification_pct": qual_rate,
                "qualified_leads": len(high_or_verify_leads),
                "sales_opportunities": correct_count,
                "purchased": len(purchased_leads),
            }
        )

    rows.sort(key=lambda x: (x["sales_opportunities"], x["qualified_leads"], x["verified_signals"]), reverse=True)
    return {
        "targets": {
            "valid_url_pct": 98.0,
            "classification_pct": 90.0,
            "deduplication_pct": 95.0,
            "dated_pct": 95.0,
            "qualification_pct": 80.0,
        },
        "sources": rows,
    }
