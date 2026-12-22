"""End-to-end tests for the Purchase Intent & Propensity Intelligence System."""

from fastapi.testclient import TestClient

from app.main import app


def test_full_intent_intelligence_pipeline():
    with TestClient(app) as client:
        # 1. Verify default product profile was seeded
        products_resp = client.get("/api/products")
        assert products_resp.status_code == 200
        products = products_resp.json()
        assert len(products) >= 1
        product_id = products[0]["id"]

        # 2. Run the 100-signal benchmark via LangGraph Research Agent
        run_resp = client.post(
            "/api/discovery/run",
            json={
                "product_id": product_id,
                "mode": "benchmark_100",
                "max_pages": 100,
                "max_cost_usd": 2.0,
                "auto_enrich_approved": True,
            },
        )
        assert run_resp.status_code == 200, run_resp.text
        run = run_resp.json()
        assert run["raw_signals_found"] == 100
        assert run["benchmark_metrics"] is not None

        bm = run["benchmark_metrics"]
        assert bm["precision"] >= 0.90, f"Precision too low: {bm}"
        assert bm["recall"] >= 0.85, f"Recall too low: {bm}"
        assert bm["false_positive_rate"] <= 0.08, f"FPR too high: {bm}"
        assert run["deduplicated_merges"] >= 2, "Expected multi-signal entity merges (Atlas & NorthStar)"
        assert run["enriched_leads"] < run["raw_signals_found"], "Selective enrichment must NOT enrich all raw signals"

        # 3. Verify Qualified Buyer Database & Strict JSON Contract
        leads_resp = client.get(f"/api/leads?product_id={product_id}")
        assert leads_resp.status_code == 200
        leads = leads_resp.json()
        assert len(leads) >= 35

        # Verify separated scores exist on every lead
        top_lead = leads[0]
        assert 0 <= top_lead["intent_score"] <= 100
        assert 0 <= top_lead["fit_score"] <= 100
        assert 0.0 <= top_lead["purchase_probability"] <= 1.0
        assert top_lead["enrichment_status"] == "enriched"
        assert top_lead["enrichment_data"] is not None

        # Verify strict JSON export matches spec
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
        pending_leads = [l for l in leads if l["enrichment_status"] in ("pending_verification", "not_eligible")]
        if pending_leads:
            blocked_id = pending_leads[0]["id"]
            block_resp = client.post(f"/api/leads/{blocked_id}/enrich")
            assert block_resp.status_code == 400
            assert "Guardrail" in block_resp.json()["detail"]

        # 5. Verify Sales Feedback Loop & ML Propensity Training
        for lead in leads[:6]:
            fb = client.post(
                f"/api/leads/{lead['id']}/feedback",
                json={"outcome": "purchased", "deal_value_usd": 12000, "notes": "Converted after demo"},
            )
            assert fb.status_code == 201
        for lead in leads[-6:]:
            fb = client.post(
                f"/api/leads/{lead['id']}/feedback",
                json={"outcome": "not_qualified", "notes": "No near-term budget"},
            )
            assert fb.status_code == 201

        train_resp = client.post(f"/api/ml/train?product_id={product_id}")
        assert train_resp.status_code == 200, train_resp.text
        model_run = train_resp.json()
        assert model_run["is_active"] is True
        assert model_run["sample_count"] >= 12
        assert 0.0 <= model_run["brier_score"] <= 1.0

        # Confirm leads now reflect the active ML model version
        rescored_leads = client.get(f"/api/leads?product_id={product_id}").json()
        assert rescored_leads[0]["scoring_model_version"] == model_run["model_version"]

        # 6. Verify Budget Guardrail stops LangGraph Research Agent cleanly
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

        # 7. Verify Analytics Summary endpoint
        analytics = client.get(f"/api/analytics/summary?product_id={product_id}")
        assert analytics.status_code == 200
        summary = analytics.json()
        assert summary["enrichment_saved_count"] > 0
        assert summary["precision_at_5"] is not None
        assert len(summary["calibration_bins"]) == 5
