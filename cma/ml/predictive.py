"""Модуль 8. Predictive AI.

Прогнозирование направления цены, вероятностей достижения TP/SL, ожидаемой
волатильности и амплитуды движения. Модели:

- GBDT-классификаторы (HistGradientBoosting / LightGBM / XGBoost при наличии):
  P(TP раньше SL для лонг-барьеров), P(TP), P(SL) — разметка triple barrier;
- TinyGRU (numpy, без внешних фреймворков): последовательностный прогноз P(up);
- LogisticPredictor: статистический базлайн;
- EWMAVolForecaster: прогноз волатильности;
- GBDT-регрессор: ожидаемая амплитуда движения (|forward return|).

Если модели не обучены — модуль честно возвращает ready=False и не влияет
на Ensemble (никаких выдуманных вероятностей).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..analysis.base import AnalysisContext, BaseModule, ModuleResult
from .calibration import BinnedCalibrator
from .features import FEATURE_NAMES, build_features
from .models_gbdt import GBDTClassifier, GBDTRegressor
from .models_gru import TinyGRU
from .models_stat import EWMAVolForecaster, LogisticPredictor


@dataclass
class ModelBundle:
    """Набор обученных моделей одного инструмента и таймфрейма."""

    symbol: str
    tf: str
    version: int
    created_at: str = ""
    seed_model: LogisticPredictor | None = None
    gbdt_up: GBDTClassifier | None = None      # P(TP раньше SL, лонг-барьеры)
    gbdt_tp: GBDTClassifier | None = None      # P(TP достигнут)
    gbdt_sl: GBDTClassifier | None = None      # P(SL достигнут)
    gru: TinyGRU | None = None
    move_model: GBDTRegressor | None = None    # ожидаемый |forward return|
    calib_up: BinnedCalibrator = field(default_factory=BinnedCalibrator)
    calib_tp: BinnedCalibrator = field(default_factory=BinnedCalibrator)
    calib_sl: BinnedCalibrator = field(default_factory=BinnedCalibrator)
    metrics: dict = field(default_factory=dict)
    feature_names: list[str] = field(default_factory=lambda: list(FEATURE_NAMES))

    def is_ready(self) -> bool:
        return self.gbdt_up is not None and self.gru is not None

    # ---- сохранение / загрузка ----

    def save(self, dir_path: Path) -> None:
        dir_path.mkdir(parents=True, exist_ok=True)
        d = dir_path / f"v{self.version}"
        d.mkdir(parents=True, exist_ok=True)
        if self.seed_model:
            self.seed_model.save(str(d / "seed.joblib"))
        if self.gbdt_up:
            self.gbdt_up.save(str(d / "gbdt_up.joblib"))
        if self.gbdt_tp:
            self.gbdt_tp.save(str(d / "gbdt_tp.joblib"))
        if self.gbdt_sl:
            self.gbdt_sl.save(str(d / "gbdt_sl.joblib"))
        if self.gru:
            self.gru.save(str(d / "gru.npz"))
        if self.move_model:
            self.move_model.save(str(d / "move.joblib"))
        meta = {
            "symbol": self.symbol, "tf": self.tf, "version": self.version,
            "created_at": self.created_at, "metrics": self.metrics,
            "calib_up": self.calib_up.to_dict(), "calib_tp": self.calib_tp.to_dict(),
            "calib_sl": self.calib_sl.to_dict(), "feature_names": self.feature_names,
        }
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, dir_path: Path, version: int) -> "ModelBundle":
        d = dir_path / f"v{version}"
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        b = cls(
            symbol=meta["symbol"], tf=meta["tf"], version=version,
            created_at=meta.get("created_at", ""), metrics=meta.get("metrics", {}),
            calib_up=BinnedCalibrator.from_dict(meta.get("calib_up", {})),
            calib_tp=BinnedCalibrator.from_dict(meta.get("calib_tp", {})),
            calib_sl=BinnedCalibrator.from_dict(meta.get("calib_sl", {})),
            feature_names=meta.get("feature_names", list(FEATURE_NAMES)),
        )
        p = lambda name: d / name  # noqa: E731
        if (p("seed.joblib")).exists():
            b.seed_model = LogisticPredictor().load(str(p("seed.joblib")))
        if (p("gbdt_up.joblib")).exists():
            b.gbdt_up = GBDTClassifier("up").load(str(p("gbdt_up.joblib")))
        if (p("gbdt_tp.joblib")).exists():
            b.gbdt_tp = GBDTClassifier("tp").load(str(p("gbdt_tp.joblib")))
        if (p("gbdt_sl.joblib")).exists():
            b.gbdt_sl = GBDTClassifier("sl").load(str(p("gbdt_sl.joblib")))
        if (p("gru.npz")).exists():
            b.gru = TinyGRU(len(FEATURE_NAMES)).load(str(p("gru.npz")))
        if (p("move.joblib")).exists():
            b.move_model = GBDTRegressor("move").load(str(p("move.joblib")))
        return b

    # ---- инференс ----

    def predict(self, X_last: np.ndarray, X_seq: np.ndarray) -> dict:
        """X_last: [1, F] последняя строка фич; X_seq: [1, T, F] окно последовательности."""
        out: dict[str, float | None] = {}
        p_gbdt = self.gbdt_up.predict_proba(X_last)[0] if self.gbdt_up else None
        p_seed = self.seed_model.predict_proba(X_last)[0] if self.seed_model else None
        p_gru = self.gru.predict_proba(X_seq)[0] if self.gru else None
        out["p_gbdt_up"] = float(p_gbdt) if p_gbdt is not None else None
        out["p_gru_up"] = float(p_gru) if p_gru is not None else None
        out["p_seed_up"] = float(p_seed) if p_seed is not None else None

        # Смешанный прогноз направления (среднее доступных моделей)
        probs = [x for x in (p_gbdt, p_gru, p_seed) if x is not None]
        p_up = float(np.mean(probs)) if probs else None
        out["p_up_raw"] = p_up
        if p_up is not None:
            out["p_up_calibrated"] = float(self.calib_up.transform(np.array([p_up]))[0])
        if self.gbdt_tp:
            out["p_tp_raw"] = float(self.gbdt_tp.predict_proba(X_last)[0])
            out["p_tp_calibrated"] = float(self.calib_tp.transform(np.array([out["p_tp_raw"]]))[0])
        if self.gbdt_sl:
            out["p_sl_raw"] = float(self.gbdt_sl.predict_proba(X_last)[0])
            out["p_sl_calibrated"] = float(self.calib_sl.transform(np.array([out["p_sl_raw"]]))[0])
        if self.move_model:
            out["expected_move_pct"] = float(self.move_model.predict(X_last)[0]) * 100
        return out


class PredictiveModule(BaseModule):
    """AI-модуль Predictive — связывает ModelBundle с конвейером анализа."""

    name = "predictive"
    title = "Predictive AI"
    description = "GBDT + GRU + статистика: направление, TP/SL-вероятности, волатильность"

    default_params = {"min_bars": 220}

    def __init__(self, bundle: ModelBundle | None = None, params: dict | None = None) -> None:
        super().__init__(params)
        self.bundle = bundle
        self.bundles: dict[tuple[str, str], ModelBundle] = {}  # (symbol, tf) → bundle
        self.vol_forecaster = EWMAVolForecaster()

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        bundle = self.bundles.get((ctx.symbol, ctx.tf)) or self.bundle
        if bundle is None or not bundle.is_ready():
            return ModuleResult(self.name, 0.0, 0.0,
                                "Модели не обучены для этой пары/таймфрейма (обучите через раздел ML или API /api/ml/train)",
                                ready=False)
        self.bundle = bundle
        min_bars = int(self.param("min_bars"))
        if ctx.n < max(min_bars, self.bundle.gru.seq_len + 10):
            return ModuleResult(self.name, 0.0, 0.0, f"Недостаточно баров ({ctx.n})", ready=False)

        X = build_features(ctx.ts, ctx.open_, ctx.high, ctx.low, ctx.close, ctx.volume)
        last = -1
        row = X[last]
        if np.isnan(row).all():
            return ModuleResult(self.name, 0.0, 0.0, "Признаки не построены", ready=False)
        seq_len = self.bundle.gru.seq_len
        seq = X[-seq_len:]
        # NaN в последовательности замещаются нулём (модели обучались на nan_to_num)
        X_last = np.nan_to_num(row[None, :], nan=0.0)
        X_seq = np.nan_to_num(seq[None, :, :], nan=0.0)
        if np.isnan(X_seq).any():
            X_seq = np.nan_to_num(X_seq, nan=0.0)

        res = self.bundle.predict(X_last, X_seq)
        p_up = res.get("p_up_calibrated") or res.get("p_up_raw")
        if p_up is None:
            return ModuleResult(self.name, 0.0, 0.0, "Прогноз направления недоступен", ready=False)

        bias = float(np.clip((p_up - 0.5) * 2.5, -1, 1))
        edge = abs(p_up - 0.5) * 2  # 0..1
        # Согласие моделей направления
        model_probs = [v for k, v in res.items() if k in ("p_gbdt_up", "p_gru_up", "p_seed_up") and v is not None]
        model_agreement = 0.0
        if len(model_probs) >= 2:
            signs = [1.0 if p > 0.5 else -1.0 for p in model_probs]
            majority = 1.0 if p_up > 0.5 else -1.0
            model_agreement = sum(1 for s in signs if s == majority) / len(signs)
        confidence = float(np.clip(0.5 * edge + 0.5 * model_agreement, 0, 1))

        vol_pct = self.vol_forecaster.forecast_vol_pct(ctx.close)
        details = {
            "p_up": round(float(p_up), 4),
            "p_tp": res.get("p_tp_calibrated"),
            "p_sl": res.get("p_sl_calibrated"),
            "expected_move_pct": res.get("expected_move_pct"),
            "vol_forecast_pct": round(vol_pct, 3) if not np.isnan(vol_pct) else None,
            "model_agreement": round(model_agreement, 2),
            "model_probs": {k: round(res[k], 4) for k in ("p_gbdt_up", "p_gru_up", "p_seed_up") if res.get(k) is not None},
            "bundle_version": self.bundle.version,
        }
        summary = (
            f"P(up)={p_up:.2%}, P(TP)={details['p_tp'] if details['p_tp'] else '—'}, "
            f"P(SL)={details['p_sl'] if details['p_sl'] else '—'}, ожид. движение {details['expected_move_pct']:.2f}%"
            if details["expected_move_pct"] else
            f"P(up)={p_up:.2%}, согласие моделей {model_agreement:.0%}"
        )
        return ModuleResult(self.name, bias, confidence, "Predictive AI: " + summary, details=details)
