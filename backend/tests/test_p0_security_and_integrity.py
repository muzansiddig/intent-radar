"""Stage 1 & Stage 2 — P0 Security, Data Integrity, ML Isolation, and Scoring Robustness Tests.

Uses a dedicated temporary SQLite database per test run so production data is never touched.
"""

from __future__ import annotations

import csv
import io
import os
import socket
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents.qualification_agent import qualify_raw_signal
from app.database import Base
from app.models import ProductProfile, QualifiedLead, RawSignal, SignalAssessment
from app.routers import analytics, discovery, feedback, leads
from app.schemas import DiscoveryRunRequest, ManualSignalInput, SalesFeedbackCreate
from app.scoring.ml_propensity import train_propensity_model
from app.scoring.scoring_engine import score_buyer
from app.security import (
    UnsafeURLError,
    _build_pinned_url_and_headers,
    is_ip_public,
    neutralize_csv_cell,
    validate_public_http_url,
    validate_url_scheme_and_format,
)


def _days_ago(n: int) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=n)).isoformat()


@pytest.fixture()
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "p0_isolated.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = Session()
    product = ProductProfile(
        name="PulseCRM Pro",
        category="B2B CRM",
        description="Modern B2B CRM platform for growing sales teams.",
        problem_solved="Replaces slow legacy CRMs and spreadsheets to stop lead leakage.",
        target_industries=["SaaS", "Logistics", "Healthcare", "FinTech"],
        target_company_sizes=["20", "40", "50", "80"],
        target_roles=["VP of Sales", "Head of RevOps", "COO", "Sales Director"],
        competitors=["Salesforce", "HubSpot", "Zoho", "Pipedrive", "Veeva"],
        intent_keywords=["CRM", "B2B CRM", "sales pipeline", "CRM alternative"],
        negative_keywords=["university assignment", "job seeker"],
        high_priority_threshold=80.0,
        verify_threshold=60.0,
        recency_window_days=45,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    try:
        yield db, product
    finally:
        db.close()
        engine.dispose()


# =============================================================================
# 1. SSRF & DNS REBINDING PROTECTION
# =============================================================================
def test_p0_ssrf_blocks_private_loopback_link_local_multicast_reserved_and_rebinding(monkeypatch):
    blocked_ips = [
        "127.0.0.1",
        "127.0.1.1",
        "::1",
        "10.0.0.1",
        "172.16.0.5",
        "192.168.1.10",
        "169.254.169.254",
        "fe80::1",
        "224.0.0.1",
        "100.64.0.1",
        "0.0.0.0",
        "240.0.0.1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
    ]
    for ip in blocked_ips:
        assert is_ip_public(ip) is False, f"IP {ip} must be blocked"

    assert is_ip_public("93.184.216.34") is True

    blocked_urls = [
        "http://127.0.0.1:8000/health",
        "http://localhost:8000/api/products",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://db.local/admin",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "gopher://127.0.0.1:6379/_INFO",
        "http://user:pass@example.com/",
    ]
    for u in blocked_urls:
        with pytest.raises(UnsafeURLError):
            validate_public_http_url(u, resolve_dns=False)

    # DNS Rebinding simulation: hostname resolves to private IP 127.0.0.1
    def _fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    with pytest.raises(UnsafeURLError, match="SSRF blocked"):
        validate_public_http_url("https://rebind.attacker.example/page", resolve_dns=True)

    # Verify DNS pinning preserves Host header and TLS SNI
    pinned_url, req_headers, exts = _build_pinned_url_and_headers(
        "https://example.org/pricing", "93.184.216.34", {"User-Agent": "Bot"}
    )
    assert pinned_url == "https://93.184.216.34/pricing"
    assert req_headers["Host"] == "example.org"
    assert exts["sni_hostname"] == "example.org"


# =============================================================================
# 2. XSS URL SCHEMES & CSV FORMULA INJECTION
# =============================================================================
def test_p0_xss_urls_and_csv_formula_injection_blocked(isolated_db):
    db, product = isolated_db

    for bad_url in [
        "javascript:alert(document.cookie)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "file:///C:/Windows/win.ini",
    ]:
        with pytest.raises(ValidationError):
            ManualSignalInput(
                source_url=bad_url,
                raw_text="We are looking for an alternative to Salesforce for 30 seats.",
            )
        with pytest.raises(ValidationError):
            DiscoveryRunRequest(product_id=product.id, mode="crawl_urls", urls=[bad_url])

    # Script tag stripping in ingested text
    sanitized = ManualSignalInput(
        source_url="https://forum.example.org/t/1",
        source_title="Need CRM <script>alert(1)</script> now",
        raw_text="We need a CRM <script>fetch('http://evil')</script> for our 30 reps.",
    )
    assert "<script" not in sanitized.source_title.lower()
    assert "<script" not in sanitized.raw_text.lower()

    # CSV formula injection neutralization
    assert neutralize_csv_cell("=CMD|' /C calc'!A0").startswith("'")
    assert neutralize_csv_cell("+SUM(A1:A5)").startswith("'")
    assert neutralize_csv_cell("-2+3").startswith("'")
    assert neutralize_csv_cell("@HYPERLINK(...)").startswith("'")
    assert neutralize_csv_cell("Normal Corp LLC") == "Normal Corp LLC"

    # End-to-end CSV export check
    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="forum",
                    source_url="https://forum.example.org/t/csv-sec",
                    source_title="Looking for Salesforce alternative",
                    raw_text="We at =CMD|' /C calc'!A0 Corp are looking for an alternative to Salesforce.",
                    company_hint="=CMD|' /C calc'!A0 Corp",
                    published_at=_days_ago(1),
                )
            ],
        ),
        db=db,
    )
    csv_resp = leads.export_customer_outcomes_dataset(product_id=product.id, format="csv", db=db)
    inner_iter = csv_resp.body_iterator.ag_frame.f_locals.get("iterator")
    csv_text = "".join(ch if isinstance(ch, str) else ch.decode("utf-8") for ch in inner_iter)
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert rows[0]["entity"].startswith("'=CMD|")


# =============================================================================
# 3. ENTITY RESOLUTION — NO SHARED-PORTAL COLLISIONS (GREENHOUSE / LEVER / ETC.)
# =============================================================================
def test_p0_entity_resolution_no_greenhouse_domain_collision(isolated_db):
    db, product = isolated_db

    # Two completely unrelated companies hosted on boards.greenhouse.io
    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="greenhouse",
                    source_url="https://boards.greenhouse.io/novatech/jobs/101",
                    source_title="Senior RevOps Manager",
                    raw_text="NovaTech Systems is hiring a Senior RevOps Manager to manage CRM pipeline and Salesforce.",
                    company_hint="NovaTech Systems",
                    published_at=_days_ago(2),
                ),
                ManualSignalInput(
                    source_type="greenhouse",
                    source_url="https://boards.greenhouse.io/velox/jobs/202",
                    source_title="Head of Sales Operations",
                    raw_text="Velox Robotics is hiring a Head of Sales Operations to run our B2B CRM and HubSpot stack.",
                    company_hint="Velox Robotics",
                    published_at=_days_ago(2),
                ),
            ],
        ),
        db=db,
    )
    all_leads = leads.list_leads(product_id=product.id, sort_by="priority_score", db=db)
    entities = {l.entity for l in all_leads}
    assert "NovaTech Systems" in entities
    assert "Velox Robotics" in entities
    assert len(all_leads) == 2
    for l in all_leads:
        assert l.entity_domain != "boards.greenhouse.io"
        assert l.priority_tier != "high_priority"  # Single hiring signal never high_priority!

    # Same company across 3 different sources MUST merge to signal_count == 3
    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="greenhouse",
                    source_url="https://boards.greenhouse.io/tribridge/jobs/301",
                    source_title="RevOps Manager",
                    raw_text="TriBridge Logistics is hiring a RevOps Manager to overhaul our CRM and Salesforce pipeline.",
                    company_hint="TriBridge Logistics Inc",
                    published_at=_days_ago(5),
                ),
                ManualSignalInput(
                    source_type="reddit",
                    source_url="https://reddit.com/r/sales/comments/tb02",
                    source_title="Migrating off Salesforce",
                    raw_text="Head of RevOps at TriBridge Logistics LLC. We are switching away from Salesforce due to renewal hikes.",
                    company_hint="TriBridge Logistics LLC",
                    published_at=_days_ago(2),
                ),
                ManualSignalInput(
                    source_type="hackernews",
                    source_url="https://news.ycombinator.com/item?id=tb03",
                    source_title="Comparing pricing for B2B CRM alternatives",
                    raw_text="At TriBridge Logistics we are comparing pricing tiers and requesting quotes for 55 seats this month.",
                    company_hint="TriBridge Logistics",
                    published_at=_days_ago(1),
                ),
            ],
        ),
        db=db,
    )
    tb = next(
        l for l in leads.list_leads(product_id=product.id, sort_by="priority_score", db=db)
        if "TriBridge" in l.entity
    )
    assert tb.signal_count == 3
    assert tb.priority_tier == "high_priority"


# =============================================================================
# 4. LIVE FALSE-POSITIVE REGRESSIONS (SEC / GREENHOUSE AE / HN BUILDER / GITHUB BOT)
# =============================================================================
def test_p0_false_positive_rules_for_sec_greenhouse_hn_and_github(isolated_db):
    db, product = isolated_db

    false_positive_cases = [
        # Real SEC self-filing by Salesforce (ticker CRM)
        RawSignal(
            id=1, run_id=1, product_id=product.id, source_type="sec_edgar",
            source_url="https://www.sec.gov/Archives/edgar/data/1108524/000110852426000258/",
            source_title="SEC Form 8-K: Salesforce, Inc. (CRM)",
            raw_text="Salesforce, Inc. (CRM) Form 8-K filed 2026-12-02.",
            company_hint="Salesforce, Inc. (CRM)",
            published_at=datetime.now(timezone.utc) - timedelta(days=5),
            engagement_count=0, content_hash="fp1",
        ),
        # Real Stripe Account Executive sales rep job ad (not a CRM buyer!)
        RawSignal(
            id=2, run_id=1, product_id=product.id, source_type="greenhouse",
            source_url="https://stripe.com/jobs/search?gh_jid=8215824",
            source_title="Account Executive - Bridge",
            raw_text="Stripe is hiring an Account Executive to close enterprise deals and update Salesforce CRM.",
            company_hint="Stripe",
            published_at=datetime.now(timezone.utc) - timedelta(days=3),
            engagement_count=0, content_hash="fp2",
        ),
        # Real HN open-source builder ("build alternatives to...")
        RawSignal(
            id=3, run_id=1, product_id=product.id, source_type="hackernews",
            source_url="https://news.ycombinator.com/item?id=50342041",
            source_title="Ask HN: Who is hiring?",
            raw_text="We rallied a massive community to build MIT/Apache-licensed alternatives to Salesforce and Adobe.",
            author_hint="possibilistic",
            published_at=datetime.now(timezone.utc) - timedelta(days=5),
            engagement_count=10, content_hash="fp3",
        ),
        # Real GitHub vendor awesome-list self-submission
        RawSignal(
            id=4, run_id=1, product_id=product.id, source_type="github",
            source_url="https://github.com/Anil-matcha/awesome-open-source-saas-alternatives/issues/6",
            source_title="Add Gravity as an alternative to HubSpot",
            raw_text="Add Gravity as an alternative to HubSpot. Paid SaaS app being replaced: HubSpot.",
            author_hint="yodu-ai",
            published_at=datetime.now(timezone.utc) - timedelta(days=1),
            engagement_count=0, content_hash="fp4",
        ),
        # Real GitHub automated bot issue
        RawSignal(
            id=5, run_id=1, product_id=product.id, source_type="github",
            source_url="https://github.com/org/repo/issues/99",
            source_title="Automated dependency CRM report",
            raw_text="We need a new CRM workflow check.",
            author_hint="github-actions[bot]",
            published_at=datetime.now(timezone.utc) - timedelta(days=1),
            engagement_count=0, content_hash="fp5",
        ),
    ]

    for raw in false_positive_cases:
        assess = qualify_raw_signal(raw, product)
        assert assess["verification_status"] != "verified", (
            f"False positive leaked through for {raw.source_type}: {assess}"
        )


# =============================================================================
# 5. ML & ANALYTICS DATA ISOLATION FROM BENCHMARK_100
# =============================================================================
def test_p0_benchmark_data_completely_isolated_from_production_ml_and_analytics(isolated_db):
    db, product = isolated_db

    # Run synthetic 100-signal benchmark
    bench_run = discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="benchmark_100",
            max_pages=100,
            max_cost_usd=2.0,
        ),
        db=db,
    )
    assert bench_run.raw_signals_found == 100

    # Production analytics (default include_benchmark=False) MUST show 0 live signals/leads
    prod_summary = analytics.analytics_summary(product_id=product.id, db=db)
    assert prod_summary.total_raw_signals == 0
    assert prod_summary.total_qualified_leads == 0
    assert prod_summary.precision_at_5 is None

    # Production ML trainer MUST REJECT training when only benchmark_100 records exist
    with pytest.raises(ValueError, match="REAL non-benchmark"):
        train_propensity_model(db, product_id=product.id)

    # Even if someone logs feedback on benchmark leads, they remain excluded from production ML
    bench_leads = leads.list_leads(product_id=product.id, sort_by="priority_score", db=db)
    for l in bench_leads[:4]:
        feedback.record_sales_feedback(l.id, SalesFeedbackCreate(outcome="purchased"), db=db)
    for l in bench_leads[-4:]:
        feedback.record_sales_feedback(l.id, SalesFeedbackCreate(outcome="not_qualified"), db=db)
    with pytest.raises(ValueError, match="REAL non-benchmark"):
        train_propensity_model(db, product_id=product.id)


# =============================================================================
# 6. DUPLICATE SIGNAL NON-INFLATION
# =============================================================================
def test_p0_duplicate_repost_different_url_cannot_inflate_scores(isolated_db):
    db, product = isolated_db

    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="reddit",
                    source_url="https://reddit.com/r/sales/comments/orig_1",
                    source_title="Looking for CRM recommendation for our 30-person team",
                    raw_text="At Meridian Tech Corp we need a recommendation for a B2B CRM for our 30-person sales team.",
                    company_hint="Meridian Tech Corp",
                    published_at=_days_ago(2),
                )
            ],
        ),
        db=db,
    )
    before = next(
        l for l in leads.list_leads(product_id=product.id, sort_by="priority_score", db=db)
        if l.entity == "Meridian Tech Corp"
    )
    snap = (before.intent_score, before.priority_score, before.signal_count)

    # Identical repost on a DIFFERENT URL
    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="reddit",
                    source_url="https://reddit.com/r/CRM/comments/repost_999",
                    source_title="Looking for CRM recommendation for our 30-person team",
                    raw_text="At Meridian Tech Corp we need a recommendation for a B2B CRM for our 30-person sales team.",
                    company_hint="Meridian Tech Corp",
                    published_at=_days_ago(2),
                )
            ],
        ),
        db=db,
    )
    after_repost = db.get(QualifiedLead, before.id)
    assert (after_repost.intent_score, after_repost.priority_score, after_repost.signal_count) == snap

    # Genuinely independent second event DOES merge & increase signal_count
    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="hackernews",
                    source_url="https://news.ycombinator.com/item?id=indep_2",
                    source_title="Migrating away from Salesforce at Meridian Tech Corp",
                    raw_text="VP of Sales at Meridian Tech Corp — contract expires next month, we are switching away from Salesforce.",
                    company_hint="Meridian Tech Corp",
                    published_at=_days_ago(1),
                )
            ],
        ),
        db=db,
    )
    after_independent = db.get(QualifiedLead, before.id)
    assert after_independent.signal_count == 2
    assert after_independent.intent_score > snap[0]


# =============================================================================
# 7. SCORING ROBUSTNESS (NULL / ZERO / NEGATIVE / MALFORMED) & OUTCOMES LIFECYCLE
# =============================================================================
def test_p0_scoring_handles_null_zero_negative_and_malformed_values_and_purchase_date(isolated_db):
    db, product = isolated_db

    malformed_assessments = [
        SignalAssessment(
            raw_signal_id=1,
            entity_name="EdgeCase Co",
            entity_type="company",
            signal_summary="Edge test",
            intent_type="recommendation_request",
            content_category="genuine_buyer",
            evidence_quote="We need a CRM recommendation.",
            evidence_verified=False,  # unverified evidence should penalize score
            evidence_url="https://example.org/edge",
            evidence_date="",
            recency_days=None,
            is_recent=True,
            verification_status="verified",
            extracted_signals={
                "engagement_count": None,
                "readiness_hits_count": "not-a-number",
                "detected_intents": None,
                "competitor_hits": [],
            },
        ),
        SignalAssessment(
            raw_signal_id=2,
            entity_name="Negative Co",
            entity_type="company",
            signal_summary="Negative engagement test",
            intent_type="commercial_interest",
            content_category="genuine_buyer",
            evidence_quote="Evaluating CRM tools.",
            evidence_verified=True,
            evidence_url="https://example.org/neg",
            evidence_date="",
            recency_days=-5,
            is_recent=True,
            verification_status="verified",
            extracted_signals={
                "engagement_count": -42,
                "readiness_hits_count": -3,
            },
        ),
    ]
    for a in malformed_assessments:
        res = score_buyer([a], product)
        assert 0.0 <= res["intent_score"] <= 100.0
        assert 0.0 <= res["fit_score"] <= 100.0
        assert 0.0 <= res["purchase_probability"] <= 1.0
        assert res["intent_breakdown"]["is_calibrated_ml"] is False

    # Same-session purchase_date & analytics response/demo rate verification
    discovery.trigger_discovery_run(
        DiscoveryRunRequest(
            product_id=product.id,
            mode="manual_batch",
            manual_signals=[
                ManualSignalInput(
                    source_type="reddit",
                    source_url="https://reddit.com/r/sales/comments/lifecycle_1",
                    source_title="Looking for Salesforce alternative",
                    raw_text="At Lifecycle Corp we are actively looking for an alternative to Salesforce for 40 seats.",
                    company_hint="Lifecycle Corp",
                    published_at=_days_ago(1),
                )
            ],
        ),
        db=db,
    )
    lc = next(
        l for l in leads.list_leads(product_id=product.id, sort_by="priority_score", db=db)
        if l.entity == "Lifecycle Corp"
    )
    for out in ("contacted", "responded", "requested_demo", "purchased"):
        feedback.record_sales_feedback(lc.id, SalesFeedbackCreate(outcome=out), db=db)

    outcomes = leads.export_customer_outcomes_dataset(product_id=product.id, format="json", db=db)
    lc_row = next(r for r in outcomes if r["lead_id"] == lc.id)
    assert lc_row["purchased"] == "Yes"
    assert lc_row["purchase_date"] != "", "purchase_date must be populated even in same session"

    summary = analytics.analytics_summary(product_id=product.id, db=db)
    assert summary.lead_response_rate == 1.0
    assert summary.demo_request_rate == 1.0
    assert summary.conversion_rate == 1.0
