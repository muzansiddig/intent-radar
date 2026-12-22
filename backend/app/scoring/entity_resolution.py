"""Deduplication & Fuzzy Entity Resolution across multiple sources.

Prevents duplicate leads for the same buyer/company across Reddit, HN, Reviews,
Job Posts, and Web Crawls. When multiple signals match the same entity, they are
merged so Active Qualification naturally upgrades the lead as evidence accumulates.
"""

from __future__ import annotations

import hashlib
import re

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import QualifiedLead, SignalAssessment

LEGAL_SUFFIXES = re.compile(
    r"\b(?:inc\.?|llc|ltd\.?|limited|corp\.?|corporation|gmbh|co\.?|company|plc|sarl|sa|fzco)\b",
    flags=re.I,
)
ARABIC_PREFIXES = re.compile(r"^(?:شركة|مؤسسة|مجموعة)\s+")


def compute_content_hash(source_url: str, raw_text: str) -> str:
    payload = f"{source_url.strip().lower()}::{' '.join(raw_text.lower().split())[:600]}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_text_fingerprint(raw_text: str) -> str:
    """URL-independent normalized content fingerprint to detect reposts across different URLs."""
    norm = re.sub(r"[^a-z0-9\u0600-\u06FF\s]", " ", (raw_text or "").lower())
    compact = " ".join(norm.split())[:600]
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()


def is_duplicate_evidence(
    new_assessment: SignalAssessment,
    new_text_fingerprint: str,
    existing_assessments: list[SignalAssessment],
    similarity_threshold: float = 90.0,
) -> bool:
    """Detect whether an incoming signal is a duplicate/repost of already-recorded evidence
    for the same entity, preventing duplicate score inflation."""
    new_quote = " ".join((new_assessment.evidence_quote or "").lower().split())
    new_url = (new_assessment.evidence_url or "").strip().lower()

    for existing in existing_assessments:
        if new_url and new_url == (existing.evidence_url or "").strip().lower():
            return True
        existing_fp = (existing.extracted_signals or {}).get("text_fingerprint")
        if existing_fp and new_text_fingerprint and existing_fp == new_text_fingerprint:
            return True
        ex_quote = " ".join((existing.evidence_quote or "").lower().split())
        if new_quote and ex_quote and fuzz.ratio(new_quote, ex_quote) >= similarity_threshold:
            return True
    return False


def normalize_entity_name(name: str) -> str:
    cleaned = name.strip().lower()
    cleaned = ARABIC_PREFIXES.sub("", cleaned)
    cleaned = LEGAL_SUFFIXES.sub("", cleaned)
    cleaned = re.sub(r"[^a-z0-9\u0600-\u06FF\s]", " ", cleaned)
    return " ".join(cleaned.split())


def find_matching_lead(
    db: Session,
    product_id: int,
    entity_name: str,
    entity_domain: str | None,
    fuzzy_threshold: float = 86.0,
) -> QualifiedLead | None:
    """Resolve entity against existing QualifiedLeads for the same product.

    1. Exact domain match (highest confidence)
    2. Exact normalized name match
    3. Fuzzy token_sort_ratio >= fuzzy_threshold (skips generic 'unidentified' labels)
    """
    norm = normalize_entity_name(entity_name)
    if entity_domain:
        domain_match = db.execute(
            select(QualifiedLead).where(
                QualifiedLead.product_id == product_id,
                QualifiedLead.entity_domain == entity_domain.lower(),
            )
        ).scalar_one_or_none()
        if domain_match:
            return domain_match

    if not norm or "unidentified prospect" in norm:
        return None

    exact = db.execute(
        select(QualifiedLead).where(
            QualifiedLead.product_id == product_id,
            QualifiedLead.normalized_entity == norm,
        )
    ).scalar_one_or_none()
    if exact:
        return exact

    candidates = db.execute(
        select(QualifiedLead).where(QualifiedLead.product_id == product_id)
    ).scalars().all()

    best_match: QualifiedLead | None = None
    best_score = 0.0
    for lead in candidates:
        if not lead.normalized_entity or "unidentified prospect" in lead.normalized_entity:
            continue
        score = fuzz.token_sort_ratio(norm, lead.normalized_entity)
        if score >= fuzzy_threshold and score > best_score:
            best_score = score
            best_match = lead
    return best_match
