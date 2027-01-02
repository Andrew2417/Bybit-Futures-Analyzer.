"""Тесты Risk Management Engine: гейты, сайзинг, kill-switch."""

from __future__ import annotations

from cma.config import RiskConfig
from cma.risk.engine import AccountState, OpenPositionRef, RiskEngine, TradeProposal


def _engine(**kw):
    return RiskEngine(RiskConfig(**kw))


def _proposal(**kw):
    base = dict(symbol="BTCUSDT", side="LONG", entry=100.0,
                stop_loss=98.0, take_profit=104.0)
    base.update(kw)
    return TradeProposal(**base)


def _state(**kw):
    base = dict(equity=10_000.0, available_margin=10_000.0, peak_equity=10_000.0)
    base.update(kw)
    return AccountState(**base)


def test_approve_valid():
    eng = _engine()
    r = eng.evaluate(_proposal(), _state())
    assert r.approved
    assert r.qty > 0
    assert r.notional > 0


def test_kill_switch_blocks():
    eng = _engine()
    r = eng.evaluate(_proposal(), _state(kill_switch=True))
    assert not r.approved
    assert any("kill-switch" in x.lower() for x in r.reasons)


def test_daily_loss_triggers_kill_switch():
    eng = _engine(daily_loss_limit_pct=5.0)
    r = eng.evaluate(_proposal(), _state(daily_pnl=-600.0))  # -6%
    assert not r.approved
    assert r.kill_switch


def test_max_positions_blocks():
    eng = _engine(max_open_positions=2)
    pos = [OpenPositionRef("ETHUSDT", "LONG", 1.0, 100.0),
           OpenPositionRef("SOLUSDT", "SHORT", 1.0, 100.0)]
    r = eng.evaluate(_proposal(), _state(open_positions=pos))
    assert not r.approved


def test_rr_too_low_blocks():
    eng = _engine(min_rr=2.0)
    r = eng.evaluate(_proposal(take_profit=102.0), _state())
    assert not r.approved


def test_leverage_cap():
    eng = _engine(max_leverage=1)
    # риск 1% от 10000=100 USDT, SL-дистанция 2 → qty 50 → notional 5000,
    # доступная маржа 1000 → требуемое плечо 5 > 1 → блок
    r = eng.evaluate(_proposal(), _state(available_margin=1000.0))
    assert not r.approved
    assert any("плечо" in x.lower() for x in r.reasons)


def test_duplicate_symbol_blocks():
    eng = _engine()
    pos = [OpenPositionRef("BTCUSDT", "LONG", 0.1, 100.0)]
    r = eng.evaluate(_proposal(), _state(open_positions=pos))
    assert not r.approved
    assert any("дублирования" in x.lower() for x in r.reasons)


def test_short_side_rr():
    eng = _engine(min_rr=1.5)
    p = _proposal(side="SHORT", entry=100.0, stop_loss=102.0, take_profit=96.0)
    r = eng.evaluate(p, _state())
    assert r.approved


def test_invalid_sl_blocks():
    eng = _engine()
    r = eng.evaluate(_proposal(stop_loss=100.0), _state())
    assert not r.approved


def test_breakeven_and_trailing():
    eng = _engine()
    assert eng.breakeven_check(100.0, 98.0, "LONG", 102.0, 1.0)
    assert not eng.breakeven_check(100.0, 98.0, "LONG", 101.0, 1.0)
    assert eng.breakeven_check(100.0, 102.0, "SHORT", 98.0, 1.0)
    new_sl = eng.trailing_check(100.0, "LONG", 105.0, 106.0, 1.0, 2.0)
    assert new_sl == 104.0
