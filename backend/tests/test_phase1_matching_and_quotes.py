"""Phase 1 Unit Tests:
- Word-boundary competitor & role matching + disambiguation for ambiguous names ('Close')
- Strict unit-adjacent company size extraction (no false matches on years/prices/percentages)
- Arabic competitor aliases (Zoho = زوهو) and Arabic dialects (عايزين، محتاجين، نبغى)
- Strict verbatim quote verification after whitespace normalization (NO fuzzy matching)
- benchmark_100 evaluates all 100 signals by default
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.qualification_agent import (
    extract_company_sizes,
    match_competitor,
    match_term_word_boundary,
    qualify_raw_signal,
    verify_quote_in_source,
)
from app.models import ProductProfile, RawSignal
from app.schemas import DiscoveryRunRequest


def _make_product() -> ProductProfile:
    return ProductProfile(
        id=1,
        name="PulseCRM Pro",
        category="B2B CRM",
        description="Modern B2B CRM platform for growing 15-200 person sales teams.",
        problem_solved="Replaces slow legacy CRMs and broken spreadsheets.",
        target_industries=["SaaS", "Logistics", "FinTech", "تقنية"],
        target_company_sizes=["15-50", "50-200", "20", "30", "50", "80"],
        target_roles=["VP of Sales", "Head of RevOps", "CTO", "COO", "Founder", "Sales Director"],
        competitors=["Salesforce", "HubSpot", "Zoho", "Pipedrive", "Dynamics 365", "Monday CRM", "Close"],
        intent_keywords=["CRM", "B2B CRM", "sales pipeline", "CRM alternative", "إدارة عملاء"],
        negative_keywords=["university assignment", "job seeker"],
        high_priority_threshold=80.0,
        verify_threshold=60.0,
        recency_window_days=45,
    )


def test_word_boundary_roles_and_ambiguous_competitors():
    # CTO must NOT match inside "director"
    assert match_term_word_boundary("CTO", "Sales Director looking at tools") is False
    assert match_term_word_boundary("CTO", "Operations director of logistics") is False
    assert match_term_word_boundary("CTO", "CTO at Kestrel FinTech Labs") is True
    assert match_term_word_boundary("CTO", "As a CTO, we need a CRM") is True

    # "Close" must NOT match ordinary English uses
    assert match_competitor("Close", "Can anyone recommend a pizza place close to our office?") is False
    assert match_competitor("Close", "We built this tool to help sales teams close faster.") is False
    assert match_competitor("Close", "Request for proposal closes next month.") is False
    assert match_competitor("Close", "Hiring an AE to close enterprise deals.") is False

    # "Close" MUST match explicit CRM / product context
    assert match_competitor("Close", "Evaluating Salesforce and Close CRM in a 2-week POC.") is True
    assert match_competitor("Close", "Running a proof of concept with Close and Salesforce.") is True
    assert match_competitor("Close", "We are looking for an alternative to Close for 30 reps.") is True
    assert match_competitor("Close", "Migrating away from Close.com this quarter.") is True


def test_company_size_extraction_requires_adjacent_unit_words():
    target_sizes = ["15-50", "50-200", "20", "30", "50", "80"]

    # Must NOT match years, prices, percentages, or bare numbers
    assert extract_company_sizes("Top 20 CRM tips in 2026 with 50% discount for $30/mo", target_sizes) == []
    assert extract_company_sizes("Version 30.2 released on 2026-05-20", target_sizes) == []

    # MUST match adjacent English & Arabic headcount/seat units
    hits_en = extract_company_sizes("We need a HubSpot alternative for 30 users this quarter.", target_sizes)
    assert "30" in hits_en and "15-50" in hits_en

    hits_seats = extract_company_sizes("Looking for 45 seats for our sales team.", target_sizes)
    assert "15-50" in hits_seats

    hits_ar = extract_company_sizes("فريق مبيعات من 30 موظف يبحث عن نظام CRM", target_sizes)
    assert "30" in hits_ar and "15-50" in hits_ar

    hits_ar_users = extract_company_sizes("نحتاج عرض سعر لـ 80 مستخدم", target_sizes)
    assert "80" in hits_ar_users and "50-200" in hits_ar_users


def test_arabic_competitor_aliases_and_dialects():
    product = _make_product()

    # Arabic competitor aliases + proclitics
    assert match_competitor("Zoho", "عايزين بديل لزوهو عشان غالي علينا") is True
    assert match_competitor("Zoho", "نبحث عن بديل لـ زوهو") is True
    assert match_competitor("HubSpot", "محتاجين بديل لهبسبوت") is True
    assert match_competitor("Salesforce", "نبغى ننتقل من سيلزفورس") is True
    assert match_competitor("Pipedrive", "جربنا بايب درايف وكان بطيء") is True

    # Dialectal Arabic buyer post qualifies cleanly
    raw_ar = RawSignal(
        id=101,
        run_id=1,
        product_id=1,
        source_type="forum",
        source_url="https://forum.example.org/t/ar-zoho-1",
        source_title="عايزين بديل لزوهو عشان غالي علينا",
        raw_text="عايزين بديل لزوهو عشان غالي علينا، فريقنا 25 موظف ومحتاجين نظام أسهل.",
        published_at=datetime.now(timezone.utc) - timedelta(days=1),
        engagement_count=5,
        content_hash="ar1",
    )
    assess = qualify_raw_signal(raw_ar, product)
    assert "Zoho" in assess["extracted_signals"]["competitor_hits"]
    assert "switching_intent" in assess["extracted_signals"]["detected_intents"]
    assert assess["extracted_signals"]["first_person_buyer"] is True
    assert assess["extracted_signals"]["size_hits"] != []
    assert assess["evidence_verified"] is True

    # Pizza place close to office must NOT match Close or CTO
    raw_pizza = RawSignal(
        id=102,
        run_id=1,
        product_id=1,
        source_type="hackernews",
        source_url="https://news.ycombinator.com/item?id=999999",
        source_title="Pizza recommendation",
        raw_text="Can anyone recommend a pizza place close to our office?",
        published_at=datetime.now(timezone.utc) - timedelta(days=1),
        engagement_count=2,
        content_hash="pizza1",
    )
    assess_pizza = qualify_raw_signal(raw_pizza, product)
    assert assess_pizza["extracted_signals"]["competitor_hits"] == []
    assert assess_pizza["extracted_signals"]["keyword_hits"] == []
    assert assess_pizza["verification_status"] != "verified"


def test_strict_verbatim_quote_verification_no_fuzzy_matching():
    source = "We need a HubSpot   alternative\nfor 30 users this quarter."

    # Exact substring after whitespace normalization -> True
    assert verify_quote_in_source("We need a HubSpot alternative for 30 users this quarter.", source) is True
    assert verify_quote_in_source("HubSpot alternative for 30 users", source) is True

    # Minor paraphrase or typo that fuzzy matching (>=88%) used to accept -> MUST be False!
    assert verify_quote_in_source("We need a HubSpot alternative for 35 users this quarter.", source) is False
    assert verify_quote_in_source("We need a HubSpot alternatives for 30 users this quarter.", source) is False
    assert verify_quote_in_source("We want a HubSpot alternative for 30 users this quarter.", source) is False
    assert verify_quote_in_source("", source) is False


def test_benchmark_100_default_evaluates_all_100():
    req = DiscoveryRunRequest(product_id=1, mode="benchmark_100")
    assert req.max_pages == 100

    req_live = DiscoveryRunRequest(product_id=1, mode="live_apis")
    assert req_live.max_pages == 20

    req_explicit = DiscoveryRunRequest(product_id=1, mode="benchmark_100", max_pages=5)
    assert req_explicit.max_pages == 5


def test_qualification_prefers_clean_text_over_raw_html():
    product = _make_product()
    raw_html_signal = RawSignal(
        id=103,
        run_id=1,
        product_id=1,
        source_type="web_crawl",
        source_url="https://acme-forum.example/thread/99",
        source_title="Need HubSpot alternative",
        raw_text="<html><body><nav>Home Pricing</nav><p>We need a HubSpot alternative for 30 users this quarter.</p></body></html>",
        clean_text="We need a HubSpot alternative for 30 users this quarter.",
        published_at=datetime.now(timezone.utc) - timedelta(days=1),
        engagement_count=0,
        content_hash="clean_html_1",
    )
    assess = qualify_raw_signal(raw_html_signal, product)
    assert assess["verification_status"] == "verified"
    assert assess["evidence_verified"] is True
    assert "<nav>" not in assess["evidence_quote"]
    assert "HubSpot alternative" in assess["evidence_quote"]


def test_editorial_seo_blog_listicles_rejected_while_forums_pass():
    product = _make_product()

    # Real-world False Positive #98 (Arabic vendor comparison blog)
    fp98 = RawSignal(
        id=98,
        run_id=1,
        product_id=1,
        source_type="searxng",
        source_url="https://blog.salesflare.com/ar/best-b2b-crm",
        source_title="أفضل 8 برامج CRM للشركات B2B + مقارنة الميزات [2026]",
        raw_text="أنت ضمن فريق مبيعات B2B صغير أو متوسط وتكره الأعمال الإدارية في CRM",
        published_at=None,
        engagement_count=0,
        content_hash="fp98",
    )
    a98 = qualify_raw_signal(fp98, product)
    assert a98["verification_status"] == "rejected"
    assert a98["extraction_method"] == "regex_prefilter"
    assert a98["content_category"] == "educational"

    # Real-world False Positive #99 (Arabic real-estate CRM blog listicle)
    fp99 = RawSignal(
        id=99,
        run_id=1,
        product_id=1,
        source_type="searxng",
        source_url="https://vilartech.com/ar/blog/top-real-estate-crm-egypt/",
        source_title="أشهر برامج CRM العقارية في مصر ٢٠٢٦: مقارنة ١٠ أنظمة بالأسعار",
        raw_text="اختيار نظام CRM عقارات من أهم القرارات لأي وكيل أو وسيط أو مطوّر في مصر.",
        published_at=None,
        engagement_count=0,
        content_hash="fp99",
    )
    a99 = qualify_raw_signal(fp99, product)
    assert a99["verification_status"] == "rejected"
    assert a99["extraction_method"] == "regex_prefilter"

    # English SEO listicle blog MUST also be rejected at Stage 1
    fp_en = RawSignal(
        id=104,
        run_id=1,
        product_id=1,
        source_type="searxng",
        source_url="https://zapier.com/blog/hubspot-alternatives/",
        source_title="The 8 Best HubSpot Alternatives in 2026",
        raw_text="Looking for a HubSpot alternative? We compared 8 CRM tools for your sales team.",
        published_at=None,
        engagement_count=0,
        content_hash="fp_en",
    )
    a_en = qualify_raw_signal(fp_en, product)
    assert a_en["verification_status"] == "rejected"
    assert a_en["extraction_method"] == "regex_prefilter"

    # Genuine buyer on a forum/community thread MUST still pass to Stage 2 & verify!
    buyer_forum = RawSignal(
        id=105,
        run_id=1,
        product_id=1,
        source_type="searxng",
        source_url="https://community.founders.example/t/zoho-alternative",
        source_title="عايزين بديل لزوهو عشان غالي علينا",
        raw_text="عايزين بديل لزوهو عشان غالي علينا وفريقنا 25 موظف ومحتاجين CRM أسهل.",
        published_at=datetime.now(timezone.utc) - timedelta(days=1),
        engagement_count=3,
        content_hash="buyer_forum_1",
    )
    a_buyer = qualify_raw_signal(buyer_forum, product)
    assert a_buyer["verification_status"] == "verified"
