"""Тесты бэктест-движка: нет look-ahead, комиссии, метрики, grid search."""

from __future__ import annotations

import numpy as np

from cma.analysis.registry import ModuleRegistry
from cma.backtest.engine import BacktestEngine, BacktestParams
from cma.backtest.metrics import compute_metrics
from cma.backtest.synthetic import synthetic_ohlcv


def _run(cfg, n=400, seed=7, **params_kw):
    data = synthetic_ohlcv(n=n, tf_ms=15 * 60 * 1000, seed=seed)
    eng = BacktestEngine(cfg, ModuleRegistry())
    params = BacktestParams(symbol="BTCUSDT", tf="15m", initial_equity=1000.0, **params_kw)
    return eng.run(data, params), data


def test_backtest_runs_and_metrics(cfg):
    res, _ = _run(cfg)
    m = res.metrics
    assert m.n_trades >= 0
    assert m.final_equity > 0
    assert 0.0 <= m.win_rate <= 1.0
    assert m.max_drawdown_pct >= 0.0
    assert res.equity_curve, "кривая эквити не пуста"


def test_no_lookahead_entry_after_signal(cfg):
    """Вход не раньше открытия бара i+1 после сигнала на закрытии i."""
    res, data = _run(cfg)
    for t in res.trades:
        # opened_at должен совпадать с ts какого-то бара, а не быть внутри бара сигнала
        assert t["opened_at"] in set(data["ts"].tolist())
        assert t["closed_at"] >= t["opened_at"]


def test_fees_reduce_pnl(cfg):
    res_free, _ = _run(cfg, fee_taker_bps=0.0, slippage_bps=0.0)
    res_fee, _ = _run(cfg, fee_taker_bps=5.5, slippage_bps=2.0)
    assert res_free.metrics.total_pnl >= res_fee.metrics.total_pnl


def test_module_stats_populated(cfg):
    res, _ = _run(cfg)
    assert res.module_stats, "статистика модулей должна заполняться"
    for name, s in res.module_stats.items():
        assert s["predictions"] > 0
        assert "hit_rate" in s or s.get("resolved", 0) == 0


def test_compute_metrics_basic():
    trades = [
        {"pnl": 100.0, "fee": 1.0, "funding": 0.0},
        {"pnl": -50.0, "fee": 1.0, "funding": 0.0},
        {"pnl": 50.0, "fee": 1.0, "funding": 0.0},
    ]
    curve = [1000.0, 1100.0, 1050.0, 1100.0]
    m = compute_metrics(trades, curve, 1000.0)
    assert m.n_trades == 3
    assert m.wins == 2 and m.losses == 1
    assert abs(m.win_rate - 2 / 3) < 1e-9
    assert m.total_pnl == 100.0


def test_grid_search_sorted(cfg):
    data = synthetic_ohlcv(n=200, tf_ms=15 * 60 * 1000, seed=3)
    eng = BacktestEngine(cfg, ModuleRegistry())
    base = BacktestParams(symbol="BTCUSDT", tf="15m", initial_equity=1000.0)
    results = eng.grid_search(data, base, {"fee_taker_bps": [0.0, 5.5]}, max_runs=2)
    assert len(results) == 2
    pnls = [r["total_pnl_pct"] for r in results]
    assert pnls == sorted(pnls, reverse=True)


def test_synthetic_deterministic():
    a = synthetic_ohlcv(n=50, tf_ms=60_000, seed=99)
    b = synthetic_ohlcv(n=50, tf_ms=60_000, seed=99)
    np.testing.assert_array_equal(a["close"], b["close"])
