"""Осцилляторы и классика: RSI, MACD, ATR, ADX, Stochastic, CCI, OBV, MFI."""

from __future__ import annotations

import numpy as np

from .overlays import ema, sma, wilder

EPS = 1e-12


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    """RSI по Уайлдеру. Первые n значений — NaN."""
    c = np.asarray(close, float)
    out = np.full(c.shape, np.nan)
    if c.size < n + 1:
        return out
    delta = np.diff(c)
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)
    avg_gain = np.nanmean(gains[:n])
    avg_loss = np.nanmean(losses[:n])
    for i in range(n, delta.size):
        avg_gain = (avg_gain * (n - 1) + gains[i]) / n
        avg_loss = (avg_loss * (n - 1) + losses[i]) / n
        if avg_loss < EPS:
            out[i + 1] = 100.0 if avg_gain > 0 else 50.0
        else:
            rs = avg_gain / avg_loss
            out[i + 1] = 100.0 - 100.0 / (1.0 + rs)
    return out


def macd(close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> dict[str, np.ndarray]:
    c = np.asarray(close, float)
    ema_fast = ema(c, fast)
    ema_slow = ema(c, slow)
    line = ema_fast - ema_slow
    sig = ema(line, signal)
    hist = line - sig
    return {"macd": line, "signal": sig, "hist": hist}


def true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    prev_close = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_close), np.abs(l - prev_close)))
    return tr


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    """ATR по Уайлдеру."""
    tr = true_range(high, low, close)
    out = np.full(tr.shape, np.nan)
    if tr.size < n + 1:
        return out
    # первый ATR — SMA первых n TR (после первого бара, где TR корректен)
    out[n] = np.nanmean(tr[1 : n + 1])
    a = 1.0 / n
    for i in range(n + 1, tr.size):
        out[i] = a * tr[i] + (1 - a) * out[i - 1]
    return out


def adx(high: np.ndarray, low: np.ndarray, close: np.ndarray,
        n: int = 14) -> dict[str, np.ndarray]:
    """ADX + DI+ / DI- (Уайлдер)."""
    h = np.asarray(high, float); l = np.asarray(low, float)
    size = h.size
    up_move = np.zeros(size)
    down_move = np.zeros(size)
    for i in range(1, size):
        up_move[i] = h[i] - h[i - 1]
        down_move[i] = l[i - 1] - l[i]
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr = true_range(h, l, close)

    tr_s = wilder(tr, n)
    plus_s = wilder(plus_dm, n)
    minus_s = wilder(minus_dm, n)

    plus_di = np.full(size, np.nan)
    minus_di = np.full(size, np.nan)
    dx = np.full(size, np.nan)
    for i in range(size):
        if np.isnan(tr_s[i]) or tr_s[i] < EPS:
            continue
        plus_di[i] = 100.0 * plus_s[i] / tr_s[i]
        minus_di[i] = 100.0 * minus_s[i] / tr_s[i]
        denom = plus_di[i] + minus_di[i]
        if denom > EPS:
            dx[i] = 100.0 * abs(plus_di[i] - minus_di[i]) / denom

    out_adx = np.full(size, np.nan)
    valid = ~np.isnan(dx)
    first = np.argmax(valid) if valid.any() else -1
    if first >= 0 and valid.sum() >= n:
        out_adx[first + n - 1] = np.nanmean(dx[first : first + n])
        a = 1.0 / n
        for i in range(first + n, size):
            if np.isnan(out_adx[i - 1]):
                continue
            out_adx[i] = a * dx[i] + (1 - a) * out_adx[i - 1]
    return {"adx": out_adx, "plus_di": plus_di, "minus_di": minus_di}


def stoch(high: np.ndarray, low: np.ndarray, close: np.ndarray,
          k_n: int = 14, d_n: int = 3, smooth_k: int = 0) -> dict[str, np.ndarray]:
    """Stochastic %K/%D (с опциональным сглаживанием %K — slow stochastic)."""
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    size = h.size
    raw_k = np.full(size, np.nan)
    for i in range(k_n - 1, size):
        hh = np.nanmax(h[i - k_n + 1 : i + 1])
        ll = np.nanmin(l[i - k_n + 1 : i + 1])
        rng = hh - ll
        raw_k[i] = 50.0 if rng < EPS else 100.0 * (c[i] - ll) / rng
    k = sma(raw_k, smooth_k) if smooth_k > 1 else raw_k
    d = sma(k, d_n)
    return {"k": k, "d": d, "raw_k": raw_k}


def cci(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 20) -> np.ndarray:
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    tp = (h + l + c) / 3.0
    tp_sma = sma(tp, n)
    out = np.full(h.shape, np.nan)
    for i in range(n - 1, h.size):
        window = tp[i - n + 1 : i + 1]
        mean_dev = np.nanmean(np.abs(window - tp_sma[i]))
        if mean_dev > EPS:
            out[i] = (tp[i] - tp_sma[i]) / (0.015 * mean_dev)
    return out


def obv(close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """On Balance Volume."""
    c = np.asarray(close, float); v = np.asarray(volume, float)
    out = np.zeros(c.shape)
    for i in range(1, c.size):
        if c[i] > c[i - 1]:
            out[i] = out[i - 1] + v[i]
        elif c[i] < c[i - 1]:
            out[i] = out[i - 1] - v[i]
        else:
            out[i] = out[i - 1]
    return out


def mfi(high: np.ndarray, low: np.ndarray, close: np.ndarray,
        volume: np.ndarray, n: int = 14) -> np.ndarray:
    """Money Flow Index."""
    h = np.asarray(high, float); l = np.asarray(low, float)
    c = np.asarray(close, float); v = np.asarray(volume, float)
    tp = (h + l + c) / 3.0
    money = tp * v
    pos = np.zeros(h.shape)
    neg = np.zeros(h.shape)
    for i in range(1, h.size):
        if tp[i] > tp[i - 1]:
            pos[i] = money[i]
        elif tp[i] < tp[i - 1]:
            neg[i] = money[i]
    out = np.full(h.shape, np.nan)
    for i in range(n, h.size):
        p = np.nansum(pos[i - n + 1 : i + 1])
        m = np.nansum(neg[i - n + 1 : i + 1])
        if m < EPS:
            out[i] = 100.0 if p > 0 else 50.0
        else:
            out[i] = 100.0 - 100.0 / (1.0 + p / m)
    return out
