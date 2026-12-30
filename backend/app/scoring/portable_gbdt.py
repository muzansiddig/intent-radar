"""Portable, Zero-Pickle, Platt-Calibrated Tabular ML Models (Pure NumPy + SciPy).

Provides:
- PortableLogisticCalibrated: exact L-BFGS-B L2 Logistic Regression with standardization.
- PortableHistGBDT: second-order log-loss Histogram Gradient Boosted Decision Trees
  (XGBoost/LightGBM Newton formulation) with column subsampling, row subsampling,
  optional validation early stopping, and out-of-fold Platt sigmoid calibration.
- 100% JSON serializable (`to_dict` / `from_dict`) — zero unsafe `pickle` required and
  immune to OS native-extension DLL blocks (Windows Smart App Control / serverless).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.optimize import minimize


def sigmoid_vec(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35.0, 35.0)))


def stratified_k_folds(y: np.ndarray, n_splits: int = 5, seed: int = 42) -> list[tuple[np.ndarray, np.ndarray]]:
    rng = np.random.default_rng(seed)
    pos = np.where(y == 1)[0]
    neg = np.where(y == 0)[0]
    rng.shuffle(pos)
    rng.shuffle(neg)
    k = max(2, min(n_splits, len(pos), len(neg)))
    pos_chunks = np.array_split(pos, k)
    neg_chunks = np.array_split(neg, k)
    folds: list[tuple[np.ndarray, np.ndarray]] = []
    for i in range(k):
        val = np.concatenate([pos_chunks[i], neg_chunks[i]])
        tr = np.concatenate(
            [pos_chunks[j] for j in range(k) if j != i]
            + [neg_chunks[j] for j in range(k) if j != i]
        )
        rng.shuffle(tr)
        rng.shuffle(val)
        folds.append((tr, val))
    return folds


def fit_platt_scaler(logits: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Fit Platt sigmoid parameters (a, b) minimizing regularized log-loss on OOF logits."""
    y_f = y.astype(float)
    eps = 1e-12

    def loss_fn(ab: np.ndarray) -> float:
        a, b = ab[0], ab[1]
        p = sigmoid_vec(a * logits + b)
        nll = -float(np.mean(y_f * np.log(p + eps) + (1.0 - y_f) * np.log(1.0 - p + eps)))
        # Tiny prior toward identity (a=1, b=0) to prevent overfitting on tiny datasets
        return nll + 1e-4 * ((a - 1.0) ** 2 + b * b)

    res = minimize(loss_fn, np.array([1.0, 0.0]), method="Nelder-Mead", options={"maxiter": 400})
    a_val = max(0.05, min(10.0, float(res.x[0])))
    b_val = max(-10.0, min(10.0, float(res.x[1])))
    return a_val, b_val


class PortableLogisticCalibrated:
    """L2-regularized Logistic Regression solved with exact L-BFGS-B + standardization."""

    model_kind = "portable_logistic_l2"

    def __init__(self, l2: float = 1.0):
        self.l2 = float(l2)
        self.means: list[float] = []
        self.stds: list[float] = []
        self.weights: list[float] = []
        self.bias: float = 0.0

    def _standardize(self, X: np.ndarray, fit: bool = False) -> np.ndarray:
        if fit:
            mu = np.mean(X, axis=0)
            sd = np.std(X, axis=0)
            sd[sd < 1e-8] = 1.0
            self.means = [float(v) for v in mu]
            self.stds = [float(v) for v in sd]
        mu_arr = np.asarray(self.means, dtype=float)
        sd_arr = np.asarray(self.stds, dtype=float)
        return (X - mu_arr) / sd_arr

    def fit(self, X: Any, y: Any) -> "PortableLogisticCalibrated":
        X_arr = np.asarray(X, dtype=float)
        y_arr = np.asarray(y, dtype=float)
        Xs = self._standardize(X_arr, fit=True)
        n, d = Xs.shape
        eps = 1e-12

        def loss_and_grad(params: np.ndarray) -> tuple[float, np.ndarray]:
            w = params[:d]
            b = params[d]
            p = sigmoid_vec(Xs @ w + b)
            loss = -float(np.mean(y_arr * np.log(p + eps) + (1.0 - y_arr) * np.log(1.0 - p + eps)))
            loss += 0.5 * (self.l2 / n) * float(np.dot(w, w))
            diff = (p - y_arr) / n
            gw = Xs.T @ diff + (self.l2 / n) * w
            gb = float(np.sum(diff))
            return loss, np.append(gw, gb)

        res = minimize(loss_and_grad, np.zeros(d + 1), jac=True, method="L-BFGS-B", options={"maxiter": 400})
        self.weights = [float(v) for v in res.x[:d]]
        self.bias = float(res.x[d])
        return self

    def predict_positive(self, X: Any) -> np.ndarray:
        X_arr = np.asarray(X, dtype=float)
        Xs = self._standardize(X_arr, fit=False)
        w = np.asarray(self.weights, dtype=float)
        return sigmoid_vec(Xs @ w + self.bias)

    def predict_proba(self, X: Any) -> list[list[float]]:
        probs = self.predict_positive(X)
        return [[float(1.0 - p), float(p)] for p in probs]

    @property
    def coef_(self) -> list[list[float]]:
        return [list(self.weights)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_kind": self.model_kind,
            "l2": self.l2,
            "means": self.means,
            "stds": self.stds,
            "weights": self.weights,
            "bias": self.bias,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PortableLogisticCalibrated":
        obj = cls(l2=float(data.get("l2", 1.0)))
        obj.means = [float(v) for v in data["means"]]
        obj.stds = [float(v) for v in data["stds"]]
        obj.weights = [float(v) for v in data["weights"]]
        obj.bias = float(data["bias"])
        return obj


class PortableHistGBDT:
    """Histogram Gradient Boosted Decision Trees (XGBoost/LightGBM Newton log-loss splits)
    with feature & row subsampling, early stopping, and optional Platt calibration."""

    model_kind = "portable_hist_gbdt"

    def __init__(
        self,
        n_estimators: int = 160,
        learning_rate: float = 0.05,
        max_depth: int = 4,
        min_samples_leaf: int = 20,
        reg_lambda: float = 3.0,
        n_bins: int = 32,
        subsample: float = 0.8,
        colsample_bytree: float = 0.8,
        early_stopping_rounds: int | None = 20,
        seed: int = 42,
    ):
        self.n_estimators = int(n_estimators)
        self.learning_rate = float(learning_rate)
        self.max_depth = int(max_depth)
        self.min_samples_leaf = int(min_samples_leaf)
        self.reg_lambda = float(reg_lambda)
        self.n_bins = int(n_bins)
        self.subsample = float(subsample)
        self.colsample_bytree = float(colsample_bytree)
        self.early_stopping_rounds = early_stopping_rounds
        self.seed = int(seed)
        self.base_score: float = 0.0
        self.trees: list[dict[str, Any]] = []
        self.feature_gains_: list[float] = []
        self.platt_a: float = 1.0
        self.platt_b: float = 0.0

    def _fit_tree(
        self,
        X_binned: np.ndarray,
        g: np.ndarray,
        h: np.ndarray,
        idx: np.ndarray,
        feat_subset: np.ndarray,
        thresholds: list[np.ndarray],
        gains_acc: np.ndarray,
        depth: int,
    ) -> dict[str, Any]:
        G = float(np.sum(g[idx]))
        H = float(np.sum(h[idx]))
        leaf_val = -G / (H + self.reg_lambda)
        if depth >= self.max_depth or len(idx) < 2 * self.min_samples_leaf:
            return {"leaf": round(leaf_val, 6)}

        parent_score = (G * G) / (H + self.reg_lambda)
        best_gain = 1e-6
        best_feat = -1
        best_bin = -1

        g_sub = g[idx]
        h_sub = h[idx]
        n_idx = len(idx)

        for f_idx in feat_subset:
            fi = int(f_idx)
            thrs = thresholds[fi]
            k_thrs = len(thrs)
            if k_thrs == 0:
                continue
            bins_col = X_binned[idx, fi]
            n_buckets = k_thrs + 1
            cnt_hist = np.bincount(bins_col, minlength=n_buckets)
            g_hist = np.bincount(bins_col, weights=g_sub, minlength=n_buckets)
            h_hist = np.bincount(bins_col, weights=h_sub, minlength=n_buckets)

            cnt_l = np.cumsum(cnt_hist[:-1])
            cnt_r = n_idx - cnt_l
            valid = (cnt_l >= self.min_samples_leaf) & (cnt_r >= self.min_samples_leaf)
            if not np.any(valid):
                continue

            G_l = np.cumsum(g_hist[:-1])
            H_l = np.cumsum(h_hist[:-1])
            G_r = G - G_l
            H_r = H - H_l
            gains = 0.5 * (
                (G_l * G_l) / (H_l + self.reg_lambda)
                + (G_r * G_r) / (H_r + self.reg_lambda)
                - parent_score
            )
            gains = np.where(valid, gains, -1.0)
            cand_bin = int(np.argmax(gains))
            cand_gain = float(gains[cand_bin])
            if cand_gain > best_gain:
                best_gain = cand_gain
                best_feat = fi
                best_bin = cand_bin

        if best_feat == -1:
            return {"leaf": round(leaf_val, 6)}

        gains_acc[best_feat] += best_gain
        best_thr = float(thresholds[best_feat][best_bin])
        left_mask = X_binned[idx, best_feat] <= best_bin
        left_idx = idx[left_mask]
        right_idx = idx[~left_mask]
        return {
            "f": best_feat,
            "t": round(best_thr, 6),
            "l": self._fit_tree(X_binned, g, h, left_idx, feat_subset, thresholds, gains_acc, depth + 1),
            "r": self._fit_tree(X_binned, g, h, right_idx, feat_subset, thresholds, gains_acc, depth + 1),
        }

    def _predict_tree_vec(self, tree: dict[str, Any], X: np.ndarray) -> np.ndarray:
        if "leaf" in tree:
            return np.full(X.shape[0], tree["leaf"], dtype=float)
        mask = X[:, tree["f"]] <= tree["t"]
        out = np.empty(X.shape[0], dtype=float)
        if np.any(mask):
            out[mask] = self._predict_tree_vec(tree["l"], X[mask])
        if np.any(~mask):
            out[~mask] = self._predict_tree_vec(tree["r"], X[~mask])
        return out

    def fit(
        self,
        X: Any,
        y: Any,
        eval_set: tuple[Any, Any] | None = None,
    ) -> "PortableHistGBDT":
        X_arr = np.asarray(X, dtype=float)
        y_arr = np.asarray(y, dtype=float)
        rng = np.random.default_rng(self.seed)

        n, d = X_arr.shape
        gains_acc = np.zeros(d, dtype=float)
        p0 = float(np.clip(np.mean(y_arr), 1e-4, 1.0 - 1e-4))
        self.base_score = math.log(p0 / (1.0 - p0))

        # Pre-bin all features once using quantile thresholds (LightGBM histogram algorithm)
        thresholds: list[np.ndarray] = []
        X_binned = np.zeros((n, d), dtype=np.int32)
        qs = np.linspace(0.02, 0.98, self.n_bins)
        for j in range(d):
            col = X_arr[:, j]
            uniq = np.unique(col)
            if len(uniq) <= 1:
                thresholds.append(np.array([], dtype=float))
            else:
                thrs = (
                    (uniq[:-1] + uniq[1:]) / 2.0
                    if len(uniq) <= self.n_bins
                    else np.unique(np.quantile(col, qs))
                )
                thresholds.append(thrs)
                # bin b means value <= thrs[b] (with searchsorted side='left')
                X_binned[:, j] = np.searchsorted(thrs, col, side="left")

        raw_pred = np.full(n, self.base_score, dtype=float)
        self.trees = []

        X_val = np.asarray(eval_set[0], dtype=float) if eval_set is not None else None
        y_val = np.asarray(eval_set[1], dtype=float) if eval_set is not None else None
        val_raw = np.full(len(y_val), self.base_score, dtype=float) if y_val is not None else None
        best_val_loss = float("inf")
        best_iter = 0
        no_improve = 0
        eps = 1e-12

        n_col = max(1, int(round(d * self.colsample_bytree)))
        all_feats = np.arange(d)

        for step in range(1, self.n_estimators + 1):
            p = sigmoid_vec(raw_pred)
            g = p - y_arr
            h = np.maximum(p * (1.0 - p), 1e-6)
            sub_size = max(2 * self.min_samples_leaf, int(n * self.subsample))
            sub_idx = rng.choice(n, size=min(n, sub_size), replace=False)
            feat_subset = (
                rng.choice(all_feats, size=n_col, replace=False) if n_col < d else all_feats
            )
            tree = self._fit_tree(X_binned, g, h, sub_idx, feat_subset, thresholds, gains_acc, depth=0)
            self.trees.append(tree)
            raw_pred += self.learning_rate * self._predict_tree_vec(tree, X_arr)

            if X_val is not None and y_val is not None and val_raw is not None:
                val_raw += self.learning_rate * self._predict_tree_vec(tree, X_val)
                pv = sigmoid_vec(val_raw)
                vloss = -float(np.mean(y_val * np.log(pv + eps) + (1.0 - y_val) * np.log(1.0 - pv + eps)))
                if vloss < best_val_loss - 1e-5:
                    best_val_loss = vloss
                    best_iter = step
                    no_improve = 0
                else:
                    no_improve += 1
                    if self.early_stopping_rounds and no_improve >= self.early_stopping_rounds:
                        break

        if best_iter > 0 and best_iter < len(self.trees):
            self.trees = self.trees[:best_iter]

        total_g = float(np.sum(gains_acc)) or 1.0
        self.feature_gains_ = [round(float(v / total_g), 6) for v in gains_acc]
        return self

    def predict_raw(self, X: Any) -> np.ndarray:
        X_arr = np.asarray(X, dtype=float)
        raw = np.full(X_arr.shape[0], self.base_score, dtype=float)
        for tree in self.trees:
            raw += self.learning_rate * self._predict_tree_vec(tree, X_arr)
        return raw

    def predict_positive(self, X: Any) -> np.ndarray:
        return sigmoid_vec(self.platt_a * self.predict_raw(X) + self.platt_b)

    def predict_proba(self, X: Any) -> list[list[float]]:
        probs = self.predict_positive(X)
        return [[float(1.0 - p), float(p)] for p in probs]

    @property
    def feature_importances_(self) -> list[float]:
        return list(self.feature_gains_)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_kind": self.model_kind,
            "learning_rate": self.learning_rate,
            "base_score": self.base_score,
            "platt_a": self.platt_a,
            "platt_b": self.platt_b,
            "feature_gains": self.feature_gains_,
            "trees": self.trees,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PortableHistGBDT":
        obj = cls(learning_rate=float(data.get("learning_rate", 0.05)))
        obj.base_score = float(data["base_score"])
        obj.platt_a = float(data.get("platt_a", 1.0))
        obj.platt_b = float(data.get("platt_b", 0.0))
        obj.feature_gains_ = [float(v) for v in data.get("feature_gains", [])]
        obj.trees = list(data["trees"])
        return obj


def load_portable_model_dict(data: dict[str, Any]):
    kind = data.get("model_kind")
    if kind == PortableHistGBDT.model_kind:
        return PortableHistGBDT.from_dict(data)
    if kind == PortableLogisticCalibrated.model_kind:
        return PortableLogisticCalibrated.from_dict(data)
    raise ValueError(f"Unsupported portable model_kind: {kind}")
