"""Обучение Predictive AI (раздел 13 ТЗ).

Конвейер: данные → признаки → triple-barrier разметка → хронологический
сплит → обучение всех моделей → калибровка на валидации → сравнение с
текущей версией → сохранение новой версии. Новая версия НЕ заменяет рабочую
модель автоматически: она становится активной только при улучшении качества
на валидации минимум на promote_min_improvement.

DataLoader — async-колбэк (symbol, tf, bars) -> dict OHLCV-массивов; так
обучение работает и с реальными данными Bybit, и с бэктест-реплеем.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

import numpy as np

from ..config import AppConfig
from ..logging_setup import get_logger
from .calibration import BinnedCalibrator
from .features import FEATURE_NAMES, build_features
from .labeling import forward_returns, triple_barrier_labels
from .models_gbdt import GBDTClassifier, GBDTRegressor
from .models_gru import TinyGRU
from .models_stat import LogisticPredictor
from .predictive import ModelBundle

log = get_logger("ml.training")

DataLoader = Callable[[str, str, int], Awaitable[dict[str, np.ndarray]]]


@dataclass
class TrainReport:
    symbol: str
    tf: str
    version: int
    promoted: bool
    reason: str = ""
    metrics: dict = field(default_factory=dict)
    samples_train: int = 0
    samples_val: int = 0
    duration_s: float = 0.0


class ModelStore:
    """Версионированное хранилище бандлов моделей на диске."""

    def __init__(self, models_dir: Path) -> None:
        self.models_dir = Path(models_dir)

    def _dir(self, symbol: str, tf: str) -> Path:
        return self.models_dir / f"{symbol}_{tf}"

    def active_version(self, symbol: str, tf: str) -> int:
        p = self._dir(symbol, tf) / "active.json"
        if p.exists():
            import json

            try:
                return int(json.loads(p.read_text())["version"])
            except (ValueError, KeyError, OSError):
                return 0
        return 0

    def _set_active(self, symbol: str, tf: str, version: int) -> None:
        import json

        self._dir(symbol, tf).mkdir(parents=True, exist_ok=True)
        (self._dir(symbol, tf) / "active.json").write_text(json.dumps({"version": version}))

    def load_active(self, symbol: str, tf: str) -> ModelBundle | None:
        v = self.active_version(symbol, tf)
        if v <= 0:
            return None
        try:
            return ModelBundle.load(self._dir(symbol, tf), v)
        except Exception:  # noqa: BLE001
            log.exception("Не удалось загрузить модель %s_%s v%s", symbol, tf, v)
            return None

    def list_versions(self, symbol: str, tf: str) -> list[dict]:
        d = self._dir(symbol, tf)
        if not d.exists():
            return []
        out = []
        for vd in sorted(d.glob("v*")):
            meta_f = vd / "meta.json"
            if meta_f.exists():
                import json

                try:
                    meta = json.loads(meta_f.read_text(encoding="utf-8"))
                    out.append({"version": meta.get("version"), "created_at": meta.get("created_at"),
                                "metrics": meta.get("metrics", {})})
                except (ValueError, OSError):
                    continue
        return out


def _prepare_dataset(candles: dict[str, np.ndarray], cfg: AppConfig) -> dict:
    X = build_features(candles["ts"], candles["open"], candles["high"], candles["low"],
                       candles["close"], candles["volume"])
    atr = _atr_for_labels(candles)
    labels = triple_barrier_labels(candles["ts"], candles["open"], candles["high"], candles["low"],
                                   candles["close"], atr,
                                   horizon=cfg.ml.horizon_bars,
                                   sl_atr_mult=cfg.ml.sl_atr_mult,
                                   tp_atr_mult=cfg.ml.tp_atr_mult)
    fwd = forward_returns(candles["close"], cfg.ml.horizon_bars)
    return {"X": X, "labels": labels, "fwd": fwd, "candles": candles}


def _atr_for_labels(candles: dict[str, np.ndarray]) -> np.ndarray:
    from ..indicators import atr as atr_i

    return atr_i(candles["high"], candles["low"], candles["close"], 14)


def _clean_rows(X: np.ndarray, labels: dict[str, np.ndarray]) -> np.ndarray:
    mask = ~np.isnan(X).any(axis=1)
    for arr in labels.values():
        mask &= ~np.isnan(arr)
    return mask


async def train_for_symbol(symbol: str, tf: str, loader: DataLoader,
                           cfg: AppConfig, store: ModelStore) -> TrainReport:
    t0 = time.time()
    cfg.ml.models_dir and Path(cfg.ml.models_dir).mkdir(parents=True, exist_ok=True)
    candles = await loader(symbol, tf, 4000)
    n = int(candles["close"].size)
    if n < cfg.ml.min_train_samples + cfg.ml.horizon_bars + 60:
        return TrainReport(symbol, tf, 0, False,
                           reason=f"Недостаточно истории: {n} баров < {cfg.ml.min_train_samples}")

    data = _prepare_dataset(candles, cfg)
    X, labels, fwd = data["X"], data["labels"], data["fwd"]
    mask_up = _clean_rows(X, {"label_up": labels["label_up"]})
    mask_tp = _clean_rows(X, {"label_tp": labels["label_tp"]})

    n_val = max(int(mask_up.sum() * cfg.ml.validation_fraction), 100)
    idx_up = np.where(mask_up)[0]
    idx_tp = np.where(mask_tp)[0]
    if idx_up.size < cfg.ml.min_train_samples:
        return TrainReport(symbol, tf, 0, False,
                           reason=f"Мало размеченных примеров: {idx_up.size} < {cfg.ml.min_train_samples}")

    val_start_up = idx_up[-n_val]
    val_start_tp = idx_tp[-n_val]
    train_up = idx_up[idx_up < val_start_up]
    val_up = idx_up[idx_up >= val_start_up]
    train_tp = idx_tp[idx_tp < val_start_tp]
    val_tp = idx_tp[idx_tp >= val_start_tp]

    y_up = labels["label_up"].astype(int)
    y_tp = labels["label_tp"].astype(int)
    y_sl = labels["label_sl"].astype(int)

    # ---- Модели ----
    seed = LogisticPredictor(seed=cfg.ml.random_seed)
    seed_metrics = seed.fit(X[train_up], y_up[train_up], X[val_up], y_up[val_up])

    gbdt_up = GBDTClassifier("up", random_state=cfg.ml.random_seed)
    gbdt_up_metrics = gbdt_up.fit(X[train_up], y_up[train_up], X[val_up], y_up[val_up])

    gbdt_tp = GBDTClassifier("tp", random_state=cfg.ml.random_seed)
    gbdt_tp.fit(X[train_tp], y_tp[train_tp], X[val_tp], y_tp[val_tp])
    gbdt_sl = GBDTClassifier("sl", random_state=cfg.ml.random_seed)
    gbdt_sl.fit(X[train_tp], y_sl[train_tp], X[val_tp], y_sl[val_tp])

    # GRU: последовательности окон длиной seq_len
    seq_len = cfg.ml.seq_len
    Xs = np.nan_to_num(X, nan=0.0)
    gru = TinyGRU(len(FEATURE_NAMES), hidden_dim=cfg.ml.gru_hidden, seq_len=seq_len, seed=cfg.ml.random_seed)

    def build_seq(idx: np.ndarray) -> np.ndarray:
        return np.stack([Xs[i - seq_len + 1: i + 1] for i in idx])

    train_seq = build_seq(train_up)
    val_seq = build_seq(val_up)
    gru_metrics = await asyncio.to_thread(
        gru.fit, train_seq, y_up[train_up].astype(float), val_seq, y_up[val_up].astype(float),
        epochs=cfg.ml.gru_epochs, verbose=False,
    )

    # Регрессор ожидаемого движения (|forward return|)
    mask_move = ~np.isnan(X).any(axis=1) & ~np.isnan(fwd)
    idx_move = np.where(mask_move)[0]
    y_move = np.abs(fwd)
    move = GBDTRegressor("move", random_state=cfg.ml.random_seed)
    move_metrics: dict = {}
    if idx_move.size > 300:
        n_val_move = max(100, idx_move.size // 5)
        tr = idx_move[:-n_val_move]
        move_metrics = move.fit(X[tr], y_move[tr])

    # ---- Калибровка на валидации ----
    calib_up = BinnedCalibrator()
    blend_val = np.mean([gbdt_up.predict_proba(X[val_up]), seed.predict_proba(X[val_up]),
                         gru.predict_proba(val_seq)], axis=0)
    calib_up.fit(blend_val, y_up[val_up])
    calib_tp = BinnedCalibrator()
    calib_tp.fit(gbdt_tp.predict_proba(X[val_tp]), y_tp[val_tp])
    calib_sl = BinnedCalibrator()
    calib_sl.fit(gbdt_sl.predict_proba(X[val_tp]), y_sl[val_tp])

    # Итоговая метрика качества: AUC основного классификатора + blended accuracy
    from sklearn.metrics import roc_auc_score

    auc_gbdt = gbdt_up_metrics.get("auc", 0.5)
    auc_gru = None
    if len(np.unique(y_up[val_up])) > 1:
        try:
            from sklearn.metrics import roc_auc_score as _auc

            auc_gru = float(_auc(y_up[val_up], gru.predict_proba(val_seq)))
        except ValueError:
            pass
    blended_acc = float(np.mean((blend_val > 0.5).astype(int) == y_up[val_up]))

    metrics = {
        "gbdt_up": gbdt_up_metrics, "seed": seed_metrics, "gru": gru_metrics,
        "move": move_metrics,
        "auc_blended": 0.5,
        "auc_gbdt": auc_gbdt,
        "auc_gru": auc_gru,
        "blended_accuracy": blended_acc,
    }
    # Blended AUC — основная метрика сравнения версий
    try:
        from sklearn.metrics import roc_auc_score as _auc

        metrics["auc_blended"] = float(_auc(y_up[val_up], blend_val)) if len(np.unique(y_up[val_up])) > 1 else 0.5
    except ValueError:
        pass

    # ---- Сравнение с активной версией ----
    incumbent_v = store.active_version(symbol, tf)
    incumbent_quality = 0.5
    if incumbent_v > 0:
        try:
            old = ModelBundle.load(store._dir(symbol, tf), incumbent_v)
            incumbent_quality = float(old.metrics.get("auc_blended", 0.5))
        except Exception:  # noqa: BLE001
            incumbent_quality = 0.5

    new_quality = metrics["auc_blended"]
    promoted = new_quality >= incumbent_quality + cfg.ml.promote_min_improvement or incumbent_v == 0
    version = incumbent_v + 1

    bundle = ModelBundle(
        symbol=symbol, tf=tf, version=version,
        created_at=str(int(time.time() * 1000)),
        seed_model=seed, gbdt_up=gbdt_up, gbdt_tp=gbdt_tp, gbdt_sl=gbdt_sl,
        gru=gru, move_model=move if idx_move.size > 300 else None,
        calib_up=calib_up, calib_tp=calib_tp, calib_sl=calib_sl,
        metrics=metrics,
    )
    bundle.save(Path(cfg.ml.models_dir) / f"{symbol}_{tf}")
    if promoted:
        store._set_active(symbol, tf, version)
        reason = "новая версия активна" if incumbent_v == 0 else f"превзошла v{incumbent_v} (AUC {incumbent_quality:.3f} → {new_quality:.3f})"
    else:
        reason = f"не превзошла v{incumbent_v} (AUC {incumbent_quality:.3f} → {new_quality:.3f}); сохранена, но не активна"

    return TrainReport(symbol, tf, version, promoted, reason, metrics,
                       int(train_up.size), int(val_up.size), round(time.time() - t0, 1))
