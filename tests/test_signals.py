"""Тесты генерации сигналов и качества (pipeline без новостей)."""

from __future__ import annotations

from cma.ensemble.engine import EnsembleEngine
from cma.ensemble.stats import ModelStats
from cma.news.engine import VERDICT_ALLOWED, VERDICT_BLOCKED, NewsVerdict
from cma.signals.generator import SignalGenerationEngine
from cma.signals.models import STATUS_CONFIRMED, STATUS_PENDING, STATUS_REJECTED
from cma.signals.quality import SignalCalibrator, compute_quality


class _NullNews:
    def verdict(self, *a, **kw):
        return NewsVerdict(VERDICT_ALLOWED, summary="тест")


def _generator(cfg, registry):
    ens = EnsembleEngine(cfg.ensemble, ModelStats())
    return SignalGenerationEngine(registry, ens, _NullNews(), cfg)


def test_pipeline_produces_signal_or_none(cfg, ctx, registry):
    gen = _generator(cfg, registry)
    signal, decision = gen.generate(ctx)
    if decision is None:
        assert signal is None
    else:
        assert decision.direction in ("LONG", "SHORT")
        assert 0.0 <= decision.agreement <= 1.0


def test_quality_threshold_rejects(cfg, ctx, registry):
    cfg.quality.threshold_global = 100.0  # недостижимый порог
    gen = _generator(cfg, registry)
    signal, decision = gen.generate(ctx)
    if decision is not None and signal is not None:
        assert signal.status == STATUS_REJECTED


def test_quality_zero_threshold_confirms(cfg, ctx, registry):
    cfg.quality.threshold_global = 0.0
    gen = _generator(cfg, registry)
    signal, decision = gen.generate(ctx)
    if decision is not None and signal is not None:
        assert signal.status in (STATUS_CONFIRMED, STATUS_PENDING)


def test_signal_fields(cfg, ctx, registry):
    gen = _generator(cfg, registry)
    signal, decision = gen.generate(ctx)
    if signal is None:
        return
    assert signal.symbol == "BTCUSDT"
    assert signal.tf == "15m"
    assert signal.side in ("LONG", "SHORT")
    assert signal.entry > 0
    assert signal.stop_loss > 0 and signal.take_profit > 0
    if signal.side == "LONG":
        assert signal.stop_loss < signal.entry < signal.take_profit
    else:
        assert signal.take_profit < signal.entry < signal.stop_loss
    assert signal.rr > 0
    assert 0.0 <= signal.quality <= 100.0
    assert signal.valid_until > signal.created_at


def test_compute_quality_range(cfg):
    from cma.analysis.base import ModuleResult
    from cma.ensemble.engine import EnsembleDecision

    dec = EnsembleDecision(direction="LONG", net=0.5, p_long_raw=0.8,
                           p_direction_raw=0.8, agreement=0.9, ai_confidence=0.85,
                           regime="UPTREND", regime_label="Восходящий", regime_fit=0.7)
    q, p_cal, bd = compute_quality(dec, NewsVerdict(VERDICT_ALLOWED), 2.0,
                                   SignalCalibrator(), cfg)
    assert 0.0 <= q <= 100.0
    assert 0.0 <= p_cal <= 1.0
    assert "components" in bd and "historical_hit_rate" in bd


def test_compute_quality_blocked_news_lower(cfg):
    from cma.ensemble.engine import EnsembleDecision

    dec = EnsembleDecision(direction="LONG", net=0.5, p_long_raw=0.8,
                           p_direction_raw=0.8, agreement=0.9, ai_confidence=0.85,
                           regime="UPTREND", regime_label="Восходящий", regime_fit=0.7)
    q_ok, _, _ = compute_quality(dec, NewsVerdict(VERDICT_ALLOWED), 2.0,
                                 SignalCalibrator(), cfg)
    q_blocked, _, _ = compute_quality(dec, NewsVerdict(VERDICT_BLOCKED, score=-2.0), 2.0,
                                      SignalCalibrator(), cfg)
    assert q_blocked < q_ok
