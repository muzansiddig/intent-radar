"""Background Worker Queue, Atomic Job Claiming, Daily Budget Ledger,
30-Day Rejected Text Retention, and Author Data Deletion Service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    BackgroundJob,
    CostLedger,
    DiscoveryRun,
    LeadSignalLink,
    ProductProfile,
    QualifiedLead,
    RawSignal,
    SalesFeedback,
    SearchQuery,
    SignalAssessment,
    SuggestedDomain,
    WorkerHeartbeat,
)
from app.pipeline import execute_discovery_pipeline
from app.schemas import DiscoveryRunRequest

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "fbclid",
    "gclid",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def today_utc_str() -> str:
    return utcnow().date().isoformat()


def normalize_url(url: str) -> str:
    """Normalize a URL for reliable deduplication (lowercase scheme/host, drop fragment & UTM params)."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        scheme = (parsed.scheme or "https").lower()
        netloc = (parsed.netloc or "").lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        path = parsed.path.rstrip("/") or "/"
        kept_params = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
        ]
        kept_params.sort()
        query = urlencode(kept_params)
        return urlunparse((scheme, netloc, path, "", query, ""))
    except Exception:
        return raw.lower()


# =============================================================================
# DAILY BUDGET & COST LEDGER
# =============================================================================
def record_cost(
    db: Session,
    *,
    provider: str,
    operation: str,
    cost_usd: float = 0.0,
    units: int = 1,
    product_id: int | None = None,
    job_id: int | None = None,
    recorded_date: str | None = None,
) -> CostLedger:
    entry = CostLedger(
        product_id=product_id,
        job_id=job_id,
        provider=provider,
        operation=operation,
        cost_usd=round(max(0.0, float(cost_usd)), 6),
        units=max(0, int(units)),
        recorded_date=recorded_date or today_utc_str(),
    )
    db.add(entry)
    db.flush()
    return entry


def get_daily_usage(db: Session, day: str | None = None) -> dict[str, Any]:
    target_day = day or today_utc_str()
    rows = db.execute(
        select(CostLedger).where(CostLedger.recorded_date == target_day)
    ).scalars().all()
    queries = sum(r.units for r in rows if r.operation == "search_query")
    pages = sum(r.units for r in rows if r.operation == "page_fetch")
    llm_calls = sum(r.units for r in rows if r.operation == "llm_judge")
    total_cost = round(sum(float(r.cost_usd or 0.0) for r in rows), 5)
    s = get_settings()
    return {
        "date": target_day,
        "queries_used": queries,
        "queries_limit": s.daily_max_queries,
        "pages_used": pages,
        "pages_limit": s.daily_max_pages,
        "llm_calls": llm_calls,
        "cost_usd": total_cost,
        "cost_limit_usd": s.daily_max_cost_usd,
    }


def check_daily_budget(
    db: Session,
    *,
    next_queries: int = 0,
    next_pages: int = 0,
    next_cost_usd: float = 0.0,
) -> tuple[bool, dict[str, Any], str | None]:
    usage = get_daily_usage(db)
    if usage["queries_used"] + next_queries > usage["queries_limit"]:
        return (
            False,
            usage,
            f"Daily query limit reached ({usage['queries_used']}/{usage['queries_limit']})",
        )
    if usage["pages_used"] + next_pages > usage["pages_limit"]:
        return (
            False,
            usage,
            f"Daily page limit reached ({usage['pages_used']}/{usage['pages_limit']})",
        )
    if usage["cost_usd"] + next_cost_usd > usage["cost_limit_usd"]:
        return (
            False,
            usage,
            f"Daily LLM/API cost limit reached (${usage['cost_usd']:.4f}/${usage['cost_limit_usd']:.2f})",
        )
    return True, usage, None


# =============================================================================
# ATOMIC JOB QUEUE & WORKER HEARTBEAT
# =============================================================================
def enqueue_job(
    db: Session,
    *,
    product_id: int | None,
    job_type: str = "discovery",
    payload: dict[str, Any] | None = None,
) -> BackgroundJob:
    job = BackgroundJob(
        product_id=product_id,
        job_type=job_type,
        status="queued",
        payload=payload or {},
        progress_log=[
            {
                "ts": utcnow().isoformat(),
                "event": "queued",
                "message": f"Job queued ({job_type})",
            }
        ],
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def claim_next_job(db: Session, worker_id: str) -> BackgroundJob | None:
    """Atomically claim the oldest queued job so two concurrent workers NEVER run the same job.

    Uses conditional UPDATE (`WHERE id = :id AND status = 'queued'`) and checks `rowcount == 1`,
    plus `FOR UPDATE SKIP LOCKED` on PostgreSQL for zero-contention multi-worker locking.
    """
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"

    for _ in range(5):
        q = select(BackgroundJob).where(BackgroundJob.status == "queued").order_by(BackgroundJob.id.asc()).limit(1)
        if dialect == "postgresql":
            q = q.with_for_update(skip_locked=True)
        candidate = db.execute(q).scalar_one_or_none()
        if candidate is None:
            return None

        now = utcnow()
        stmt = (
            update(BackgroundJob)
            .where(BackgroundJob.id == candidate.id, BackgroundJob.status == "queued")
            .values(
                status="running",
                claimed_by=worker_id,
                claimed_at=now,
                started_at=now,
            )
        )
        res = db.execute(stmt)
        db.commit()
        if res.rowcount == 1:
            claimed = db.get(BackgroundJob, candidate.id)
            if claimed is not None:
                log = list(claimed.progress_log or [])
                log.append(
                    {
                        "ts": now.isoformat(),
                        "event": "claimed",
                        "message": f"Claimed atomically by worker '{worker_id}'",
                    }
                )
                claimed.progress_log = log
                db.commit()
                db.refresh(claimed)
                return claimed
    return None


def record_heartbeat(
    db: Session,
    *,
    worker_id: str,
    status: str = "idle",
    current_job_id: int | None = None,
    schedule_enabled: bool | None = None,
    schedule_interval_hours: int | None = None,
    meta: dict[str, Any] | None = None,
) -> WorkerHeartbeat:
    now = utcnow()
    hb = db.get(WorkerHeartbeat, worker_id)
    if hb is None:
        s = get_settings()
        hb = WorkerHeartbeat(
            worker_id=worker_id,
            status=status,
            current_job_id=current_job_id,
            schedule_enabled=True if schedule_enabled is None else schedule_enabled,
            schedule_interval_hours=schedule_interval_hours or s.worker_schedule_interval_hours,
            last_seen_at=now,
            started_at=now,
            meta=meta or {},
        )
        db.add(hb)
    else:
        hb.status = status
        hb.current_job_id = current_job_id
        hb.last_seen_at = now
        if schedule_enabled is not None:
            hb.schedule_enabled = schedule_enabled
        if schedule_interval_hours is not None:
            hb.schedule_interval_hours = schedule_interval_hours
        if meta is not None:
            hb.meta = meta
    db.commit()
    db.refresh(hb)
    return hb


def get_worker_status(db: Session) -> dict[str, Any]:
    s = get_settings()
    hb = db.execute(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(1)
    ).scalar_one_or_none()
    if hb is None:
        return {
            "online": False,
            "worker_id": None,
            "status": "offline",
            "last_seen_at": None,
            "current_job_id": None,
            "schedule_enabled": True,
            "schedule_interval_hours": s.worker_schedule_interval_hours,
        }
    last_seen = hb.last_seen_at
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    age_s = (utcnow() - last_seen).total_seconds()
    online = hb.status != "stopped" and age_s <= s.worker_heartbeat_stale_seconds
    return {
        "online": online,
        "worker_id": hb.worker_id,
        "status": hb.status if online else "offline",
        "last_seen_at": last_seen.isoformat(),
        "seconds_since_last_seen": int(max(0, age_s)),
        "current_job_id": hb.current_job_id if online else None,
        "schedule_enabled": hb.schedule_enabled,
        "schedule_interval_hours": hb.schedule_interval_hours,
    }


def execute_claimed_job(db: Session, job: BackgroundJob) -> BackgroundJob:
    """Execute an already-claimed job safely, enforcing daily budget limits and updating logs."""
    log = list(job.progress_log or [])
    try:
        if job.status == "cancelled":
            return job

        if job.job_type == "retention_cleanup":
            days = int((job.payload or {}).get("retention_days", get_settings().rejected_retention_days))
            purged = purge_old_rejected_texts(db, retention_days=days)
            log.append(
                {
                    "ts": utcnow().isoformat(),
                    "event": "retention_cleanup",
                    "message": f"Purged text from {purged} rejected records older than {days}d (hashes preserved)",
                }
            )
            job.status = "completed"
            job.stop_reason = f"Purged {purged} rejected records"
            job.completed_at = utcnow()
            job.progress_log = log
            db.commit()
            db.refresh(job)
            return job

        # Discovery job: enforce daily budget BEFORE launching work
        allowed, usage, budget_reason = check_daily_budget(db, next_queries=1, next_pages=1)
        if not allowed:
            log.append({"ts": utcnow().isoformat(), "event": "budget_blocked", "message": budget_reason})
            job.status = "completed"
            job.stop_reason = budget_reason
            job.completed_at = utcnow()
            job.progress_log = log
            db.commit()
            db.refresh(job)
            return job

        payload = dict(job.payload or {})
        if job.product_id is None:
            raise ValueError("Discovery job is missing product_id")

        payload.setdefault("product_id", job.product_id)
        payload.setdefault("mode", "live_apis")
        req = DiscoveryRunRequest.model_validate(payload)
        run = execute_discovery_pipeline(db, req)

        # Record usage into daily cost ledger
        record_cost(
            db,
            provider="discovery_worker",
            operation="search_query",
            cost_usd=0.0,
            units=max(1, len(run.sources_requested or [])),
            product_id=job.product_id,
            job_id=job.id,
        )
        record_cost(
            db,
            provider="discovery_worker",
            operation="page_fetch",
            cost_usd=float(run.estimated_cost_usd or 0.0),
            units=int(run.pages_scanned or 0),
            product_id=job.product_id,
            job_id=job.id,
        )

        log.append(
            {
                "ts": utcnow().isoformat(),
                "event": "completed",
                "message": (
                    f"Run #{run.id} completed: raw={run.raw_signals_found}, "
                    f"verified={run.verified_signals}, rejected={run.rejected_signals}, "
                    f"needs_review={run.revisit_signals}"
                ),
            }
        )
        job.result_run_id = run.id
        job.status = "completed"
        job.stop_reason = run.status
        job.completed_at = utcnow()
        job.progress_log = log
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        log.append({"ts": utcnow().isoformat(), "event": "failed", "message": str(exc)[:500]})
        job.status = "failed"
        job.error_message = str(exc)[:1000]
        job.stop_reason = "error"
        job.completed_at = utcnow()
        job.progress_log = log
        db.commit()
        db.refresh(job)
        return job


# =============================================================================
# 30-DAY REJECTED RETENTION & AUTHOR DELETION (PRIVACY GOVERNANCE)
# =============================================================================
def purge_old_rejected_texts(db: Session, retention_days: int | None = None) -> int:
    """Delete raw_text / clean_text / evidence_quote of rejected signals older than
    `retention_days` (default 30), while KEEPING content_hash & normalized_url so
    rejected posts are never re-collected."""
    days = get_settings().rejected_retention_days if retention_days is None else int(retention_days)
    cutoff = utcnow() - timedelta(days=max(0, days))

    rejected_raws = db.execute(
        select(RawSignal)
        .join(SignalAssessment, SignalAssessment.raw_signal_id == RawSignal.id)
        .where(
            SignalAssessment.verification_status == "rejected",
            RawSignal.fetched_at < cutoff,
            RawSignal.text_purged_at.is_(None),
        )
    ).scalars().all()

    purged_count = 0
    now = utcnow()
    for raw in rejected_raws:
        raw.raw_text = ""
        raw.clean_text = None
        raw.text_purged_at = now
        if raw.assessment is not None:
            raw.assessment.evidence_quote = ""
        purged_count += 1

    if purged_count:
        db.commit()
    return purged_count


def delete_author_data(db: Session, author: str) -> dict[str, int]:
    """Delete ALL records associated with an author (RawSignals, Assessments, Links,
    Feedback, and individual QualifiedLeads) inside a single transaction."""
    clean_author = (author or "").strip()
    if not clean_author:
        return {"raw_signals": 0, "assessments": 0, "leads": 0, "feedback": 0}

    author_lower = clean_author.lower()
    raws = db.execute(
        select(RawSignal).where(func.lower(RawSignal.author_hint) == author_lower)
    ).scalars().all()
    raw_ids = [r.id for r in raws]

    assessments = (
        db.execute(
            select(SignalAssessment).where(SignalAssessment.raw_signal_id.in_(raw_ids))
        ).scalars().all()
        if raw_ids
        else []
    )
    assess_ids = [a.id for a in assessments]

    links = (
        db.execute(
            select(LeadSignalLink).where(LeadSignalLink.assessment_id.in_(assess_ids))
        ).scalars().all()
        if assess_ids
        else []
    )
    affected_lead_ids = {lnk.lead_id for lnk in links}

    # Also find leads directly named after the individual author
    direct_leads = db.execute(
        select(QualifiedLead).where(func.lower(QualifiedLead.entity) == author_lower)
    ).scalars().all()
    for dl in direct_leads:
        affected_lead_ids.add(dl.id)

    for lnk in links:
        db.delete(lnk)
    db.flush()

    deleted_leads = 0
    deleted_feedback = 0
    for lid in affected_lead_ids:
        lead = db.get(QualifiedLead, lid)
        if lead is None:
            continue
        remaining_links = db.execute(
            select(LeadSignalLink).where(LeadSignalLink.lead_id == lid)
        ).scalars().all()
        if not remaining_links or lead.entity.strip().lower() == author_lower:
            fbs = db.execute(
                select(SalesFeedback).where(SalesFeedback.lead_id == lid)
            ).scalars().all()
            deleted_feedback += len(fbs)
            db.delete(lead)
            deleted_leads += 1
        else:
            lead.signal_count = len(remaining_links)

    for a in assessments:
        db.delete(a)
    for r in raws:
        db.delete(r)

    db.commit()
    return {
        "raw_signals": len(raws),
        "assessments": len(assessments),
        "leads": deleted_leads,
        "feedback": deleted_feedback,
    }
