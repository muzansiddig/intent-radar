import csv
import io

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import LeadSignalLink, ModelRun, QualifiedLead, RawSignal, SalesFeedback, SignalAssessment
from app.schemas import ModelRunOut, SalesFeedbackCreate, SalesFeedbackOut
from app.search.query_learner import record_user_feedback_on_query
from app.scoring.ml_propensity import (
    LightweightLogisticPropensity,
    NEGATIVE_OUTCOMES,
    POSITIVE_OUTCOMES,
    _compute_roc_auc,
    compute_calibration_bins,
    compute_precision_at_k,
    train_propensity_model,
)

router = APIRouter(tags=["feedback-and-ml"])


class UCISandboxRequest(BaseModel):
    csv_text: str | None = None


@router.post("/api/ml/uci-sandbox")
def run_uci_online_shoppers_sandbox(payload: UCISandboxRequest):
    """Isolated E-Commerce ML Sandbox for testing UCI Online Shoppers Intention CSV.

    Scientific Guardrail:
    Explicitly isolated from the B2B SaaS Scoring Engine — never saved as the active
    B2B production model, because e-commerce session purchase patterns do NOT transfer
    directly to B2B software buying cycles.
    """
    uci_numeric_cols = [
        "Administrative",
        "Administrative_Duration",
        "Informational",
        "Informational_Duration",
        "ProductRelated",
        "ProductRelated_Duration",
        "BounceRates",
        "ExitRates",
        "PageValues",
        "SpecialDay",
    ]
    X_rows: list[list[float]] = []
    y_rows: list[int] = []

    if payload.csv_text and payload.csv_text.strip():
        reader = csv.DictReader(io.StringIO(payload.csv_text.strip()))
        for row in reader:
            rev = str(row.get("Revenue", "")).strip().lower()
            if rev not in ("true", "false", "1", "0"):
                continue
            try:
                feats = [float(row.get(col, 0.0) or 0.0) for col in uci_numeric_cols]
            except ValueError:
                continue
            X_rows.append(feats)
            y_rows.append(1 if rev in ("true", "1") else 0)
            if len(X_rows) >= 2000:
                break
        source_mode = "uploaded_uci_csv"
    else:
        raise HTTPException(
            status_code=400,
            detail=(
                "يرجى لصق أو رفع محتوى ملف UCI Online Shoppers Intention CSV "
                "(يحتوي على أعمدة ProductRelated, PageValues, BounceRates, ExitRates, Revenue)."
            ),
        )

    if len(X_rows) < 20 or sum(y_rows) < 3 or (len(y_rows) - sum(y_rows)) < 3:
        raise HTTPException(
            status_code=400,
            detail="الملف يحتاج على الأقل 20 جلسة (مع 3 حالات شراء و3 حالات عدم شراء على الأقل).",
        )

    # 80/20 train/test split for honest out-of-sample evaluation
    split_idx = int(len(X_rows) * 0.8)
    X_train, y_train = X_rows[:split_idx], y_rows[:split_idx]
    X_test, y_test = X_rows[split_idx:], y_rows[split_idx:]

    clf = LightweightLogisticPropensity(lr=0.1, epochs=600, l2=0.02)
    clf.fit(X_train, y_train)
    probs = [float(p[1]) for p in clf.predict_proba(X_test)]

    scored = list(zip(probs, y_test))
    brier = round(sum((p - y) ** 2 for p, y in scored) / len(scored), 4)
    auc = _compute_roc_auc(y_test, probs)
    p10 = compute_precision_at_k(scored, 10)
    p20 = compute_precision_at_k(scored, 20)
    coefs = [abs(w) for w in clf.coef_[0]]
    total_w = sum(coefs) or 1.0
    importances = {
        uci_numeric_cols[i]: round(coefs[i] / total_w, 4) for i in range(len(uci_numeric_cols))
    }

    return {
        "sandbox_mode": source_mode,
        "scientific_isolation_warning": (
            "تنبيه علمي: هذا النموذج مدرّب ومعزول في بيئة تجارب التجارة الإلكترونية (UCI Online Shoppers) "
            "فقط لاختبار المعايرة، ولا يُفعَّل أبداً لتقييم عملاء B2B SaaS."
        ),
        "total_sessions": len(X_rows),
        "train_sessions": len(X_train),
        "test_sessions": len(X_test),
        "positive_rate_pct": round((sum(y_rows) / len(y_rows)) * 100.0, 2),
        "brier_score": brier,
        "roc_auc": auc,
        "precision_at_10": p10,
        "precision_at_20": p20,
        "calibration_bins": compute_calibration_bins(scored, n_bins=5),
        "feature_importances": importances,
    }


@router.post("/api/leads/{lead_id}/feedback", response_model=SalesFeedbackOut, status_code=201)
def record_sales_feedback(
    lead_id: int,
    payload: SalesFeedbackCreate,
    db: Session = Depends(get_db),
):
    lead = db.get(QualifiedLead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Qualified lead not found")

    event = SalesFeedback(
        lead_id=lead.id,
        outcome=payload.outcome,
        notes=payload.notes,
        deal_value_usd=payload.deal_value_usd,
    )
    db.add(event)
    lead.latest_outcome = payload.outcome
    db.commit()
    db.refresh(event)

    # Thompson Sampling learning: update Beta(1 + correct, 1 + wrong) STRICTLY from human user feedback
    is_pos = payload.outcome in POSITIVE_OUTCOMES
    is_neg = payload.outcome in NEGATIVE_OUTCOMES
    if is_pos or is_neg:
        linked_qids = db.execute(
            select(RawSignal.query_id)
            .join(SignalAssessment, SignalAssessment.raw_signal_id == RawSignal.id)
            .join(LeadSignalLink, LeadSignalLink.assessment_id == SignalAssessment.id)
            .where(LeadSignalLink.lead_id == lead.id, RawSignal.query_id.is_not(None))
        ).scalars().all()
        for qid in set(linked_qids):
            if qid is not None:
                record_user_feedback_on_query(db, int(qid), is_correct=is_pos)

    return event


@router.post("/api/ml/train", response_model=ModelRunOut)
def train_ml_propensity(product_id: int | None = None, db: Session = Depends(get_db)):
    try:
        return train_propensity_model(db, product_id=product_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/ml/models", response_model=list[ModelRunOut])
def list_ml_models(db: Session = Depends(get_db)):
    return db.execute(
        select(ModelRun).order_by(ModelRun.created_at.desc())
    ).scalars().all()
