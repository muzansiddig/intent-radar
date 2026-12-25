"""Manual Labeling & Precision/Recall Evaluation Tool for 200 Real Public Posts.

Collects real posts from the 3 active public connectors (Hacker News, GitHub, Stack Exchange),
provides an interactive resumable terminal labeling workflow for 200 posts, and measures
exact Precision, Recall, F1, False Positive Rate, and needs_review rate against IntentRadar's
qualification pipeline.

Usage:
    # 1. Fetch up to 200 real posts into JSONL
    cd backend
    python scripts/label_real_posts.py fetch --output data/real_posts_200.jsonl --target 200

    # 2. Label posts manually in terminal (resumable: y=buyer, n=not buyer, s=skip, u=undo, q=quit)
    python scripts/label_real_posts.py label --input data/real_posts_200.jsonl

    # 3. Evaluate IntentRadar precision & recall on manually labeled dataset
    python scripts/label_real_posts.py evaluate --input data/real_posts_200.jsonl --report data/eval_report.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.qualification_agent import qualify_raw_signal
from app.connectors.registry import ENABLED_SOURCE_IDS, get_connector
from app.models import ProductProfile, RawSignal
from app.scoring.entity_resolution import compute_content_hash


DEFAULT_QUERIES = [
    "CRM alternative",
    "HubSpot alternative",
    "Salesforce alternative",
    "Zoho CRM alternative",
    "B2B CRM recommendation",
    "sales pipeline tool",
    "switch from HubSpot",
    "Pipedrive alternative",
]


def default_product_profile() -> ProductProfile:
    return ProductProfile(
        id=1,
        name="PulseCRM Pro — B2B Revenue & Pipeline Platform",
        category="B2B CRM",
        description="Modern B2B CRM and revenue pipeline platform for 15-200 person sales teams.",
        problem_solved="Replaces slow legacy CRMs and broken spreadsheets to stop lead leakage.",
        target_industries=["SaaS", "Logistics", "FinTech", "Biotech", "Consulting", "Agency", "تقنية"],
        target_company_sizes=["15-50", "50-200", "20", "30", "50", "80", "120"],
        target_roles=["VP of Sales", "Head of RevOps", "COO", "CTO", "Founder", "Sales Director"],
        competitors=["Salesforce", "HubSpot", "Zoho", "Pipedrive", "Dynamics 365", "Monday CRM", "Close"],
        intent_keywords=["CRM", "B2B CRM", "sales pipeline", "CRM alternative", "إدارة عملاء"],
        negative_keywords=["university assignment", "job seeker", "my resume", "sponsored post"],
        high_priority_threshold=80.0,
        verify_threshold=60.0,
        recency_window_days=45,
    )


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def save_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


async def fetch_real_posts(
    target_count: int = 200,
    queries: list[str] | None = None,
    sources: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch deduplicated real posts strictly from enabled connectors (HN, GitHub, Stack Exchange)."""
    active_sources = [s for s in (sources or sorted(ENABLED_SOURCE_IDS)) if s in ENABLED_SOURCE_IDS]
    query_list = queries or DEFAULT_QUERIES
    per_source_target = max(1, (target_count + len(active_sources) - 1) // max(1, len(active_sources)))

    profile = default_product_profile()
    profile_dict = {
        "name": profile.name,
        "category": profile.category,
        "competitors": profile.competitors,
        "intent_keywords": profile.intent_keywords,
    }

    collected: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()

    for src_id in active_sources:
        conn = get_connector(src_id)
        if conn is None:
            continue
        res = await conn.fetch_with_status(
            queries=query_list,
            product_profile=profile_dict,
            max_items=per_source_target,
        )
        print(f"[{src_id}] status={res.status} fetched={len(res.docs)} error={res.error}")
        for doc in res.docs:
            url = (doc.get("source_url") or "").strip()
            text = (doc.get("raw_text") or "").strip()
            if not url or not text:
                continue
            h = compute_content_hash(url, text)
            if h in seen_hashes:
                continue
            seen_hashes.add(h)
            collected.append(
                {
                    "id": len(collected) + 1,
                    "source_type": doc.get("source_type", src_id),
                    "source_url": url,
                    "source_title": doc.get("source_title", ""),
                    "raw_text": text,
                    "author_hint": doc.get("author_hint"),
                    "company_hint": doc.get("company_hint"),
                    "published_at": doc.get("published_at"),
                    "engagement_count": int(doc.get("engagement_count") or 0),
                    "content_hash": h,
                    "manual_label": None,  # True=genuine current buyer, False=not buyer, None=unlabeled
                    "manual_notes": "",
                }
            )
            if len(collected) >= target_count:
                return collected

    return collected


def apply_manual_label(
    rows: list[dict[str, Any]], index: int, label: bool, notes: str = ""
) -> None:
    rows[index]["manual_label"] = bool(label)
    rows[index]["manual_notes"] = notes.strip()
    rows[index]["labeled_at"] = datetime.now(timezone.utc).isoformat()


def run_interactive_labeling(path: Path) -> None:
    rows = load_jsonl(path)
    if not rows:
        print(f"No posts found in {path}. Run the 'fetch' command first.")
        return

    history: list[int] = []
    idx = 0
    while idx < len(rows):
        if rows[idx].get("manual_label") is not None:
            idx += 1
            continue

        row = rows[idx]
        labeled_so_far = sum(1 for r in rows if r.get("manual_label") is not None)
        print("\n" + "=" * 78)
        print(
            f"Post #{row.get('id', idx + 1)} ({idx + 1}/{len(rows)}) | "
            f"Labeled: {labeled_so_far}/{len(rows)} | Source: {row.get('source_type')} | "
            f"Date: {row.get('published_at') or 'unknown'}"
        )
        print(f"URL:   {row.get('source_url')}")
        print(f"TITLE: {row.get('source_title')}")
        print("-" * 78)
        print((row.get("raw_text") or "")[:1200])
        print("-" * 78)

        choice = input("[y=Current Buyer | n=Not Buyer | s=Skip | u=Undo | q=Quit]: ").strip().lower()
        if choice == "y":
            apply_manual_label(rows, idx, True)
            save_jsonl(path, rows)
            history.append(idx)
            idx += 1
        elif choice == "n":
            apply_manual_label(rows, idx, False)
            save_jsonl(path, rows)
            history.append(idx)
            idx += 1
        elif choice == "s":
            idx += 1
        elif choice == "u" and history:
            prev = history.pop()
            rows[prev]["manual_label"] = None
            save_jsonl(path, rows)
            idx = prev
        elif choice == "q":
            save_jsonl(path, rows)
            print(f"Saved progress ({labeled_so_far}/{len(rows)} labeled) to {path}.")
            return
        else:
            print("Invalid input. Enter y, n, s, u, or q.")

    total_labeled = sum(1 for r in rows if r.get("manual_label") is not None)
    print(f"\nDone! Total labeled: {total_labeled}/{len(rows)} saved to {path}.")


def evaluate_labeled_dataset(
    rows: list[dict[str, Any]],
    product: ProductProfile | None = None,
    llm_judge_fn: Callable[[str, str, ProductProfile], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Measure Precision, Recall, F1, FPR, and needs_review rate on manually labeled posts."""
    prod = product or default_product_profile()
    labeled_rows = [r for r in rows if isinstance(r.get("manual_label"), bool)]

    tp = fp = tn = fn = 0
    needs_review_total = 0
    needs_review_positives = 0
    by_source: dict[str, dict[str, int]] = {}
    false_positives: list[dict[str, Any]] = []
    false_negatives: list[dict[str, Any]] = []

    for i, row in enumerate(labeled_rows, start=1):
        pub_dt = None
        if row.get("published_at"):
            try:
                pub_dt = datetime.fromisoformat(str(row["published_at"]).replace("Z", "+00:00"))
            except ValueError:
                pub_dt = None

        raw = RawSignal(
            id=int(row.get("id") or i),
            run_id=0,
            product_id=prod.id,
            source_type=str(row.get("source_type") or "hackernews"),
            source_url=str(row.get("source_url") or ""),
            source_title=str(row.get("source_title") or ""),
            raw_text=str(row.get("raw_text") or ""),
            author_hint=row.get("author_hint"),
            company_hint=row.get("company_hint"),
            published_at=pub_dt,
            engagement_count=int(row.get("engagement_count") or 0),
            content_hash=str(row.get("content_hash") or f"eval_{i}"),
        )
        assess = qualify_raw_signal(raw, prod, llm_judge_fn=llm_judge_fn)
        status = assess["verification_status"]
        predicted_buyer = status == "verified"
        actual_buyer = bool(row["manual_label"])

        if status == "needs_review":
            needs_review_total += 1
            if actual_buyer:
                needs_review_positives += 1

        src = raw.source_type
        bucket = by_source.setdefault(src, {"tp": 0, "fp": 0, "tn": 0, "fn": 0, "needs_review": 0})
        if status == "needs_review":
            bucket["needs_review"] += 1

        if actual_buyer and predicted_buyer:
            tp += 1
            bucket["tp"] += 1
        elif (not actual_buyer) and predicted_buyer:
            fp += 1
            bucket["fp"] += 1
            false_positives.append(
                {
                    "id": row.get("id"),
                    "source_type": src,
                    "source_url": raw.source_url,
                    "source_title": raw.source_title,
                    "evidence_quote": assess.get("evidence_quote"),
                    "intent_type": assess.get("intent_type"),
                }
            )
        elif (not actual_buyer) and (not predicted_buyer):
            tn += 1
            bucket["tn"] += 1
        else:
            fn += 1
            bucket["fn"] += 1
            false_negatives.append(
                {
                    "id": row.get("id"),
                    "source_type": src,
                    "source_url": raw.source_url,
                    "source_title": raw.source_title,
                    "status": status,
                    "reason": assess.get("rejection_reason"),
                }
            )

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0

    source_metrics: dict[str, dict[str, Any]] = {}
    for src, b in by_source.items():
        sp = b["tp"] / (b["tp"] + b["fp"]) if (b["tp"] + b["fp"]) > 0 else 0.0
        sr = b["tp"] / (b["tp"] + b["fn"]) if (b["tp"] + b["fn"]) > 0 else 0.0
        source_metrics[src] = {
            **b,
            "precision": round(sp, 4),
            "recall": round(sr, 4),
        }

    return {
        "total_posts": len(rows),
        "labeled_count": len(labeled_rows),
        "unlabeled_count": len(rows) - len(labeled_rows),
        "true_positives": tp,
        "false_positives": fp,
        "true_negatives": tn,
        "false_negatives": fn,
        "needs_review_count": needs_review_total,
        "needs_review_true_buyers": needs_review_positives,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
        "false_positive_rate": round(fpr, 4),
        "by_source": source_metrics,
        "false_positives_sample": false_positives[:25],
        "false_negatives_sample": false_negatives[:25],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="IntentRadar 200-Real-Post Manual Labeling & Eval CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch up to 200 real posts from HN, GitHub, Stack Exchange")
    p_fetch.add_argument("--output", type=Path, default=Path("data/real_posts_200.jsonl"))
    p_fetch.add_argument("--target", type=int, default=200)

    p_label = sub.add_parser("label", help="Interactively label posts in terminal (resumable)")
    p_label.add_argument("--input", type=Path, default=Path("data/real_posts_200.jsonl"))

    p_eval = sub.add_parser("evaluate", help="Compute Precision & Recall on manually labeled JSONL")
    p_eval.add_argument("--input", type=Path, default=Path("data/real_posts_200.jsonl"))
    p_eval.add_argument("--report", type=Path, default=None)

    args = parser.parse_args()

    if args.cmd == "fetch":
        posts = asyncio.run(fetch_real_posts(target_count=args.target))
        save_jsonl(args.output, posts)
        print(f"Saved {len(posts)} real deduplicated posts to {args.output}")
        return 0

    if args.cmd == "label":
        run_interactive_labeling(args.input)
        return 0

    if args.cmd == "evaluate":
        rows = load_jsonl(args.input)
        report = evaluate_labeled_dataset(rows)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Report written to {args.report}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
