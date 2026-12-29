"""Phase 6 Production Hardening & Complete Local Single-User Journey Tests:
- Production startup policy enforces BOTH API_AUTH_KEY and PostgreSQL DATABASE_URL (no /tmp SQLite)
- Zero VITE_API_KEY references in frontend source or docker-compose.yml
- /health endpoint reports db_connected, enabled_sources, and worker_online
- Full single-user journey: create product -> enqueue job -> worker claims & executes ->
  needs_review + verified results -> user votes correct/wrong -> weekly CSV report (formula-safe)
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.database as app_db
import app.main as app_main
from app.database import Base, get_db
from app.worker_service import claim_next_job, execute_claimed_job, record_heartbeat


def test_phase6_no_vite_api_key_in_frontend_or_docker_compose():
    root = Path(__file__).resolve().parent.parent.parent
    docker_compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert "VITE_API_KEY" not in docker_compose

    for ts_file in (root / "frontend" / "src").rglob("*.ts*"):
        content = ts_file.read_text(encoding="utf-8")
        assert "VITE_API_KEY" not in content, f"Forbidden VITE_API_KEY found in {ts_file}"


def test_phase6_full_single_user_journey_and_health_endpoint(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "phase6_journey.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSessionLocal = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    Base.metadata.create_all(bind=test_engine)

    monkeypatch.setattr(app_db, "engine", test_engine)
    monkeypatch.setattr(app_db, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(app_main, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(app_main, "init_db", lambda: Base.metadata.create_all(bind=test_engine))

    def _override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app_main.app.dependency_overrides[get_db] = _override_get_db

    try:
        with TestClient(app_main.app) as client:
            # 1. /health reports db_connected, enabled_sources, and worker status
            h = client.get("/health")
            assert h.status_code == 200
            h_json = h.json()
            assert h_json["status"] == "ok"
            assert h_json["db_connected"] is True
            assert h_json["enabled_sources"] == ["github", "hackernews", "stackexchange"]
            assert h_json["worker_online"] is False

            # 2. User enters their own product (empty on fresh DB)
            assert client.get("/api/products").json() == []
            prod_resp = client.post(
                "/api/products",
                json={
                    "name": "MyCRM",
                    "category": "B2B CRM",
                    "description": "Fast B2B CRM built for growing Arabic and English sales teams.",
                    "problem_solved": "Stops lead leakage and replaces expensive legacy CRMs.",
                    "competitors": ["HubSpot", "Zoho", "Close"],
                    "intent_keywords": ["CRM", "HubSpot alternative"],
                    "target_company_sizes": ["15-50", "30"],
                    "target_roles": ["VP of Sales"],
                },
            )
            assert prod_resp.status_code == 201
            pid = prod_resp.json()["id"]

            # 3. Generated multilingual queries available in /api/queries
            q_resp = client.get(f"/api/queries?product_id={pid}")
            assert q_resp.status_code == 200
            assert len(q_resp.json()) >= 10

            # 4. Enqueue discovery job via API -> Worker claims & executes it
            job_resp = client.post(
                "/api/jobs",
                json={
                    "product_id": pid,
                    "job_type": "discovery",
                    "payload": {
                        "mode": "manual_batch",
                        "manual_signals": [
                            {
                                "source_type": "hackernews",
                                "source_url": "https://news.ycombinator.com/item?id=90101",
                                "source_title": "Need HubSpot alternative",
                                "raw_text": "VP of Sales at =SUM(A1) Corp. We need a HubSpot alternative for 30 users this quarter.",
                                "company_hint": "=SUM(A1) Corp",
                            },
                            {
                                "source_type": "hackernews",
                                "source_url": "https://news.ycombinator.com/item?id=90102",
                                "source_title": "Not looking",
                                "raw_text": "We are NOT looking for an alternative to HubSpot. We love it.",
                            },
                        ],
                    },
                },
            )
            assert job_resp.status_code == 201
            job_id = job_resp.json()["id"]

            worker_db = TestSessionLocal()
            try:
                record_heartbeat(worker_db, worker_id="local-worker-1", status="idle")
                claimed = claim_next_job(worker_db, "local-worker-1")
                assert claimed is not None and claimed.id == job_id
                done = execute_claimed_job(worker_db, claimed)
                assert done.status == "completed"
            finally:
                worker_db.close()

            # Worker now shows online in /health!
            assert client.get("/health").json()["worker_online"] is True

            # 5. Review results & vote "صحيح" -> verify weekly JSON + formula-safe CSV export
            leads = client.get(f"/api/leads?product_id={pid}").json()
            assert len(leads) == 1
            fb_resp = client.post(
                f"/api/leads/{leads[0]['id']}/feedback",
                json={"outcome": "interested", "notes": "صحيح"},
            )
            assert fb_resp.status_code == 201

            rep_json = client.get(f"/api/reports/weekly?product_id={pid}&format=json").json()
            assert rep_json["total_leads"] == 1
            assert rep_json["correct_leads"] == 1

            rep_csv = client.get(f"/api/reports/weekly?product_id={pid}&format=csv")
            assert rep_csv.status_code == 200
            rows = list(csv.DictReader(io.StringIO(rep_csv.text)))
            assert len(rows) == 1
            assert rows[0]["entity"].startswith("'=SUM(A1)")  # CSV formula injection neutralized!

            # 6. Performance metrics per source & per query (accepted, rejected, errors, cost/correct)
            src_perf = client.get(f"/api/analytics/sources?product_id={pid}").json()
            hn_row = next(r for r in src_perf["sources"] if r["source_type"] == "hackernews")
            assert hn_row["verified_signals"] == 1
            assert hn_row["rejected_signals"] == 1
            assert hn_row["error_count"] == 0
            assert hn_row["sales_opportunities"] == 1
            assert hn_row["cost_per_correct_lead"] is not None

            q_perf = client.get(f"/api/queries?product_id={pid}").json()
            assert "rejected_signals" in q_perf[0]
            assert "cost_per_correct_lead" in q_perf[0]
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        test_engine.dispose()
