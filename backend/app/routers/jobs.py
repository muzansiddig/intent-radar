"""Jobs Queue, Worker Status/Scheduling, Daily Budget, Privacy/Retention, and Suggested Domains API."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BackgroundJob, ProductProfile, SuggestedDomain, WorkerHeartbeat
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
