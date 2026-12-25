"""End-to-end HTTP tests for the Purchase Intent & Propensity Intelligence System.

Runs strictly against an isolated temporary SQLite database (never mutates production DB)
and preserves strict ML isolation of synthetic benchmark_100 records.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.database as app_db
import app.main as app_main
from app.database import Base, get_db


def _days_ago(n: int) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=n)).isoformat()


def test_full_intent_intelligence_pipeline(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "pipeline_http_isolated.db"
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
            # 1. Fresh DB has NO default seeded CRM product; user creates their own product
            empty_products = client.get("/api/products")
            assert empty_products.status_code == 200
            assert empty_products.json() == []

            create_resp = client.post(
                "/api/products",
                json={
                    "name": "PulseCRM Pro — B2B Revenue & Pipeline Platform",
                    "category": "B2B CRM",
                    "description": "Modern B2B CRM and revenue pipeline platform for 15-200 person sales teams.",
                    "problem_solved": "Replaces slow legacy CRMs and broken spreadsheets, stopping lead leakage.",
                    "target_industries": ["SaaS", "Logistics", "FinTech", "Biotech", "Consulting", "Energy", "Agency", "Industrial", "Healthcare", "لوجستية", "تقنية", "صناعات"],
                    "target_company_sizes": ["15-50", "50-200", "20", "25", "30", "40", "50", "80", "120"],
                    "target_roles": ["VP of Sales", "Head of RevOps", "COO", "CTO", "Founder", "Sales Director", "Operations Manager", "Sales Ops", "مدير المبيعات", "مؤسس"],
                    "competitors": ["Salesforce", "HubSpot", "Zoho", "Pipedrive", "Dynamics 365", "Monday CRM", "Close"],
                    "intent_keywords": ["CRM", "B2B CRM", "sales pipeline", "lead scoring", "CRM alternative", "إدارة عملاء", "إدارة المبيعات", "برنامج إدارة الشركات", "نظام CRM"],
                    "negative_keywords": ["university assignment", "job seeker", "my resume", "sponsored post"],
                    "high_priority_threshold": 70.0,
                    "verify_threshold": 55.0,
                    "recency_window_days": 45,
                },
            )
            assert create_resp.status_code == 201, create_resp.text
            product_id = create_resp.json()["id"]

            # 2. Run benchmark_100 WITHOUT passing max_pages — MUST evaluate all 100 by default
            run_resp = client.post(
                "/api/discovery/run",
                json={
                    "product_id": product_id,
                    "mode": "benchmark_100",
                    "max_cost_usd": 2.0,
                    "auto_enrich_approved": True,
                },
            )
            assert run_resp.status_code == 200, run_resp.text
            run = run_resp.json()
            assert run["raw_signals_found"] == 100
            assert run["benchmark_metrics"] is not None
            assert run["benchmark_metrics"]["total_evaluated"] == 100

            bm = run["benchmark_metrics"]
            assert bm["precision"] >= 0.90, f"Precision too low: {bm}"
            assert bm["recall"] >= 0.85, f"Recall too low: {bm}"
            assert bm["false_positive_rate"] <= 0.08, f"FPR too high: {bm}"
            assert run["deduplicated_merges"] >= 2, "Expected multi-signal entity merges"
            assert run["enriched_leads"] < run["raw_signals_found"], (
                "Selective enrichment must NOT enrich all raw signals"
            )

            # 3. Verify Qualified Buyer Database & Strict JSON Contract
            leads_resp = client.get(f"/api/leads?product_id={product_id}")
            assert leads_resp.status_code == 200
            bench_leads = leads_resp.json()
            assert len(bench_leads) >= 35

            top_lead = bench_leads[0]
            assert 0 <= top_lead["intent_score"] <= 100
            assert 0 <= top_lead["fit_score"] <= 100
            assert 0.0 <= top_lead["purchase_probability"] <= 1.0

            export_resp = client.get(f"/api/leads/export/json?product_id={product_id}")
            assert export_resp.status_code == 200
            exported = export_resp.json()
            required_keys = {
                "entity",
                "signal",
                "intent_type",
                "evidence_url",
                "evidence_date",
                "intent_score",
                "fit_score",
                "purchase_probability",
                "verification_status",
                "enrichment_status",
            }
            assert required_keys.issubset(exported[0].keys())

            # 4. Verify Active Qualification Guardrail blocks enrichment on non-approved leads
            pending_leads = [
                l for l in bench_leads if l["enrichment_status"] in ("pending_verification", "not_eligible")
            ]
            if pending_leads:
                blocked_id = pending_leads[0]["id"]
                block_resp = client.post(f"/api/leads/{blocked_id}/enrich")
                assert block_resp.status_code == 400
                assert "Guardrail" in block_resp.json()["detail"]

            # 5. Strict Synthetic Isolation: logging feedback ONLY on benchmark_100 leads MUST NOT allow ML training
            for lead in bench_leads[:4]:
                fb = client.post(
                    f"/api/leads/{lead['id']}/feedback",
                    json={"outcome": "purchased", "deal_value_usd": 12000},
                )
                assert fb.status_code == 201
            for lead in bench_leads[-4:]:
                fb = client.post(
                    f"/api/leads/{lead['id']}/feedback",
                    json={"outcome": "not_qualified"},
                )
                assert fb.status_code == 201

            blocked_train = client.post(f"/api/ml/train?product_id={product_id}")
            assert blocked_train.status_code == 400
            assert "REAL non-benchmark" in blocked_train.json()["detail"]

            # 6. Ingest 10 REAL non-benchmark signals, log outcomes, and train production ML
            real_companies = [
                "AtlasRealLogistics",
                "BeaconRealHealth",
                "CobaltRealTech",
                "DeltaRealEnergy",
                "EchoRealSystems",
                "FalconRealGroup",
                "GraniteRealLabs",
                "HarborRealSupply",
                "IndigoRealCloud",
                "JuniperRealOps",
            ]
            manual_payload = {
                "product_id": product_id,
                "mode": "manual_batch",
                "auto_enrich_approved": True,
                "manual_signals": [
                    {
                        "source_type": "hackernews",
                        "source_url": f"https://news.ycombinator.com/item?id=8800{i}",
                        "source_title": f"Need HubSpot alternative for {cname}",
                        "raw_text": (
                            f"VP of Sales at {cname}. We need a HubSpot alternative for "
                            f"{25 + i * 5} users this quarter due to renewal hikes."
                        ),
                        "company_hint": cname,
                        "published_at": _days_ago(1 + (i % 4)),
                        "engagement_count": 10 + i,
                    }
                    for i, cname in enumerate(real_companies)
                ],
            }
            live_resp = client.post("/api/discovery/run", json=manual_payload)
            assert live_resp.status_code == 200, live_resp.text
            assert live_resp.json()["verified_signals"] == 10

            all_leads = client.get(f"/api/leads?product_id={product_id}").json()
            real_leads = [l for l in all_leads if l["entity"] in real_companies]
            assert len(real_leads) == 10

            for lead in real_leads[:5]:
                fb = client.post(
                    f"/api/leads/{lead['id']}/feedback",
                    json={"outcome": "purchased", "deal_value_usd": 12000, "notes": "Converted after demo"},
                )
                assert fb.status_code == 201
            for lead in real_leads[5:]:
                fb = client.post(
                    f"/api/leads/{lead['id']}/feedback",
                    json={"outcome": "not_qualified", "notes": "No near-term budget"},
                )
                assert fb.status_code == 201

            train_resp = client.post(f"/api/ml/train?product_id={product_id}")
            assert train_resp.status_code == 200, train_resp.text
            model_run = train_resp.json()
            assert model_run["is_active"] is True
            assert model_run["sample_count"] == 10  # Strictly the 10 real leads
            assert 0.0 <= model_run["brier_score"] <= 1.0

            rescored_leads = client.get(f"/api/leads?product_id={product_id}").json()
            real_rescored = [l for l in rescored_leads if l["entity"] in real_companies]
            assert real_rescored[0]["scoring_model_version"] == model_run["model_version"]

            # 7. Verify explicit max_pages=5 budget guardrail still stops cleanly
            budget_run = client.post(
                "/api/discovery/run",
                json={
                    "product_id": product_id,
                    "mode": "benchmark_100",
                    "max_pages": 5,
                    "max_cost_usd": 0.50,
                },
            )
            assert budget_run.status_code == 200
            b_data = budget_run.json()
            assert b_data["status"] == "stopped_budget"
            assert b_data["pages_scanned"] == 5

            # 8. Verify Analytics Summary excludes benchmark_100 and reports real metrics
            analytics = client.get(f"/api/analytics/summary?product_id={product_id}")
            assert analytics.status_code == 200
            summary = analytics.json()
            assert summary["total_raw_signals"] == 10
            assert summary["precision_at_5"] is not None
            assert len(summary["calibration_bins"]) == 5
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)
        test_engine.dispose()
