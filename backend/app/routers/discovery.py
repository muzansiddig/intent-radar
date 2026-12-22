from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.crawlers import get_crawler_capabilities
from app.agents.qualification_agent import get_active_llm_provider
from app.connectors.registry import list_connectors_metadata
from app.database import get_db
from app.models import DiscoveryRun, RawSignal, SignalAssessment
from app.pipeline import execute_discovery_pipeline
from app.schemas import DiscoveryRunOut, DiscoveryRunRequest

router = APIRouter(prefix="/api/discovery", tags=["discovery"])


@router.get("/connectors")
def list_source_connectors():
    """List all independent Source Connectors with their intent-strength tiers & policies."""
    return list_connectors_metadata()


@router.get("/capabilities")
def discovery_capabilities():
    return {
        "crawlers": get_crawler_capabilities(),
        "ai_extraction": get_active_llm_provider(),
        "agent_orchestrator": "langgraph",
        "connectors_count": len(list_connectors_metadata()),
    }


@router.post("/run", response_model=DiscoveryRunOut)
def trigger_discovery_run(payload: DiscoveryRunRequest, db: Session = Depends(get_db)):
    try:
        return execute_discovery_pipeline(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/runs", response_model=list[DiscoveryRunOut])
def list_discovery_runs(product_id: int | None = None, db: Session = Depends(get_db)):
    q = select(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).limit(30)
    if product_id is not None:
        q = q.where(DiscoveryRun.product_id == product_id)
    return db.execute(q).scalars().all()


@router.get("/runs/{run_id}/signals")
def list_run_signals(run_id: int, status: str | None = None, db: Session = Depends(get_db)):
    """Inspect all Raw Signals and Qualification verdicts (including rejected/revisit items)."""
    run = db.get(DiscoveryRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Discovery run not found")
    rows = db.execute(
        select(RawSignal, SignalAssessment)
        .outerjoin(SignalAssessment, SignalAssessment.raw_signal_id == RawSignal.id)
        .where(RawSignal.run_id == run_id)
        .order_by(RawSignal.id.asc())
    ).all()
    results = []
    for raw, assess in rows:
        if status and (not assess or assess.verification_status != status):
            continue
        results.append(
            {
                "raw_signal_id": raw.id,
                "source_type": raw.source_type,
                "source_url": raw.source_url,
                "source_title": raw.source_title,
                "crawler_engine": raw.crawler_engine,
                "ground_truth_buyer": raw.ground_truth_buyer,
                "entity_name": assess.entity_name if assess else None,
                "intent_type": assess.intent_type if assess else None,
                "content_category": assess.content_category if assess else None,
                "evidence_quote": assess.evidence_quote if assess else None,
                "evidence_verified": assess.evidence_verified if assess else False,
                "verification_status": assess.verification_status if assess else "pending",
                "rejection_reason": assess.rejection_reason if assess else None,
                "confidence": assess.confidence if assess else 0.0,
            }
        )
    return results
