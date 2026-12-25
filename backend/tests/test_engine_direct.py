"""Direct in-process end-to-end verification of the entire Purchase Intent & Propensity Pipeline.

Runs strictly against an isolated temporary SQLite database (never touches production DB).
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import ProductProfile
from app.routers import analytics, discovery, feedback, leads, products
from app.routers.feedback import UCISandboxRequest
from app.schemas import DiscoveryRunRequest, ManualSignalInput, SalesFeedbackCreate


def _days_ago(n: int) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=n)).isoformat()


def test_end_to_end_pipeline_and_100_signal_benchmark(tmp_path: Path):
    db_path = tmp_path / "e2e_isolated.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = Session()

    try:
        product = ProductProfile(
            name="PulseCRM Pro — B2B Revenue & Pipeline Platform",
            category="B2B CRM",
            description="Modern B2B CRM platform.",
            problem_solved="Replaces slow legacy CRMs and broken spreadsheets to stop lead leakage.",
            target_industries=["SaaS", "Logistics", "FinTech", "Biotech", "Healthcare", "Industrial", "لوجستية", "تقنية"],
            target_company_sizes=["20", "30", "40", "50", "80", "120"],
            target_roles=["VP of Sales", "Head of RevOps", "COO", "CTO", "Founder", "Sales Director", "مدير المبيعات"],
            competitors=["Salesforce", "HubSpot", "Zoho", "Pipedrive", "Dynamics 365", "Monday CRM", "Close"],
            intent_keywords=["CRM", "B2B CRM", "sales pipeline", "CRM alternative", "إدارة عملاء", "إدارة المبيعات", "نظام CRM"],
            negative_keywords=["university assignment", "job seeker", "my resume", "sponsored post"],
            high_priority_threshold=80.0,
            verify_threshold=60.0,
            recency_window_days=45,
        )
        db.add(product)
        db.commit()
        db.refresh(product)
        product_id = product.id

        # 1. Execute 100-signal synthetic benchmark via LangGraph Research Agent
        run = discovery.trigger_discovery_run(
            DiscoveryRunRequest(
                product_id=product_id,
                mode="benchmark_100",
                max_pages=100,
                max_cost_usd=2.0,
                auto_enrich_approved=True,
            ),
            db=db,
        )
        assert run.raw_signals_found == 100
        bm = run.benchmark_metrics
        assert bm is not None
        assert bm["precision"] >= 0.90
        assert bm["recall"] >= 0.85
        assert bm["false_positive_rate"] <= 0.08

        # 2. Ingest 10 real non-benchmark buyer signals across distinct companies
        company_names = [
            "AlphaLogistics Group",
            "BetaMed Diagnostics",
            "GammaFinTech Holdings",
            "DeltaRobotics Systems",
            "EpsilonEnergy Partners",
            "ZetaRetail Ventures",
            "EtaCloud Operations",
            "ThetaCyber Security",
            "IotaBioLabs Research",
            "KappaSupply Freight",
        ]
        real_items = [
            ManualSignalInput(
                source_type="reddit",
                source_url=f"https://reddit.com/r/sales/comments/real_{i}",
                source_title=f"Looking for Salesforce alternative at {cname}",
                raw_text=f"VP of Sales at {cname}. We are actively looking for an alternative to Salesforce before Q1 renewal for {20 + i*5} reps.",
                company_hint=cname,
                published_at=_days_ago(1 + (i % 5)),
                engagement_count=12 + i,
            )
            for i, cname in enumerate(company_names)
        ]
        live_run = discovery.trigger_discovery_run(
            DiscoveryRunRequest(
                product_id=product_id,
                mode="manual_batch",
                manual_signals=real_items,
                auto_enrich_approved=True,
            ),
            db=db,
        )
        assert live_run.verified_signals == 10

        # 3. Verify Strict JSON Export
        exported = leads.export_leads_strict_json(product_id=product_id, db=db)
        assert len(exported) >= 10
        for key in (
            "entity", "signal", "intent_type", "evidence_url", "evidence_date",
            "intent_score", "fit_score", "purchase_probability",
            "verification_status", "enrichment_status",
        ):
            assert key in exported[0].model_dump()

        # 4. Verify Active Qualification Guardrail on non-approved leads
        all_leads = leads.list_leads(product_id=product_id, sort_by="priority_score", db=db)
        blocked = [l for l in all_leads if l.enrichment_status in ("pending_verification", "not_eligible")]
        if blocked:
            with pytest.raises(HTTPException) as exc_info:
                leads.trigger_selective_enrichment(blocked[0].id, db=db)
            assert exc_info.value.status_code == 400

        # 5. Record REAL Sales Feedback on the 10 non-benchmark leads & train production ML
        real_leads = [l for l in all_leads if l.entity in company_names]
        assert len(real_leads) == 10
        for l in real_leads[:5]:
            feedback.record_sales_feedback(
                l.id, SalesFeedbackCreate(outcome="purchased", deal_value_usd=12000), db=db
            )
        for l in real_leads[5:]:
            feedback.record_sales_feedback(
                l.id, SalesFeedbackCreate(outcome="not_qualified", notes="No budget"), db=db
            )

        model_run = feedback.train_ml_propensity(product_id=product_id, db=db)
        assert model_run.is_active is True
        assert model_run.sample_count == 10  # Strictly the 10 REAL leads (0 benchmark leakage!)

        # 6. Verify Budget Guardrail stops LangGraph cleanly
        budget_run = discovery.trigger_discovery_run(
            DiscoveryRunRequest(product_id=product_id, mode="benchmark_100", max_pages=5, max_cost_usd=0.50),
            db=db,
        )
        assert budget_run.status == "stopped_budget"
        assert budget_run.pages_scanned == 5

        # 7. Verify 12 Connectors metadata (ONLY HN, GitHub, Stack Exchange enabled; others DISABLED)
        connectors_meta = discovery.list_source_connectors()
        assert len(connectors_meta) == 12
        enabled_ids = {c["id"] for c in connectors_meta if c["enabled"]}
        assert enabled_ids == {"hackernews", "github", "stackexchange"}
        reddit_meta = next(c for c in connectors_meta if c["id"] == "reddit")
        assert reddit_meta["runtime_status"] == "DISABLED"

        # 8. Verify Analytics Summary excludes benchmark_100 by default & includes response/demo rates
        summary = analytics.analytics_summary(product_id=product_id, db=db)
        assert summary.total_raw_signals == 10
        assert summary.total_qualified_leads == 10
        assert summary.lead_response_rate == 0.5
        assert summary.demo_request_rate == 0.5
        assert summary.conversion_rate == 0.5

        # 9. Verify Isolated UCI Sandbox
        csv_lines = [
            "Administrative,Administrative_Duration,Informational,Informational_Duration,ProductRelated,ProductRelated_Duration,BounceRates,ExitRates,PageValues,SpecialDay,Revenue"
        ]
        for i in range(30):
            is_buy = i % 3 == 0
            pv = 24.5 if is_buy else 0.0
            br = 0.005 if is_buy else 0.12
            pr = 35 if is_buy else 4
            csv_lines.append(f"2,40,1,15,{pr},{pr*25},{br},{br+0.01},{pv},0.0,{'TRUE' if is_buy else 'FALSE'}")
        uci_res = feedback.run_uci_online_shoppers_sandbox(UCISandboxRequest(csv_text="\n".join(csv_lines)))
        assert uci_res["total_sessions"] == 30
        assert uci_res["roc_auc"] >= 0.8
    finally:
        db.close()
        engine.dispose()
