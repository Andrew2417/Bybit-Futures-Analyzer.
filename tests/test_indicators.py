"""Тесты индикаторов: причинность (нет look-ahead), формы, граничные случаи."""

from __future__ import annotations

import numpy as np

from cma.indicators import (adx, atr, bollinger, ema, ichimoku, macd, mfi, rsi,
                            sma, stoch, rolling_vwap)


def _series(n=200, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    high = close * (1 + np.abs(rng.normal(0, 0.005, n)))
    low = close * (1 - np.abs(rng.normal(0, 0.005, n)))
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    volume = np.abs(rng.normal(1000, 200, n))
    return open_, high, low, close, volume


def test_shapes_and_warmup():
    o, h, l, c, v = _series()
    assert ema(c, 20).shape == c.shape
    assert sma(c, 50).shape == c.shape
    assert rsi(c, 14).shape == c.shape
    m = macd(c)
    assert m["macd"].shape == m["signal"].shape == m["hist"].shape == c.shape
    bb = bollinger(c, 20)
    assert bb["mid"].shape == c.shape
    assert atr(h, l, c, 14).shape == c.shape
    assert adx(h, l, c, 14)["adx"].shape == c.shape
    st = stoch(h, l, c, 14)
    assert st["k"].shape == st["d"].shape == c.shape
    assert mfi(h, l, c, v, 14).shape == c.shape
    assert rolling_vwap(h, l, c, v, 20).shape == c.shape
    ich = ichimoku(h, l, c)
    assert ich["tenkan"].shape == c.shape


def test_causality_no_lookahead():
    """Значение индикатора на баре i не зависит от баров > i."""
    o, h, l, c, v = _series()
    full = rsi(c, 14)
    cut = 120
    partial = rsi(c[:cut], 14)
    np.testing.assert_allclose(full[:cut], partial, equal_nan=True)
    full_ema = ema(c, 20)
    np.testing.assert_allclose(full_ema[:cut], ema(c[:cut], 20), equal_nan=True)


def test_rsi_bounds():
    o, h, l, c, v = _series()
    r = rsi(c, 14)
    finite = r[np.isfinite(r)]
    assert (finite >= 0).all() and (finite <= 100).all()


def test_ema_monotonic_trend():
    x = np.linspace(1, 2, 100)
    e = ema(x, 10)
    assert e[-1] > e[-5] > e[-20]


def test_empty_and_short_series():
    assert ema(np.array([]), 5).size == 0
    assert rsi(np.array([1.0, 2.0]), 14).shape == (2,)
    assert atr(np.array([1.0]), np.array([1.0]), np.array([1.0]), 14).shape == (1,)
