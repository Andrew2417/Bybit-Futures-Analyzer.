"""Статистические модели Predictive AI.

- LogisticPredictor: логистическая регрессия на нормированных фичах
  (быстрый базлайн и стабильный «голос» в ensemble).
- EWMAVolForecaster: экспоненциально-взвешенный прогноз волатильности
  (модель RiskMetrics, λ=0.94) + сглаживание ATR.
"""

from __future__ import annotations

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score


class LogisticPredictor:
    def __init__(self, name: str = "stat_logistic", seed: int = 42) -> None:
        self.name = name
        self.model = LogisticRegression(C=0.5, max_iter=500, random_state=seed)
        self.mu: np.ndarray | None = None
        self.sd: np.ndarray | None = None
        self.trained = False

    def fit(self, X: np.ndarray, y: np.ndarray, X_val: np.ndarray | None = None,
            y_val: np.ndarray | None = None) -> dict:
        X = np.nan_to_num(np.asarray(X, float), nan=0.0)
        y = np.asarray(y, int)
        self.mu = X.mean(axis=0)
        self.sd = np.maximum(X.std(axis=0), 1e-9)
        Xs = (X - self.mu) / self.sd
        self.model.fit(Xs, y)
        self.trained = True
        metrics: dict = {}
        if X_val is not None and y_val is not None and len(y_val) > 0:
            proba = self.predict_proba(X_val)
            proba = np.clip(proba, 1e-9, 1 - 1e-9)
            yv = np.asarray(y_val, int)
            metrics = {
                "accuracy": float(np.mean((proba > 0.5).astype(int) == yv)),
                "logloss": float(-np.mean(yv * np.log(proba) + (1 - yv) * np.log(1 - proba))),
                "auc": float(roc_auc_score(yv, proba)) if len(np.unique(yv)) > 1 else 0.5,
            }
        return metrics

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if not self.trained:
            raise RuntimeError("Модель не обучена")
        Xs = (np.nan_to_num(np.asarray(X, float), nan=0.0) - self.mu) / self.sd
        return self.model.predict_proba(Xs)[:, 1]

    def save(self, path: str) -> None:
        import joblib

        joblib.dump({"model": self.model, "mu": self.mu, "sd": self.sd, "name": self.name}, path)

    def load(self, path: str) -> "LogisticPredictor":
        import joblib

        data = joblib.load(path)
        self.model, self.mu, self.sd = data["model"], data["mu"], data["sd"]
        self.trained = True
        return self


class EWMAVolForecaster:
    """Прогноз волатильности: RiskMetrics EWMA + скользящий ATR (статистика)."""

    LAMBDA = 0.94

    def __init__(self) -> None:
        self.last_var: float | None = None

    def update(self, returns: np.ndarray) -> float:
        r = np.asarray(returns, float)
        var = float(np.nanvar(r[: min(50, r.size)]))
        for x in r:
            var = self.LAMBDA * var + (1 - self.LAMBDA) * float(x) ** 2
        self.last_var = var
        return math_sqrt(var)

    def forecast_vol_pct(self, closes: np.ndarray) -> float:
        c = np.asarray(closes, float)
        rets = np.diff(np.log(c))[-100:]
        if rets.size < 10:
            return float("nan")
        return self.update(rets) * 100.0


def math_sqrt(x: float) -> float:
    return float(np.sqrt(max(x, 0.0)))
