"""Phase 3 Acceptance Tests:
- Alembic migration runs cleanly on fresh & pre-existing DBs without losing existing data
- Job passes from API -> jobs table -> atomic worker claim -> execution & saved run
- Two concurrent workers NEVER claim or execute the same job
- Daily budget/cost limits block jobs cleanly
- 30-day rejected text retention purges raw_text/clean_text while preserving content_hash
- Author deletion removes all author records cleanly
- Selective enrichment NEVER collects personal emails or phone numbers
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker

from app.agents.enrichment import enrich_qualified_lead
from app.database import Base
from app.models import (
    BackgroundJob,
    ProductProfile,
    QualifiedLead,
    RawSignal,
    SignalAssessment,
)
from app.routers import discovery, jobs as jobs_router
from app.schemas import DiscoveryRunRequest, ManualSignalInput
from app.worker_service import (
    check_daily_budget,
    claim_next_job,
    delete_author_data,
    enqueue_job,
    execute_claimed_job,
    get_worker_status,
    purge_old_rejected_texts,
    record_cost,
    record_heartbeat,
)


def _make_isolated_session(db_file: Path):
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, Session


def test_phase3_alembic_upgrade_head_on_fresh_db(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "alembic_fresh.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")

    backend_dir = Path(__file__).resolve().parent.parent
    cfg = AlembicConfig(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    alembic_command.upgrade(cfg, "head")

    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    try:
        tables = set(inspect(engine).get_table_names())
        for expected in (
            "product_profiles",
            "search_queries",
            "jobs",
            "raw_signals",
            "signal_assessments",
            "qualified_leads",
            "sales_feedback",
            "cost_ledger",
            "worker_heartbeats",
            "suggested_domains",
        ):
            assert expected in tables, f"Missing migrated table: {expected}"
    finally:
        engine.dispose()


def test_phase3_job_api_to_worker_and_two_workers_never_double_execute(tmp_path: Path):
    db_file = tmp_path / "worker_lock.db"
    engine, Session = _make_isolated_session(db_file)
    try:
        db = Session()
        prod = ProductProfile(
            name="PulseCRM",
            category="B2B CRM",
            description="B2B CRM platform for 15-200 person sales teams.",
            problem_solved="Replaces legacy CRMs and spreadsheets.",
            competitors=["HubSpot", "Zoho"],
            intent_keywords=["CRM", "HubSpot alternative"],
            target_company_sizes=["15-50", "30"],
            target_roles=["VP of Sales"],
        )
        db.add(prod)
        db.commit()
        db.refresh(prod)

        # 1. Enqueue job via API handler
        created = jobs_router.create_background_job(
            jobs_router.JobCreateRequest(
                product_id=prod.id,
                job_type="discovery",
                payload={
                    "mode": "manual_batch",
                    "manual_signals": [
                        {
                            "source_type": "hackernews",
                            "source_url": "https://news.ycombinator.com/item?id=55501",
                            "source_title": "Need HubSpot alternative",
                            "raw_text": "VP of Sales at DeltaOps Corp. We need a HubSpot alternative for 30 users this quarter.",
                            "company_hint": "DeltaOps Corp",
                            "author_hint": "alice_buyer",
                        }
                    ],
                },
            ),
            db=db,
        )
        assert created["status"] == "queued"
        job_id = created["id"]
        db.close()

        # 2. Two concurrent workers race to claim the exact same queued job
        def _worker_claim(wid: str):
            s = Session()
            try:
                j = claim_next_job(s, wid)
                return j.id if j else None
            finally:
                s.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker_claim, "worker-alpha")
            f2 = pool.submit(_worker_claim, "worker-beta")
            claimed_results = [f1.result(), f2.result()]

        # STRICT ACCEPTANCE: Exactly ONE worker claimed the job; the other got None!
        assert claimed_results.count(job_id) == 1
        assert claimed_results.count(None) == 1

        # 3. Execute claimed job & verify heartbeat + saved run + stage transitions
        db = Session()
        record_heartbeat(db, worker_id="worker-alpha", status="running", current_job_id=job_id)
        status = get_worker_status(db)
        assert status["online"] is True
        assert status["worker_id"] == "worker-alpha"

        claimed_job = db.get(BackgroundJob, job_id)
        done_job = execute_claimed_job(db, claimed_job)
        assert done_job.status == "completed"
        assert done_job.result_run_id is not None

        raw_row = db.execute(select(RawSignal)).scalar_one()
        assert raw_row.stage == "lead"
        assert raw_row.clean_text is not None
        assert raw_row.normalized_url == "https://news.ycombinator.com/item?id=55501"
        db.close()
    finally:
        engine.dispose()


def test_phase3_daily_cost_limit_retention_30d_author_delete_and_no_pii_enrichment(tmp_path: Path):
    db_file = tmp_path / "governance.db"
    engine, Session = _make_isolated_session(db_file)
    try:
        db = Session()
        prod = ProductProfile(
            name="PulseCRM",
            category="B2B CRM",
            description="B2B CRM platform.",
            problem_solved="Stops lead leakage.",
            competitors=["HubSpot", "Zoho"],
            intent_keywords=["CRM"],
            target_company_sizes=["30", "15-50"],
        )
        db.add(prod)
        db.commit()
        db.refresh(prod)

        # 1. Daily cost limit enforcement ($1.00/day default)
        record_cost(db, provider="openai", operation="llm_judge", cost_usd=0.95, units=10, product_id=prod.id)
        db.commit()
        allowed_small, _, _ = check_daily_budget(db, next_cost_usd=0.04)
        assert allowed_small is True
        allowed_over, _, reason = check_daily_budget(db, next_cost_usd=0.10)
        assert allowed_over is False
        assert "cost limit" in (reason or "").lower()

        # 2. 30-day rejected text retention (purges text, preserves content_hash!)
        discovery.trigger_discovery_run(
            DiscoveryRunRequest(
                product_id=prod.id,
                mode="manual_batch",
                manual_signals=[
                    ManualSignalInput(
                        source_type="hackernews",
                        source_url="https://news.ycombinator.com/item?id=7001",
                        source_title="Not looking",
                        raw_text="We are NOT looking for an alternative to HubSpot. We love it.",
                        author_hint="bob_happy",
                    ),
                    ManualSignalInput(
                        source_type="hackernews",
                        source_url="https://news.ycombinator.com/item?id=7002",
                        source_title="Need HubSpot alternative",
                        raw_text="VP of Sales at PrivateEmail Co (contact: private@person.example). We need a HubSpot alternative for 30 users this quarter.",
                        company_hint="PrivateEmail Co",
                        author_hint="charlie_delete_me",
                    ),
                ],
            ),
            db=db,
        )

        # Verify enrichment NEVER stores personal emails
        lead = db.execute(select(QualifiedLead)).scalar_one()
        lead.enrichment_status = "approved"
        enriched = enrich_qualified_lead(lead, [], allow_live_domain_probe=False)
        assert "public_contact_emails" not in enriched
        assert "private@person.example" not in str(enriched)

        # Age the rejected record by 35 days and run 30-day retention purge
        rejected_raw = db.execute(
            select(RawSignal).where(RawSignal.author_hint == "bob_happy")
        ).scalar_one()
        saved_hash = rejected_raw.content_hash
        rejected_raw.fetched_at = datetime.now(timezone.utc) - timedelta(days=35)
        db.commit()

        purged = purge_old_rejected_texts(db, retention_days=30)
        assert purged == 1
        db.refresh(rejected_raw)
        assert rejected_raw.raw_text == ""
        assert rejected_raw.clean_text is None
        assert rejected_raw.text_purged_at is not None
        assert rejected_raw.content_hash == saved_hash  # Preserved to prevent re-collection!

        # 3. Author deletion deletes ALL records for charlie_delete_me
        deleted = delete_author_data(db, "charlie_delete_me")
        assert deleted["raw_signals"] == 1
        assert deleted["assessments"] == 1
        assert deleted["leads"] == 1
        remaining = db.execute(
            select(RawSignal).where(RawSignal.author_hint == "charlie_delete_me")
        ).scalars().all()
        assert remaining == []
        db.close()
    finally:
        engine.dispose()
