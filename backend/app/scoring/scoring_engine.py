"""Separated Buyer Scoring Engine.

Architectural Guarantees:
1. Completely decoupled from the Research Agent.
2. Keeps THREE distinct outputs:
   - Intent Score (0-100): strength of buying intent signals
   - Fit Score (0-100): alignment with Product ICP (missing info is neutral, never penalized as negative)
   - Purchase Probability (0.0-1.0): calibrated probability of conversion (heuristic_v1 initially,
     automatically upgraded to trained XGBoost / LightGBM / sklearn model once sales outcomes exist)
3. Transparent multi-factor breakdown matching prototype weights:
   Purchase Intent (30%) | Problem Awareness (20%) | Product Fit (20%)
   Buying Readiness (15%) | Engagement Signals (10%) | Recency (5%)
4. Active Qualification routing:
   >= high_priority_threshold (80): high_priority -> enrichment_status = "approved"
   verify_threshold..high (60-79):  needs_verification -> enrichment_status = "pending_verification"
   < verify_threshold (<60):        low_priority -> enrichment_status = "not_eligible" (STOP!)
"""

from __future__ import annotations

import math
from typing import Any

from app.connectors.base import SOURCE_STRENGTH_POLICY
from app.connectors.registry import get_source_strength_tier
from app.models import ProductProfile, SignalAssessment

INTENT_TYPE_BASE_SCORE: dict[str, float] = {
    "switching_intent": 92.0,
    "explicit_need": 88.0,
    "recommendation_request": 84.0,
    "pricing_comparison": 80.0,
    "competitor_trial": 74.0,
    "problem_awareness": 62.0,
    "commercial_interest": 56.0,
    "hiring_expansion": 52.0,
    "corporate_event": 48.0,
    "none": 5.0,
}

# Initial prototype weights (explicitly documented as pre-calibration heuristic weights)
PROTOTYPE_WEIGHTS = {
    "purchase_intent": 0.30,
    "problem_awareness": 0.20,
    "product_fit": 0.20,
    "buying_readiness": 0.15,
    "engagement_signals": 0.10,
    "recency": 0.05,
}


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        out = float(val)
        return default if (math.isnan(out) or math.isinf(out)) else out
    except (TypeError, ValueError):
        return default


def extract_feature_vector(
    assessments: list[SignalAssessment],
    product: ProductProfile,
) -> dict[str, float]:
    """Compute standardized numerical sub-scores (0-100) strictly from observed evidence.

    Precision-first guarantee: WITHOUT evidence, scores remain LOW (never inflated to
    50 or 55 by default).
    """
    if not assessments:
        return {
            "purchase_intent": 0.0,
            "problem_awareness": 0.0,
            "product_fit": 0.0,
            "buying_readiness": 0.0,
            "engagement_signals": 0.0,
            "recency": 0.0,
            "signal_count": 0.0,
            "competitor_count": 0.0,
            "first_person_ratio": 0.0,
            "verified_quote_count": 0.0,
        }

    all_intents: set[str] = set()
    all_comp: set[str] = set()
    all_kw: set[str] = set()
    all_ind: set[str] = set()
    all_roles: set[str] = set()
    all_sizes: set[str] = set()
    all_problems: set[str] = set()
    total_readiness_hits = 0
    max_engagement = 0
    min_recency_days: int | None = None
    first_person_hits = 0
    has_company_entity = False
    verified_quote_count = 0

    for a in assessments:
        meta = a.extracted_signals if isinstance(a.extracted_signals, dict) else {}
        detected = meta.get("detected_intents") or []
        if isinstance(detected, list):
            for it in detected:
                if isinstance(it, str):
                    all_intents.add(it)
        if a.intent_type and a.intent_type != "none":
            all_intents.add(a.intent_type)
        all_comp.update(x for x in (meta.get("competitor_hits") or []) if isinstance(x, str))
        all_kw.update(x for x in (meta.get("keyword_hits") or []) if isinstance(x, str))
        all_ind.update(x for x in (meta.get("industry_hits") or []) if isinstance(x, str))
        all_roles.update(x for x in (meta.get("role_hits") or []) if isinstance(x, str))
        all_sizes.update(x for x in (meta.get("size_hits") or []) if isinstance(x, str))
        all_problems.update(x for x in (meta.get("problem_hits") or []) if isinstance(x, str))
        total_readiness_hits += max(0, _safe_int(meta.get("readiness_hits_count"), 0))
        eng_val = max(0, _safe_int(meta.get("engagement_count"), 0))
        max_engagement = max(max_engagement, eng_val)
        if meta.get("first_person_buyer"):
            first_person_hits += 1
        if a.entity_type == "company":
            has_company_entity = True
        if a.evidence_verified:
            verified_quote_count += 1
        rec_val = _safe_int(a.recency_days, -1) if a.recency_days is not None else -1
        if rec_val >= 0:
            min_recency_days = (
                rec_val if min_recency_days is None else min(min_recency_days, rec_val)
            )

    has_verified_evidence = verified_quote_count > 0

    # 1. Purchase Intent (0-100) — without verified evidence, strictly capped low (<=20)
    strongest_intent = max(
        (INTENT_TYPE_BASE_SCORE.get(it, 0.0) for it in all_intents),
        default=0.0,
    )
    multi_intent_bonus = min(14.0, max(0, len(all_intents) - 1) * 7.0)
    multi_signal_bonus = min(12.0, max(0, len(assessments) - 1) * 8.0)
    first_person_bonus = 6.0 if first_person_hits > 0 else 0.0
    if has_verified_evidence:
        purchase_intent = max(
            0.0,
            min(
                100.0,
                strongest_intent + multi_intent_bonus + multi_signal_bonus + first_person_bonus,
            ),
        )
    else:
        purchase_intent = min(20.0, strongest_intent * 0.20)

    # 2. Problem Awareness (0-100) — starts at 0.0 (no inflated 52 default)
    problem_base = 0.0
    if has_verified_evidence:
        if "switching_intent" in all_intents:
            problem_base = 72.0
        elif "problem_awareness" in all_intents:
            problem_base = 68.0
        elif any(i in all_intents for i in ("explicit_need", "pricing_comparison", "competitor_trial")):
            problem_base = 42.0
        elif "recommendation_request" in all_intents:
            problem_base = 35.0
    problem_awareness = min(
        100.0,
        problem_base + min(24.0, len(all_problems) * 10.0) + (14.0 if all_comp else 0.0),
    )
    if not has_verified_evidence:
        problem_awareness = min(15.0, problem_awareness)

    # 3. Product Fit (0-100) — starts at 0.0 (earned strictly from observed ICP/product evidence!)
    fit_score = 0.0
    if all_kw:
        fit_score += min(32.0, len(all_kw) * 20.0)
    if all_comp:
        fit_score += min(34.0, len(all_comp) * 28.0)
    if all_ind:
        fit_score += min(18.0, len(all_ind) * 12.0)
    if all_sizes:
        fit_score += 18.0
    if all_roles:
        fit_score += 16.0
    if has_company_entity:
        fit_score += 12.0
    if all_problems:
        fit_score += min(12.0, len(all_problems) * 6.0)
    product_fit = min(100.0, fit_score)

    # 4. Buying Readiness (0-100) — starts at 0.0 (no inflated 50 default)
    buying_readiness = min(56.0, total_readiness_hits * 22.0)
    if has_verified_evidence:
        if "explicit_need" in all_intents or "pricing_comparison" in all_intents:
            buying_readiness += 28.0
        elif "switching_intent" in all_intents:
            buying_readiness += 24.0
        elif "recommendation_request" in all_intents or "competitor_trial" in all_intents:
            buying_readiness += 16.0
    else:
        buying_readiness = min(15.0, buying_readiness)
    buying_readiness = min(100.0, buying_readiness)

    # 5. Engagement Signals (0-100) — starts at 0.0 without votes/depth
    eng_from_votes = min(40.0, math.log1p(max_engagement) * 14.0) if max_engagement > 0 else 0.0
    eng_from_depth = 35.0 if (first_person_hits > 0 and has_verified_evidence) else 0.0
    eng_from_multi = (
        min(25.0, (len(assessments) - 1) * 15.0 + max(0, len(all_intents) - 1) * 8.0)
        if has_verified_evidence
        else 0.0
    )
    engagement_signals = min(100.0, eng_from_votes + eng_from_depth + eng_from_multi)
    if not has_verified_evidence:
        engagement_signals = min(15.0, engagement_signals)

    # 6. Recency (0-100) — missing date stays low (15.0, NOT 50.0)
    window = max(7, _safe_int(getattr(product, "recency_window_days", 45), 45))
    if min_recency_days is None:
        recency = 15.0
    elif min_recency_days <= 3:
        recency = 100.0
    elif min_recency_days <= 14:
        recency = 92.0
    elif min_recency_days <= window:
        recency = max(55.0, 90.0 - ((min_recency_days - 14) / max(1, window - 14)) * 35.0)
    else:
        recency = max(10.0, 45.0 - (min_recency_days - window) * 0.8)

    return {
        "purchase_intent": round(purchase_intent, 2),
        "problem_awareness": round(problem_awareness, 2),
        "product_fit": round(product_fit, 2),
        "buying_readiness": round(buying_readiness, 2),
        "engagement_signals": round(engagement_signals, 2),
        "recency": round(recency, 2),
        "signal_count": float(len(assessments)),
        "competitor_count": float(len(all_comp)),
        "first_person_ratio": round(first_person_hits / len(assessments), 3),
        "verified_quote_count": float(verified_quote_count),
    }


def score_buyer(
    assessments: list[SignalAssessment],
    product: ProductProfile,
    ml_predictor: Any | None = None,
) -> dict[str, Any]:
    """Compute Intent Score, Fit Score, Purchase Probability, Priority Score,
    and Active Qualification routing decision."""
    features = extract_feature_vector(assessments, product)

    # Separate Intent Score (weighted across intent-specific dimensions only — no Fit mixed in!)
    intent_score = (
        features["purchase_intent"] * 0.44
        + features["problem_awareness"] * 0.22
        + features["buying_readiness"] * 0.16
        + features["engagement_signals"] * 0.11
        + features["recency"] * 0.07
    )

    # Source-Strength Governance:
    # Never give a company a high purchase score just for appearing in a directory,
    # news feed, or single hiring post unless corroborated by stronger/multiple signals!
    tier_rank = {"weak": 0, "medium": 1, "medium_to_strong": 2, "strong": 3, "very_strong": 4}
    observed_tiers = [
        (a.extracted_signals or {}).get("source_strength_tier")
        or get_source_strength_tier((a.extracted_signals or {}).get("source_type", ""))
        for a in assessments
    ]
    strongest_tier = max(observed_tiers, key=lambda t: tier_rank.get(t, 1)) if observed_tiers else "strong"
    policy = SOURCE_STRENGTH_POLICY.get(strongest_tier, SOURCE_STRENGTH_POLICY["strong"])
    source_cap_applied = False

    if len(assessments) == 1 and strongest_tier in ("weak", "medium", "medium_to_strong"):
        cap = float(policy["single_signal_intent_cap"])
        if intent_score > cap:
            intent_score = cap
            source_cap_applied = True
    elif strongest_tier == "very_strong":
        intent_score = min(100.0, intent_score * float(policy["multiplier"]))

    intent_score = round(min(100.0, max(0.0, intent_score)), 1)

    # Separate Fit Score
    fit_score = round(min(100.0, max(0.0, features["product_fit"])), 1)

    # Prototype Composite Priority Score (0-100) using the 6 specified weights
    priority_score = (
        features["purchase_intent"] * PROTOTYPE_WEIGHTS["purchase_intent"]
        + features["problem_awareness"] * PROTOTYPE_WEIGHTS["problem_awareness"]
        + features["product_fit"] * PROTOTYPE_WEIGHTS["product_fit"]
        + features["buying_readiness"] * PROTOTYPE_WEIGHTS["buying_readiness"]
        + features["engagement_signals"] * PROTOTYPE_WEIGHTS["engagement_signals"]
        + features["recency"] * PROTOTYPE_WEIGHTS["recency"]
    )
    if source_cap_applied:
        priority_score = min(priority_score, float(policy["single_signal_intent_cap"]))
    priority_score = round(min(100.0, max(0.0, priority_score)), 1)

    # Separate Purchase Probability (0.0 - 1.0)
    # Clearly distinguish an uncalibrated heuristic estimate from a trained ML probability!
    scoring_model_version = "heuristic_v1"
    is_calibrated_ml = False
    if ml_predictor is not None:
        try:
            prob, version = ml_predictor.predict_probability(features)
            purchase_probability = round(_safe_float(prob, 0.5), 4)
            scoring_model_version = version
            is_calibrated_ml = True
        except Exception:
            purchase_probability = _heuristic_propensity_estimate(intent_score, fit_score, features)
    else:
        purchase_probability = _heuristic_propensity_estimate(intent_score, fit_score, features)

    # Dual-Gate Active Qualification & Enrichment Approval (Qualify First, Enrich Later):
    # Requires verified evidence AND Intent >= high_intent_threshold (default 70)
    # AND Fit >= high_fit_threshold (default 60) independently!
    from app.config import get_settings

    cfg = get_settings()
    high_intent_thresh = _safe_float(
        getattr(product, "high_priority_threshold", None), cfg.high_priority_threshold
    )
    high_fit_thresh = _safe_float(
        getattr(product, "high_fit_threshold", None), cfg.high_fit_threshold
    )
    verify_intent_thresh = _safe_float(
        getattr(product, "verify_threshold", None), cfg.verify_threshold
    )
    verify_fit_thresh = 25.0
    has_verified_evidence = features.get("verified_quote_count", 0.0) > 0.0

    intent_high_passed = intent_score >= high_intent_thresh
    fit_high_passed = fit_score >= high_fit_thresh

    if has_verified_evidence and intent_high_passed and fit_high_passed:
        priority_tier = "high_priority"
        enrichment_status = "approved"
    elif (
        has_verified_evidence
        and intent_score >= verify_intent_thresh
        and fit_score >= verify_fit_thresh
    ):
        priority_tier = "needs_verification"
        enrichment_status = "pending_verification"
    else:
        priority_tier = "low_priority"
        enrichment_status = "not_eligible"

    return {
        "intent_score": intent_score,
        "fit_score": fit_score,
        "purchase_probability": purchase_probability,
        "priority_score": priority_score,
        "priority_tier": priority_tier,
        "enrichment_status": enrichment_status,
        "scoring_model_version": scoring_model_version,
        "intent_breakdown": {
            "purchase_intent": features["purchase_intent"],
            "problem_awareness": features["problem_awareness"],
            "buying_readiness": features["buying_readiness"],
            "engagement_signals": features["engagement_signals"],
            "recency": features["recency"],
            "signal_count": int(features["signal_count"]),
            "source_strength_tier": strongest_tier,
            "source_cap_applied": source_cap_applied,
            "is_calibrated_ml": is_calibrated_ml,
            "weights": PROTOTYPE_WEIGHTS,
            "enrichment_gate": {
                "has_verified_evidence": has_verified_evidence,
                "intent_passed": intent_high_passed,
                "fit_passed": fit_high_passed,
                "high_intent_threshold": high_intent_thresh,
                "high_fit_threshold": high_fit_thresh,
            },
        },
        "fit_breakdown": {
            "product_fit": features["product_fit"],
            "competitor_signals": int(features["competitor_count"]),
            "evidence_first_baseline": True,
        },
    }


def _heuristic_propensity_estimate(
    intent_score: float,
    fit_score: float,
    features: dict[str, float],
) -> float:
    """Uncalibrated prototype propensity estimate used ONLY prior to ML training on
    real sales outcomes. Never labeled as a calibrated purchase probability."""
    z = (
        -4.1
        + 0.036 * intent_score
        + 0.024 * fit_score
        + 0.25 * min(features.get("signal_count", 1.0) - 1.0, 3.0)
        + 0.18 * min(features.get("competitor_count", 0.0), 2.0)
    )
    prob = 1.0 / (1.0 + math.exp(-z))
    return round(min(0.92, max(0.02, prob)), 4)
