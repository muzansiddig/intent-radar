"""Autonomous Data Research Agent built with LangGraph.

Core Architectural Principle:
- The Research Agent plans queries, navigates sources, reads content, and decides
  what is worth passing forward as Raw Signals.
- It enforces strict budget, page, and attempt limits (stops immediately when reached).
- It NEVER writes directly to QualifiedLead and NEVER acts as its own judge.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.crawlers import crawl_single_url, is_domain_blocked, run_async
from app.agents.state import CandidateDocument, ResearchAgentState
from app.benchmark.dataset_100 import get_benchmark_100_signals
from app.connectors.registry import SOURCE_REGISTRY, get_connector, is_connector_enabled
from app.search.providers import SearchProviderChain

# Transparent per-operation estimated cost (USD) for budget guardrail governance
COST_PER_API_QUERY = 0.002
COST_PER_WEB_CRAWL = 0.012
COST_PER_BROWSER_FALLBACK = 0.035
COST_PER_MANUAL_ITEM = 0.001


def _trace_event(node: str, message: str, **meta: Any) -> dict[str, Any]:
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "node": node,
        "message": message,
        "meta": meta,
    }


def plan_queries_node(state: ResearchAgentState) -> dict[str, Any]:
    """Node 1: Decide WHAT to search for based on the Product Profile."""
    profile = state["product_profile"]
    mode = state.get("mode", "benchmark_100")
    trace = list(state.get("trace", []))

    keywords = profile.get("intent_keywords") or []
    competitors = profile.get("competitors") or []
    name = profile.get("name", "")

    queries: list[str] = []
    selected_queries = state.get("selected_queries") or []
    if mode == "live_apis":
        if selected_queries:
            queries = [str(q["query_text"]).strip() for q in selected_queries if q.get("query_text")]
        else:
            # High-intent query templates fallback when called outside DB-backed pipeline
            for comp in competitors[:3]:
                queries.append(f"{comp} alternative")
            for kw in keywords[:3]:
                queries.append(kw)
            if not queries and name:
                queries.append(f"looking for {name} alternative")
            queries = queries[:5]
    elif mode == "crawl_urls":
        queries = [f"crawl:{u}" for u in state.get("seed_urls", [])]
    elif mode == "manual_batch":
        queries = [f"manual_ingest:{len(state.get('manual_signals', []))} items"]
    else:
        queries = ["benchmark_100:evaluation_suite"]

    trace.append(
        _trace_event(
            "plan_queries",
            f"Planned {len(queries)} targeted buyer-intent queries for mode={mode}",
            queries=queries,
        )
    )
    return {"planned_queries": queries, "trace": trace}


def collect_candidates_node(state: ResearchAgentState) -> dict[str, Any]:
    """Node 2: Gather candidate content via Crawlers/APIs within strict budget & attempt limits."""
    mode = state.get("mode", "benchmark_100")
    default_pages = 100 if mode == "benchmark_100" else 20
    max_pages = int(state.get("max_pages") or default_pages)
    max_cost = float(state.get("max_cost_usd", 0.50))
    max_attempts = int(state.get("max_attempts", 3))
    sources = state.get("sources") or ["hackernews", "github", "stackexchange"]
    trace = list(state.get("trace", []))

    pages_scanned = int(state.get("pages_scanned", 0))
    cost = float(state.get("estimated_cost_usd", 0.0))
    attempts = int(state.get("attempts_used", 0))
    docs: list[CandidateDocument] = []
    budget_exhausted = False
    stop_reason: str | None = None

    def _can_continue(next_cost: float) -> bool:
        nonlocal budget_exhausted, stop_reason
        if pages_scanned >= max_pages:
            budget_exhausted = True
            stop_reason = f"Reached max_pages limit ({max_pages})"
            return False
        if cost + next_cost > max_cost:
            budget_exhausted = True
            stop_reason = f"Reached max_cost_usd budget (${max_cost:.2f})"
            return False
        return True

    if mode == "benchmark_100":
        benchmark_items = get_benchmark_100_signals()
        for item in benchmark_items:
            if not _can_continue(COST_PER_MANUAL_ITEM):
                break
            pages_scanned += 1
            cost += COST_PER_MANUAL_ITEM
            docs.append(item)
        trace.append(
            _trace_event(
                "collect_candidates",
                f"Loaded {len(docs)} benchmark signals for precision evaluation",
                pages_scanned=pages_scanned,
                cost_usd=round(cost, 4),
            )
        )

    elif mode == "manual_batch":
        for item in state.get("manual_signals", []):
            if not _can_continue(COST_PER_MANUAL_ITEM):
                break
            pages_scanned += 1
            cost += COST_PER_MANUAL_ITEM
            docs.append(
                CandidateDocument(
                    source_type=item.get("source_type", "manual"),
                    source_url=item["source_url"],
                    source_title=item.get("source_title", ""),
                    raw_text=item["raw_text"],
                    author_hint=item.get("author_hint"),
                    company_hint=item.get("company_hint"),
                    published_at=item.get("published_at")
                    or datetime.now(timezone.utc).date().isoformat(),
                    crawler_engine="manual_api",
                    engagement_count=int(item.get("engagement_count", 0)),
                )
            )
        trace.append(
            _trace_event(
                "collect_candidates",
                f"Ingested {len(docs)} manual candidate signals",
                pages_scanned=pages_scanned,
                cost_usd=round(cost, 4),
            )
        )

    elif mode == "crawl_urls":
        use_browser = bool(state.get("use_browser_fallback", False))
        for url in state.get("seed_urls", []):
            op_cost = COST_PER_BROWSER_FALLBACK if use_browser else COST_PER_WEB_CRAWL
            if not _can_continue(op_cost):
                break
            doc = None
            for attempt in range(1, max_attempts + 1):
                attempts += 1
                doc = run_async(crawl_single_url(url, use_browser_fallback=use_browser))
                if doc:
                    break
            pages_scanned += 1
            cost += op_cost
            if doc:
                docs.append(doc)
        trace.append(
            _trace_event(
                "collect_candidates",
                f"Crawled {pages_scanned} URLs; retrieved {len(docs)} readable documents",
                crawler_attempts=attempts,
                cost_usd=round(cost, 4),
            )
        )

    elif mode == "live_apis":
        queries = state.get("planned_queries", [])
        selected_queries = state.get("selected_queries") or []
        query_id_by_text = {
            str(q["query_text"]).strip(): int(q["id"])
            for q in selected_queries
            if q.get("query_text") and q.get("id") is not None
        }
        query_pages_delta: dict[int, int] = {}
        connector_cfg = state.get("connector_config") or {}
        profile = state.get("product_profile") or {}
        use_browser = bool(state.get("use_browser_fallback", True))
        per_source_limit = max(4, max_pages // max(1, len(sources)))
        connector_counts: dict[str, int] = {}
        connector_statuses: list[dict[str, Any]] = []

        # 1. Optional Web Search Provider Chain (SearXNG primary + official API fallback) -> FULL-PAGE fetch!
        run_web_search = (
            "searxng" in sources
            or "web_search" in sources
            or bool(connector_cfg.get("enable_web_search"))
        )
        if run_web_search and not budget_exhausted:
            chain = SearchProviderChain()
            ws_added = 0
            ws_errors: list[str] = []
            ws_ok = False
            per_q_hits = max(2, min(5, per_source_limit // max(1, min(len(queries), 3))))
            for q_text in queries[:3]:
                if not _can_continue(COST_PER_API_QUERY):
                    break
                attempts += 1
                cost += COST_PER_API_QUERY
                q_id = query_id_by_text.get(q_text)
                hits, prov_trace = run_async(chain.search(q_text, max_results=per_q_hits))
                for pt in prov_trace:
                    if pt.get("ok"):
                        ws_ok = True
                    elif pt.get("error"):
                        ws_errors.append(f"{pt.get('provider')}: {pt.get('error')}")
                for hit in hits:
                    if is_domain_blocked(hit.url):
                        continue
                    if not _can_continue(COST_PER_WEB_CRAWL):
                        break
                    # ALWAYS fetch the full page (Trafilatura -> Crawl4AI on JS); NEVER judge from snippets!
                    full_doc = run_async(crawl_single_url(hit.url, use_browser_fallback=use_browser))
                    pages_scanned += 1
                    cost += COST_PER_WEB_CRAWL
                    if q_id is not None:
                        query_pages_delta[q_id] = query_pages_delta.get(q_id, 0) + 1
                    if not full_doc:
                        continue
                    full_doc["source_type"] = hit.source
                    full_doc["source_id"] = hit.source_id
                    if not full_doc.get("source_title") and hit.title:
                        full_doc["source_title"] = hit.title[:450]
                    if hit.published_at and not full_doc.get("published_at"):
                        full_doc["published_at"] = hit.published_at
                    if q_id is not None:
                        full_doc["query_id"] = q_id
                    docs.append(full_doc)
                    ws_added += 1
                if budget_exhausted:
                    break
            connector_counts["searxng"] = ws_added
            connector_statuses.append(
                {
                    "source_id": "searxng",
                    "status": "LIVE_VERIFIED" if ws_ok else "FAILED",
                    "raw_count": ws_added,
                    "error": "; ".join(ws_errors[:3]) if (ws_errors and not ws_ok) else None,
                }
            )

        # 2. Official API Connectors (Hacker News, GitHub, Stack Exchange; others explicitly DISABLED)
        for src_id in sources:
            if src_id in ("searxng", "web_search"):
                continue
            if src_id in SOURCE_REGISTRY and not is_connector_enabled(src_id):
                connector_statuses.append(
                    {
                        "source_id": src_id,
                        "status": "DISABLED",
                        "error": "Connector is disabled (enabled sources: hackernews, github, stackexchange)",
                    }
                )
                continue
            connector = get_connector(src_id)
            if not connector:
                connector_statuses.append(
                    {"source_id": src_id, "status": "FAILED", "error": "Unknown connector"}
                )
                continue
            if not _can_continue(COST_PER_API_QUERY):
                break
            # Prefer English / non-empty queries for EN-heavy tech APIs while keeping query_id attribution
            api_queries = [q for q in queries if q.isascii()][:3] or queries[:3]
            attempts += 1
            cost += COST_PER_API_QUERY
            primary_qid = query_id_by_text.get(api_queries[0]) if api_queries else None
            c_res = run_async(
                connector.fetch_with_status(
                    queries=api_queries,
                    product_profile=profile,
                    max_items=per_source_limit,
                    extra_config=connector_cfg,
                )
            )
            connector_statuses.append(c_res.to_trace_dict())
            added_here = 0
            for d in c_res.docs:
                if pages_scanned >= max_pages:
                    budget_exhausted = True
                    stop_reason = f"Reached max_pages limit ({max_pages})"
                    break
                if d.get("query_id") is None and primary_qid is not None:
                    d["query_id"] = primary_qid
                pages_scanned += 1
                if d.get("query_id") is not None:
                    qid_val = int(d["query_id"])
                    query_pages_delta[qid_val] = query_pages_delta.get(qid_val, 0) + 1
                docs.append(d)
                added_here += 1
            connector_counts[src_id] = added_here
            if budget_exhausted:
                break

        failed_or_limited = [
            s for s in connector_statuses if s["status"] not in ("LIVE_VERIFIED", "PARTIALLY_WORKING")
        ]
        summary_msg = (
            f"Multi-Source Connectors fetched {len(docs)} items across {len(connector_statuses)} source(s)"
        )
        if failed_or_limited:
            issues = ", ".join(f"{s['source_id']}={s['status']}" for s in failed_or_limited)
            summary_msg += f" | Issues: {issues}"

        trace.append(
            _trace_event(
                "collect_candidates",
                summary_msg,
                connector_counts=connector_counts,
                connector_statuses=connector_statuses,
                pages_scanned=pages_scanned,
                cost_usd=round(cost, 4),
                budget_exhausted=budget_exhausted,
            )
        )

    return {
        "fetched_documents": docs,
        "pages_scanned": pages_scanned,
        "estimated_cost_usd": round(cost, 4),
        "attempts_used": attempts,
        "budget_exhausted": budget_exhausted,
        "stop_reason": stop_reason,
        "query_pages_delta": query_pages_delta if mode == "live_apis" else {},
        "trace": trace,
    }


def prefilter_worth_reading_node(state: ResearchAgentState) -> dict[str, Any]:
    """Node 3: Research Agent decides what is worth sending to Qualification vs obvious noise.

    Notice: It does NOT score or qualify buyers — it only drops duplicate URLs within
    the same run and unreadable/empty content, then emits Raw Signals.
    """
    docs = state.get("fetched_documents", [])
    trace = list(state.get("trace", []))

    seen_urls: set[str] = set()
    worth_reading: list[CandidateDocument] = []
    dropped = 0

    for doc in docs:
        url = (doc.get("source_url") or "").strip()
        text = ((doc.get("clean_text") or "").strip() or (doc.get("raw_text") or "").strip())
        if not url or len(text) < 20:
            dropped += 1
            continue
        # Preserve unique URL+snippet keys for benchmark/multi-comment pages
        dedup_key = f"{url}::{text[:80].lower()}"
        if dedup_key in seen_urls:
            dropped += 1
            continue
        seen_urls.add(dedup_key)
        worth_reading.append(doc)

    trace.append(
        _trace_event(
            "prefilter_worth_reading",
            f"Emitting {len(worth_reading)} Raw Signals to Qualification Agent (dropped {dropped} empty/in-run duplicates)",
            emitted=len(worth_reading),
            dropped=dropped,
            stop_reason=state.get("stop_reason"),
        )
    )
    return {
        "raw_signals_to_emit": worth_reading,
        "trace": trace,
    }


def build_research_agent_graph():
    """Compile the LangGraph Research Agent workflow."""
    graph = StateGraph(ResearchAgentState)
    graph.add_node("plan_queries", plan_queries_node)
    graph.add_node("collect_candidates", collect_candidates_node)
    graph.add_node("prefilter_worth_reading", prefilter_worth_reading_node)

    graph.add_edge(START, "plan_queries")
    graph.add_edge("plan_queries", "collect_candidates")
    graph.add_edge("collect_candidates", "prefilter_worth_reading")
    graph.add_edge("prefilter_worth_reading", END)
    return graph.compile()


_COMPILED_RESEARCH_GRAPH = build_research_agent_graph()


def run_research_agent(initial_state: ResearchAgentState) -> ResearchAgentState:
    """Invoke the compiled LangGraph Research Agent and return emitted Raw Signals."""
    return _COMPILED_RESEARCH_GRAPH.invoke(initial_state)
