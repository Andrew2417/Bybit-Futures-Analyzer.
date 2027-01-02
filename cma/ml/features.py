"""Построение признаков для Predictive AI.

Все признаки строго причинны: строка i рассчитана по данным баров ≤ i.
Это обязательное условие отсутствия Look-Ahead Bias (раздел 3.2 ТЗ).
"""

from __future__ import annotations

import numpy as np

from ..indicators import adx as adx_i
from ..indicators import atr as atr_i
from ..indicators import bollinger
from ..indicators import ema
from ..indicators import macd as macd_i
from ..indicators import mfi as mfi_i
from ..indicators import rsi as rsi_i
from ..indicators import stoch

FEATURE_NAMES = [
    "ret1", "ret3", "ret6", "ret12", "ret24",
    "rsi14", "macd_hist_norm", "ema20_close_ratio", "ema20_50_spread",
    "bb_pct_b", "bb_bandwidth", "atr_pct", "adx14", "stoch_k", "stoch_d",
    "mfi14", "vol_z", "delta_ratio", "body_ratio", "upper_wick_ratio",
    "ret_vol_6", "ret_vol_24", "hour_sin", "hour_cos", "ema50_close_ratio",
    "range_pct", "gap_prev_close", "cum_ret_12", "cum_ret_48",
]


def build_features(ts: np.ndarray, open_: np.ndarray, high: np.ndarray, low: np.ndarray,
                   close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """Матрица признаков [n_bars, n_features]. NaN на тёплых барах.

    Индексация: строка i соответствует бару i (закрытие бара i).
    """
    c = np.asarray(close, float)
    o = np.asarray(open_, float)
    h = np.asarray(high, float)
    l = np.asarray(low, float)
    v = np.asarray(volume, float)
    t = np.asarray(ts, np.int64)
    n = c.size
    X = np.full((n, len(FEATURE_NAMES)), np.nan)

    safe_c = np.maximum(c, 1e-12)
    # Доходности
    for k, name in ((1, "ret1"), (3, "ret3"), (6, "ret6"), (12, "ret12"), (24, "ret24")):
        X[k:, FEATURE_NAMES.index(name)] = (c[k:] - c[:-k]) / safe_c[:-k]

    rsi = rsi_i(c, 14)
    X[:, FEATURE_NAMES.index("rsi14")] = rsi

    macd = macd_i(c)
    hist = macd["hist"]
    X[:, FEATURE_NAMES.index("macd_hist_norm")] = hist / safe_c * 100

    e20 = ema(c, 20)
    e50 = ema(c, 50)
    X[:, FEATURE_NAMES.index("ema20_close_ratio")] = e20 / safe_c - 1
    X[:, FEATURE_NAMES.index("ema50_close_ratio")] = e50 / safe_c - 1
    spread = (e20 - e50) / np.maximum(np.abs(e50), 1e-12)
    X[:, FEATURE_NAMES.index("ema20_50_spread")] = spread

    bb = bollinger(c, 20, 2.0)
    X[:, FEATURE_NAMES.index("bb_pct_b")] = bb["pct_b"]
    X[:, FEATURE_NAMES.index("bb_bandwidth")] = bb["bandwidth"]

    atr = atr_i(h, l, c, 14)
    X[:, FEATURE_NAMES.index("atr_pct")] = atr / safe_c * 100

    adx = adx_i(h, l, c, 14)
    X[:, FEATURE_NAMES.index("adx14")] = adx["adx"]

    st = stoch(h, l, c, 14, 3)
    X[:, FEATURE_NAMES.index("stoch_k")] = st["k"]
    X[:, FEATURE_NAMES.index("stoch_d")] = st["d"]

    mfi = mfi_i(h, l, c, v, 14)
    X[:, FEATURE_NAMES.index("mfi14")] = mfi

    # Объёмный z-score относительно скользящего окна 48
    v_mean = _rolling_mean(v, 48)
    v_std = _rolling_std(v, 48)
    X[:, FEATURE_NAMES.index("vol_z")] = (v - v_mean) / np.maximum(v_std, 1e-12)

    # Дельта-аппроксимация (позиция тела)
    rng = np.maximum(h - l, 1e-12)
    body_frac = (c - o) / rng
    delta = v * body_frac
    delta_ratio = _rolling_mean(delta, 12) / np.maximum(_rolling_mean(v, 12), 1e-12)
    X[:, FEATURE_NAMES.index("delta_ratio")] = delta_ratio
    X[:, FEATURE_NAMES.index("body_ratio")] = body_frac
    upper_wick = (h - np.maximum(c, o)) / rng
    X[:, FEATURE_NAMES.index("upper_wick_ratio")] = upper_wick

    # Локальная волатильность
    for w, name in ((6, "ret_vol_6"), (24, "ret_vol_24")):
        rets = np.concatenate([[0.0], np.diff(c) / safe_c[:-1]])
        X[:, FEATURE_NAMES.index(name)] = _rolling_std(rets, w)

    # Время суток (сезонность funding/ликвидности)
    hour = (t // 3_600_000) % 24
    X[:, FEATURE_NAMES.index("hour_sin")] = np.sin(2 * np.pi * hour / 24)
    X[:, FEATURE_NAMES.index("hour_cos")] = np.cos(2 * np.pi * hour / 24)

    rng_pct = (h - l) / safe_c * 100
    X[:, FEATURE_NAMES.index("range_pct")] = rng_pct

    gap = (o - np.concatenate([[o[0]], c[:-1]])) / safe_c
    X[:, FEATURE_NAMES.index("gap_prev_close")] = gap

    for w, name in ((12, "cum_ret_12"), (48, "cum_ret_48")):
        rets = np.concatenate([[0.0], np.diff(c) / safe_c[:-1]])
        X[:, FEATURE_NAMES.index(name)] = _rolling_sum(rets, w)

    return X


def _rolling_mean(x: np.ndarray, w: int) -> np.ndarray:
    out = np.full(x.shape, np.nan)
    cs = np.cumsum(np.insert(np.nan_to_num(x), 0, 0.0))
    out[w - 1:] = (cs[w:] - cs[:-w]) / w
    return out


def _rolling_std(x: np.ndarray, w: int) -> np.ndarray:
    out = np.full(x.shape, np.nan)
    for i in range(w - 1, x.size):
        out[i] = np.nanstd(x[i - w + 1: i + 1])
    return out


def _rolling_sum(x: np.ndarray, w: int) -> np.ndarray:
    out = np.full(x.shape, np.nan)
    cs = np.cumsum(np.insert(np.nan_to_num(x), 0, 0.0))
    out[w - 1:] = cs[w:] - cs[:-w]
    return out
