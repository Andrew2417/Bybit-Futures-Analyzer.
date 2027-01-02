"""Метрики эффективности бэктеста/торговли."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class BacktestMetrics:
    total_pnl: float = 0.0
    total_pnl_pct: float = 0.0
    n_trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe: float = 0.0
    expectancy: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    max_win: float = 0.0
    max_loss: float = 0.0
    fees_paid: float = 0.0
    funding_paid: float = 0.0
    longest_loss_streak: int = 0
    final_equity: float = 0.0
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.__dict__.items()}
        d["extra"] = self.extra
        return d


def compute_metrics(trades: list[dict], equity_curve: list[float],
                    initial_equity: float) -> BacktestMetrics:
    m = BacktestMetrics()
    m.final_equity = equity_curve[-1] if equity_curve else initial_equity
    m.total_pnl = m.final_equity - initial_equity
    m.total_pnl_pct = (m.final_equity / initial_equity - 1) * 100 if initial_equity else 0.0

    pnls = [t["pnl"] for t in trades]
    m.n_trades = len(pnls)
    if pnls:
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        m.wins, m.losses = len(wins), len(losses)
        m.win_rate = len(wins) / m.n_trades
        gross_win = sum(wins)
        gross_loss = -sum(losses)
        m.profit_factor = gross_win / gross_loss if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
        m.avg_win = float(np.mean(wins)) if wins else 0.0
        m.avg_loss = float(np.mean(losses)) if losses else 0.0
        m.expectancy = float(np.mean(pnls))
        m.max_win = max(pnls)
        m.max_loss = min(pnls)
        m.fees_paid = sum(t.get("fee", 0.0) for t in trades)
        m.funding_paid = sum(t.get("funding", 0.0) for t in trades)
        streak = 0
        for p in pnls:
            streak = streak + 1 if p <= 0 else 0
            m.longest_loss_streak = max(m.longest_loss_streak, streak)

    # Просадка по equity-кривой
    if equity_curve:
        peak = equity_curve[0]
        max_dd = 0.0
        for v in equity_curve:
            peak = max(peak, v)
            if peak > 0:
                max_dd = max(max_dd, (peak - v) / peak * 100)
        m.max_drawdown_pct = max_dd
        # Sharpe по пошаговым доходностям
        rets = np.diff(np.array(equity_curve)) / np.maximum(np.array(equity_curve[:-1]), 1e-9)
        if rets.size > 5 and np.std(rets) > 1e-12:
            m.sharpe = float(np.mean(rets) / np.std(rets) * math.sqrt(252 * 24))  # годовой, предположение 1ч-бары
        m.extra["sharpe_note"] = "Sharpe нормирован на часовые интервалы"
    return m
