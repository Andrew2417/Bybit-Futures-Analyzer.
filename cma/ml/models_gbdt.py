"""Градиентный бустинг для Predictive AI.

Основная реализация — HistGradientBoosting (scikit-learn): тот же алгоритм
семейства LightGBM (histogram-based gradient boosting), без внешних зависимостей.
Если установлены lightgbm/xgboost — используются они (опциональные зависимости).

Интерфейс единый: fit / predict_proba / save / load — что позволяет без
перекодировки заменить лёгкие модели на более производительные (ТЗ раздел 2).
"""

from __future__ import annotations

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import roc_auc_score

try:  # опциональные ускорители
    import lightgbm as lgb  # type: ignore

    HAS_LGB = True
except ImportError:
    HAS_LGB = False

try:
    import xgboost as xgb  # type: ignore

    HAS_XGB = True
except ImportError:
    HAS_XGB = False


class GBDTClassifier:
    """Бинарный классификатор на градиентном бустинге."""

    def __init__(self, name: str, booster: str = "hist_gb", random_state: int = 42) -> None:
        self.name = name
        self.booster = booster
        self.random_state = random_state
        self.model: HistGradientBoostingClassifier | object | None = None
        self.importances: np.ndarray | None = None

    def fit(self, X: np.ndarray, y: np.ndarray, X_val: np.ndarray | None = None,
            y_val: np.ndarray | None = None) -> dict:
        X = np.nan_to_num(np.asarray(X, float), nan=0.0)
        y = np.asarray(y, int)
        if self.booster == "lightgbm" and HAS_LGB:
            self.model = lgb.LGBMClassifier(
                n_estimators=300, learning_rate=0.05, num_leaves=31, subsample=0.8,
                colsample_bytree=0.8, random_state=self.random_state, verbose=-1,
            )
        elif self.booster == "xgboost" and HAS_XGB:
            self.model = xgb.XGBClassifier(
                n_estimators=300, max_depth=5, learning_rate=0.05, subsample=0.8,
                colsample_bytree=0.8, random_state=self.random_state, eval_metric="logloss",
            )
        else:
            self.model = HistGradientBoostingClassifier(
                max_iter=250, learning_rate=0.06, max_leaf_nodes=24, l2_regularization=1.0,
                random_state=self.random_state,
            )
        self.model.fit(X, y)
        metrics: dict = {}
        if X_val is not None and y_val is not None and len(y_val) > 0:
            proba = self.predict_proba(X_val)
            proba = np.clip(proba, 1e-9, 1 - 1e-9)
            yv = np.asarray(y_val, int)
            logloss = float(-np.mean(yv * np.log(proba) + (1 - yv) * np.log(1 - proba)))
            acc = float(np.mean((proba > 0.5).astype(int) == yv))
            auc = float(roc_auc_score(yv, proba)) if len(np.unique(yv)) > 1 else 0.5
            metrics = {"accuracy": acc, "logloss": logloss, "auc": auc, "n_val": int(len(yv))}
        try:
            self.importances = getattr(self.model, "feature_importances_", None)
        except Exception:  # noqa: BLE001
            self.importances = None
        return metrics

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if self.model is None:
            raise RuntimeError("Модель не обучена")
        X = np.nan_to_num(np.asarray(X, float), nan=0.0)
        return np.asarray(self.model.predict_proba(X)[:, 1], float)

    def save(self, path: str) -> None:
        import joblib

        joblib.dump({"model": self.model, "booster": self.booster, "name": self.name}, path)

    def load(self, path: str) -> "GBDTClassifier":
        import joblib

        data = joblib.load(path)
        self.model = data["model"]
        self.booster = data["booster"]
        return self


class GBDTRegressor:
    """Регрессор (например, ожидаемая амплитуда движения)."""

    def __init__(self, name: str, random_state: int = 42) -> None:
        self.name = name
        self.random_state = random_state
        self.model: HistGradientBoostingRegressor | None = None

    def fit(self, X: np.ndarray, y: np.ndarray) -> dict:
        X = np.nan_to_num(np.asarray(X, float), nan=0.0)
        y = np.asarray(y, float)
        self.model = HistGradientBoostingRegressor(
            max_iter=200, learning_rate=0.06, max_leaf_nodes=20, random_state=self.random_state,
        )
        self.model.fit(X, y)
        pred = self.model.predict(X)
        rmse = float(np.sqrt(np.mean((pred - y) ** 2)))
        return {"rmse_train": rmse}

    def predict(self, X: np.ndarray) -> np.ndarray:
        if self.model is None:
            raise RuntimeError("Модель не обучена")
        X = np.nan_to_num(np.asarray(X, float), nan=0.0)
        return np.asarray(self.model.predict(X), float)

    def save(self, path: str) -> None:
        import joblib

        joblib.dump({"model": self.model, "name": self.name}, path)

    def load(self, path: str) -> "GBDTRegressor":
        import joblib

        data = joblib.load(path)
        self.model = data["model"]
        return self
