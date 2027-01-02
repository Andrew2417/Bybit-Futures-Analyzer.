"""CMA Indicator Library — чистый numpy, без pandas (лёгкий для мобильных устройств).

Все функции причинны (causal): значение на баре i использует только данные ≤ i.
Возврат: numpy-массивы той же длины, NaN на неопределённых ранних барах.
"""

from .overlays import (
    bollinger,
    cross_above,
    cross_below,
    ema,
    ichimoku,
    rolling_vwap,
    psar,
    sma,
    vwap_daily,
    wilder,
)
from .oscillators import (
    adx,
    atr,
    cci,
    macd,
    mfi,
    obv,
    rsi,
    stoch,
    true_range,
)
from .structure import (
    SwingPoint,
    bos_choch,
    classify_swing_labels,
    detect_false_breakout,
    impulse_bars,
    market_structure,
    support_resistance,
    swing_points,
)

__all__ = [
    "sma", "ema", "wilder", "bollinger", "cross_above", "cross_below",
    "vwap_daily", "rolling_vwap", "ichimoku", "psar",
    "rsi", "macd", "true_range", "atr", "adx", "stoch", "cci", "obv", "mfi",
    "swing_points", "SwingPoint", "classify_swing_labels", "bos_choch",
    "market_structure", "support_resistance", "detect_false_breakout",
    "impulse_bars",
]
