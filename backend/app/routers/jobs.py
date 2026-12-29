"""Jobs Queue, Worker Status/Scheduling, Daily Budget, Privacy/Retention, and Suggested Domains API."""

from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    BackgroundJob,
    CostLedger,
    LeadSignalLink,
    ProductProfile,
    QualifiedLead,
    RawSignal,
    SearchQuery,
    SignalAssessment,
    SuggestedDomain,
    WorkerHeartbeat,
)
from app.search.query_learner import sync_product_queries
from app.security import neutralize_csv_cell
from app.worker_service import (
    delete_author_data,
    enqueue_job,
    get_daily_usage,
    get_worker_status,
    purge_old_rejected_texts,
    utcnow,
)

router = APIRouter(prefix="/api", tags=["jobs-and-worker"])


class JobCreateRequest(BaseModel):
    product_id: int | None = None
    job_type: Literal["discovery", "retention_cleanup"] = "discovery"
    payload: dict[str, Any] = Field(default_factory=dict)


class WorkerScheduleUpdate(BaseModel):
    schedule_enabled: bool = True
    schedule_interval_hours: int = Field(default=24, ge=1, le=168)


class DomainDecisionRequest(BaseModel):
    status: Literal["approved", "rejected"]


@router.post("/jobs", status_code=201)
def create_background_job(req: JobCreateRequest, db: Session = Depends(get_db)):
    if req.job_type == "discovery":
        if req.product_id is None or db.get(ProductProfile, req.product_id) is None:
            raise HTTPException(status_code=404, detail="ProductProfile not found")
    job = enqueue_job(
        db,
        product_id=req.product_id,
        job_type=req.job_type,
        payload=req.payload,
    )
    return _serialize_job(job)


@router.get("/jobs")
def list_background_jobs(product_id: int | None = None, limit: int = 30, db: Session = Depends(get_db)):
    q = select(BackgroundJob).order_by(BackgroundJob.created_at.desc()).limit(max(1, min(limit, 100)))
    if product_id is not None:
        q = q.where(BackgroundJob.product_id == product_id)
    jobs = db.execute(q).scalars().all()
    return [_serialize_job(j) for j in jobs]


@router.post("/jobs/{job_id}/cancel")
def cancel_background_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(BackgroundJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in ("completed", "failed", "cancelled"):
        return _serialize_job(job)
    job.status = "cancelled"
    job.stop_reason = "Cancelled by user"
    job.completed_at = utcnow()
    log = list(job.progress_log or [])
    log.append({"ts": utcnow().isoformat(), "event": "cancelled", "message": "Cancelled by user"})
    job.progress_log = log
    db.commit()
    db.refresh(job)
    return _serialize_job(job)


@router.get("/worker/status")
def worker_status(db: Session = Depends(get_db)):
    return {
        "worker": get_worker_status(db),
        "daily_budget": get_daily_usage(db),
    }


@router.post("/worker/schedule")
def update_worker_schedule(req: WorkerScheduleUpdate, db: Session = Depends(get_db)):
    hb = db.execute(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(1)
    ).scalar_one_or_none()
    if hb is None:
        hb = WorkerHeartbeat(
            worker_id="default-schedule",
            status="stopped",
            schedule_enabled=req.schedule_enabled,
            schedule_interval_hours=req.schedule_interval_hours,
        )
        db.add(hb)
    else:
        hb.schedule_enabled = req.schedule_enabled
        hb.schedule_interval_hours = req.schedule_interval_hours
    db.commit()
    return get_worker_status(db)


@router.get("/costs/daily")
def daily_costs(date: str | None = None, db: Session = Depends(get_db)):
    return get_daily_usage(db, day=date)


@router.post("/retention/purge")
def trigger_retention_purge(retention_days: int | None = None, db: Session = Depends(get_db)):
    purged = purge_old_rejected_texts(db, retention_days=retention_days)
    return {"purged_rejected_records": purged}


@router.delete("/authors/{author}")
def delete_author_endpoint(author: str, db: Session = Depends(get_db)):
    result = delete_author_data(db, author)
    return {"author": author, "deleted": result}


@router.get("/domains/suggested")
def list_suggested_domains(product_id: int | None = None, db: Session = Depends(get_db)):
    q = select(SuggestedDomain).order_by(SuggestedDomain.accepted_count.desc(), SuggestedDomain.hits_count.desc())
    if product_id is not None:
        q = q.where(SuggestedDomain.product_id == product_id)
    rows = db.execute(q).scalars().all()
    return [
        {
            "id": r.id,
            "product_id": r.product_id,
            "domain": r.domain,
            "sample_url": r.sample_url,
            "hits_count": r.hits_count,
            "accepted_count": r.accepted_count,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/domains/suggested/{domain_id}/decision")
def decide_suggested_domain(domain_id: int, req: DomainDecisionRequest, db: Session = Depends(get_db)):
    row = db.get(SuggestedDomain, domain_id)
    if not row:
        raise HTTPException(status_code=404, detail="Suggested domain not found")
    row.status = req.status
    row.decided_at = utcnow()
    db.commit()
    db.refresh(row)
    return {"id": row.id, "domain": row.domain, "status": row.status}


@router.get("/queries")
def list_product_queries(product_id: int, db: Session = Depends(get_db)):
    prod = db.get(ProductProfile, product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="ProductProfile not found")
    rows = sync_product_queries(db, prod)

    # Aggregate real accepted/rejected/cost counts per query_id from persisted signals & leads
    q_ids = [q.id for q in rows]
    rejected_by_q: dict[int, int] = {}
    review_by_q: dict[int, int] = {}
    cost_by_q: dict[int, float] = {}
    if q_ids:
        sig_rows = db.execute(
            select(RawSignal.query_id, SignalAssessment.id, SignalAssessment.verification_status)
            .join(SignalAssessment, SignalAssessment.raw_signal_id == RawSignal.id)
            .where(RawSignal.query_id.in_(q_ids))
        ).all()
        assess_to_q: dict[int, int] = {}
        for qid, aid, vstatus in sig_rows:
            if qid is None:
                continue
            assess_to_q[aid] = qid
            if vstatus == "rejected":
                rejected_by_q[qid] = rejected_by_q.get(qid, 0) + 1
            elif vstatus in ("needs_review", "revisit"):
                review_by_q[qid] = review_by_q.get(qid, 0) + 1

        if assess_to_q:
            link_rows = db.execute(
                select(LeadSignalLink.assessment_id, QualifiedLead.id, QualifiedLead.estimated_cost_usd)
                .join(QualifiedLead, QualifiedLead.id == LeadSignalLink.lead_id)
                .where(LeadSignalLink.assessment_id.in_(list(assess_to_q.keys())))
            ).all()
            seen_q_lead: set[tuple[int, int]] = set()
            for aid, lid, lcost in link_rows:
                qid = assess_to_q.get(aid)
                if qid is None or (qid, lid) in seen_q_lead:
                    continue
                seen_q_lead.add((qid, lid))
                cost_by_q[qid] = round(cost_by_q.get(qid, 0.0) + float(lcost or 0.0), 4)

    out = []
    for q in rows:
        q_cost = round(cost_by_q.get(q.id, 0.0), 4)
        correct = int(q.alpha_correct or 0)
        cost_per_correct = round(q_cost / correct, 4) if correct > 0 else None
        out.append(
            {
                "id": q.id,
                "product_id": q.product_id,
                "query_text": q.query_text,
                "query_type": q.query_type,
                "language": q.language,
                "alpha_correct": correct,
                "beta_wrong": int(q.beta_wrong or 0),
                "pages_fetched": int(q.pages_fetched or 0),
                "accepted_leads": int(q.accepted_leads or 0),
                "rejected_signals": int(rejected_by_q.get(q.id, 0)),
                "needs_review_signals": int(review_by_q.get(q.id, 0)),
                "estimated_cost_usd": q_cost,
                "cost_per_correct_lead": cost_per_correct,
                "pages_since_last_accept": int(q.pages_since_last_accept or 0),
                "is_paused": q.is_paused,
                "pause_reason": q.pause_reason,
                "checkpoint_cursor": q.checkpoint_cursor,
                "last_run_at": q.last_run_at.isoformat() if q.last_run_at else None,
            }
        )
    return out


@router.get("/needs-review")
def list_needs_review_signals(product_id: int | None = None, db: Session = Depends(get_db)):
    q = (
        select(RawSignal, SignalAssessment)
        .join(SignalAssessment, SignalAssessment.raw_signal_id == RawSignal.id)
        .where(SignalAssessment.verification_status.in_(("needs_review", "revisit")))
        .order_by(SignalAssessment.created_at.desc())
        .limit(100)
    )
    if product_id is not None:
        q = q.where(RawSignal.product_id == product_id)
    rows = db.execute(q).all()
    return [
        {
            "assessment_id": a.id,
            "raw_signal_id": r.id,
            "source_type": r.source_type,
            "source_url": r.source_url,
            "source_title": r.source_title,
            "author": r.author_hint,
            "entity_name": a.entity_name,
            "evidence_quote": a.evidence_quote,
            "evidence_date": a.evidence_date,
            "verification_status": a.verification_status,
            "rejection_reason": a.rejection_reason,
            "llm_verdict": (a.extracted_signals or {}).get("llm_verdict"),
        }
        for r, a in rows
    ]


@router.get("/reports/weekly")
def weekly_report(
    product_id: int | None = None,
    format: Literal["json", "csv"] = "json",
    days: int = 7,
    db: Session = Depends(get_db),
):
    cutoff = utcnow() - timedelta(days=max(1, min(days, 90)))
    lead_q = select(QualifiedLead).where(
        QualifiedLead.ground_truth_buyer.is_(None),
        QualifiedLead.created_at >= cutoff,
    )
    if product_id is not None:
        lead_q = lead_q.where(QualifiedLead.product_id == product_id)
    leads = db.execute(lead_q.order_by(QualifiedLead.priority_score.desc())).scalars().all()

    cost_q = select(CostLedger).where(CostLedger.created_at >= cutoff)
    if product_id is not None:
        cost_q = cost_q.where(CostLedger.product_id == product_id)
    costs = db.execute(cost_q).scalars().all()
    total_cost_usd = round(sum(float(c.cost_usd or 0.0) for c in costs), 4)
    correct_leads = sum(
        1 for l in leads if l.latest_outcome in ("interested", "requested_demo", "requested_quotation", "purchased")
    )
    wrong_leads = sum(1 for l in leads if l.latest_outcome in ("rejected", "not_qualified"))
    cost_per_correct = round(total_cost_usd / correct_leads, 4) if correct_leads > 0 else None

    rows = [
        {
            "lead_id": l.id,
            "entity": l.entity,
            "priority_tier": l.priority_tier,
            "intent_score": l.intent_score,
            "fit_score": l.fit_score,
            "reason": l.signal,
            "evidence_quote": l.evidence_quote,
            "evidence_url": l.evidence_url,
            "evidence_date": l.evidence_date,
            "latest_outcome": l.latest_outcome,
        }
        for l in leads
    ]

    if format == "csv":
        buf = io.StringIO()
        fieldnames = [
            "lead_id",
            "entity",
            "priority_tier",
            "intent_score",
            "fit_score",
            "reason",
            "evidence_quote",
            "evidence_url",
            "evidence_date",
            "latest_outcome",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: neutralize_csv_cell(v) for k, v in row.items()})
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=intentradar_weekly_report.csv"},
        )

    return {
        "window_days": days,
        "total_leads": len(rows),
        "high_priority_leads": sum(1 for l in leads if l.priority_tier == "high_priority"),
        "correct_leads": correct_leads,
        "wrong_leads": wrong_leads,
        "total_cost_usd": total_cost_usd,
        "cost_per_correct_lead": cost_per_correct,
        "leads": rows,
    }


def _serialize_job(job: BackgroundJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "product_id": job.product_id,
        "job_type": job.job_type,
        "status": job.status,
        "payload": job.payload,
        "claimed_by": job.claimed_by,
        "claimed_at": job.claimed_at.isoformat() if job.claimed_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "result_run_id": job.result_run_id,
        "stop_reason": job.stop_reason,
        "error_message": job.error_message,
        "progress_log": job.progress_log or [],
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }
