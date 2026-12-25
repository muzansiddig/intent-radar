"""Standalone Background Worker Process for IntentRadar.

Architecture:
- Vercel serves ONLY the React frontend and fast FastAPI endpoints.
- This separate Python worker runs locally or on a small VPS, polls PostgreSQL/SQLite `jobs`,
  claims jobs atomically (safe with multiple workers), sends regular heartbeats, runs daily
  scheduled discovery jobs, and executes the 30-day rejected text retention cleanup.

Usage:
    cd backend
    python worker.py                 # continuous daemon with daily scheduler
    python worker.py --once          # process at most one queued job and exit
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import time
from datetime import timedelta

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.models import ProductProfile, WorkerHeartbeat
from app.worker_service import (
    claim_next_job,
    enqueue_job,
    execute_claimed_job,
    purge_old_rejected_texts,
    record_heartbeat,
    utcnow,
)

_STOP_REQUESTED = False


def _handle_signal(_signum, _frame):
    global _STOP_REQUESTED
    _STOP_REQUESTED = True


def maybe_enqueue_scheduled_jobs(db, worker_id: str) -> int:
    """If daily scheduling is enabled and interval elapsed, enqueue discovery jobs for active products."""
    hb = db.get(WorkerHeartbeat, worker_id)
    if hb is None or not hb.schedule_enabled:
        return 0

    now = utcnow()
    last_sched = hb.last_scheduled_run_at
    if last_sched is not None:
        if last_sched.tzinfo is None:
            last_sched = last_sched.replace(tzinfo=now.tzinfo)
        if now - last_sched < timedelta(hours=max(1, hb.schedule_interval_hours)):
            return 0

    products = db.execute(
        select(ProductProfile).where(ProductProfile.is_active.is_(True))
    ).scalars().all()
    if not products:
        return 0

    enqueued = 0
    for prod in products:
        enqueue_job(
            db,
            product_id=prod.id,
            job_type="discovery",
            payload={
                "mode": "live_apis",
                "sources": ["hackernews", "github", "stackexchange"],
                "max_pages": 25,
                "auto_enrich_approved": True,
                "scheduled": True,
            },
        )
        enqueued += 1

    # Also run daily 30-day rejected text retention cleanup
    purge_old_rejected_texts(db)
    hb.last_scheduled_run_at = now
    db.commit()
    return enqueued


def run_worker_iteration(worker_id: str, run_scheduler: bool = True) -> bool:
    """Claim and run at most one queued job. Returns True if a job was processed."""
    db = SessionLocal()
    try:
        record_heartbeat(db, worker_id=worker_id, status="idle", current_job_id=None)
        if run_scheduler:
            maybe_enqueue_scheduled_jobs(db, worker_id)

        job = claim_next_job(db, worker_id=worker_id)
        if job is None:
            return False

        record_heartbeat(db, worker_id=worker_id, status="running", current_job_id=job.id)
        execute_claimed_job(db, job)
        record_heartbeat(db, worker_id=worker_id, status="idle", current_job_id=None)
        return True
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="IntentRadar Background Worker")
    parser.add_argument(
        "--worker-id",
        default=f"worker-{socket.gethostname()}-{os.getpid()}",
        help="Unique worker identifier",
    )
    parser.add_argument("--once", action="store_true", help="Process one job and exit")
    parser.add_argument("--no-schedule", action="store_true", help="Disable daily auto-scheduling")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    init_db()
    settings = get_settings()
    poll_s = max(1.0, float(settings.worker_poll_interval_seconds))
    print(f"[IntentRadar Worker] Started id={args.worker_id} poll={poll_s}s")

    if args.once:
        processed = run_worker_iteration(args.worker_id, run_scheduler=not args.no_schedule)
        print(f"[IntentRadar Worker] --once completed (processed_job={processed})")
        return 0

    try:
        while not _STOP_REQUESTED:
            processed = run_worker_iteration(args.worker_id, run_scheduler=not args.no_schedule)
            if not processed:
                time.sleep(poll_s)
    finally:
        db = SessionLocal()
        try:
            record_heartbeat(db, worker_id=args.worker_id, status="stopped", current_job_id=None)
        finally:
            db.close()
        print(f"[IntentRadar Worker] Stopped cleanly id={args.worker_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
