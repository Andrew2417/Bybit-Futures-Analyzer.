"""Signal Generation Engine — конвейер формирования сигнала (раздел 5/9 ТЗ).

Поток: активные AI-модули → Ensemble Engine → SL/TP (ATR + структура + режим) →
новостной фильтр → расчёт качества → порог качества → статус сигнала.

Статусы: BLOCKED-новости или низкое качество → REJECTED; INSUFFICIENT при
require_news_confirmation → PENDING (не исполняется); иначе CONFIRMED и
сигнал передаётся TradingManager'у (который ещё раз прогоняет его через
Risk Engine перед исполнением).
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np

from ..analysis.base import AnalysisContext
from ..analysis.registry import ModuleRegistry
from ..config import AppConfig, TF_MINUTES
from ..ensemble.engine import EnsembleDecision, EnsembleEngine
from ..news.engine import NewsVerdict, VERDICT_ALLOWED, VERDICT_BLOCKED, VERDICT_CRITICAL, VERDICT_INSUFFICIENT
from ..signals.models import Signal, STATUS_CONFIRMED, STATUS_PENDING, STATUS_REJECTED
from .quality import SignalCalibrator, compute_quality

HistoryCallback = Callable[[str, str, str, float], float | None]


class SignalGenerationEngine:
    def __init__(self, registry: ModuleRegistry, ensemble: EnsembleEngine,
                 news, cfg: AppConfig,
                 calibrator: SignalCalibrator | None = None,
                 history_cb: HistoryCallback | None = None) -> None:
        self.registry = registry
        self.ensemble = ensemble
        self.news = news
        self.cfg = cfg
        self.calibrator = calibrator or SignalCalibrator()
        self.history_cb = history_cb
        self.last_signal_meta: dict[str, dict] = {}  # key=symbol|tf → {ts, side}

    # ------------------------------------------------------------------

    def generate(self, ctx: AnalysisContext) -> tuple[Signal | None, EnsembleDecision | None]:
        cfg = self.cfg
        symbol, tf = ctx.symbol, ctx.tf

        results = self.registry.run(ctx)
        decision = self.ensemble.decide(results)
        if decision is None:
            return None, None

        key = f"{symbol}|{tf}"
        meta = self.last_signal_meta.get(key)
        cooldown_bars = 3
        tf_ms = TF_MINUTES[tf] * 60_000
        now_bar = int(ctx.ts[-1])
        if meta and meta["side"] == decision.direction and now_bar - meta["bar"] < cooldown_bars * TF_MINUTES[tf]:
            return None, decision  # антиспам: тот же сигнал недавно уже был
        self.last_signal_meta[key] = {"bar": now_bar, "side": decision.direction}

        signal = Signal.create(symbol, decision.direction, tf, cfg.trading.mode,
                               validity_bars=6, tf_minutes=TF_MINUTES[tf])
        signal.price = ctx.last_close
        signal.regime = decision.regime
        signal.regime_label = decision.regime_label

        # ---- SL/TP ----
        entry = ctx.last_close
        atr = ctx.indicator_pack()["atr14"][-1]
        regime_det = results.get("regime")
        sl_mult, tp_mult, rr_target = 1.0, 2.0, 2.0
        if regime_det and regime_det.details.get("suggested_sl_atr_mult"):
            sl_mult = float(regime_det.details["suggested_sl_atr_mult"])
            tp_mult = float(regime_det.details["suggested_tp_atr_mult"])
            rr_target = float(regime_det.details["suggested_rr"])
        if np.isnan(atr) or atr <= 0:
            return None, decision

        sl_dist = np.clip(sl_mult * atr, 0.5 * atr, 3.5 * atr)
        # структурное уточнение: за ближайший уровень против направления
        pa = results.get("price_action")
        if pa and pa.details.get("levels"):
            if decision.direction == "LONG":
                below = [lv["price"] for lv in pa.details["levels"] if lv["price"] < entry - 0.1 * atr]
                if below:
                    nearest = max(below)
                    sl_struct = entry - nearest + 0.25 * atr
                    if 0.5 * atr <= sl_struct <= 3.5 * atr:
                        sl_dist = max(sl_dist, sl_struct)
            else:
                above = [lv["price"] for lv in pa.details["levels"] if lv["price"] > entry + 0.1 * atr]
                if above:
                    nearest = min(above)
                    sl_struct = nearest - entry + 0.25 * atr
                    if 0.5 * atr <= sl_struct <= 3.5 * atr:
                        sl_dist = max(sl_dist, sl_struct)

        rr = rr_target
        tp_dist = sl_dist * rr
        signal.entry = float(round(entry, 8))
        if decision.direction == "LONG":
            signal.stop_loss = float(round(entry - sl_dist, 8))
            signal.take_profit = float(round(entry + tp_dist, 8))
        else:
            signal.stop_loss = float(round(entry + sl_dist, 8))
            signal.take_profit = float(round(entry - tp_dist, 8))
        signal.rr = round(rr, 2)

        # ---- Новостной фильтр (обязательный) ----
        nv = self.news.verdict(symbol, decision.direction)
        signal.news_verdict = nv.verdict
        signal.news_summary = nv.summary
        signal.news_score = float(nv.score)
        if nv.verdict == VERDICT_CRITICAL:
            signal.rationale.append(nv.summary)
            signal.status = STATUS_REJECTED
            signal.rationale.append("Критическое новостное событие: сигнал отклонён, открытие позиций запрещено")
            self._finalize(signal, decision, results)
            return signal, decision

        # ---- Качество ----
        p_tp = None
        predictive = results.get("predictive")
        if predictive and predictive.ready and predictive.details.get("p_tp") is not None:
            p_tp = float(predictive.details["p_tp"])
        historical = self.history_cb(symbol, tf, decision.direction, 0.0) if self.history_cb else None
        quality, p_cal, breakdown = compute_quality(
            decision, nv, signal.rr, self.calibrator, cfg,
            historical_hit_rate=historical, p_tp=p_tp)
        signal.quality = quality
        signal.p_direction = p_cal
        signal.p_tp = predictive.details.get("p_tp") if predictive and predictive.ready else None
        signal.p_sl = predictive.details.get("p_sl") if predictive and predictive.ready else None
        signal.ai_confidence = decision.ai_confidence
        signal.historical_hit_rate = historical
        signal.rationale.append(
            f"Качество {quality:.1f}% = P(dir) {p_cal:.1%} × согласие {decision.agreement:.0%} × "
            f"режим {decision.regime_fit:.0%} × RR {signal.rr} × новости ({nv.verdict})")

        # ---- Порог качества ----
        threshold = cfg.threshold_for(symbol, tf, decision.direction)
        insufficient_news = nv.verdict == VERDICT_INSUFFICIENT and cfg.quality.require_news_confirmation

        if insufficient_news:
            signal.status = STATUS_PENDING
            signal.rationale.append(f"Новостные данные недостаточны — сигнал «Ожидает подтверждения» "
                                    f"(порог {threshold:.0f}%)")
        elif quality < threshold:
            signal.status = STATUS_REJECTED
            signal.rationale.append(f"Качество {quality:.1f}% ниже порога {threshold:.0f}% — сигнал отклонён")
        elif nv.verdict == VERDICT_ALLOWED or not cfg.quality.require_news_confirmation:
            signal.status = STATUS_CONFIRMED
            signal.rationale.append(f"Порог качества пройден: {quality:.1f}% ≥ {threshold:.0f}%; "
                                    f"ожидается проверка Risk Management перед исполнением")
        else:
            signal.status = STATUS_PENDING

        self._finalize(signal, decision, results)
        return signal, decision

    def _finalize(self, signal: Signal, decision: EnsembleDecision, results: dict) -> None:
        signal.module_results = {
            name: {"bias": v.get("bias"), "confidence": v.get("confidence"),
                   "summary": v.get("summary"), "details": v.get("details")}
            for name, v in decision.module_votes.items()
        }
        if results.get("regime"):
            signal.module_results["regime"] = {
                "bias": 0.0, "confidence": 0.0, "summary": results["regime"].summary,
                "details": results["regime"].details,
            }
        if decision.regime_label:
            signal.rationale.insert(0, f"Режим рынка: {decision.regime_label}")
        signal.updated_at = int(time.time() * 1000)

    def note_execution(self, signal: Signal) -> None:
        """Вызывается TradingManager'ом при исполнении (статус EXECUTED)."""
        signal.status = "EXECUTED"
        signal.executed_at = int(time.time() * 1000)
        signal.updated_at = signal.executed_at
