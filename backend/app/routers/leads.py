import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from app.agents.enrichment import enrich_qualified_lead
from app.database import get_db
from app.models import LeadSignalLink, QualifiedLead
from app.schemas import (
    QualifiedLeadContract,
    QualifiedLeadDetailOut,
    QualifiedLeadOut,
    SalesFeedbackOut,
    SignalAssessmentOut,
)
from app.security import neutralize_csv_cell

router = APIRouter(prefix="/api/leads", tags=["leads"])


def _to_strict_contract(lead: QualifiedLead) -> QualifiedLeadContract:
    return QualifiedLeadContract(
        entity=lead.entity,
        signal=lead.signal,
        intent_type=lead.intent_type,
        evidence_url=lead.evidence_url,
        evidence_date=lead.evidence_date,
        intent_score=int(round(lead.intent_score)),
        fit_score=int(round(lead.fit_score)),
        purchase_probability=round(float(lead.purchase_probability), 4),
        verification_status=lead.verification_status,
        enrichment_status=lead.enrichment_status,
    )


@router.get("", response_model=list[QualifiedLeadOut])
def list_leads(
    product_id: int | None = None,
    priority_tier: str | None = None,
    enrichment_status: str | None = None,
    intent_type: str | None = None,
    outcome: str | None = None,
    sort_by: str = Query(
        default="priority_score",
        pattern="^(priority_score|purchase_probability|intent_score|fit_score|updated_at)$",
    ),
    db: Session = Depends(get_db),
):
    q = select(QualifiedLead)
    if product_id is not None:
        q = q.where(QualifiedLead.product_id == product_id)
    if priority_tier:
        q = q.where(QualifiedLead.priority_tier == priority_tier)
    if enrichment_status:
        q = q.where(QualifiedLead.enrichment_status == enrichment_status)
    if intent_type:
        q = q.where(QualifiedLead.intent_type == intent_type)
    if outcome:
        q = q.where(QualifiedLead.latest_outcome == outcome)

    sort_col = getattr(QualifiedLead, sort_by)
    q = q.order_by(desc(sort_col), desc(QualifiedLead.purchase_probability))
    return db.execute(q).scalars().all()


@router.get("/export/json", response_model=list[QualifiedLeadContract])
def export_leads_strict_json(
    product_id: int | None = None,
    min_priority_score: float = 0.0,
    db: Session = Depends(get_db),
):
    """Export ranked buyer candidates in the strict JSON contract format."""
    q = (
        select(QualifiedLead)
        .where(QualifiedLead.priority_score >= min_priority_score)
        .order_by(desc(QualifiedLead.priority_score))
    )
    if product_id is not None:
        q = q.where(QualifiedLead.product_id == product_id)
    leads = db.execute(q).scalars().all()
    return [_to_strict_contract(lead) for lead in leads]


@router.get("/outcomes-dataset")
def export_customer_outcomes_dataset(
    product_id: int | None = None,
    format: str = Query(default="json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
):
    """Dedicated proprietary Customer Outcomes Dataset (ground-truth training asset):
    Lead ID | Source | Entity | Intent signal | Intent score | Fit score |
    Contacted | Responded | Demo requested | Purchased | Purchase date
    """
    q = (
        select(QualifiedLead)
        .options(
            joinedload(QualifiedLead.signal_links).joinedload(LeadSignalLink.assessment),
            joinedload(QualifiedLead.feedback_events),
        )
        .execution_options(populate_existing=True)
        .order_by(desc(QualifiedLead.priority_score))
    )
    if product_id is not None:
        q = q.where(QualifiedLead.product_id == product_id)
    lead_rows = db.execute(q).unique().scalars().all()

    dataset = []
    for lead in lead_rows:
        outcomes_seen = {ev.outcome for ev in lead.feedback_events}
        if lead.latest_outcome and lead.latest_outcome != "uncontacted":
            outcomes_seen.add(lead.latest_outcome)

        # Infer funnel progression cleanly from recorded sales feedback events
        purchased_ev = next((ev for ev in lead.feedback_events if ev.outcome == "purchased"), None)
        purchased = "purchased" in outcomes_seen
        demo_requested = bool(
            outcomes_seen & {"requested_demo", "requested_quotation", "purchased"}
        )
        responded = bool(
            outcomes_seen & {"responded", "interested", "requested_demo", "requested_quotation", "purchased"}
        )
        contacted = bool(outcomes_seen - {"uncontacted"})

        primary_source = "unknown"
        if lead.signal_links:
            first_assess = lead.signal_links[0].assessment
            if first_assess and first_assess.extracted_signals:
                primary_source = str(first_assess.extracted_signals.get("source_type", "unknown"))

        dataset.append(
            {
                "lead_id": lead.id,
                "entity": lead.entity,
                "source": primary_source,
                "intent_signal": lead.signal,
                "intent_type": lead.intent_type,
                "intent_score": round(float(lead.intent_score), 1),
                "fit_score": round(float(lead.fit_score), 1),
                "purchase_probability": round(float(lead.purchase_probability), 4),
                "contacted": "Yes" if contacted else "No",
                "responded": "Yes" if responded else "No",
                "demo_requested": "Yes" if demo_requested else "No",
                "purchased": "Yes" if purchased else "No",
                "purchase_date": purchased_ev.created_at.date().isoformat() if purchased_ev else "",
                "latest_outcome": lead.latest_outcome,
            }
        )

    if format == "csv":
        buf = io.StringIO()
        fieldnames = [
            "lead_id",
            "entity",
            "source",
            "intent_signal",
            "intent_type",
            "intent_score",
            "fit_score",
            "purchase_probability",
            "contacted",
            "responded",
            "demo_requested",
            "purchased",
            "purchase_date",
            "latest_outcome",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for row in dataset:
            writer.writerow({k: neutralize_csv_cell(v) for k, v in row.items()})
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=customer_outcomes_dataset.csv"},
        )

    return dataset


@router.get("/{lead_id}", response_model=QualifiedLeadDetailOut)
def get_lead_detail(lead_id: int, db: Session = Depends(get_db)):
    lead = db.execute(
        select(QualifiedLead)
        .options(
            joinedload(QualifiedLead.signal_links).joinedload(LeadSignalLink.assessment),
            joinedload(QualifiedLead.feedback_events),
        )
        .where(QualifiedLead.id == lead_id)
    ).unique().scalar_one_or_none()
    if not lead:
        raise HTTPException(status_code=404, detail="Qualified lead not found")

    assessments = [
        SignalAssessmentOut.model_validate(link.assessment)
        for link in lead.signal_links
        if link.assessment is not None
    ]
    feedbacks = [
        SalesFeedbackOut.model_validate(ev)
        for ev in sorted(lead.feedback_events, key=lambda x: x.created_at, reverse=True)
    ]

    base = QualifiedLeadOut.model_validate(lead).model_dump()
    return QualifiedLeadDetailOut(
        **base,
        assessments=assessments,
        feedback_events=feedbacks,
        strict_json=_to_strict_contract(lead),
    )


@router.post("/{lead_id}/approve-enrichment", response_model=QualifiedLeadOut)
def manually_approve_enrichment(lead_id: int, db: Session = Depends(get_db)):
    """Human-in-the-loop verification: promote a 60-79 lead to enrichment_status='approved'."""
    lead = db.get(QualifiedLead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if lead.enrichment_status == "enriched":
        return lead
    lead.enrichment_status = "approved"
    lead.verification_status = "verified"
    db.commit()
    db.refresh(lead)
    return lead


@router.post("/{lead_id}/enrich", response_model=QualifiedLeadOut)
def trigger_selective_enrichment(
    lead_id: int,
    allow_live_domain_probe: bool = False,
    db: Session = Depends(get_db),
):
    """Execute Selective Enrichment ONLY if the lead passed Active Qualification (approved)."""
    lead = db.execute(
        select(QualifiedLead)
        .options(joinedload(QualifiedLead.signal_links).joinedload(LeadSignalLink.assessment))
        .where(QualifiedLead.id == lead_id)
    ).unique().scalar_one_or_none()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    assessments = [link.assessment for link in lead.signal_links if link.assessment is not None]
    try:
        enrich_qualified_lead(
            lead,
            assessments,
            allow_live_domain_probe=allow_live_domain_probe,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()
    db.refresh(lead)
    return lead
