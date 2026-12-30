"""Phase 3 Unit Tests:
- Evidence-first scoring: without evidence, scores are LOW (never 50 or 55 by default)
- Dual-gate enrichment: requires BOTH Intent AND Fit independently (high Intent + low Fit blocked;
  low Intent + high Fit blocked; both high with verified evidence approved)
- Active connectors: ONLY hackernews, github, stackexchange are enabled; all others DISABLED
- 200-real-post manual labeling & precision/recall CLI evaluation accuracy
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from app.agents.research_agent import run_research_agent
from app.connectors.registry import (
    ENABLED_SOURCE_IDS,
    SOURCE_REGISTRY,
    get_connector,
    is_connector_enabled,
    list_connectors_metadata,
)
from app.models import ProductProfile, SignalAssessment
from app.scoring.scoring_engine import extract_feature_vector, score_buyer


def _make_product() -> ProductProfile:
    return ProductProfile(
        id=1,
        name="PulseCRM Pro",
        category="B2B CRM",
        description="Modern B2B CRM platform for 15-200 person sales teams.",
        problem_solved="Replaces slow legacy CRMs and broken spreadsheets.",
        target_industries=["SaaS", "Logistics", "FinTech"],
        target_company_sizes=["15-50", "50-200", "30", "50"],
        target_roles=["VP of Sales", "Head of RevOps", "CTO", "Founder"],
        competitors=["Salesforce", "HubSpot", "Zoho", "Pipedrive", "Close"],
        intent_keywords=["CRM", "B2B CRM", "sales pipeline"],
        negative_keywords=["job seeker"],
        high_priority_threshold=80.0,
        verify_threshold=60.0,
        recency_window_days=45,
    )


def test_phase3_no_evidence_scores_are_low_not_50_or_55():
    product = _make_product()

    # Empty assessments -> strictly 0.0 across all dimensions
    empty_feats = extract_feature_vector([], product)
    assert empty_feats["purchase_intent"] == 0.0
    assert empty_feats["problem_awareness"] == 0.0
    assert empty_feats["product_fit"] == 0.0
    assert empty_feats["buying_readiness"] == 0.0
    assert empty_feats["engagement_signals"] == 0.0
    assert empty_feats["recency"] == 0.0

    # Assessment with NO verified evidence and NO fit hits -> all scores stay genuinely LOW
    unverified = SignalAssessment(
        raw_signal_id=1,
        entity_name="Unknown User",
        entity_type="unknown",
        signal_summary="Unverified mention",
        intent_type="commercial_interest",
        content_category="irrelevant",
        evidence_quote="",
        evidence_verified=False,
        evidence_url="https://news.ycombinator.com/item?id=1",
        evidence_date="",
        recency_days=None,
        is_recent=True,
        verification_status="needs_review",
        extracted_signals={
            "detected_intents": ["commercial_interest"],
            "keyword_hits": [],
            "competitor_hits": [],
            "industry_hits": [],
            "role_hits": [],
            "size_hits": [],
            "problem_hits": [],
            "readiness_hits_count": 0,
            "first_person_buyer": False,
            "engagement_count": 0,
            "source_type": "hackernews",
        },
    )
    feats = extract_feature_vector([unverified], product)
    assert feats["product_fit"] == 0.0
    assert feats["buying_readiness"] <= 15.0
    assert feats["problem_awareness"] <= 15.0
    assert feats["purchase_intent"] <= 20.0
    assert feats["recency"] <= 20.0

    scored = score_buyer([unverified], product)
    assert scored["intent_score"] < 25.0
    assert scored["fit_score"] == 0.0
    assert scored["priority_tier"] == "low_priority"
    assert scored["enrichment_status"] == "not_eligible"


def test_phase3_enrichment_gate_requires_intent_and_fit_independently():
    product = _make_product()

    # Case 1: High Intent (switching + readiness + recency) BUT LOW Fit (no keyword/competitor/role/size/company)
    high_intent_low_fit = SignalAssessment(
        raw_signal_id=2,
        entity_name="Anonymous",
        entity_type="individual",
        signal_summary="Switching ASAP",
        intent_type="switching_intent",
        content_category="genuine_buyer",
        evidence_quote="We urgently need to switch ASAP this quarter with budget approved.",
        evidence_verified=True,
        evidence_url="https://news.ycombinator.com/item?id=2",
        evidence_date="2026-12-24",
        recency_days=1,
        is_recent=True,
        verification_status="verified",
        extracted_signals={
            "detected_intents": ["switching_intent", "explicit_need"],
            "keyword_hits": [],
            "competitor_hits": [],
            "industry_hits": [],
            "role_hits": [],
            "size_hits": [],
            "problem_hits": [],
            "readiness_hits_count": 3,
            "first_person_buyer": True,
            "engagement_count": 20,
            "source_type": "hackernews",
            "source_strength_tier": "strong",
        },
    )
    res1 = score_buyer([high_intent_low_fit], product)
    assert res1["intent_score"] >= 80.0
    assert res1["fit_score"] < 25.0
    assert res1["enrichment_status"] != "approved"
    assert res1["priority_tier"] != "high_priority"
    assert res1["intent_breakdown"]["enrichment_gate"]["intent_passed"] is True
    assert res1["intent_breakdown"]["enrichment_gate"]["fit_passed"] is False

    # Case 2: High Fit (all ICP attributes) BUT LOW Intent (weak commercial interest, stale, no readiness)
    low_intent_high_fit = SignalAssessment(
        raw_signal_id=3,
        entity_name="Acme SaaS Corp",
        entity_type="company",
        signal_summary="General mention",
        intent_type="commercial_interest",
        content_category="genuine_buyer",
        evidence_quote="VP of Sales at Acme SaaS Corp reviewing HubSpot CRM for 50 seats.",
        evidence_verified=True,
        evidence_url="https://news.ycombinator.com/item?id=3",
        evidence_date="2026-10-01",
        recency_days=80,
        is_recent=False,
        verification_status="verified",
        extracted_signals={
            "detected_intents": ["commercial_interest"],
            "keyword_hits": ["CRM", "B2B CRM"],
            "competitor_hits": ["HubSpot"],
            "industry_hits": ["SaaS"],
            "role_hits": ["VP of Sales"],
            "size_hits": ["50", "50-200"],
            "problem_hits": [],
            "readiness_hits_count": 0,
            "first_person_buyer": False,
            "engagement_count": 0,
            "source_type": "hackernews",
            "source_strength_tier": "strong",
        },
    )
    res2 = score_buyer([low_intent_high_fit], product)
    assert res2["fit_score"] >= 80.0
    assert res2["intent_score"] < 60.0
    assert res2["enrichment_status"] != "approved"
    assert res2["priority_tier"] != "high_priority"
    assert res2["intent_breakdown"]["enrichment_gate"]["intent_passed"] is False
    assert res2["intent_breakdown"]["enrichment_gate"]["fit_passed"] is True

    # Case 3: BOTH High Intent AND High Fit + Verified Evidence -> APPROVED!
    both_high = SignalAssessment(
        raw_signal_id=4,
        entity_name="Atlas Freight Logistics",
        entity_type="company",
        signal_summary="Switching from HubSpot this quarter",
        intent_type="switching_intent",
        content_category="genuine_buyer",
        evidence_quote="VP of Sales at Atlas Freight Logistics: we need a HubSpot alternative for 30 users this quarter.",
        evidence_verified=True,
        evidence_url="https://news.ycombinator.com/item?id=4",
        evidence_date="2026-12-24",
        recency_days=1,
        is_recent=True,
        verification_status="verified",
        extracted_signals={
            "detected_intents": ["switching_intent", "explicit_need"],
            "keyword_hits": ["CRM"],
            "competitor_hits": ["HubSpot"],
            "industry_hits": ["Logistics"],
            "role_hits": ["VP of Sales"],
            "size_hits": ["30", "15-50"],
            "problem_hits": ["legacy"],
            "readiness_hits_count": 2,
            "first_person_buyer": True,
            "engagement_count": 15,
            "source_type": "hackernews",
            "source_strength_tier": "strong",
        },
    )
    res3 = score_buyer([both_high], product)
    assert res3["intent_score"] >= 80.0
    assert res3["fit_score"] >= 60.0
    assert res3["priority_tier"] == "high_priority"
    assert res3["enrichment_status"] == "approved"
    assert res3["intent_breakdown"]["enrichment_gate"]["intent_passed"] is True
    assert res3["intent_breakdown"]["enrichment_gate"]["fit_passed"] is True


def test_phase3_only_hn_github_stackexchange_enabled_others_disabled():
    assert ENABLED_SOURCE_IDS == frozenset({"hackernews", "github", "stackexchange"})

    meta = list_connectors_metadata()
    enabled_ids = {c["id"] for c in meta if c["enabled"]}
    disabled_ids = {c["id"] for c in meta if not c["enabled"]}
    assert enabled_ids == {"hackernews", "github", "stackexchange"}
    assert disabled_ids == set(SOURCE_REGISTRY.keys()) - enabled_ids

    for c in meta:
        if c["id"] in enabled_ids:
            assert c["runtime_status"] == "READY"
            assert c["default_enabled"] is True
            assert get_connector(c["id"]) is not None
            assert is_connector_enabled(c["id"]) is True
        else:
            assert c["runtime_status"] == "DISABLED"
            assert c["default_enabled"] is False
            assert get_connector(c["id"]) is None
            assert is_connector_enabled(c["id"]) is False

    # Research agent must refuse to execute disabled connectors (e.g. reddit, gdelt, greenhouse)
    res = run_research_agent(
        {
            "product_profile": {"id": 1, "name": "PulseCRM", "competitors": ["HubSpot"], "intent_keywords": ["CRM"]},
            "mode": "live_apis",
            "sources": ["reddit", "greenhouse", "gdelt", "sec_edgar"],
            "max_pages": 10,
            "max_cost_usd": 1.0,
            "max_attempts": 1,
            "trace": [],
        }
    )
    assert res["raw_signals_to_emit"] == []
    collect_event = next(e for e in res["trace"] if e["node"] == "collect_candidates")
    statuses = {s["source_id"]: s["status"] for s in collect_event["meta"]["connector_statuses"]}
    assert statuses == {
        "reddit": "DISABLED",
        "greenhouse": "DISABLED",
        "gdelt": "DISABLED",
        "sec_edgar": "DISABLED",
    }


def test_phase3_manual_labeling_tool_computes_precision_and_recall(tmp_path: Path):
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "label_real_posts.py"
    spec = importlib.util.spec_from_file_location("label_real_posts", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    dataset_path = tmp_path / "real_posts_sample.jsonl"
    sample_rows = [
        {
            "id": 1,
            "source_type": "hackernews",
            "source_url": "https://news.ycombinator.com/item?id=101",
            "source_title": "Need HubSpot alternative",
            "raw_text": "We need a HubSpot alternative for 30 users this quarter.",
            "published_at": "2026-12-24",
            "engagement_count": 10,
            "manual_label": None,
        },
        {
            "id": 2,
            "source_type": "github",
            "source_url": "https://github.com/org/repo/issues/102",
            "source_title": "عايزين بديل لزوهو",
            "raw_text": "عايزين بديل لزوهو عشان غالي علينا",
            "published_at": "2026-12-24",
            "engagement_count": 4,
            "manual_label": None,
        },
        {
            "id": 3,
            "source_type": "hackernews",
            "source_url": "https://news.ycombinator.com/item?id=103",
            "source_title": "Not switching",
            "raw_text": "We are NOT looking for an alternative to HubSpot. We love it.",
            "published_at": "2026-12-24",
            "engagement_count": 5,
            "manual_label": None,
        },
        {
            "id": 4,
            "source_type": "stackexchange",
            "source_url": "https://softwarerecs.stackexchange.com/questions/104",
            "source_title": "Already bought",
            "raw_text": "A year ago we looked for a HubSpot alternative, but we already bought Pipedrive.",
            "published_at": "2026-12-24",
            "engagement_count": 2,
            "manual_label": None,
        },
        {
            "id": 5,
            "source_type": "hackernews",
            "source_url": "https://news.ycombinator.com/item?id=105",
            "source_title": "Pizza nearby",
            "raw_text": "Can anyone recommend a pizza place close to our office?",
            "published_at": "2026-12-24",
            "engagement_count": 1,
            "manual_label": None,
        },
        {
            "id": 6,
            "source_type": "hackernews",
            "source_url": "https://news.ycombinator.com/item?id=106",
            "source_title": "Unlabeled item",
            "raw_text": "Should remain skipped during evaluation.",
            "published_at": "2026-12-24",
            "engagement_count": 0,
            "manual_label": None,
        },
    ]
    mod.save_jsonl(dataset_path, sample_rows)
    loaded = mod.load_jsonl(dataset_path)
    assert len(loaded) == 6

    mod.apply_manual_label(loaded, 0, True, "Clear buyer")
    mod.apply_manual_label(loaded, 1, True, "Arabic dialect buyer")
    mod.apply_manual_label(loaded, 2, False, "Negated")
    mod.apply_manual_label(loaded, 3, False, "Past solved")
    mod.apply_manual_label(loaded, 4, False, "Off-topic pizza")
    mod.save_jsonl(dataset_path, loaded)

    report = mod.evaluate_labeled_dataset(mod.load_jsonl(dataset_path))
    assert report["total_posts"] == 6
    assert report["labeled_count"] == 5
    assert report["unlabeled_count"] == 1
    assert report["true_positives"] == 2
    assert report["false_positives"] == 0
    assert report["true_negatives"] == 3
    assert report["false_negatives"] == 0
    assert report["precision"] == 1.0
    assert report["recall"] == 1.0
    assert report["f1_score"] == 1.0
    assert report["false_positive_rate"] == 0.0


def test_phase3_portable_hist_gbdt_json_roundtrip_and_calibration():
    import numpy as np
    from app.scoring.portable_gbdt import (
        PortableHistGBDT,
        fit_platt_scaler,
        load_portable_model_dict,
    )

    rng = np.random.default_rng(7)
    n = 120
    X = rng.normal(size=(n, 4))
    logits = 2.0 * X[:, 0] - 1.5 * X[:, 1] + 0.8 * X[:, 2]
    y = (logits + rng.normal(scale=0.5, size=n) > 0).astype(int)

    clf = PortableHistGBDT(
        n_estimators=40,
        learning_rate=0.08,
        max_depth=3,
        min_samples_leaf=8,
        early_stopping_rounds=10,
        seed=42,
    ).fit(X[:90], y[:90], eval_set=(X[90:], y[90:]))
    a, b = fit_platt_scaler(clf.predict_raw(X[90:]), y[90:])
    clf.platt_a, clf.platt_b = a, b

    probs_before = clf.predict_positive(X[90:])
    reloaded = load_portable_model_dict(clf.to_dict())
    probs_after = reloaded.predict_positive(X[90:])
    assert np.allclose(probs_before, probs_after, atol=1e-6)
    acc = float(np.mean((probs_after >= 0.5).astype(int) == y[90:]))
    assert acc >= 0.80
    assert sum(clf.feature_importances_) > 0.99
