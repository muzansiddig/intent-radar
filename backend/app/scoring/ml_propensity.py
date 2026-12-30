"""ML Propensity Training, Calibration, and Evaluation Metrics Engine.

Moves the system from prototype heuristic weights -> data-driven Purchase Probability
prediction as real SalesFeedback outcomes accumulate.
- Uses XGBoost (preferred) -> LightGBM -> scikit-learn GradientBoosting/LogisticRegression fallback.
- Evaluates Precision@K, Conversion Rate, False Positive Rate, Brier Score, ROC-AUC,
  and Calibration Curves.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import pickle
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ModelRun, QualifiedLead
from app.scoring.portable_gbdt import (
    PortableHistGBDT,
    PortableLogisticCalibrated,
    fit_platt_scaler,
    load_portable_model_dict,
    stratified_k_folds,
)

MODELS_DIR = (
    Path("/tmp/ml_artifacts")
    if os.environ.get("VERCEL")
    else Path(__file__).resolve().parent.parent.parent / "ml_artifacts"
)
MODELS_DIR.mkdir(parents=True, exist_ok=True)

FEATURE_ORDER = [
    "purchase_intent",
    "problem_awareness",
    "product_fit",
    "buying_readiness",
    "engagement_signals",
    "recency",
    "signal_count",
    "competitor_count",
]

POSITIVE_OUTCOMES = {
    "interested",
    "requested_demo",
    "requested_quotation",
    "purchased",
}
NEGATIVE_OUTCOMES = {
    "rejected",
    "not_qualified",
}


def lead_to_feature_row(lead: QualifiedLead) -> list[float]:
    ib = lead.intent_breakdown or {}
    fb = lead.fit_breakdown or {}
    return [
        float(ib.get("purchase_intent", lead.intent_score)),
        float(ib.get("problem_awareness", 55.0)),
        float(fb.get("product_fit", lead.fit_score)),
        float(ib.get("buying_readiness", 50.0)),
        float(ib.get("engagement_signals", 40.0)),
        float(ib.get("recency", 75.0)),
        float(lead.signal_count or 1),
        float(fb.get("competitor_signals", 0)),
    ]


class ActivePropensityPredictor:
    def __init__(self, model: Any, version: str):
        self.model = model
        self.version = version

    def predict_probability(self, features: dict[str, float]) -> tuple[float, str]:
        row = [[float(features.get(k, 0.0)) for k in FEATURE_ORDER]]
        prob = float(self.model.predict_proba(row)[0][1])
        return min(0.98, max(0.01, prob)), self.version


def load_active_predictor(db: Session) -> ActivePropensityPredictor | None:
    run = db.execute(
        select(ModelRun).where(ModelRun.is_active.is_(True)).order_by(ModelRun.created_at.desc())
    ).scalar_one_or_none()
    if not run:
        return None
    artifact = Path(run.artifact_path)
    if not artifact.exists():
        return None
    try:
        if artifact.suffix == ".json":
            data = json.loads(artifact.read_text(encoding="utf-8"))
            model = load_portable_model_dict(data)
            return ActivePropensityPredictor(model=model, version=run.model_version)
        with artifact.open("rb") as f:
            model = pickle.load(f)
        return ActivePropensityPredictor(model=model, version=run.model_version)
    except Exception:
        return None


def compute_precision_at_k(scored_labels: list[tuple[float, int]], k: int) -> float | None:
    if not scored_labels:
        return None
    ordered = sorted(scored_labels, key=lambda x: x[0], reverse=True)[:k]
    if not ordered:
        return None
    return round(sum(lbl for _, lbl in ordered) / len(ordered), 4)


def compute_calibration_bins(scored_labels: list[tuple[float, int]], n_bins: int = 5) -> list[dict[str, Any]]:
    if not scored_labels:
        return []
    bins: list[dict[str, Any]] = []
    step = 1.0 / n_bins
    for i in range(n_bins):
        lo, hi = i * step, (i + 1) * step
        items = [
            (p, y)
            for p, y in scored_labels
            if (p >= lo and (p < hi or (i == n_bins - 1 and p <= hi)))
        ]
        if items:
            mean_pred = round(sum(p for p, _ in items) / len(items), 3)
            actual_rate = round(sum(y for _, y in items) / len(items), 3)
        else:
            mean_pred = round((lo + hi) / 2.0, 3)
            actual_rate = None
        bins.append(
            {
                "bin": f"{int(lo * 100)}–{int(hi * 100)}%",
                "count": len(items),
                "predicted_avg": mean_pred,
                "actual_rate": actual_rate,
            }
        )
    return bins


class LightweightLogisticPropensity:
    """Fast, zero-bloat L2-regularized Logistic Regression trained via gradient descent
    when xgboost/lightgbm are not installed, keeping memory footprint tiny on 16GB RAM machines."""

    def __init__(self, lr: float = 0.08, epochs: int = 800, l2: float = 0.05):
        self.lr = lr
        self.epochs = epochs
        self.l2 = l2
        self.weights: list[float] = []
        self.bias: float = 0.0
        self.means: list[float] = []
        self.stds: list[float] = []

    @staticmethod
    def _sigmoid(z: float) -> float:
        z = max(-30.0, min(30.0, z))
        return 1.0 / (1.0 + math.exp(-z))

    def _standardize(self, X: list[list[float]], fit: bool = False) -> list[list[float]]:
        n_feat = len(X[0])
        if fit:
            self.means = [sum(row[j] for row in X) / len(X) for j in range(n_feat)]
            self.stds = []
            for j in range(n_feat):
                var = sum((row[j] - self.means[j]) ** 2 for row in X) / max(1, len(X))
                self.stds.append(math.sqrt(var) if var > 1e-9 else 1.0)
        return [
            [(row[j] - self.means[j]) / self.stds[j] for j in range(n_feat)]
            for row in X
        ]

    def fit(self, X: list[list[float]], y: list[int]) -> "LightweightLogisticPropensity":
        Xs = self._standardize(X, fit=True)
        n = len(Xs)
        m = len(Xs[0])
        self.weights = [0.0] * m
        self.bias = 0.0
        for _ in range(self.epochs):
            grad_w = [0.0] * m
            grad_b = 0.0
            for i in range(n):
                z = self.bias + sum(self.weights[j] * Xs[i][j] for j in range(m))
                err = self._sigmoid(z) - y[i]
                grad_b += err
                for j in range(m):
                    grad_w[j] += err * Xs[i][j]
            self.bias -= self.lr * (grad_b / n)
            for j in range(m):
                self.weights[j] -= self.lr * ((grad_w[j] / n) + self.l2 * self.weights[j])
        return self

    def predict_proba(self, X: list[list[float]]) -> list[list[float]]:
        Xs = self._standardize(X, fit=False)
        out: list[list[float]] = []
        for row in Xs:
            z = self.bias + sum(self.weights[j] * row[j] for j in range(len(self.weights)))
            p = self._sigmoid(z)
            out.append([1.0 - p, p])
        return out

    @property
    def coef_(self) -> list[list[float]]:
        return [self.weights]


def _compute_roc_auc(y_true: list[int], y_score: list[float]) -> float | None:
    pos = [s for s, y in zip(y_score, y_true) if y == 1]
    neg = [s for s, y in zip(y_score, y_true) if y == 0]
    if not pos or not neg:
        return None
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return round(wins / (len(pos) * len(neg)), 4)


def _build_classifier(n_samples: int, n_pos: int, n_neg: int):
    """Select best portable, zero-pickle calibrated tabular classifier:
    - PortableHistGBDT (Newton log-loss GBDT + Platt calibration) when >=30 real samples (>=8/class)
    - PortableLogisticCalibrated (exact L-BFGS-B L2 Logistic Regression) for smaller datasets.
    """
    min_class = min(n_pos, n_neg)
    if n_samples >= 30 and min_class >= 8:
        return (
            PortableHistGBDT(
                n_estimators=100,
                learning_rate=0.06,
                max_depth=3,
                min_samples_leaf=max(5, min_class // 3),
                reg_lambda=2.0,
                subsample=0.85,
                colsample_bytree=0.85,
                early_stopping_rounds=15,
                seed=42,
            ),
            "portable_hist_gbdt",
        )
    return PortableLogisticCalibrated(l2=1.5), "calibrated_logistic_regression"


def train_propensity_model(db: Session, product_id: int | None = None) -> ModelRun:
    """Train a calibrated Purchase Probability model STRICTLY from real SalesFeedback
    outcomes on non-benchmark leads.

    Scientific & Data Integrity Isolation:
    Synthetic benchmark records (`ground_truth_buyer is not None`) are STRICTLY excluded
    from production ML training so benchmark fixtures can never pollute production scoring.
    """
    query = select(QualifiedLead).where(QualifiedLead.ground_truth_buyer.is_(None))
    if product_id is not None:
        query = query.where(QualifiedLead.product_id == product_id)
    leads = db.execute(query).scalars().all()

    X_rows: list[list[float]] = []
    y_rows: list[int] = []

    for lead in leads:
        label: int | None = None
        if lead.latest_outcome in POSITIVE_OUTCOMES:
            label = 1
        elif lead.latest_outcome in NEGATIVE_OUTCOMES:
            label = 0

        if label is not None:
            X_rows.append(lead_to_feature_row(lead))
            y_rows.append(label)

    n_samples = len(y_rows)
    n_pos = sum(y_rows)
    n_neg = n_samples - n_pos

    if n_samples < 8 or n_pos < 2 or n_neg < 2:
        raise ValueError(
            f"Production ML training requires at least 8 REAL non-benchmark leads with logged "
            f"sales outcomes (>=2 positive and >=2 negative). Currently have {n_samples} real "
            f"labeled leads ({n_pos} positive, {n_neg} negative). Synthetic benchmark_100 records "
            f"are strictly isolated and excluded from production training."
        )

    clf, algo_name = _build_classifier(n_samples, n_pos, n_neg)

    # Honest stratified K-fold out-of-fold probability estimates for EVERY algorithm
    X_np = np.asarray(X_rows, dtype=float)
    y_np = np.asarray(y_rows, dtype=int)
    k_folds = min(5, min(n_pos, n_neg))
    eval_probs = [0.5] * n_samples
    oof_logits = np.zeros(n_samples, dtype=float)

    if k_folds >= 2:
        for tr_idx, val_idx in stratified_k_folds(y_np, n_splits=k_folds, seed=42):
            fold_clf, _ = _build_classifier(len(tr_idx), int(np.sum(y_np[tr_idx])), int(np.sum(y_np[tr_idx] == 0)))
            fold_clf.fit(X_np[tr_idx], y_np[tr_idx])
            if isinstance(fold_clf, PortableHistGBDT):
                logits_val = fold_clf.predict_raw(X_np[val_idx])
                oof_logits[val_idx] = logits_val
            preds = fold_clf.predict_proba(X_np[val_idx])
            for idx, pr in zip(val_idx, preds):
                eval_probs[int(idx)] = float(pr[1])
    else:
        clf.fit(X_np, y_np)
        eval_probs = [float(p[1]) for p in clf.predict_proba(X_np)]

    # Fit final production model on all labeled data (+ out-of-fold Platt calibration for GBDT)
    clf.fit(X_np, y_np)
    if isinstance(clf, PortableHistGBDT) and k_folds >= 2:
        clf.platt_a, clf.platt_b = fit_platt_scaler(oof_logits, y_np)
        eval_probs = [float(p) for p in (1.0 / (1.0 + np.exp(-np.clip(clf.platt_a * oof_logits + clf.platt_b, -35, 35))))]

    scored_pairs = list(zip(eval_probs, y_rows))
    p5 = compute_precision_at_k(scored_pairs, 5) or 0.0
    p10 = compute_precision_at_k(scored_pairs, 10) or 0.0
    brier = round(sum((p - y) ** 2 for p, y in scored_pairs) / len(scored_pairs), 4)
    auc = _compute_roc_auc(y_rows, eval_probs)

    # Extract transparent feature importances
    importances: dict[str, float] = {}
    if hasattr(clf, "feature_importances_"):
        raw_imp = [float(v) for v in clf.feature_importances_]
        total = sum(raw_imp) or 1.0
        importances = {
            FEATURE_ORDER[i]: round(raw_imp[i] / total, 4)
            for i in range(len(FEATURE_ORDER))
        }
    elif hasattr(clf, "coef_"):
        coefs = [abs(float(v)) for v in clf.coef_[0]]
        total = sum(coefs) or 1.0
        importances = {
            FEATURE_ORDER[i]: round(coefs[i] / total, 4)
            for i in range(len(FEATURE_ORDER))
        }

    # Deactivate old models & persist new safe JSON artifact (no unsafe pickle)
    existing_runs = db.execute(select(ModelRun)).scalars().all()
    next_num = len(existing_runs) + 1
    for r in existing_runs:
        r.is_active = False

    version = f"ml_{algo_name}_v{next_num}"
    artifact_path = MODELS_DIR / f"{version}.json"
    artifact_path.write_text(json.dumps(clf.to_dict(), ensure_ascii=False), encoding="utf-8")

    model_run = ModelRun(
        model_version=version,
        algorithm=algo_name,
        sample_count=n_samples,
        positive_count=n_pos,
        precision_at_5=p5,
        precision_at_10=p10,
        brier_score=brier,
        roc_auc=auc,
        feature_importances=importances,
        artifact_path=str(artifact_path),
        is_active=True,
    )
    db.add(model_run)
    db.flush()

    # Re-score existing leads with the newly calibrated ML probability
    all_leads = db.execute(select(QualifiedLead)).scalars().all()
    for lead in all_leads:
        row = [lead_to_feature_row(lead)]
        prob = float(clf.predict_proba(row)[0][1])
        lead.purchase_probability = round(min(0.98, max(0.01, prob)), 4)
        lead.scoring_model_version = version

    db.commit()
    db.refresh(model_run)
    return model_run
