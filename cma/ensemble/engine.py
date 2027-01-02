"""AI Ensemble Engine — гибридная система принятия решений (раздел 5 ТЗ).

Задачи движка:
1. приём результатов активных аналитических модулей;
2. отсев неготовых, контроль минимального числа активных модулей;
3. адаптивные веса по фактической эффективности каждого модуля;
4. модуляция весов текущим рыночным режимом (Market Regime AI);
5. объединение прогнозов выбранным алгоритмом;
6. расчёт вероятностей LONG/SHORT, согласованности и уверенности AI;
7. передача контекста в новостной модуль и Risk Engine (выше по стеку).

Ensemble НЕ смешивает «уверенность моделей» и «реальную статистику»: они
идут отдельными полями и объединяются только в SignalQuality (signals/quality.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..analysis.base import ModuleResult
from ..analysis.registry import ModuleRegistry
from ..config import EnsembleConfig
from .stats import ModelStats

# Группы модулей для модуляции режимом
_TREND_MODULES = {"technical", "price_action", "volatility", "predictive"}
_FLOW_MODULES = {"volume", "order_flow", "futures"}


@dataclass
class EnsembleDecision:
    direction: str                       # LONG | SHORT
    net: float                           # взвешенный голос -1..+1
    p_long_raw: float                    # «сырая» вероятность LONG (ансамблевая)
    p_direction_raw: float               # сырая вероятность выбранного направления
    agreement: float                     # доля модулей, согласных с направлением
    ai_confidence: float                 # уверенность AI (0..1) — НЕ вероятность прибыли
    regime: str = "RANGE"
    regime_label: str = ""
    regime_fit: float = 0.5
    active_modules: int = 0
    module_votes: dict[str, dict[str, Any]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class EnsembleEngine:
    def __init__(self, config: EnsembleConfig, stats: ModelStats | None = None) -> None:
        self.config = config
        self.stats = stats or ModelStats(window=config.adaptive_window)

    # ------------------------------------------------------------------

    def decide(self, results: dict[str, ModuleResult]) -> EnsembleDecision | None:
        """Объединить результаты модулей. None => сигнал невозможен (недостаточно модулей)."""
        cfg = self.config
        voters: dict[str, ModuleResult] = {}
        regime_res: ModuleResult | None = None
        for name, r in results.items():
            if name == "regime":
                regime_res = r
                continue
            if r.ready and np.isfinite(r.bias) and float(cfg.module_weights.get(name, 1.0)) > 0:
                voters[name] = r

        if len(voters) < cfg.min_active_modules:
            return None

        regime = "RANGE"
        regime_label = ""
        fit_long = fit_short = 0.5
        if regime_res and regime_res.ready and regime_res.details.get("regime"):
            regime = regime_res.details["regime"]
            regime_label = regime_res.details.get("regime_label", "")
            fit_long = float(regime_res.details.get("fit_long", 0.5))
            fit_short = float(regime_res.details.get("fit_short", 0.5))

        weights: dict[str, float] = {}
        for name in voters:
            base = float(cfg.module_weights.get(name, 1.0))
            if base <= 0:  # нулевой вес = отключённый модуль, вес перераспределяется
                continue
            if cfg.adaptive_weights:
                base *= self.stats.adaptive_multiplier(
                    name, cfg.adaptive_floor, cfg.adaptive_ceiling)
            # модуляция режимом: трендовые модули усиливаются в тренде,
            # flow-модули — в боковике/переходных состояниях
            if regime in ("STRONG_UPTREND", "UPTREND", "STRONG_DOWNTREND", "DOWNTREND"):
                if name in _TREND_MODULES:
                    base *= 1.1
                elif name in _FLOW_MODULES:
                    base *= 0.9
            elif regime == "RANGE":
                if name in _TREND_MODULES:
                    base *= 0.9
                elif name in _FLOW_MODULES:
                    base *= 1.1
            weights[name] = max(base, 1e-6)

        total_w = sum(weights.values())
        net = sum(weights[n] * voters[n].bias * max(voters[n].confidence, 0.05)
                  for n in voters) / max(total_w, 1e-9)

        algo = cfg.merge_algorithm
        if algo == "majority":
            ups = sum(1 for n in voters if voters[n].bias > 0)
            downs = len(voters) - ups
            net = (ups - downs) / max(len(voters), 1)
        elif algo == "confidence_weighted":
            net = sum(weights[n] * voters[n].bias * (voters[n].confidence ** 2)
                      for n in voters) / max(sum(weights[n] * voters[n].confidence ** 2 for n in voters), 1e-9)

        direction = "LONG" if net >= 0 else "SHORT"
        fit = fit_long if direction == "LONG" else fit_short

        aligned_w = sum(weights[n] for n in voters
                        if np.sign(voters[n].bias) == np.sign(net) and voters[n].bias != 0)
        total_bias_w = sum(weights[n] for n in voters if voters[n].bias != 0)
        agreement = aligned_w / max(total_bias_w, 1e-9)
        ai_confidence = float(np.clip(0.6 * agreement + 0.4 * min(1.0, abs(net) * 2.0), 0, 1))

        # Вероятность направления через сигмоиду net-голоса
        p_long_raw = float(1.0 / (1.0 + np.exp(-cfg.sigmoid_gain * net)))

        decision = EnsembleDecision(
            direction=direction,
            net=float(np.clip(net, -1, 1)),
            p_long_raw=p_long_raw,
            p_direction_raw=p_long_raw if direction == "LONG" else 1 - p_long_raw,
            agreement=float(agreement),
            ai_confidence=ai_confidence,
            regime=regime, regime_label=regime_label, regime_fit=float(fit),
            active_modules=len(voters),
            module_votes={
                n: {"bias": round(float(voters[n].bias), 3),
                    "confidence": round(float(voters[n].confidence), 3),
                    "weight": round(weights[n], 3),
                    "summary": voters[n].summary,
                    "details": voters[n].details}
                for n in voters
            },
            notes=[],
        )
        return decision
