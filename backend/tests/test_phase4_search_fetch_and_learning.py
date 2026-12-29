"""Phase 4 Acceptance Tests:
- Multilingual query generation (4 types x EN + MSA + Egyptian + Gulf + Sudanese)
- Domain blocklist (linkedin.com, reddit.com, facebook.com NEVER fetched)
- Trafilatura first -> Crawl4AI ONLY on JS failure (SSRF enforced on every URL & redirect)
- SearchProviderChain isolates SearXNG failure and falls back cleanly
- Thompson Sampling Beta(1+correct, 1+wrong) updated ONLY by user feedback, ~20% exploration,
  auto-pause after 30 pages with 0 accepted leads, checkpoint does NOT advance on failure
- Suggested domains proposed to user before permanent addition
- Two consecutive discovery runs produce ZERO duplicates on the second run
"""

from __future__ import annotations

import asyncio
import random
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.agents.crawlers as crawlers
from app.agents.state import CandidateDocument
from app.database import Base
from app.models import ProductProfile, RawSignal, SearchQuery, SuggestedDomain
from app.routers import discovery, feedback
from app.schemas import DiscoveryRunRequest, ManualSignalInput, SalesFeedbackCreate
from app.search.providers import (
    SearchHit,
    SearchProvider,
    SearchProviderChain,
    SearchProviderResult,
)
from app.search.query_learner import (
    generate_product_queries,
    record_query_execution_progress,
    record_suggested_domain,
    record_user_feedback_on_query,
    select_queries_thompson_sampling,
    sync_product_queries,
)


def _isolated_db(tmp_path: Path):
    db_file = tmp_path / "phase4.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = Session()
    prod = ProductProfile(
        name="PulseCRM Pro",
        category="B2B CRM",
        description="Modern B2B CRM platform for 15-200 person sales teams.",
        problem_solved="Stops lead leakage and replaces slow legacy CRMs.",
        competitors=["HubSpot", "Zoho", "Salesforce"],
        intent_keywords=["CRM", "sales pipeline"],
        target_company_sizes=["15-50", "30"],
        target_roles=["VP of Sales"],
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)
    return engine, db, prod


def test_phase4_multilingual_query_generation_4_types_and_dialects(tmp_path: Path):
    engine, db, prod = _isolated_db(tmp_path)
    try:
        generated = generate_product_queries(prod)
        types = {qt for _, qt, _ in generated}
        langs = {lg for _, _, lg in generated}

        assert types == {"alternative", "complaint", "recommendation", "tender"}
        assert {"en", "ar_msa", "ar_eg", "ar_gulf", "ar_sd"}.issubset(langs)

        texts = " | ".join(q for q, _, _ in generated)
        assert "عايزين بديل" in texts
        assert "نبغى بديل" in texts
        assert "دايرين بديل" in texts
        assert "زوهو" in texts
        assert "مناقصة" in texts

        rows = sync_product_queries(db, prod)
        assert len(rows) == len(generated)
        # Re-syncing must be idempotent (zero duplicates)
        rows_again = sync_product_queries(db, prod)
        assert len(rows_again) == len(rows)
    finally:
        db.close()
        engine.dispose()


def test_phase4_domain_blocklist_and_trafilatura_before_crawl4ai(monkeypatch):
    # 1. Domain blocklist strictly refuses linkedin, reddit, facebook & subdomains
    for blocked in (
        "https://www.linkedin.com/posts/someone-crm",
        "https://linkedin.com/in/buyer",
        "https://www.reddit.com/r/sales/comments/abc",
        "https://old.reddit.com/r/CRM/comments/xyz",
        "https://m.facebook.com/groups/saas/123",
    ):
        assert crawlers.is_domain_blocked(blocked) is True
        assert asyncio.run(crawlers.crawl_single_url(blocked)) is None

    assert crawlers.is_domain_blocked("https://community.example.org/t/crm-switch") is False

    # 2. Normal HTML page -> Trafilatura extracts text, Crawl4AI is NOT called!
    crawl4ai_calls = []

    async def _fake_robots(_url):
        return True

    async def _fake_wait(_url):
        return None

    async def _fake_http_normal(url, **_kwargs):
        html = (
            "<html><head><title>HubSpot Alternative Thread</title></head>"
            "<body><article><p>We need a HubSpot alternative for 30 users this quarter because renewal "
            "pricing doubled on our sales team and reporting is too slow for daily pipeline reviews.</p></article></body></html>"
        ).encode("utf-8")
        return 200, url, {"content-type": "text/html"}, html

    async def _fake_crawl4ai(url):
        crawl4ai_calls.append(url)
        return CandidateDocument(
            source_type="web_crawl",
            source_url=url,
            source_title="JS Page",
            raw_text="<html>js</html>",
            clean_text="We need a HubSpot alternative for 30 users this quarter rendered via JS.",
            published_at=None,
            crawler_engine="crawl4ai",
            engagement_count=0,
        )

    monkeypatch.setattr(crawlers, "validate_public_http_url", lambda u, resolve_dns=True: (u, ["93.184.216.34"]))
    monkeypatch.setattr(crawlers, "_is_allowed_by_robots", _fake_robots)
    monkeypatch.setattr(crawlers._DOMAIN_RATE_LIMITER, "wait", _fake_wait)
    monkeypatch.setattr(crawlers, "safe_async_http_get", _fake_http_normal)
    monkeypatch.setattr(crawlers, "fetch_url_with_crawl4ai", _fake_crawl4ai)

    doc_normal = asyncio.run(crawlers.crawl_single_url("https://forum.example.org/t/1"))
    assert doc_normal is not None
    assert doc_normal["crawler_engine"] in ("trafilatura", "httpx")
    assert "HubSpot alternative" in (doc_normal["clean_text"] or "")
    assert crawl4ai_calls == []  # Crawl4AI was NOT invoked for normal HTML!

    # 3. JS-only SPA shell -> Trafilatura fails -> Crawl4AI fallback IS invoked!
    async def _fake_http_js_shell(url, **_kwargs):
        html = b'<html><head><title>App</title></head><body><div id="root"></div><noscript>Please enable JavaScript</noscript></body></html>'
        return 200, url, {"content-type": "text/html"}, html

    monkeypatch.setattr(crawlers, "safe_async_http_get", _fake_http_js_shell)
    doc_js = asyncio.run(crawlers.crawl_single_url("https://spa.example.org/thread/2"))
    assert doc_js is not None
    assert doc_js["crawler_engine"] == "crawl4ai"
    assert crawl4ai_calls == ["https://spa.example.org/thread/2"]


def test_phase4_search_provider_failure_isolation_and_fallback():
    class _BrokenPrimary(SearchProvider):
        name = "searxng"

        async def search(self, query: str, max_results: int = 10) -> SearchProviderResult:
            return SearchProviderResult(provider_name=self.name, ok=False, error="Connection refused")

    class _WorkingFallback(SearchProvider):
        name = "official_web_search"

        async def search(self, query: str, max_results: int = 10) -> SearchProviderResult:
            return SearchProviderResult(
                provider_name=self.name,
                ok=True,
                hits=[SearchHit(title="CRM switch", url="https://forum.example.org/crm-1", source="official_web_search")],
            )

    chain = SearchProviderChain(primary=_BrokenPrimary(), fallback=_WorkingFallback())
    hits, trace = asyncio.run(chain.search("HubSpot alternative", max_results=5))
    assert len(hits) == 1
    assert hits[0].url == "https://forum.example.org/crm-1"
    assert trace[0]["provider"] == "searxng" and trace[0]["ok"] is False
    assert trace[1]["provider"] == "official_web_search" and trace[1]["ok"] is True


def test_phase4_thompson_sampling_autopause_checkpoint_and_zero_duplicates_across_two_runs(tmp_path: Path):
    engine, db, prod = _isolated_db(tmp_path)
    try:
        queries = sync_product_queries(db, prod)
        q_good, q_bad, q_untested = queries[0], queries[1], queries[2]

        # Simulate tested history: q_good has high user approval; q_bad has high user rejections
        record_query_execution_progress(db, q_good.id, pages_delta=5, accepted_delta=3, checkpoint_cursor="p5")
        record_query_execution_progress(db, q_bad.id, pages_delta=5, accepted_delta=0, checkpoint_cursor="p5")
        for _ in range(8):
            record_user_feedback_on_query(db, q_good.id, is_correct=True)
            record_user_feedback_on_query(db, q_bad.id, is_correct=False)

        # Checkpoint MUST NOT advance when commit_succeeded=False
        record_query_execution_progress(
            db, q_good.id, pages_delta=10, accepted_delta=0, checkpoint_cursor="p15", commit_succeeded=False
        )
        db.refresh(q_good)
        assert q_good.checkpoint_cursor == "p5"

        # Auto-pause after 30 pages without any accepted lead
        record_query_execution_progress(db, q_bad.id, pages_delta=25, accepted_delta=0, checkpoint_cursor="p30")
        db.refresh(q_bad)
        assert q_bad.is_paused is True
        assert "30" in (q_bad.pause_reason or "")

        # Thompson sampling excludes paused queries and includes ~20% untested exploration
        selected = select_queries_thompson_sampling(db, prod.id, k=5, explore_ratio=0.20, rng=random.Random(42))
        selected_ids = [q.id for q in selected]
        assert q_bad.id not in selected_ids
        assert q_good.id in selected_ids
        assert any(q.pages_fetched == 0 for q in selected)

        # Suggested domain tracking (ignores built-in platforms, tracks useful new domains)
        assert record_suggested_domain(db, prod.id, "https://news.ycombinator.com/item?id=1", accepted=True) is None
        dom = record_suggested_domain(db, prod.id, "https://saas-founders.dev/t/12", accepted=True)
        assert dom is not None
        assert dom.domain == "saas-founders.dev"
        assert dom.status == "suggested"
        assert dom.accepted_count == 1

        # Two consecutive discovery runs with the same items -> ZERO duplicates created on run 2!
        batch = [
            ManualSignalInput(
                source_type="hackernews",
                source_url="https://news.ycombinator.com/item?id=44001&utm_source=test",
                source_title="Need HubSpot alternative",
                raw_text="VP of Sales at TwinRun Corp. We need a HubSpot alternative for 30 users this quarter.",
                company_hint="TwinRun Corp",
            )
        ]
        run1 = discovery.trigger_discovery_run(
            DiscoveryRunRequest(product_id=prod.id, mode="manual_batch", manual_signals=batch),
            db=db,
        )
        assert run1.raw_signals_found == 1
        assert run1.verified_signals == 1

        # Second run with same URL (without UTM param) MUST deduplicate cleanly -> 0 new raw signals!
        batch_run2 = [
            ManualSignalInput(
                source_type="hackernews",
                source_url="https://news.ycombinator.com/item?id=44001",
                source_title="Need HubSpot alternative",
                raw_text="VP of Sales at TwinRun Corp. We need a HubSpot alternative for 30 users this quarter.",
                company_hint="TwinRun Corp",
            )
        ]
        run2 = discovery.trigger_discovery_run(
            DiscoveryRunRequest(product_id=prod.id, mode="manual_batch", manual_signals=batch_run2),
            db=db,
        )
        assert run2.raw_signals_found == 0
        assert run2.verified_signals == 0
    finally:
        db.close()
        engine.dispose()


def test_phase4_end_to_end_live_apis_thompson_searxng_full_page_and_dedup(tmp_path: Path, monkeypatch):
    """End-to-end integration: execute_discovery_pipeline(mode='live_apis', sources=['searxng'])
    selects queries via Thompson Sampling, skips blocked domains, fetches FULL PAGE via
    crawl_single_url (not snippets), stores raw_text + clean_text separately, advances
    checkpoint after commit, records suggested_domains, and deduplicates 100% on run #2."""
    import app.agents.research_agent as ra

    engine, db, prod = _isolated_db(tmp_path)
    try:
        crawled_urls: list[str] = []

        async def _fake_chain_search(self, query: str, max_results: int = 10):
            return (
                [
                    SearchHit(
                        title="Blocked LinkedIn post",
                        url="https://www.linkedin.com/posts/someone-crm-1",
                        snippet="short snippet",
                        source="searxng",
                        source_id="sx:blocked",
                    ),
                    SearchHit(
                        title="Need HubSpot alternative",
                        url="https://community.saas-buyers.dev/t/crm-switch-101",
                        snippet="tiny snippet only",
                        source="searxng",
                        source_id="sx:valid101",
                        published_at="2026-12-28",
                    ),
                ],
                [{"provider": "searxng", "ok": True, "hits": 2, "error": None}],
            )

        async def _fake_crawl_single_url(url: str, use_browser_fallback: bool = True):
            crawled_urls.append(url)
            return CandidateDocument(
                source_type="web_crawl",
                source_url=url,
                source_title="Need HubSpot alternative",
                raw_text="<html><body><p>VP of Sales at Atlas Freight. We need a HubSpot alternative for 30 users this quarter.</p></body></html>",
                clean_text="VP of Sales at Atlas Freight. We need a HubSpot alternative for 30 users this quarter.",
                published_at="2026-12-28",
                crawler_engine="trafilatura",
                engagement_count=0,
            )

        monkeypatch.setattr(ra.SearchProviderChain, "search", _fake_chain_search)
        monkeypatch.setattr(ra, "crawl_single_url", _fake_crawl_single_url)

        run1 = discovery.trigger_discovery_run(
            DiscoveryRunRequest(
                product_id=prod.id,
                mode="live_apis",
                sources=["searxng"],
                max_pages=6,
            ),
            db=db,
        )
        # Blocked LinkedIn URL MUST never be passed to crawl_single_url
        assert all("linkedin.com" not in u for u in crawled_urls)
        assert "https://community.saas-buyers.dev/t/crm-switch-101" in crawled_urls

        assert run1.raw_signals_found == 1
        assert run1.verified_signals == 1

        raw = db.execute(select(RawSignal).where(RawSignal.run_id == run1.id)).scalar_one()
        assert raw.query_id is not None
        assert "<html>" in raw.raw_text
        assert raw.clean_text and "<html>" not in raw.clean_text
        assert raw.stage == "lead"

        # Checkpoint advanced ONLY after commit
        used_q = db.get(SearchQuery, raw.query_id)
        assert used_q is not None
        assert used_q.pages_fetched >= 1
        assert used_q.accepted_leads >= 1
        assert used_q.checkpoint_cursor == f"run:{run1.id}"

        # New external domain was recorded as suggested for user review
        dom = db.execute(
            select(SuggestedDomain).where(
                SuggestedDomain.product_id == prod.id,
                SuggestedDomain.domain == "community.saas-buyers.dev",
            )
        ).scalar_one_or_none()
        assert dom is not None
        assert dom.status == "suggested"
        assert dom.accepted_count == 1

        # Second run against same search hits -> ZERO duplicates stored!
        run2 = discovery.trigger_discovery_run(
            DiscoveryRunRequest(
                product_id=prod.id,
                mode="live_apis",
                sources=["searxng"],
                max_pages=6,
            ),
            db=db,
        )
        assert run2.raw_signals_found == 0
        assert run2.verified_signals == 0
    finally:
        db.close()
        engine.dispose()


def test_phase4_searxng_provider_sends_time_range_month_by_default(monkeypatch):
    import httpx
    from app.search.providers import SearXNGSearchProvider

    captured_params: dict = {}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"results": [{"title": "Need CRM", "url": "https://community.example.dev/t/1", "content": "hi"}]}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            captured_params.update(params or {})
            return _FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    prov = SearXNGSearchProvider(base_url="http://127.0.0.1:8888")
    res = asyncio.run(prov.search('"HubSpot alternative" "we need" -blog', max_results=5))
    assert res.ok is True
    assert captured_params.get("time_range") == "month"
    assert captured_params.get("format") == "json"
