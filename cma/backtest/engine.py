"""Backtesting Engine (раздел 3.2 ТЗ).

Последовательное воспроизведение исторического рынка:
- индикаторы causal по построению (значение на баре i использует данные ≤ i);
- сигнал, сформированный на закрытии бара i, исполняется по открытии бара i+1
  (никакого look-ahead исполнения);
- SL/TP проверяются по high/low баров; при попадании обеих границ в один бар
  приоритет SL (консервативное допущение против переоптимизма);
- комиссии, проскальзывание и funding учитываются на каждой сделке/интервале;
- новостной модуль в бэктесте честно недоступен (исторический новостной фон
  не воспроизводится) — сигналы помечаются INSUFFICIENT-новостями, что
  конфигурируется флагом require_news_confirmation;
- статистика модулей накапливается в ModelStats (адаптивные веса работают
  внутри бэктеста так же, как в live).

Сравнение конфигураций и оптимизация параметров — grid_search().
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..analysis.base import AnalysisContext
from ..config import AppConfig, TF_MINUTES
from ..ensemble.engine import EnsembleEngine
from ..ensemble.stats import ModelStats
from ..logging_setup import get_logger
from ..signals.generator import SignalGenerationEngine
from ..signals.quality import SignalCalibrator
from ..signals.models import Signal, STATUS_CONFIRMED, STATUS_PENDING, STATUS_REJECTED
from .metrics import BacktestMetrics, compute_metrics

log = get_logger("backtest")


@dataclass
class BacktestParams:
    symbol: str = "BTCUSDT"
    tf: str = "1h"
    initial_equity: float = 10_000.0
    fee_taker_bps: float = 5.5
    slippage_bps: float = 2.0
    funding_rate_avg: float = 0.0001      # средняя ставка на 8ч интервал
    risk_per_trade_pct: float = 1.0
    max_open_positions: int = 3
    quality_threshold: float | None = None   # None => из конфига
    use_news: bool = False                   # новости в бэктесте недоступны
    warmup_bars: int = 220
    label: str = ""


@dataclass
class BacktestResult:
    run_id: str
    params: BacktestParams
    metrics: BacktestMetrics
    equity_curve: list[float]
    trades: list[dict]
    rejected_signals: int = 0
    pending_signals: int = 0
    duration_s: float = 0.0
    module_stats: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id, "params": self.params.__dict__,
            "metrics": self.metrics.to_dict(), "equity_curve": self.equity_curve,
            "trades": self.trades, "rejected_signals": self.rejected_signals,
            "pending_signals": self.pending_signals,
            "duration_s": self.duration_s, "module_stats": self.module_stats,
        }


class BacktestEngine:
    def __init__(self, cfg: AppConfig, registry, news=None) -> None:
        self.cfg = cfg
        self.registry = registry
        self.news = news

    def run(self, data: dict[str, np.ndarray], params: BacktestParams) -> BacktestResult:
        t0 = time.time()
        run_id = uuid.uuid4().hex[:12]
        n = data["ts"].size
        tf_ms = TF_MINUTES[params.tf] * 60_000

        # Конфиг бэктеста (копия с подстановкой параметров)
        cfg = self.cfg.model_copy(deep=True)
        cfg.risk.risk_per_trade_pct = params.risk_per_trade_pct
        cfg.risk.max_open_positions = params.max_open_positions
        cfg.quality.require_news_confirmation = params.use_news
        if params.quality_threshold is not None:
            cfg.quality.threshold_global = params.quality_threshold
        cfg.trading.fee_taker_bps = params.fee_taker_bps
        cfg.trading.entry_slippage_bps = params.slippage_bps

        stats = ModelStats(window=cfg.ensemble.adaptive_window, min_predictions=15)
        ensemble = EnsembleEngine(cfg.ensemble, stats)
        news_engine = _NullNews() if not params.use_news else self.news
        generator = SignalGenerationEngine(self.registry, ensemble, news_engine, cfg,
                                           calibrator=SignalCalibrator())

        equity = params.initial_equity
        equity_curve: list[float] = []
        trades: list[dict] = []
        open_positions: list[dict] = []   # {signal, qty, entry_exec, sl, tp, opened_bar, fee, funding, best}
        rejected = pending = 0

        # Причинный пак индикаторов на всю выборку (значения на баре i — из данных ≤ i)
        full_ctx = AnalysisContext(symbol=params.symbol, tf=params.tf,
                                   ts=data["ts"], open_=data["open"], high=data["high"],
                                   low=data["low"], close=data["close"], volume=data["volume"],
                                   turnover=data["turnover"], config=cfg)
        pack = full_ctx.indicator_pack()

        last_funding_bar = -1
        start_i = min(params.warmup_bars, n - 2)

        for i in range(start_i, n - 1):
            # ---- обработка открытых позиций по бару i ----
            hi, lo = data["high"][i], data["low"][i]
            still_open: list[dict] = []
            price_i = float(data["close"][i])
            for pos in open_positions:
                # funding на пересечении 8-часовых границ
                bar_ts = int(data["ts"][i])
                if pos["last_funding_ts"] // (8 * 3_600_000) != bar_ts // (8 * 3_600_000):
                    sign = 1.0 if pos["side"] == "LONG" else -1.0
                    pos["funding"] += sign * params.funding_rate_avg * pos["qty"] * data["close"][i - 1]
                    pos["last_funding_ts"] = bar_ts

                direction = 1.0 if pos["side"] == "LONG" else -1.0
                pos["best"] = max(pos["best"], hi) if pos["side"] == "LONG" else min(pos["best"], lo)

                # перенос в безубыток / трейлинг
                risk_dist = pos["risk_dist"]
                if cfg.risk.move_sl_to_be_at_rr > 0 and not pos["be_moved"]:
                    reached = price_i >= pos["entry"] + risk_dist * cfg.risk.move_sl_to_be_at_rr \
                        if pos["side"] == "LONG" else price_i <= pos["entry"] - risk_dist * cfg.risk.move_sl_to_be_at_rr
                    if reached:
                        buffer = risk_dist * 0.1
                        pos["sl"] = pos["entry"] + buffer if pos["side"] == "LONG" else pos["entry"] - buffer
                        pos["be_moved"] = True
                if cfg.risk.trailing_stop_atr_mult > 0:
                    atr_i = pack["atr14"][i]
                    if not np.isnan(atr_i) and atr_i > 0:
                        trail = pos["best"] - atr_i * cfg.risk.trailing_stop_atr_mult \
                            if pos["side"] == "LONG" else pos["best"] + atr_i * cfg.risk.trailing_stop_atr_mult
                        if (pos["side"] == "LONG" and trail > pos["entry"]) or \
                           (pos["side"] == "SHORT" and trail < pos["entry"]):
                            pos["sl"] = max(pos["sl"], trail) if pos["side"] == "LONG" else min(pos["sl"], trail)

                # SL приоритетнее TP при одновременном касании (консервативно)
                hit_sl = lo <= pos["sl"] if pos["side"] == "LONG" else hi >= pos["sl"]
                hit_tp = hi >= pos["tp"] if pos["side"] == "LONG" else lo <= pos["tp"]

                price = price_i
                if hit_sl:
                    exit_price = pos["sl"]
                    reason = "SL"
                elif hit_tp:
                    exit_price = pos["tp"]
                    reason = "TP"
                elif (i - pos["opened_bar"]) > 400:  # страховка от вечной позиции
                    exit_price = price
                    reason = "TIMEOUT"
                else:
                    still_open.append(pos)
                    continue
                exit_fee = pos["qty"] * exit_price * params.fee_taker_bps / 10_000
                pnl = direction * (exit_price - pos["entry"]) * pos["qty"] - pos["fee"] - exit_fee - pos["funding"]
                equity += pnl
                trades.append({
                    "symbol": params.symbol, "side": pos["side"], "qty": pos["qty"],
                    "entry": pos["entry"], "exit": exit_price, "sl": pos["sl0"], "tp": pos["tp"],
                    "pnl": round(pnl, 4), "fee": round(pos["fee"] + exit_fee, 4),
                    "funding": round(pos["funding"], 4), "reason": reason,
                    "opened_at": int(data["ts"][pos["opened_bar"]]),
                    "closed_at": int(data["ts"][i]),
                    "quality": pos["quality"], "regime": pos["regime"],
                })
                # разрешить исходы прогнозов модулей (по ts записи при открытии)
                correct = direction * (exit_price - pos["entry"]) > 0
                for mod, pred_up, pred_ts in pos["preds"]:
                    stats.resolve(mod, 1, correct, pnl / max(params.initial_equity, 1e-9), ts=pred_ts)
            open_positions = still_open

            # ---- формирование сигнала на закрытии бара i ----
            if len(open_positions) >= cfg.risk.max_open_positions:
                equity_curve.append(equity)
                continue

            ctx = AnalysisContext(
                symbol=params.symbol, tf=params.tf,
                ts=data["ts"][: i + 1], open_=data["open"][: i + 1], high=data["high"][: i + 1],
                low=data["low"][: i + 1], close=data["close"][: i + 1], volume=data["volume"][: i + 1],
                turnover=data["turnover"][: i + 1], config=cfg,
            )
            ctx._pack = pack  # причинный пак переиспользуется

            signal, decision = generator.generate(ctx)
            if decision is None:
                equity_curve.append(equity)
                continue

            # прогнозы модулей логируются (исход разрешится при закрытии сделки)
            bar_ts = int(data["ts"][i])
            preds = [(name, v["bias"] > 0, bar_ts) for name, v in decision.module_votes.items()]
            for name, pred_up, _ts in preds:
                conf = decision.module_votes.get(name, {}).get("confidence", 0.0)
                stats.record(name, params.symbol, params.tf, pred_up, conf, ts=bar_ts)

            if signal is None:
                equity_curve.append(equity)
                continue
            if signal.status == STATUS_REJECTED:
                rejected += 1
                equity_curve.append(equity)
                continue
            if signal.status == STATUS_PENDING:
                pending += 1
                equity_curve.append(equity)
                continue

            # ---- исполнение на открытии бара i+1 ----
            entry_price = float(data["open"][i + 1])
            slip = entry_price * params.slippage_bps / 10_000
            entry_exec = entry_price + slip if signal.side == "LONG" else entry_price - slip
            risk_per_unit = abs(signal.entry - signal.stop_loss)
            risk_amount = equity * cfg.risk.risk_per_trade_pct / 100.0
            qty = risk_amount / max(risk_per_unit, 1e-12)
            notional = qty * entry_exec
            max_notional = equity * cfg.risk.max_notional_pct_equity / 100.0
            if qty <= 0 or notional > max_notional:
                qty = max_notional / entry_exec
            fee = qty * entry_exec * params.fee_taker_bps / 10_000
            open_positions.append({
                "signal": signal, "side": signal.side, "qty": qty,
                "entry": entry_exec, "sl": signal.stop_loss, "sl0": signal.stop_loss,
                "tp": signal.take_profit, "opened_bar": i + 1,
                "fee": fee, "funding": 0.0, "best": entry_exec,
                "risk_dist": risk_per_unit, "be_moved": False,
                "last_funding_ts": int(data["ts"][i + 1]),
                "quality": signal.quality, "regime": signal.regime,
                "preds": preds,
            })
            equity_curve.append(equity)

        # закрыть остаток по последней цене
        for pos in open_positions:
            direction = 1.0 if pos["side"] == "LONG" else -1.0
            exit_price = float(data["close"][n - 1])
            exit_fee = pos["qty"] * exit_price * params.fee_taker_bps / 10_000
            pnl = direction * (exit_price - pos["entry"]) * pos["qty"] - pos["fee"] - exit_fee - pos["funding"]
            equity += pnl
            trades.append({
                "symbol": params.symbol, "side": pos["side"], "qty": pos["qty"],
                "entry": pos["entry"], "exit": exit_price, "sl": pos["sl0"], "tp": pos["tp"],
                "pnl": round(pnl, 4), "fee": round(pos["fee"] + exit_fee, 4),
                "funding": round(pos["funding"], 4), "reason": "EOD",
                "opened_at": int(data["ts"][pos["opened_bar"]]),
                "closed_at": int(data["ts"][n - 1]),
                "quality": pos["quality"], "regime": pos["regime"],
            })
        equity_curve.append(equity)

        metrics = compute_metrics(trades, equity_curve, params.initial_equity)
        result = BacktestResult(run_id, params, metrics, equity_curve, trades,
                                rejected, pending, round(time.time() - t0, 2),
                                stats.all_stats())
        return result

    # ---------------- оптимизация ----------------

    def grid_search(self, data: dict[str, np.ndarray], base_params: BacktestParams,
                    grid: dict[str, list], max_runs: int = 30) -> list[dict]:
        """Перебор сетки параметров (сравнение конфигураций, ТЗ 3.2).

        Возвращает ранжированный по total_pnl_pct список результатов.
        Ограничен max_runs — комбинаторика защищена от взрыва.
        """
        import itertools

        keys = list(grid.keys())
        combos = list(itertools.product(*[grid[k] for k in keys]))[:max_runs]
        results = []
        for combo in combos:
            p = BacktestParams(**{**base_params.__dict__, **dict(zip(keys, combo))})
            try:
                res = self.run(data, p)
                results.append({"params": dict(zip(keys, combo)),
                                "total_pnl_pct": round(res.metrics.total_pnl_pct, 2),
                                "win_rate": round(res.metrics.win_rate, 3),
                                "profit_factor": res.metrics.profit_factor,
                                "max_dd_pct": round(res.metrics.max_drawdown_pct, 2),
                                "n_trades": res.metrics.n_trades,
                                "run_id": res.run_id})
            except Exception as e:  # noqa: BLE001
                log.warning("Комбинация %s упала: %s", dict(zip(keys, combo)), e)
        results.sort(key=lambda r: -r["total_pnl_pct"])
        return results


class _NullNews:
    """Новостной фильтр для бэктеста: исторические новости не воспроизводятся."""

    def verdict(self, symbol: str, direction: str):  # noqa: ANN201
        from ..news.engine import NewsVerdict, VERDICT_INSUFFICIENT

        return NewsVerdict(VERDICT_INSUFFICIENT,
                           summary="Исторический новостной фон в бэктесте не воспроизводится")
