"""Product Query Generator (EN + Arabic MSA/Egyptian/Gulf/Sudanese),
Beta-Bernoulli Thompson Sampling Learner, Auto-Pause Guardrail, and Suggested Domains.

Design inspiration:
- Query learning bandit concepts inspired by eracle/OpenOutFind (@1fd0370, Apache-2.0).
  See THIRD_PARTY_NOTICES.md for full attribution and license notice.
"""

from __future__ import annotations

import random
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.qualification_agent import COMPETITOR_ARABIC_ALIASES, PLATFORM_IGNORED_HOSTS
from app.models import ProductProfile, SearchQuery, SuggestedDomain

AUTO_PAUSE_ZERO_ACCEPT_PAGES = 30
EXPLORATION_RATIO_DEFAULT = 0.20


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def generate_product_queries(product: ProductProfile) -> list[tuple[str, str, str]]:
    """Generate targeted buying-intent search queries from a ProductProfile across 4 types:
    alternative | complaint | recommendation | tender
    in English, MSA Arabic, Egyptian, Gulf, and Sudanese dialects.

    Returns list of `(query_text, query_type, language)`.
    """
    category = (product.category or product.name or "software").strip()
    competitors = [c.strip() for c in (product.competitors or []) if c.strip()]
    keywords = [k.strip() for k in (product.intent_keywords or []) if k.strip()]
    primary_kw = keywords[0] if keywords else category

    queries: list[tuple[str, str, str]] = []

    # 1. Alternative / Switching queries (first-person buyer discussions, EN + MSA + EG + Gulf + SD)
    for comp in competitors[:4]:
        queries.append((f'"{comp} alternative" "looking for" OR "we need" -blog', "alternative", "en"))
        queries.append((f'"switching from {comp}" {primary_kw} forum OR community', "alternative", "en"))
        ar_aliases = COMPETITOR_ARABIC_ALIASES.get(comp.lower(), [])
        ar_comp = ar_aliases[0] if ar_aliases else comp
        queries.append((f'"بديل لـ {ar_comp}" "نبحث" OR "نحتاج" -أفضل -مقارنة', "alternative", "ar_msa"))
        queries.append((f'"عايزين بديل" ل{ar_comp} OR {comp}', "alternative", "ar_eg"))
        queries.append((f'"نبغى بديل" ل{ar_comp} OR {comp}', "alternative", "ar_gulf"))
        queries.append((f'"دايرين بديل" ل{ar_comp} OR {comp}', "alternative", "ar_sd"))

    # 2. Problem / Complaint queries (first-person pain points, not SEO reviews)
    for comp in competitors[:2]:
        queries.append((f'"{comp}" ("too expensive" OR "frustrated with") "our team" -blog', "complaint", "en"))
        ar_aliases = COMPETITOR_ARABIC_ALIASES.get(comp.lower(), [])
        ar_comp = ar_aliases[0] if ar_aliases else comp
        queries.append((f'مشكلة {ar_comp} "غالي علينا" OR "عايزين نغير"', "complaint", "ar_eg"))
    queries.append((f'"struggling with" {primary_kw} spreadsheets "looking for" -blog', "complaint", "en"))
    queries.append((f'"نعاني من مشكلة" {category} "نبحث عن حل"', "complaint", "ar_msa"))

    # 3. Recommendation queries (peer forums & communities, excluding blog listicles)
    queries.append((f'"can anyone recommend" {primary_kw} "for our team" -blog', "recommendation", "en"))
    queries.append((f'"looking for a" {category} "small team" OR "sales team" forum OR community -blog', "recommendation", "en"))
    queries.append((f'"نبحث عن ترشيح" برنامج {category} -أفضل -مقارنة', "recommendation", "ar_msa"))
    queries.append((f'"محتاجين ترشيح" برنامج {category}', "recommendation", "ar_eg"))
    queries.append((f'"أحد يرشح لنا" نظام {category}', "recommendation", "ar_gulf"))
    queries.append((f'"دايرين زول يرشح لينا" برنامج {category}', "recommendation", "ar_sd"))

    # 4. Tender / RFP / Procurement queries
    queries.append((f'{primary_kw} ("request for proposal" OR "RFP" OR "tender")', "tender", "en"))
    queries.append((f'"مناقصة" نظام {category} OR "طلب عرض سعر"', "tender", "ar_msa"))

    # Deduplicate preserving order
    seen: set[str] = set()
    unique: list[tuple[str, str, str]] = []
    for q_text, q_type, lang in queries:
        key = q_text.strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append((q_text.strip(), q_type, lang))
    return unique


def sync_product_queries(db: Session, product: ProductProfile) -> list[SearchQuery]:
    """Ensure all generated queries for `product` exist in `search_queries` without duplicating."""
    existing = db.execute(
        select(SearchQuery).where(SearchQuery.product_id == product.id)
    ).scalars().all()
    existing_keys = {q.query_text.strip().lower() for q in existing}

    created: list[SearchQuery] = []
    for q_text, q_type, lang in generate_product_queries(product):
        if q_text.lower() not in existing_keys:
            row = SearchQuery(
                product_id=product.id,
                query_text=q_text,
                query_type=q_type,
                language=lang,
            )
            db.add(row)
            created.append(row)
            existing_keys.add(q_text.lower())

    if created:
        db.commit()
        for row in created:
            db.refresh(row)

    return db.execute(
        select(SearchQuery).where(SearchQuery.product_id == product.id).order_by(SearchQuery.id.asc())
    ).scalars().all()


def select_queries_thompson_sampling(
    db: Session,
    product_id: int,
    *,
    k: int = 10,
    explore_ratio: float = EXPLORATION_RATIO_DEFAULT,
    rng: random.Random | None = None,
) -> list[SearchQuery]:
    """Select up to `k` active (non-paused) queries using Beta(1 + correct, 1 + wrong)
    Thompson sampling, dedicating ~20% of slots to untested/new queries."""
    generator = rng or random.Random()
    active = db.execute(
        select(SearchQuery).where(
            SearchQuery.product_id == product_id,
            SearchQuery.is_paused.is_(False),
        )
    ).scalars().all()
    if not active or k <= 0:
        return []

    untested = [q for q in active if q.pages_fetched == 0 or (q.alpha_correct + q.beta_wrong) == 0]
    tested = [q for q in active if q not in untested]

    explore_slots = min(len(untested), max(1, round(k * explore_ratio))) if untested else 0
    selected: list[SearchQuery] = []

    if explore_slots > 0:
        untested_copy = list(untested)
        generator.shuffle(untested_copy)
        selected.extend(untested_copy[:explore_slots])

    remaining_slots = k - len(selected)
    if remaining_slots > 0:
        pool = list(tested) + [q for q in untested if q not in selected]
        scored = [
            (generator.betavariate(1 + max(0, q.alpha_correct), 1 + max(0, q.beta_wrong)), q)
            for q in pool
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        selected.extend(q for _, q in scored[:remaining_slots])

    return selected[:k]


def record_user_feedback_on_query(
    db: Session, query_id: int, *, is_correct: bool
) -> SearchQuery | None:
    """Update Beta(1 + correct, 1 + wrong) counters STRICTLY from human user feedback
    (never from LLM predictions)."""
    q = db.get(SearchQuery, query_id)
    if q is None:
        return None
    if is_correct:
        q.alpha_correct = int(q.alpha_correct or 0) + 1
        q.pages_since_last_accept = 0
        if q.is_paused:
            q.is_paused = False
            q.pause_reason = None
    else:
        q.beta_wrong = int(q.beta_wrong or 0) + 1
    db.commit()
    db.refresh(q)
    return q


def record_query_execution_progress(
    db: Session,
    query_id: int,
    *,
    pages_delta: int,
    accepted_delta: int,
    checkpoint_cursor: str | None = None,
    commit_succeeded: bool = True,
) -> SearchQuery | None:
    """Update query page counters and advance checkpoint ONLY after a successful DB save.
    Auto-pauses query if it reaches 30 consecutive pages with 0 accepted leads."""
    q = db.get(SearchQuery, query_id)
    if q is None:
        return None
    if not commit_succeeded:
        # Checkpoint MUST NOT advance on failure!
        return q

    q.pages_fetched = int(q.pages_fetched or 0) + max(0, int(pages_delta))
    q.last_run_at = _utcnow()
    if accepted_delta > 0:
        q.accepted_leads = int(q.accepted_leads or 0) + int(accepted_delta)
        q.pages_since_last_accept = 0
    else:
        q.pages_since_last_accept = int(q.pages_since_last_accept or 0) + max(0, int(pages_delta))

    if checkpoint_cursor is not None:
        q.checkpoint_cursor = checkpoint_cursor

    if q.pages_since_last_accept >= AUTO_PAUSE_ZERO_ACCEPT_PAGES and not q.is_paused:
        q.is_paused = True
        q.pause_reason = (
            f"Auto-paused after {q.pages_since_last_accept} pages without any accepted lead"
        )

    db.commit()
    db.refresh(q)
    return q


def record_suggested_domain(
    db: Session, product_id: int, url: str, *, accepted: bool = False
) -> SuggestedDomain | None:
    """Track useful new external web domains discovered via search and propose them
    to the user before ever adding them as permanent sources."""
    try:
        host = (urlparse(url).hostname or "").lower().strip()
        if host.startswith("www."):
            host = host[4:]
    except Exception:
        return None

    if not host or host in PLATFORM_IGNORED_HOSTS or any(
        host.endswith("." + p) for p in PLATFORM_IGNORED_HOSTS
    ):
        return None

    row = db.execute(
        select(SuggestedDomain).where(
            SuggestedDomain.product_id == product_id,
            SuggestedDomain.domain == host,
        )
    ).scalar_one_or_none()
    if row is None:
        row = SuggestedDomain(
            product_id=product_id,
            domain=host,
            sample_url=url[:1000],
            hits_count=1,
            accepted_count=1 if accepted else 0,
            status="suggested",
        )
        db.add(row)
    else:
        row.hits_count = int(row.hits_count or 0) + 1
        if accepted:
            row.accepted_count = int(row.accepted_count or 0) + 1
    db.commit()
    db.refresh(row)
    return row
