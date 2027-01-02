"""Синтетический генератор OHLCV для тестов и офлайн-разработки бэктестов.

Это инструмент разработки (как любые тестовые фикстуры) — НЕ рыночные данные.
Детерминирован (seed), поддерживает тренды, боковики и импульсы, что позволяет
проверять модули анализа и бэктест-цикл без сети.
"""

from __future__ import annotations

import math

import numpy as np


def synthetic_ohlcv(n: int = 600, tf_ms: int = 900_000, seed: int = 42,
                    start_price: float = 100.0,
                    trend_strength: float = 0.0,       # дрейф за бар (доля)
                    volatility: float = 0.006,
                    impulse_every: int = 120) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    price = start_price
    ts = np.arange(n, dtype=np.int64) * tf_ms + 1_700_000_000_000
    o = np.zeros(n); h = np.zeros(n); l = np.zeros(n); c = np.zeros(n); v = np.zeros(n)
    for i in range(n):
        regime_drift = trend_strength * (1 if (i // impulse_every) % 2 == 0 else -1)
        ret = regime_drift + rng.normal(0, volatility)
        impulse = rng.random() < 0.02
        ret *= 4 if impulse else 1
        o[i] = price
        c[i] = max(price * (1 + ret), 1e-6)
        wick = abs(rng.normal(0, volatility * 0.5)) * price
        h[i] = max(o[i], c[i]) + wick
        l[i] = min(o[i], c[i]) - wick
        l[i] = max(l[i], 1e-6)
        v[i] = float(rng.lognormal(8, 0.5) * (3 if impulse else 1))
        price = c[i]
    turnover = v * (h + l + c) / 3
    return {"ts": ts, "open": o, "high": h, "low": l, "close": c, "volume": v,
            "turnover": turnover}
