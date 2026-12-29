"""Discovery Controller & End-to-End Pipeline Orchestrator.

Enforces the exact architectural flow:
Discovery Controller
  -> Research Agent (LangGraph) -> Raw Signals ONLY
  -> Qualification Agent (Signal Extraction + Evidence Verification)
  -> Qualified? (No -> Reject / Revisit | Yes -> Continue)
  -> Entity Resolution & Deduplication
  -> Separated Buyer Scoring Engine (Intent Score, Fit Score, Purchase Probability)
  -> Active Qualification Threshold Gate (>=80 High -> Approve Enrichment | 60-79 Verify | <60 Stop)
  -> Selective Enrichment (ONLY approved leads)
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.enrichment import enrich_qualified_lead
from app.agents.qualification_agent import qualify_raw_signal
from app.agents.research_agent import run_research_agent
from app.agents.state import ResearchAgentState
from app.config import get_settings
from app.models import (
    DiscoveryRun,
    LeadSignalLink,
    ProductProfile,
    QualifiedLead,
    RawSignal,
    SignalAssessment,
)
from app.schemas import DiscoveryRunRequest
from app.scoring.entity_resolution import (
    compute_content_hash,
    compute_text_fingerprint,
    find_matching_lead,
    is_duplicate_evidence,
    normalize_entity_name,
)
from app.scoring.ml_propensity import load_active_predictor
from app.scoring.scoring_engine import score_buyer
from app.search.query_learner import (
    record_query_execution_progress,
    record_suggested_domain,
    select_queries_thompson_sampling,
    sync_product_queries,
)


def _normalize_dedup_url(url: str) -> str:
    from app.worker_service import normalize_url

    return normalize_url(url)


def _parse_iso_datetime(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    try:
        return datetime.fromisoformat(str(date_str).replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.strptime(str(date_str)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def execute_discovery_pipeline(db: Session, req: DiscoveryRunRequest) -> DiscoveryRun:
    product = db.get(ProductProfile, req.product_id)
    if not product:
        raise ValueError(f"ProductProfile #{req.product_id} not found")

    run = DiscoveryRun(
        product_id=product.id,
        mode=req.mode,
        status="running",
        sources_requested=req.sources,
        max_pages=req.max_pages,
        max_cost_usd=req.max_cost_usd,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    # Select learned queries via Thompson Sampling (~20% exploration) for live autonomous discovery
    selected_queries_payload: list[dict[str, Any]] = []
    if req.mode == "live_apis":
        sync_product_queries(db, product)
        chosen = select_queries_thompson_sampling(
            db,
            product.id,
            k=min(8, max(3, req.max_pages // 2)),
        )
        selected_queries_payload = [
            {
                "id": q.id,
                "query_text": q.query_text,
                "query_type": q.query_type,
                "language": q.language,
            }
            for q in chosen
        ]

    # 1. Invoke the separated LangGraph Research Agent (emits Raw Signals ONLY)
    initial_state: ResearchAgentState = {
        "product_profile": {
            "id": product.id,
            "name": product.name,
            "category": product.category,
            "description": product.description,
            "problem_solved": product.problem_solved,
            "competitors": product.competitors or [],
            "intent_keywords": product.intent_keywords or [],
            "negative_keywords": product.negative_keywords or [],
        },
        "mode": req.mode,
        "sources": req.sources,
        "connector_config": req.connector_config,
        "seed_urls": req.urls,
        "manual_signals": [m.model_dump() for m in req.manual_signals],
        "use_browser_fallback": req.use_browser_fallback,
        "selected_queries": selected_queries_payload,
        "max_pages": req.max_pages,
        "max_cost_usd": req.max_cost_usd,
        "max_attempts": req.max_attempts,
        "pages_scanned": 0,
        "estimated_cost_usd": 0.0,
        "attempts_used": 0,
        "budget_exhausted": False,
        "stop_reason": None,
        "trace": [],
    }

    agent_result = run_research_agent(initial_state)
    emitted_docs = agent_result.get("raw_signals_to_emit", [])
    trace = list(agent_result.get("trace", []))

    run.pages_scanned = int(agent_result.get("pages_scanned", 0))
    run.estimated_cost_usd = float(agent_result.get("estimated_cost_usd", 0.0))

    # Load active ML predictor if trained; otherwise Scoring Engine uses heuristic_v1
    ml_predictor = load_active_predictor(db)

    # Counters & benchmark confusion matrix
    raw_created = 0
    verified_count = 0
    rejected_count = 0
    revisit_count = 0
    leads_created = 0
    dedup_merges = 0
    enriched_count = 0
    skipped_duplicate_raw = 0
    query_accepted_delta: dict[int, int] = {}
    query_pages_from_agent: dict[int, int] = {
        int(k): int(v) for k, v in (agent_result.get("query_pages_delta") or {}).items()
    }
    suggested_domain_candidates: list[tuple[str, bool]] = []

    tp = fp = tn = fn = 0
    has_ground_truth = False

    per_signal_cost = (
        round(run.estimated_cost_usd / max(1, len(emitted_docs)), 5)
        if emitted_docs
        else 0.0
    )

    # Vercel Serverless timeout guard: stop issuing new external LLM calls before function timeout
    pipeline_started = time.monotonic()
    settings = get_settings()
    vercel_deadline_s = (
        float(getattr(settings, "vercel_pipeline_timeout_seconds", 22.0))
        if os.environ.get("VERCEL")
        else None
    )

    for doc in emitted_docs:
        raw_text_val = doc["raw_text"]
        clean_text_val = doc.get("clean_text") or " ".join(raw_text_val.split())
        source_id_val = doc.get("source_id")
        norm_url_val = _normalize_dedup_url(doc["source_url"])
        c_hash = compute_content_hash(norm_url_val or doc["source_url"], clean_text_val)

        # Cross-run deduplication: (source, source_id) -> normalized_url -> content_hash
        if req.mode != "benchmark_100":
            dup_found = None
            if source_id_val:
                dup_found = db.execute(
                    select(RawSignal).where(
                        RawSignal.product_id == product.id,
                        RawSignal.source_type == doc.get("source_type", "web"),
                        RawSignal.source_id == str(source_id_val),
                    )
                ).scalar_one_or_none()
            if dup_found is None and norm_url_val:
                dup_found = db.execute(
                    select(RawSignal).where(
                        RawSignal.product_id == product.id,
                        RawSignal.normalized_url == norm_url_val,
                    )
                ).scalar_one_or_none()
            if dup_found is None:
                dup_found = db.execute(
                    select(RawSignal).where(
                        RawSignal.product_id == product.id,
                        RawSignal.content_hash == c_hash,
                    )
                ).scalar_one_or_none()
            if dup_found:
                skipped_duplicate_raw += 1
                continue

        raw_signal = RawSignal(
            run_id=run.id,
            product_id=product.id,
            source_type=doc.get("source_type", "web"),
            source_id=str(source_id_val) if source_id_val is not None else None,
            source_url=doc["source_url"],
            normalized_url=norm_url_val or None,
            source_title=doc.get("source_title", ""),
            raw_text=raw_text_val,
            clean_text=clean_text_val,
            author_hint=doc.get("author_hint"),
            company_hint=doc.get("company_hint"),
            published_at=_parse_iso_datetime(doc.get("published_at")),
            crawler_engine=doc.get("crawler_engine", "httpx"),
            engagement_count=int(doc.get("engagement_count", 0)),
            content_hash=c_hash,
            query_id=doc.get("query_id"),
            stage="raw",
            ground_truth_buyer=doc.get("ground_truth_buyer"),
        )
        db.add(raw_signal)
        db.flush()
        raw_created += 1

        # 2. Separated Qualification & Authoritative LLM Judge (respecting Vercel deadline)
        skip_reason = None
        if vercel_deadline_s is not None and (time.monotonic() - pipeline_started) >= vercel_deadline_s:
            skip_reason = (
                f"Vercel runtime budget ({vercel_deadline_s:.0f}s) reached; deferred to needs_review"
            )
        assessment_data = qualify_raw_signal(raw_signal, product, skip_llm_reason=skip_reason)
        assessment = SignalAssessment(**assessment_data)
        db.add(assessment)
        db.flush()

        # Stage tracking: raw -> filtered -> judged -> lead
        if assessment.extraction_method == "regex_prefilter":
            raw_signal.stage = "filtered"
            raw_signal.stage_rejection_reason = assessment.rejection_reason
        else:
            raw_signal.stage = "judged"
            raw_signal.stage_rejection_reason = assessment.rejection_reason

        # Track benchmark accuracy if ground_truth_buyer is provided
        gt = doc.get("ground_truth_buyer")
        if gt is not None:
            has_ground_truth = True
            predicted_buyer = assessment.verification_status == "verified"
            if gt and predicted_buyer:
                tp += 1
            elif (not gt) and predicted_buyer:
                fp += 1
            elif (not gt) and (not predicted_buyer):
                tn += 1
            elif gt and (not predicted_buyer):
                fn += 1

        if assessment.verification_status == "rejected":
            rejected_count += 1
            if raw_signal.source_type in ("searxng", "official_web_search", "web_crawl"):
                suggested_domain_candidates.append((raw_signal.source_url, False))
            continue
        if assessment.verification_status in ("revisit", "needs_review"):
            revisit_count += 1
            if raw_signal.source_type in ("searxng", "official_web_search", "web_crawl"):
                suggested_domain_candidates.append((raw_signal.source_url, False))
            continue

        verified_count += 1
        raw_signal.stage = "lead"
        raw_signal.stage_rejection_reason = None
        if raw_signal.query_id is not None:
            query_accepted_delta[raw_signal.query_id] = query_accepted_delta.get(raw_signal.query_id, 0) + 1
        if raw_signal.source_type in ("searxng", "official_web_search", "web_crawl"):
            suggested_domain_candidates.append((raw_signal.source_url, True))

        # 3. Entity Resolution & Deduplication across sources
        matched_lead = find_matching_lead(
            db,
            product_id=product.id,
            entity_name=assessment.entity_name,
            entity_domain=assessment.entity_domain,
        )

        if matched_lead is not None:
            # Query all persisted verified assessments linked to this entity directly from DB
            linked_assessments = list(
                db.execute(
                    select(SignalAssessment)
                    .join(LeadSignalLink, LeadSignalLink.assessment_id == SignalAssessment.id)
                    .where(LeadSignalLink.lead_id == matched_lead.id)
                ).scalars().all()
            )
            new_text_fp = (assessment.extracted_signals or {}).get("text_fingerprint") or compute_text_fingerprint(
                f"{raw_signal.source_title or ''}\n{raw_signal.raw_text or ''}"
            )

            # Evidence-level deduplication: prevent reposts/duplicate URLs from inflating scores!
            if is_duplicate_evidence(assessment, new_text_fp, linked_assessments):
                skipped_duplicate_raw += 1
                dedup_merges += 1
                target_lead = matched_lead
                target_assessments = linked_assessments
            else:
                dedup_merges += 1
                db.add(LeadSignalLink(lead_id=matched_lead.id, assessment_id=assessment.id))
                db.flush()

                if assessment not in linked_assessments:
                    linked_assessments.append(assessment)

                score_out = score_buyer(linked_assessments, product, ml_predictor=ml_predictor)

                matched_lead.signal_count = len(linked_assessments)
                matched_lead.intent_score = score_out["intent_score"]
                matched_lead.fit_score = score_out["fit_score"]
                matched_lead.purchase_probability = score_out["purchase_probability"]
                matched_lead.priority_score = score_out["priority_score"]
                matched_lead.priority_tier = score_out["priority_tier"]
                matched_lead.intent_breakdown = score_out["intent_breakdown"]
                matched_lead.fit_breakdown = score_out["fit_breakdown"]
                matched_lead.scoring_model_version = score_out["scoring_model_version"]
                matched_lead.estimated_cost_usd = round(
                    (matched_lead.estimated_cost_usd or 0.0) + per_signal_cost, 4
                )
                if not matched_lead.entity_domain and assessment.entity_domain:
                    matched_lead.entity_domain = assessment.entity_domain
                # Upgrade primary signal if the new signal is stronger/newer
                if assessment.intent_type in ("switching_intent", "explicit_need"):
                    matched_lead.signal = assessment.signal_summary
                    matched_lead.intent_type = assessment.intent_type
                    matched_lead.evidence_quote = assessment.evidence_quote
                    matched_lead.evidence_url = assessment.evidence_url
                    matched_lead.evidence_date = assessment.evidence_date

                # Active Qualification: promote enrichment_status if score crossed threshold!
                if matched_lead.enrichment_status != "enriched":
                    matched_lead.enrichment_status = score_out["enrichment_status"]
                target_lead = matched_lead
                target_assessments = linked_assessments
        else:
            # 4. Separated Buyer Scoring Engine on fresh entity
            score_out = score_buyer([assessment], product, ml_predictor=ml_predictor)
            new_lead = QualifiedLead(
                product_id=product.id,
                entity=assessment.entity_name,
                normalized_entity=normalize_entity_name(assessment.entity_name),
                entity_domain=assessment.entity_domain,
                entity_type=assessment.entity_type,
                signal=assessment.signal_summary,
                intent_type=assessment.intent_type,
                evidence_quote=assessment.evidence_quote,
                evidence_url=assessment.evidence_url,
                evidence_date=assessment.evidence_date,
                intent_score=score_out["intent_score"],
                fit_score=score_out["fit_score"],
                purchase_probability=score_out["purchase_probability"],
                priority_score=score_out["priority_score"],
                intent_breakdown=score_out["intent_breakdown"],
                fit_breakdown=score_out["fit_breakdown"],
                scoring_model_version=score_out["scoring_model_version"],
                priority_tier=score_out["priority_tier"],
                verification_status="verified",
                enrichment_status=score_out["enrichment_status"],
                signal_count=1,
                estimated_cost_usd=per_signal_cost,
                ground_truth_buyer=gt,
            )
            db.add(new_lead)
            db.flush()
            db.add(LeadSignalLink(lead_id=new_lead.id, assessment_id=assessment.id))
            db.flush()
            leads_created += 1
            target_lead = new_lead
            target_assessments = [assessment]

        # 5. Selective Enrichment — ONLY runs if Active Qualification approved it!
        if req.auto_enrich_approved and target_lead.enrichment_status == "approved":
            enrich_qualified_lead(
                target_lead,
                target_assessments,
                allow_live_domain_probe=(req.mode in ("live_apis", "crawl_urls")),
            )
            enriched_count += 1
            run.estimated_cost_usd = round(run.estimated_cost_usd + 0.025, 4)

    # Finalize DiscoveryRun record & trace
    benchmark_metrics: dict[str, Any] | None = None
    if has_ground_truth:
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        total_eval = tp + fp + tn + fn
        enrichment_saved_pct = (
            round((1.0 - (enriched_count / max(1, total_eval))) * 100.0, 1)
        )
        benchmark_metrics = {
            "total_evaluated": total_eval,
            "true_positives": tp,
            "false_positives": fp,
            "true_negatives": tn,
            "false_negatives": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1_score": round(f1, 4),
            "false_positive_rate": round(fpr, 4),
            "enrichment_resources_saved_pct": enrichment_saved_pct,
        }

    trace.append(
        {
            "ts": datetime.now(timezone.utc).isoformat(),
            "node": "qualification_and_scoring_pipeline",
            "message": (
                f"Verified {verified_count}/{raw_created} signals "
                f"(rejected={rejected_count}, revisit={revisit_count}, merged={dedup_merges}); "
                f"selectively enriched {enriched_count} approved leads."
            ),
            "meta": {
                "skipped_duplicate_raw": skipped_duplicate_raw,
                "benchmark_metrics": benchmark_metrics,
            },
        }
    )

    run.raw_signals_found = raw_created
    run.verified_signals = verified_count
    run.rejected_signals = rejected_count
    run.revisit_signals = revisit_count
    run.qualified_leads_created = leads_created
    run.deduplicated_merges = dedup_merges
    run.enriched_leads = enriched_count
    run.benchmark_metrics = benchmark_metrics
    run.agent_trace = trace
    run.status = "stopped_budget" if agent_result.get("budget_exhausted") else "completed"
    run.completed_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(run)

    # Advance SearchQuery checkpoints & counters ONLY after DB commit succeeded!
    if req.mode == "live_apis" and (query_pages_from_agent or query_accepted_delta):
        all_qids = set(query_pages_from_agent.keys()) | set(query_accepted_delta.keys())
        for qid in all_qids:
            record_query_execution_progress(
                db,
                qid,
                pages_delta=query_pages_from_agent.get(qid, 0),
                accepted_delta=query_accepted_delta.get(qid, 0),
                checkpoint_cursor=f"run:{run.id}",
                commit_succeeded=True,
            )

    # Record useful new external web domains as suggestions for user review
    for dom_url, was_accepted in suggested_domain_candidates:
        record_suggested_domain(db, product.id, dom_url, accepted=was_accepted)

    return run
