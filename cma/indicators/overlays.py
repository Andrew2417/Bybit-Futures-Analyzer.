"""Оверлейные индикаторы: SMA, EMA, Bollinger, VWAP, Ichimoku, Parabolic SAR."""

from __future__ import annotations

import numpy as np

EPS = 1e-12


def _first_finite(x: np.ndarray) -> int:
    """Индекс первого конечного значения (или len(x), если всех нет)."""
    mask = np.isfinite(x)
    return int(mask.argmax()) if mask.any() else int(x.size)


def sma(x: np.ndarray, n: int) -> np.ndarray:
    """Простая скользящая средняя. Ведущие NaN пропускаются (сид — первые n конечных)."""
    x = np.asarray(x, dtype=float)
    out = np.full(x.shape, np.nan)
    if n <= 0 or x.size < n:
        return out
    start = _first_finite(x)
    z = x[start:]
    if z.size < n or not np.isfinite(z[:n]).all():
        return out
    cs = np.cumsum(np.insert(z, 0, 0.0))
    out[start + n - 1 :] = (cs[n:] - cs[:-n]) / n
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    """Экспоненциальная средняя: сид — SMA первых n конечных значений, далее рекурсия."""
    x = np.asarray(x, dtype=float)
    out = np.full(x.shape, np.nan)
    if n <= 0 or x.size < n:
        return out
    start = _first_finite(x)
    z = x[start:]
    if z.size < n or not np.isfinite(z[:n]).all():
        return out
    alpha = 2.0 / (n + 1.0)
    seed = start + n - 1
    out[seed] = np.mean(z[:n])
    for i in range(seed + 1, x.size):
        if not np.isfinite(x[i]):
            out[i] = out[i - 1]
        else:
            out[i] = alpha * x[i] + (1 - alpha) * out[i - 1]
    return out


def wilder(x: np.ndarray, n: int) -> np.ndarray:
    """Сглаживание Уайлдера (alpha = 1/n), сид — SMA первых n конечных значений."""
    x = np.asarray(x, dtype=float)
    out = np.full(x.shape, np.nan)
    if n <= 0 or x.size < n:
        return out
    start = _first_finite(x)
    z = x[start:]
    if z.size < n or not np.isfinite(z[:n]).all():
        return out
    a = 1.0 / n
    seed = start + n - 1
    out[seed] = np.mean(z[:n])
    for i in range(seed + 1, x.size):
        if not np.isfinite(x[i]):
            out[i] = out[i - 1]
        else:
            out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def bollinger(x: np.ndarray, n: int = 20, k: float = 2.0) -> dict[str, np.ndarray]:
    """Полосы Боллинджера + bandwidth + %B."""
    x = np.asarray(x, dtype=float)
    mid = sma(x, n)
    out_upper = np.full(x.shape, np.nan)
    out_lower = np.full(x.shape, np.nan)
    for i in range(n - 1, x.size):
        window = x[i - n + 1 : i + 1]
        s = np.std(window, ddof=0)
        out_upper[i] = mid[i] + k * s
        out_lower[i] = mid[i] - k * s
    bandwidth = (out_upper - out_lower) / np.maximum(np.abs(mid), EPS)
    pct_b = (x - out_lower) / np.maximum(out_upper - out_lower, EPS)
    return {"mid": mid, "upper": out_upper, "lower": out_lower, "bandwidth": bandwidth, "pct_b": pct_b}


def cross_above(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """True на баре i, если a пересекает b снизу вверх."""
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    out = np.zeros(a.shape, dtype=bool)
    for i in range(1, a.size):
        if np.isnan(a[i]) or np.isnan(b[i]) or np.isnan(a[i - 1]) or np.isnan(b[i - 1]):
            continue
        out[i] = a[i - 1] <= b[i - 1] and a[i] > b[i]
    return out


def cross_below(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    out = np.zeros(a.shape, dtype=bool)
    for i in range(1, a.size):
        if np.isnan(a[i]) or np.isnan(b[i]) or np.isnan(a[i - 1]) or np.isnan(b[i - 1]):
            continue
        out[i] = a[i - 1] >= b[i - 1] and a[i] < b[i]
    return out


def vwap_daily(ts: np.ndarray, high: np.ndarray, low: np.ndarray,
               close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """Сессионный VWAP с якорем в UTC-полночь (типовая практика для крипты)."""
    ts = np.asarray(ts, dtype=np.int64)
    h = np.asarray(high, float); l = np.asarray(low, float)
    c = np.asarray(close, float); v = np.asarray(volume, float)
    tp = (h + l + c) / 3.0
    day = ts // 86_400_000  # мс -> сутки
    pv = tp * v
    out = np.full(ts.shape, np.nan)
    cum_pv = 0.0
    cum_v = 0.0
    prev_day = None
    for i in range(ts.size):
        if prev_day is None or day[i] != prev_day:
            cum_pv = 0.0
            cum_v = 0.0
            prev_day = day[i]
        cum_pv += pv[i]
        cum_v += v[i]
        if cum_v > EPS:
            out[i] = cum_pv / cum_v
    return out


def rolling_vwap(high: np.ndarray, low: np.ndarray, close: np.ndarray,
                 volume: np.ndarray, n: int) -> np.ndarray:
    """Скользящий VWAP за последние n баров."""
    tp = (np.asarray(high, float) + np.asarray(low, float) + np.asarray(close, float)) / 3.0
    v = np.asarray(volume, float)
    pv = tp * v
    return sma(pv, n) / np.maximum(sma(v, n), EPS)


def ichimoku(high: np.ndarray, low: np.ndarray, close: np.ndarray,
             tenkan_n: int = 9, kijun_n: int = 26, senkou_n: int = 52) -> dict[str, np.ndarray]:
    """Ишимоку.

    Возвращает и «сырые» линии, и видимые значения облака (span_* —
    сырая линия, вычисленная senkou_n баров назад, т.е. то, что видно на баре i).
    Всё причинно: на баре i используются только данные ≤ i.
    """
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    size = h.size

    def mid_range(n: int) -> np.ndarray:
        out = np.full(size, np.nan)
        for i in range(n - 1, size):
            out[i] = (np.nanmax(h[i - n + 1 : i + 1]) + np.nanmin(l[i - n + 1 : i + 1])) / 2.0
        return out

    tenkan = mid_range(tenkan_n)
    kijun = mid_range(kijun_n)
    span_a_raw = (tenkan + kijun) / 2.0
    span_b_raw = mid_range(senkou_n)

    span_a = np.full(size, np.nan)  # видимая верхняя/нижняя граница облака (26 вперёд)
    span_b = np.full(size, np.nan)
    if size > kijun_n:
        span_a[kijun_n:] = span_a_raw[:-kijun_n]
        span_b[kijun_n:] = span_b_raw[:-kijun_n]
    chikou = np.full(size, np.nan)
    if size > kijun_n:
        chikou[: size - kijun_n] = c[kijun_n:]  # текущее закрытие, отложенное назад
    return {
        "tenkan": tenkan, "kijun": kijun,
        "span_a_raw": span_a_raw, "span_b_raw": span_b_raw,
        "span_a": span_a, "span_b": span_b, "chikou": chikou,
    }


def psar(high: np.ndarray, low: np.ndarray, af_init: float = 0.02,
         af_step: float = 0.02, af_max: float = 0.2) -> dict[str, np.ndarray]:
    """Parabolic SAR (алгоритм Wilder).

    Возвращает сам SAR и направление тренда (trend: +1 rising, -1 falling).
    """
    h = np.asarray(high, float)
    l = np.asarray(low, float)
    size = h.size
    sar = np.full(size, np.nan)
    trend = np.zeros(size, dtype=int)
    if size < 3:
        return {"sar": sar, "trend": trend}

    rising = h[1] >= h[0]
    trend[0] = 1 if rising else -1
    sar[0] = l[0] if rising else h[0]
    ep = h[0] if rising else l[0]
    af = af_init
    for i in range(1, size):
        if rising:
            new_sar = sar[i - 1] + af * (ep - sar[i - 1])
            new_sar = min(new_sar, l[i - 1], l[i - 2] if i >= 2 else l[i - 1])
            if h[i] > ep:
                ep = h[i]
                af = min(af + af_step, af_max)
            if l[i] < new_sar:  # разворот
                rising = False
                new_sar = ep
                ep = l[i]
                af = af_init
        else:
            new_sar = sar[i - 1] + af * (ep - sar[i - 1])
            new_sar = max(new_sar, h[i - 1], h[i - 2] if i >= 2 else h[i - 1])
            if l[i] < ep:
                ep = l[i]
                af = min(af + af_step, af_max)
            if h[i] > new_sar:  # разворот
                rising = True
                new_sar = ep
                ep = h[i]
                af = af_init
        sar[i] = new_sar
        trend[i] = 1 if rising else -1
    return {"sar": sar, "trend": trend}
