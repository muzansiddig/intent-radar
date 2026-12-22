"""Signal Extraction & Evidence Verification Agent (Qualification Agent).

Strictly separated from the Research Agent and Scoring Engine:
- Reads a RawSignal and extracts structured intent signals + verbatim evidence quote.
- Programmatically verifies that the quoted evidence actually appears in the raw text.
- Distinguishes genuine buying intent from educational articles, ads/promos, and spam.
- Evaluates signal recency without fabricating missing fields.
- Hybrid AI layer: Local bilingual NLP (EN + AR) works immediately with zero API keys;
  optional single shared LLM client (OpenAI / Gemini / Ollama) enhances extraction when configured.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from rapidfuzz import fuzz

from app.config import get_settings
from app.connectors.registry import get_source_strength_tier
from app.models import ProductProfile, RawSignal
from app.scoring.entity_resolution import compute_text_fingerprint

settings = get_settings()

# Builder / open-source self-promotion / directory commentary patterns that are NOT buyers
BUILDER_OR_VENDOR_PATTERNS = [
    r"\b(?:build(?:ing)?|built|creat(?:e|ing)|develop(?:ing)?|rally|rallied)\b.*\balternative(?:s)?\s+to\b",
    r"\badd\s+[A-Za-z0-9_\-]+\s+as\s+an?\s+alternative\s+to\b",
    r"\bawesome[- ]open[- ]source\b",
    r"\bsupposed\s+to\s+replace\b",
    r"\bpaid\s+saas\s+app\s+being\s+replaced\b",
]

# Buying / stack-ownership capability roles for hiring connectors (excludes generic sales rep / AE ads)
HIRING_CAPABILITY_ROLE_PATTERNS = [
    r"\b(?:revops|revenue\s+operations|sales\s+ops|sales\s+operations)\b",
    r"\b(?:crm\s+(?:admin|administrator|manager|lead|architect|specialist|owner))\b",
    r"\b(?:salesforce|hubspot|dynamics)\s+(?:admin|administrator|architect|lead|engineer|migration)\b",
    r"\b(?:business\s+systems|enterprise\s+systems|gtm\s+systems|it\s+procurement|procurement\s+manager)\b",
    r"\b(?:head\s+of\s+(?:revops|sales\s+ops|revenue\s+operations|it|systems))\b",
]

CORPORATE_EVENT_ACTION_PATTERNS = [
    r"\b(?:series\s+[a-d]|funding|raised\s+\$|expansion|expanding|acquir(?:ed|ing)|merger|migration|modernization|digital\s+transformation|new\s+branch|rfp|tender|procurement)\b",
]

# Bilingual (EN + AR) high-precision signal lexicons
INTENT_PATTERNS: dict[str, list[str]] = {
    "switching_intent": [
        r"\balternative(?:s)?\s+to\b",
        r"\breplace\s+(?:our|my|current)?\s*\w+",
        r"\bmigrat(?:e|ing)\s+(?:away\s+)?from\b",
        r"\bswitch(?:ing)?\s+(?:away\s+)?from\b",
        r"\bleaving\s+\w+\s+for\b",
        r"\bditching\b",
        r"\bmoving\s+off\b",
        r"نبحث\s+عن\s+بديل",
        r"بديل\s+ل[ـ]?",
        r"الانتقال\s+من",
        r"نريد\s+استبدال",
    ],
    "explicit_need": [
        r"\bwe\s+(?:urgently\s+)?need\s+(?:a|an|new)\b",
        r"\blooking\s+to\s+(?:buy|purchase|implement|adopt|deploy)\b",
        r"\brequest\s+for\s+proposal\b|\brfp\b",
        r"\bready\s+to\s+(?:buy|switch|upgrade|sign)\b",
        r"\bshopping\s+for\s+(?:a|an)\b",
        r"\bneed\s+to\s+implement\b",
        r"نحتاج\s+(?:إلى\s+)?نظام",
        r"محتاجين\s+(?:برنامج|نظام|أداة)",
        r"نرغب\s+في\s+شراء",
        r"مطلوب\s+(?:نظام|برنامج)",
    ],
    "recommendation_request": [
        r"\bcan\s+(?:anyone|someone)\s+recommend\b",
        r"\bany\s+recommendations\s+for\b",
        r"\brecommend\s+(?:a|an)\s+\w+",
        r"\bwhat\s+(?:crm|tool|software|platform|erp|system)\s+(?:do\s+you|would\s+you)\s+recommend\b",
        r"\blooking\s+for\s+recommendations\b",
        r"ترشيح\s+(?:برنامج|نظام|أداة)",
        r"أحد\s+يرشح\s+(?:لنا|لي)",
        r"بماذا\s+تنصحون",
        r"اقترحوا\s+(?:علينا|لي)",
    ],
    "pricing_comparison": [
        r"\bcompar(?:e|ing)\s+pricing\b",
        r"\bpricing\s+(?:comparison|quote|tiers)\b",
        r"\bhow\s+much\s+does\s+.*cost\b",
        r"\brequest(?:ing)?\s+(?:a\s+)?quote\b",
        r"\b(?:vs\.?|versus)\b.*\b(?:pricing|cost|worth|better)\b",
        r"\bbudget\s+of\s+\$?\d+",
        r"مقارنة\s+أسعار",
        r"عرض\s+سعر",
        r"كم\s+تكلفة",
        r"أسعار\s+(?:البرامج|الأنظمة)",
    ],
    "competitor_trial": [
        r"\b(?:currently\s+)?trial(?:ing|ed)?\b",
        r"\bevaluating\s+\w+\s+and\b",
        r"\btesting\s+out\b",
        r"\bdemo\s+(?:with|scheduled)\b",
        r"\bproof\s+of\s+concept\b|\bpoc\b",
        r"نجرب\s+(?:حالياً\s+)?",
        r"فترة\s+تجريبية",
        r"جربنا\s+(?:نظام|برنامج)",
    ],
    "problem_awareness": [
        r"\bstruggling\s+with\b",
        r"\bfrustrated\s+with\b",
        r"\bhate\s+how\s+.*(?:slow|expensive|clunky|broken)\b",
        r"\blosing\s+track\s+of\b",
        r"\bspreadsheets?\s+(?:are|is)\s+(?:breaking|not\s+scaling|a\s+mess)\b",
        r"\bpain\s+point\b",
        r"\btoo\s+expensive\b",
        r"\bnightmare\s+to\s+manage\b",
        r"نعاني\s+من\s+مشكلة",
        r"تشتت\s+بيانات",
        r"فقدان\s+العملاء",
        r"مشكلة\s+في\s+متابعة",
    ],
    "commercial_interest": [
        r"\bbest\s+\w+\s+(?:software|tool|platform|system|solution)\s+for\b",
        r"\btop\s+\w+\s+tools?\s+for\s+our\b",
        r"\bevaluating\s+(?:options|vendors|tools|solutions)\b",
        r"أفضل\s+(?:برنامج|نظام|أداة)\s+لإدارة",
        r"نبحث\s+عن\s+(?:برنامج|نظام|أداة)",
    ],
}

EDUCATIONAL_PATTERNS = [
    r"\bwhat\s+is\s+(?:a\s+)?(?:crm|erp|saas|automation)\b",
    r"\bultimate\s+guide\s+to\b",
    r"\bcomplete\s+beginner(?:'s)?\s+guide\b",
    r"\b10\s+tips\s+for\b|\btop\s+\d+\s+(?:best\s+)?(?:crm|tools|tips)\s+(?:in|for)\s+202\d\b",
    r"\bhow\s+to\s+learn\b|\btutorial\b|\bglossary\b|\bdefinition\s+of\b",
    r"\bstudy\s+notes\b|\buniversity\s+assignment\b|\bcase\s+study\s+essay\b",
    r"ما\s+هو\s+نظام",
    r"دليل\s+شامل\s+للمبتدئين",
    r"مقال\s+تعريفي",
    r"تعلم\s+أساسيات",
]

PROMOTIONAL_PATTERNS = [
    r"\bwe\s+(?:just\s+)?launched\b|\bintroducing\s+our\s+new\b",
    r"\bcheck\s+out\s+our\s+(?:new\s+)?(?:tool|platform|app|crm|product)\b",
    r"\bsign\s+up\s+(?:now|today)\s+for\s+\d+%\s+off\b",
    r"\buse\s+code\b.*\bdiscount\b|\blimited\s+time\s+offer\b",
    r"\bbook\s+a\s+free\s+demo\s+with\s+us\b|\bsponsored\s+post\b|\b#ad\b",
    r"\bwe\s+built\s+this\s+tool\s+to\s+help\b",
    r"أطلقنا\s+اليوم",
    r"خصم\s+\d+%",
    r"احجز\s+عرضاً\s+مجانياً\s+معنا",
    r"إعلان\s+ممول",
]

JOB_SEEKER_PATTERNS = [
    r"\blooking\s+for\s+a\s+job\s+as\b",
    r"\bhiring\s+me\b|\bopen\s+to\s+work\b|\bmy\s+resume\b|\bcv\s+attached\b",
    r"\bcertified\s+admin\s+seeking\s+roles?\b",
    r"أبحث\s+عن\s+وظيفة",
    r"السيرة\s+الذاتية",
]

READINESS_PATTERNS = [
    r"\b(?:q[1-4]|this\s+quarter|this\s+month|next\s+month|by\s+end\s+of|urgently|asap|immediately)\b",
    r"\bbudget\b|\$\d+[kKmM]?|\b\d+[kK]\s*(?:usd|eur|sar|aed|\/yr|\/mo)\b",
    r"\b(?:vp|cto|ceo|coo|founder|head\s+of|director\s+of|revops|sales\s+ops|operations\s+manager|owner)\b",
    r"\b(?:\d{2,4})\s*(?:employees|seats|users|reps|staff|people|team\s+members)\b",
    r"\bcontract\s+(?:renewal|expir|ends)\b",
    r"ميزانية|هذا\s+الربع|عاجل|خلال\s+أسبوعين|فريق\s+من\s+\d+|مدير|مؤسس|تجديد\s+العقد",
]

ENTITY_COMPANY_PATTERNS = [
    r"\b(?:at|for|with|from)\s+([A-Z][A-Za-z0-9&\-\.]+(?:\s+[A-Z][A-Za-z0-9&\-\.]+){0,2})\s+(?:Inc\.?|LLC|Ltd\.?|Corp\.?|GmbH|Technologies|Logistics|Health|Solutions|Group|Labs|Studio|Agency|Systems|Ventures|Digital)\b",
    r"\b(?:company|firm|agency|startup|team)\s+(?:called|named)\s+([A-Z][A-Za-z0-9&\-\.]+(?:\s+[A-Z][A-Za-z0-9&\-\.]+){0,2})\b",
    r"(?:شركة|مؤسسة|مجموعة)\s+([\u0600-\u06FFa-zA-Z0-9]+(?:\s+[\u0600-\u06FFa-zA-Z0-9]+){0,2})",
]


def get_active_llm_provider() -> dict[str, Any]:
    pref = settings.llm_provider.lower().strip()
    if pref == "local_nlp":
        return {"provider": "local_nlp", "model": "bilingual_intent_nlp_v1", "external_api": False}
    if pref in ("openai", "auto") and settings.openai_api_key:
        return {"provider": "openai", "model": settings.openai_model, "external_api": True}
    if pref in ("gemini", "auto") and settings.gemini_api_key:
        return {"provider": "gemini", "model": settings.gemini_model, "external_api": True}
    if pref == "ollama":
        return {"provider": "ollama", "model": settings.ollama_model, "external_api": False}
    return {"provider": "local_nlp", "model": "bilingual_intent_nlp_v1", "external_api": False}


def _parse_date(dt_val: datetime | str | None) -> tuple[str, int | None]:
    """Parse real event date. Never fabricate 'today' when publication date is missing."""
    today = datetime.now(timezone.utc).date()
    if dt_val is None or str(dt_val).strip() == "":
        return "", None
    if isinstance(dt_val, datetime):
        d = dt_val.date()
    else:
        try:
            d = date.fromisoformat(str(dt_val)[:10])
        except ValueError:
            return "", None
    delta = max(0, (today - d).days)
    return d.isoformat(), delta


# Source platform / portal domains that MUST NEVER be attributed as a company's own entity_domain
PLATFORM_IGNORED_HOSTS = {
    "reddit.com",
    "old.reddit.com",
    "news.ycombinator.com",
    "ycombinator.com",
    "github.com",
    "api.github.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "g2.com",
    "capterra.com",
    "medium.com",
    "quora.com",
    "example.com",
    "example.org",
    "greenhouse.io",
    "boards.greenhouse.io",
    "boards-api.greenhouse.io",
    "lever.co",
    "jobs.lever.co",
    "api.lever.co",
    "ashbyhq.com",
    "jobs.ashbyhq.com",
    "workable.com",
    "apply.workable.com",
    "indeed.com",
    "glassdoor.com",
    "stackexchange.com",
    "stackoverflow.com",
    "softwarerecs.stackexchange.com",
    "ted.europa.eu",
    "api.ted.europa.eu",
    "usaspending.gov",
    "api.usaspending.gov",
    "sec.gov",
    "efts.sec.gov",
    "openstreetmap.org",
    "nominatim.openstreetmap.org",
    "commoncrawl.org",
    "index.commoncrawl.org",
    "gdeltproject.org",
    "api.gdeltproject.org",
}


def _is_platform_host(host: str) -> bool:
    h = (host or "").lower().strip()
    if h.startswith("www."):
        h = h[4:]
    if not h:
        return True
    if h in PLATFORM_IGNORED_HOSTS:
        return True
    return any(h.endswith("." + plat) for plat in PLATFORM_IGNORED_HOSTS)


def _extract_domain_from_text_or_url(text: str, source_url: str) -> str | None:
    """Never invent domains, and NEVER assign a shared portal/job-board domain
    (e.g. boards.greenhouse.io, jobs.lever.co, sec.gov) as a company's entity_domain."""
    domain_matches = re.findall(
        r"\b(?:https?://)?(?:www\.)?([a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)*\.(?:com|io|ai|co|net|org|sa|ae|eg|de|uk))\b",
        text,
    )
    for dm in domain_matches:
        low = dm.lower()
        if not _is_platform_host(low):
            return low
    try:
        host = (urlparse(source_url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host and not _is_platform_host(host):
            return host
    except Exception:
        pass
    return None


def _extract_entity(raw_signal: RawSignal, text: str) -> tuple[str, str]:
    """Extract entity name & type strictly from observed data; never hallucinate."""
    if raw_signal.company_hint and raw_signal.company_hint.strip():
        return raw_signal.company_hint.strip(), "company"
    for pat in ENTITY_COMPANY_PATTERNS:
        m = re.search(pat, text)
        if m:
            candidate = m.group(0).strip()
            # Clean leading prepositions for English patterns
            candidate = re.sub(r"^(?:at|for|with|from|company called|company named|startup called|team called)\s+", "", candidate, flags=re.I)
            return candidate[:200], "company"
    if raw_signal.author_hint and raw_signal.author_hint.strip():
        return raw_signal.author_hint.strip(), "individual"
    return "Unidentified Prospect (Source Author)", "unknown"


def _pick_evidence_quote(text: str, matched_spans: list[tuple[int, int]]) -> str:
    """Select the exact verbatim sentence from raw_text containing the strongest signal."""
    sentences = re.split(r"(?<=[.!?؟\n])\s+", text.strip())
    sentences = [s.strip() for s in sentences if len(s.strip()) >= 12]
    if not sentences:
        return text.strip()[:280]

    if matched_spans:
        first_start = matched_spans[0][0]
        cursor = 0
        for sent in sentences:
            idx = text.find(sent, cursor)
            if idx == -1:
                idx = text.find(sent)
            if idx != -1 and idx <= first_start <= idx + len(sent) + 2:
                return sent[:320]
            cursor = max(cursor, idx + len(sent))
    return sentences[0][:320]


def verify_quote_in_source(quote: str, raw_text: str) -> bool:
    """Anti-hallucination check: confirm the evidence quote exists in the raw source text."""
    if not quote or not raw_text:
        return False
    q_norm = " ".join(quote.lower().split())
    t_norm = " ".join(raw_text.lower().split())
    if q_norm in t_norm:
        return True
    # Allow minor punctuation normalization via partial fuzzy match
    return fuzz.partial_ratio(q_norm, t_norm) >= 88.0


def _try_llm_extraction(raw_text: str, product: ProductProfile) -> dict[str, Any] | None:
    """Optional single-provider LLM extraction (OpenAI / Gemini / Ollama).
    Returns None cleanly if not configured or on any failure so local NLP takes over."""
    provider_info = get_active_llm_provider()
    provider = provider_info["provider"]
    if provider == "local_nlp":
        return None

    system_prompt = (
        "You are a strict Buyer Intent Verification Agent. Analyze the text for genuine purchase intent "
        f"relevant to product '{product.name}' ({product.description}; problem solved: {product.problem_solved}; "
        f"competitors: {', '.join(product.competitors or [])}).\n"
        "RULES:\n"
        "1. Distinguish genuine buyer intent from educational articles, vendor promotions/ads, and job seekers.\n"
        "2. Copy evidence_quote VERBATIM from the text. Never invent missing company names or domains.\n"
        "3. Return ONLY valid JSON with keys: entity_name (string or null), entity_type (company|individual|unknown), "
        "content_category (genuine_buyer|educational|promotional_ad|job_seeker|spam|irrelevant), "
        "intent_type (switching_intent|explicit_need|recommendation_request|pricing_comparison|competitor_trial|problem_awareness|commercial_interest|none), "
        "signal_summary (short string), evidence_quote (verbatim string), confidence (0.0-1.0)."
    )

    try:
        if provider == "openai":
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={
                    "model": settings.openai_model,
                    "response_format": {"type": "json_object"},
                    "temperature": 0.0,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": raw_text[:3500]},
                    ],
                },
                timeout=15.0,
            )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                parsed["_method"] = "openai"
                return parsed

        elif provider == "gemini":
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
            )
            resp = httpx.post(
                url,
                json={
                    "contents": [{"parts": [{"text": f"{system_prompt}\n\nTEXT:\n{raw_text[:3500]}"}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
                },
                timeout=15.0,
            )
            if resp.status_code == 200:
                text_out = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(text_out)
                parsed["_method"] = "gemini"
                return parsed

        elif provider == "ollama":
            resp = httpx.post(
                f"{settings.ollama_base_url.rstrip('/')}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": f"{system_prompt}\n\nTEXT:\n{raw_text[:3000]}",
                    "format": "json",
                    "stream": False,
                },
                timeout=20.0,
            )
            if resp.status_code == 200:
                parsed = json.loads(resp.json().get("response", "{}"))
                parsed["_method"] = "ollama"
                return parsed
    except Exception:
        return None
    return None


def qualify_raw_signal(raw_signal: RawSignal, product: ProductProfile) -> dict[str, Any]:
    """Run Signal Extraction & Evidence Verification on one RawSignal.

    Returns a structured dict ready to instantiate SignalAssessment.
    """
    text = f"{raw_signal.source_title or ''}\n{raw_signal.raw_text or ''}".strip()
    low_text = text.lower()

    evidence_date, recency_days = _parse_date(raw_signal.published_at)
    is_recent = True if recency_days is None else recency_days <= product.recency_window_days
    is_very_stale = recency_days is not None and recency_days > (product.recency_window_days * 2)

    # 1. Check automated bots, builder/vendor self-promotion, and non-buyer categories
    author_low = (raw_signal.author_hint or "").strip().lower()
    is_bot_author = author_low.endswith("[bot]") or "github-actions" in author_low
    neg_hits = [nk for nk in (product.negative_keywords or []) if nk.lower() in low_text]
    promo_hits = [p for p in PROMOTIONAL_PATTERNS if re.search(p, text, flags=re.I)]
    builder_hits = [p for p in BUILDER_OR_VENDOR_PATTERNS if re.search(p, text, flags=re.I)]
    edu_hits = [p for p in EDUCATIONAL_PATTERNS if re.search(p, text, flags=re.I)]
    job_seeker_hits = [p for p in JOB_SEEKER_PATTERNS if re.search(p, text, flags=re.I)]

    # 2. Match product relevance (keywords, competitors, industries, problem terms)
    kw_hits = [kw for kw in (product.intent_keywords or []) if kw.lower() in low_text]
    comp_hits = [c for c in (product.competitors or []) if c.lower() in low_text]
    industry_hits = [ind for ind in (product.target_industries or []) if ind.lower() in low_text]
    role_hits = [r for r in (product.target_roles or []) if r.lower() in low_text]
    size_hits = [s for s in (product.target_company_sizes or []) if s.lower() in low_text]

    # Product problem keywords (tokens >= 4 chars)
    problem_tokens = [
        tok for tok in re.findall(r"[\w\u0600-\u06FF]{4,}", (product.problem_solved or "").lower())
        if tok not in {"with", "that", "from", "this", "have", "their", "company", "companies", "teams"}
    ]
    problem_hits = list({tok for tok in problem_tokens if tok in low_text})

    # 3. Detect buying intent types in priority order
    detected_intents: list[str] = []
    matched_spans: list[tuple[int, int]] = []
    for intent_key, patterns in INTENT_PATTERNS.items():
        for pat in patterns:
            m = re.search(pat, text, flags=re.I)
            if m:
                if intent_key not in detected_intents:
                    detected_intents.append(intent_key)
                matched_spans.append((m.start(), m.end()))
                break

    readiness_hits = [p for p in READINESS_PATTERNS if re.search(p, text, flags=re.I)]

    # 4. Determine content category with strict separation for hiring, corporate events,
    # directory listings, builders/vendors, and bots
    first_person_buyer = bool(
        re.search(
            r"\b(?:we|our|my\s+team|my\s+company|our\s+company|our\s+org|our\s+sales|we're|we\s+are)\b|نحن|شركتنا|فريقنا|عندنا|نحتاج|محتاجين|نبحث",
            text,
            flags=re.I,
        )
    )

    src_type = (raw_signal.source_type or "").lower()
    src_strength_tier = get_source_strength_tier(src_type)
    entity_preview_name, _ = _extract_entity(raw_signal, text)
    entity_low = entity_preview_name.lower()
    is_competitor_entity = any(
        c.lower() in entity_low for c in (product.competitors or []) if len(c.strip()) >= 3
    )

    if is_bot_author:
        content_category = "spam"
    elif src_type in ("openstreetmap", "common_crawl") and not any(
        i in detected_intents
        for i in ("switching_intent", "explicit_need", "recommendation_request", "pricing_comparison")
    ):
        content_category = "directory_context"
    elif src_type == "ted_europa":
        # Genuine EU public procurement tenders count as explicit_need ONLY when
        # the tender title explicitly matches a configured product keyword!
        if kw_hits:
            content_category = "genuine_buyer"
            if not detected_intents:
                detected_intents = ["explicit_need"]
        else:
            content_category = "irrelevant"
            detected_intents = []
    elif src_type in ("greenhouse", "lever"):
        # Never treat a generic sales-rep/AE job ad as buyer intent; require stack-ownership role
        has_capability_role = any(re.search(p, text, flags=re.I) for p in HIRING_CAPABILITY_ROLE_PATTERNS)
        if has_capability_role and (kw_hits or comp_hits):
            content_category = "hiring_signal"
            detected_intents = ["hiring_expansion"]
        else:
            content_category = "irrelevant"
            detected_intents = []
    elif src_type in ("sec_edgar", "gdelt"):
        # Never treat competitor self-filings (e.g. Salesforce ticker CRM) or bare mentions as buyer intent
        has_action_event = any(re.search(p, text, flags=re.I) for p in CORPORATE_EVENT_ACTION_PATTERNS)
        if is_competitor_entity:
            content_category = "irrelevant"
            detected_intents = []
        elif has_action_event and (kw_hits or comp_hits or industry_hits):
            content_category = "corporate_event"
            if not detected_intents:
                detected_intents = ["corporate_event"]
        else:
            content_category = "irrelevant"
            detected_intents = []
    elif promo_hits or builder_hits:
        content_category = "promotional_ad"
    elif job_seeker_hits and not detected_intents:
        content_category = "job_seeker"
    elif edu_hits and not (first_person_buyer and any(i in detected_intents for i in ("switching_intent", "explicit_need", "recommendation_request", "pricing_comparison"))):
        content_category = "educational"
    elif detected_intents and (kw_hits or comp_hits or problem_hits or industry_hits):
        # On discussion boards (HN/GitHub), switching_intent must show buyer perspective, not third-person commentary
        if src_type in ("hackernews", "github") and detected_intents == ["switching_intent"] and not first_person_buyer:
            content_category = "irrelevant"
            detected_intents = []
        else:
            content_category = "genuine_buyer"
    elif detected_intents and first_person_buyer:
        content_category = "genuine_buyer"
    elif len(text) < 35:
        content_category = "spam"
    else:
        content_category = "irrelevant"

    # Optional LLM refinement (never blindly trusted — quote is still verified programmatically!)
    extraction_method = "local_nlp"
    llm_result = _try_llm_extraction(text, product)

    primary_intent = detected_intents[0] if detected_intents else "none"
    entity_name, entity_type = _extract_entity(raw_signal, text)
    entity_domain = _extract_domain_from_text_or_url(text, raw_signal.source_url)
    evidence_quote = _pick_evidence_quote(text, matched_spans)

    if llm_result:
        extraction_method = llm_result.get("_method", "llm")
        if llm_result.get("content_category") in {
            "genuine_buyer", "educational", "promotional_ad", "job_seeker", "spam", "irrelevant"
        }:
            content_category = llm_result["content_category"]
        if llm_result.get("intent_type") in set(INTENT_PATTERNS.keys()) | {"none"}:
            primary_intent = llm_result["intent_type"]
            if primary_intent != "none" and primary_intent not in detected_intents:
                detected_intents.insert(0, primary_intent)
        if llm_result.get("entity_name") and entity_type == "unknown":
            # Only accept LLM entity name if it actually appears in the raw text!
            cand = str(llm_result["entity_name"]).strip()
            if cand.lower() in low_text:
                entity_name = cand
                entity_type = llm_result.get("entity_type", "company")
        llm_quote = str(llm_result.get("evidence_quote") or "").strip()
        if llm_quote and verify_quote_in_source(llm_quote, text):
            evidence_quote = llm_quote[:320]

    # 5. Programmatic anti-hallucination evidence verification
    evidence_verified = verify_quote_in_source(evidence_quote, text)

    # 6. Human-readable signal summary
    if llm_result and llm_result.get("signal_summary"):
        signal_summary = str(llm_result["signal_summary"])[:450]
    else:
        summary_map = {
            "switching_intent": f"Actively seeking alternative to {', '.join(comp_hits) if comp_hits else 'current vendor'}",
            "explicit_need": f"Explicitly stated need to adopt {product.name} / {product.category}",
            "recommendation_request": f"Requesting peer recommendation for {product.category} solution",
            "pricing_comparison": f"Comparing vendor pricing/plans ({', '.join(comp_hits) if comp_hits else product.category})",
            "competitor_trial": f"Currently trialing/evaluating {', '.join(comp_hits) if comp_hits else 'competing solution'}",
            "problem_awareness": f"Reporting active pain points aligned with {product.name}",
            "commercial_interest": f"Researching top commercial {product.category} tools",
            "hiring_expansion": f"Hiring stack-ownership capability related to {product.category} (indirect expansion signal, not direct purchase proof)",
            "corporate_event": f"Corporate expansion/funding event mentioning {product.category} context (requires corroboration)",
            "none": "No verified purchase intent signal detected",
        }
        signal_summary = summary_map.get(primary_intent, "General signal")

    # 7. Qualification Gate Decision (Verified vs Revisit vs Rejected)
    verification_status = "verified"
    rejection_reason: str | None = None

    if content_category == "directory_context":
        verification_status = "revisit"
        rejection_reason = "Directory/Web index listing only — never scored as high-intent buyer without an active buying signal"
    elif content_category in ("promotional_ad", "educational", "job_seeker", "spam", "irrelevant"):
        verification_status = "rejected"
        rejection_reason = f"Filtered out as {content_category} (non-buying content)"
    elif neg_hits and not comp_hits:
        verification_status = "rejected"
        rejection_reason = f"Matched negative filter keyword(s): {', '.join(neg_hits[:3])}"
    elif primary_intent == "none" or not evidence_verified:
        verification_status = "rejected"
        rejection_reason = "No verifiable buying intent evidence found in source text"
    elif is_very_stale:
        verification_status = "revisit"
        rejection_reason = f"Signal is stale ({recency_days} days old > {product.recency_window_days * 2}d limit); revisit for fresher activity"
    elif not (kw_hits or comp_hits or problem_hits or industry_hits):
        verification_status = "revisit"
        rejection_reason = "Intent detected but weak explicit product relevance; requires additional signal"

    confidence = 0.0
    if verification_status == "verified":
        confidence = min(
            0.98,
            0.52
            + 0.12 * min(len(detected_intents), 3)
            + 0.08 * min(len(comp_hits) + len(kw_hits), 3)
            + (0.08 if first_person_buyer else 0.0)
            + (0.06 if readiness_hits else 0.0)
            + (0.04 if is_recent else -0.06),
        )
    elif verification_status == "revisit":
        confidence = 0.42
    else:
        confidence = 0.12

    return {
        "raw_signal_id": raw_signal.id,
        "entity_name": entity_name,
        "entity_domain": entity_domain,
        "entity_type": entity_type,
        "signal_summary": signal_summary,
        "intent_type": primary_intent,
        "content_category": content_category,
        "evidence_quote": evidence_quote,
        "evidence_verified": evidence_verified,
        "evidence_url": raw_signal.source_url,
        "evidence_date": evidence_date,
        "recency_days": recency_days,
        "is_recent": is_recent,
        "verification_status": verification_status,
        "rejection_reason": rejection_reason,
        "extraction_method": extraction_method,
        "confidence": round(confidence, 3),
        "extracted_signals": {
            "detected_intents": detected_intents,
            "keyword_hits": kw_hits,
            "competitor_hits": comp_hits,
            "industry_hits": industry_hits,
            "role_hits": role_hits,
            "size_hits": size_hits,
            "problem_hits": problem_hits[:8],
            "readiness_hits_count": len(readiness_hits),
            "first_person_buyer": first_person_buyer,
            "engagement_count": int(raw_signal.engagement_count or 0),
            "source_type": raw_signal.source_type,
            "source_strength_tier": src_strength_tier,
            "text_fingerprint": compute_text_fingerprint(text),
            "missing_info_not_penalized": True,
        },
    }
