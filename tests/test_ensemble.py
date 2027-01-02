"""Тесты Ensemble Engine: объединение, веса, блокировки."""

from __future__ import annotations

from cma.analysis.base import ModuleResult
from cma.config import EnsembleConfig
from cma.ensemble.engine import EnsembleEngine
from cma.ensemble.stats import ModelStats


def _res(name, bias, conf=0.8, ready=True):
    return ModuleResult(module=name, bias=bias, confidence=conf, ready=ready,
                        summary="", details={})


def _engine(**kw):
    return EnsembleEngine(EnsembleConfig(**kw), ModelStats())


def test_long_consensus():
    eng = _engine()
    results = {n: _res(n, 0.6) for n in ("technical", "price_action", "volume", "order_flow")}
    d = eng.decide(results)
    assert d is not None
    assert d.direction == "LONG"
    assert d.agreement == 1.0
    assert 0.5 < d.p_long_raw < 1.0


def test_short_consensus():
    eng = _engine()
    results = {n: _res(n, -0.5) for n in ("technical", "price_action", "volume", "order_flow")}
    d = eng.decide(results)
    assert d is not None
    assert d.direction == "SHORT"
    assert d.p_long_raw < 0.5


def test_too_few_modules_blocked():
    eng = _engine(min_active_modules=3)
    results = {"technical": _res("technical", 0.9)}
    assert eng.decide(results) is None


def test_not_ready_excluded():
    eng = _engine(min_active_modules=2)
    results = {
        "technical": _res("technical", 0.9),
        "price_action": _res("price_action", 0.9),
        "volume": _res("volume", -0.9, ready=False),
    }
    d = eng.decide(results)
    assert d is not None
    assert "volume" not in d.module_votes


def test_zero_weight_module_excluded():
    eng = _engine(min_active_modules=2)
    eng.config.module_weights = {"technical": 1.0, "price_action": 1.0, "volume": 0.0}
    results = {n: _res(n, 0.5) for n in ("technical", "price_action", "volume")}
    d = eng.decide(results)
    assert d is not None
    assert "volume" not in d.module_votes


def test_regime_not_a_voter():
    eng = _engine(min_active_modules=2)
    results = {
        "technical": _res("technical", 0.5),
        "price_action": _res("price_action", 0.5),
        "regime": _res("regime", 0.0),
    }
    d = eng.decide(results)
    assert d is not None
    assert "regime" not in d.module_votes


def test_adaptive_weights_from_stats():
    stats = ModelStats(window=100, min_predictions=5)
    for i in range(20):
        stats.record("technical", "BTCUSDT", "15m", True, 0.9, correct=True)
        stats.record("volume", "BTCUSDT", "15m", True, 0.9, correct=False)
    eng = EnsembleEngine(EnsembleConfig(min_active_modules=2), stats)
    results = {"technical": _res("technical", 0.5), "volume": _res("volume", 0.5)}
    d = eng.decide(results)
    assert d is not None
    w_tech = d.module_votes["technical"]["weight"]
    w_vol = d.module_votes["volume"]["weight"]
    assert w_tech > w_vol  # успешный модуль получает больший вес


def test_stats_hit_rate_and_f1():
    stats = ModelStats(window=100, min_predictions=1)
    for _ in range(4):
        stats.record("m", "S", "15m", True, 0.8, correct=True)
    for _ in range(2):
        stats.record("m", "S", "15m", True, 0.8, correct=False)
    for _ in range(2):
        stats.record("m", "S", "15m", False, 0.8, correct=False)
    for _ in range(2):
        stats.record("m", "S", "15m", False, 0.8, correct=True)
    s = stats.stats("m")
    assert s["predictions"] == 10
    assert s["resolved"] == 10
    assert abs(s["hit_rate"] - 0.6) < 1e-9
    assert abs(s["precision_up"] - 4 / 6) < 1e-3
    assert abs(s["recall_up"] - 4 / 6) < 1e-3


def test_stats_resolve_by_ts():
    stats = ModelStats(window=100, min_predictions=1)
    stats.record("m", "S", "15m", True, 0.8, ts=1000)
    stats.record("m", "S", "15m", False, 0.8, ts=2000)
    stats.record("m", "S", "15m", True, 0.8, ts=3000)
    stats.resolve("m", 1, correct=False, ts=1000)
    s = stats.stats("m")
    assert s["resolved"] == 1
    assert s["hit_rate"] == 0.0
