"""Разметка данных (labels) для Predictive AI: Triple Barrier Method.

Барьеры выставляются по ATR на момент входа (i+1 — сигнал исполняется на
открытии следующего бара, что исключает утечку):
  TP = entry + rr*sl_dist (для лонга), SL = entry - sl_dist,
  горизонт H баров. Метки:
  label_up[i]   = 1, если TP-лонга достигнут раньше SL-лонга (иначе 0);
  label_tp[i]   = 1, если TP (любой стороны) достигнут раньше SL;
  label_sl[i]   = 1, если SL достигнут раньше TP;
  timeout-случаи (ни барьер) не используются для label_up, но остаются
  в потоке для tp/sl-моделей как 0/0 — модели обучаются разделять все три
  исхода честно.
"""

from __future__ import annotations

import numpy as np


def triple_barrier_labels(ts: np.ndarray, open_: np.ndarray, high: np.ndarray,
                          low: np.ndarray, close: np.ndarray,
                          atr: np.ndarray, horizon: int = 8,
                          sl_atr_mult: float = 1.0,
                          tp_atr_mult: float = 2.0) -> dict[str, np.ndarray]:
    n = close.size
    label_up = np.full(n, np.nan)
    label_tp = np.full(n, np.nan)
    label_sl = np.full(n, np.nan)

    for i in range(n - horizon - 1):
        a = atr[i]
        if np.isnan(a) or a <= 0:
            continue
        entry = open_[i + 1]  # исполнение на открытии следующего бара
        sl_dist = sl_atr_mult * a
        tp_dist = tp_atr_mult * a
        tp_long = entry + tp_dist
        sl_long = entry - sl_dist

        hit_tp = False
        hit_sl = False
        for j in range(i + 1, i + 1 + horizon):
            # SL приоритетнее при одновременном касании (консервативная разметка)
            if low[j] <= sl_long:
                hit_sl = True
            if high[j] >= tp_long:
                hit_tp = True
            if hit_sl:
                break
            if hit_tp:
                break
        label_tp[i] = 1.0 if hit_tp else 0.0
        label_sl[i] = 1.0 if hit_sl else 0.0
        if hit_tp and not hit_sl:
            label_up[i] = 1.0
        elif hit_sl and not hit_tp:
            label_up[i] = 0.0
        # таймаут или одновременное касание — label_up остаётся NaN

    return {"label_up": label_up, "label_tp": label_tp, "label_sl": label_sl}


def forward_returns(close: np.ndarray, horizon: int = 8) -> np.ndarray:
    """Форвардная доходность (только для ОЦЕНКИ после прогноза, не для фич)."""
    n = close.size
    out = np.full(n, np.nan)
    c = np.asarray(close, float)
    for i in range(n - horizon):
        out[i] = (c[i + horizon] - c[i]) / max(c[i], 1e-12)
    return out


def walk_forward_split(n: int, validation_fraction: float = 0.2) -> tuple[int, int]:
    """Хронологический сплит train/valid (без перемешивания времени)."""
    val_start = max(int(n * (1 - validation_fraction)), 1)
    return val_start, n
