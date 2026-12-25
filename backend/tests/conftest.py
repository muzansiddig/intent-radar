"""Shared pytest fixtures: deterministic mock LLM judge for offline unit & E2E tests.

Production code NEVER auto-promotes signals without a valid LLM verdict; unit tests
inject this deterministic mock judge unless marked with `@pytest.mark.no_mock_llm`.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

import app.agents.qualification_agent as qa
from app.models import ProductProfile

_NEGATION_RE = re.compile(
    r"\b(?:not\s+looking\s+for|don't\s+need|do\s+not\s+need|not\s+switching|we\s+love\s+it|happy\s+with)\b"
    r"|لا\s+نبحث\s+عن|لسنا\s+بحاجة|راضون\s+عنه|مبسوطين\s+منه",
    flags=re.I,
)
_PAST_RESOLVED_RE = re.compile(
    r"\b(?:a\s+year\s+ago|last\s+year|already\s+bought|already\s+switched|already\s+purchased|we\s+bought\s+\w+\s+and)\b"
    r"|اشترينا\s+بالفعل|انتقلنا\s+من\s+زمان|العام\s+الماضي",
    flags=re.I,
)


def deterministic_mock_llm_judge(
    title: str, body: str, product: ProductProfile
) -> dict[str, Any]:
    """Deterministic offline mock LLM judge used ONLY in unit/integration tests."""
    full_text = f"{title}\n{body}".strip() if title else body.strip()
    norm_text = qa._normalize_for_match(full_text)

    kw_hits = [kw for kw in (product.intent_keywords or []) if qa.match_term_word_boundary(kw, full_text)]
    comp_hits = [c for c in (product.competitors or []) if qa.match_competitor(c, full_text)]
    ind_hits = [ind for ind in (product.target_industries or []) if qa.match_term_word_boundary(ind, full_text)]
    prob_tokens = [
        tok for tok in re.findall(r"[\w\u0600-\u06FF]{4,}", (product.problem_solved or "").lower())
        if tok not in {"with", "that", "from", "this", "have", "their", "company", "companies", "teams"}
    ]
    prob_hits = [tok for tok in prob_tokens if qa.match_term_word_boundary(tok, full_text)]

    is_relevant = bool(kw_hits or comp_hits or prob_hits)
    is_negated = bool(_NEGATION_RE.search(norm_text))
    need_is_current = not bool(_PAST_RESOLVED_RE.search(norm_text))

    promo_hit = any(re.search(p, full_text, flags=re.I) for p in qa.PROMOTIONAL_PATTERNS)
    builder_hit = any(re.search(p, full_text, flags=re.I) for p in qa.BUILDER_OR_VENDOR_PATTERNS)
    edu_hit = any(re.search(p, full_text, flags=re.I) for p in qa.EDUCATIONAL_PATTERNS)
    job_seeker_hit = any(re.search(p, full_text, flags=re.I) for p in qa.JOB_SEEKER_PATTERNS)
    hiring_cap_hit = any(re.search(p, full_text, flags=re.I) for p in qa.HIRING_CAPABILITY_ROLE_PATTERNS)

    detected_intents: list[str] = []
    matched_spans: list[tuple[int, int]] = []
    for intent_key, patterns in qa.INTENT_PATTERNS.items():
        for pat in patterns:
            m = re.search(pat, norm_text, flags=re.I)
            if m:
                if intent_key not in detected_intents:
                    detected_intents.append(intent_key)
                matched_spans.append((m.start(), m.end()))
                break

    if hiring_cap_hit and (kw_hits or comp_hits) and not detected_intents:
        detected_intents = ["hiring_expansion"]

    first_person = bool(
        re.search(
            r"\b(?:we|our|my\s+team|my\s+company|our\s+company|our\s+org|our\s+sales|we're|we\s+are)\b"
            r"|نحن|شركتنا|فريقنا|عندنا|علينا|نحتاج|محتاجين|محتاج|عايزين|عايز|نبغى|نبي|بدنا|ودنا|نبحث|نريد|نجرب|جربنا",
            norm_text,
            flags=re.I,
        )
    )

    if promo_hit or builder_hit:
        poster_role = "vendor"
        is_prospect = False
    elif edu_hit and not (
        first_person
        and any(
            i in detected_intents
            for i in ("switching_intent", "explicit_need", "recommendation_request", "pricing_comparison")
        )
    ):
        poster_role = "advice"
        is_prospect = False
    elif job_seeker_hit and not detected_intents:
        poster_role = "unclear"
        is_prospect = False
    elif is_negated or not need_is_current or not is_relevant:
        poster_role = "asker" if first_person else "unclear"
        is_prospect = False
    elif detected_intents:
        poster_role = "asker"
        is_prospect = True
    else:
        poster_role = "unclear"
        is_prospect = False

    primary_intent = detected_intents[0] if detected_intents else "none"
    quote = qa._pick_evidence_quote(full_text, matched_spans) if (is_prospect and is_relevant) else ""
    est_intent = 85 if (is_prospect and primary_intent in ("switching_intent", "explicit_need")) else (75 if is_prospect else 10)
    est_fit = min(100, (30 if comp_hits else 0) + (25 if kw_hits else 0) + (15 if ind_hits else 0))

    return {
        "_method": "mock_llm",
        "poster_role": poster_role,
        "is_prospect": is_prospect,
        "need_is_current": need_is_current,
        "is_negated": is_negated,
        "is_relevant_to_product": is_relevant,
        "intent_score": est_intent,
        "fit_score": est_fit,
        "intent_type": primary_intent if is_prospect else "none",
        "reason": f"Mock LLM verdict: {primary_intent}" if is_prospect else f"Non-buyer ({poster_role})",
        "signal_summary": f"Mock LLM verdict: {primary_intent}" if is_prospect else "Non-buyer",
        "evidence_quote": quote,
        "entity_name": None,
        "entity_type": "unknown",
        "confidence": 0.90 if is_prospect else 0.10,
    }


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "no_mock_llm: disable automatic mock LLM judge fixture to test real fail-closed behavior",
    )


@pytest.fixture(autouse=True)
def _auto_mock_llm_judge(request, monkeypatch):
    if request.node.get_closest_marker("no_mock_llm"):
        return
    monkeypatch.setattr(qa, "call_llm_judge", deterministic_mock_llm_judge)
