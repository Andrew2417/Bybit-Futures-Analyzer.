"""Модуль 7. Market Regime AI.

Классификация рыночного режима: сильный/обычный восходящий тренд, сильный/
обычный нисходящий, боковик, высокая/низкая волатильность, переходное состояние.
Модуль не голосует за направление — он определяет, КАКИЕ модели и стратегии
подходят текущему рынку:ensemble использует regime_fit для адаптации весов,
а Risk Engine может ужесточать требования в неблагоприятных режимах.

Также подбирает параметры SL/TP под режим (тренд — шире стопы и выше RR,
боковик — короче горизонт).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .base import AnalysisContext, BaseModule, ModuleResult

REGIMES = {
    "STRONG_UPTREND": "Сильный восходящий тренд",
    "UPTREND": "Восходящий тренд",
    "RANGE": "Боковое движение",
    "DOWNTREND": "Нисходящий тренд",
    "STRONG_DOWNTREND": "Сильный нисходящий тренд",
    "HIGH_VOLATILITY": "Высокая волатильность",
    "LOW_VOLATILITY": "Низкая волатильность",
    "TRANSITION": "Переходное состояние",
}

# Насколько режим «подходит» для trade-стратегии по направлению:
# (fit_long, fit_short) в 0..1. SIDEWAYS одинаково нейтрален.
_TREND_FIT = {
    "STRONG_UPTREND": (1.0, 0.25), "UPTREND": (0.85, 0.4),
    "STRONG_DOWNTREND": (0.25, 1.0), "DOWNTREND": (0.4, 0.85),
    "RANGE": (0.5, 0.5), "TRANSITION": (0.45, 0.45),
    "HIGH_VOLATILITY": (0.5, 0.5), "LOW_VOLATILITY": (0.4, 0.4),
}


@dataclass
class RegimeState:
    regime: str
    adx: float
    ema_slope_atr: float
    bandwidth_rank: float
    hv_pct: float


class MarketRegimeModule(BaseModule):
    name = "regime"
    title = "Market Regime AI"
    description = "Определение рыночного режима и подстройка стратегий"

    default_params = {
        "adx_trend": 25.0, "adx_strong": 35.0,
        "slope_strong": 0.25,     # |EMA20 slope| / ATR на бар
        "hv_high": 1.5, "hv_low": 0.4,  # % дневной HV границы (норм. по ATR%)
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        short = self._require_bars(ctx, minimum=210)
        if short:
            return short
        p = ctx.indicator_pack()
        i = ctx.n - 1

        adx_val = float(p["adx"]["adx"][i]) if not np.isnan(p["adx"]["adx"][i]) else 15.0
        ema20 = p["ema20"][i]
        ema20_prev = p["ema20"][i - 5] if i >= 5 else np.nan
        atr_val = p["atr14"][i]
        slope = (ema20 - ema20_prev) / 5.0 / max(atr_val, 1e-12) if not np.isnan(ema20_prev) else 0.0

        bb = p["bb"]
        bw = bb["bandwidth"]
        win = min(120, ctx.n)
        valid = bw[-win:][~np.isnan(bw[-win:])]
        rank = float(np.searchsorted(np.sort(valid), bw[i]) / max(valid.size - 1, 1) * 100) if valid.size > 20 else 50.0

        atr_pct = atr_val / ctx.last_close * 100  # ATR в % цены
        hv_pct = atr_pct  # прокси HV через ATR%

        # Правило приоритета: сначала волатильностные ветки, затем тренд/боковик
        if adx_val < float(self.param("adx_trend")) * 0.6 and rank < 15:
            regime = "LOW_VOLATILITY"
        elif rank > 92 and (slope == 0 or adx_val < 20):
            regime = "HIGH_VOLATILITY"
        elif abs(slope) < 0.06 and adx_val < float(self.param("adx_trend")):
            regime = "RANGE"
        elif slope > 0 and adx_val >= float(self.param("adx_strong")):
            regime = "STRONG_UPTREND"
        elif slope > 0 and adx_val >= float(self.param("adx_trend")):
            regime = "UPTREND"
        elif slope < 0 and adx_val >= float(self.param("adx_strong")):
            regime = "STRONG_DOWNTREND"
        elif slope < 0 and adx_val >= float(self.param("adx_trend")):
            regime = "DOWNTREND"
        else:
            regime = "TRANSITION"

        # В.High volatility может быть и трендом — уточнить
        if regime in ("UPTREND", "DOWNTREND", "RANGE") and rank > 95:
            regime = "TRANSITION"  # слишком хаотично для уверенной классификации

        state = RegimeState(regime, adx_val, float(slope), rank, float(hv_pct))
        sl_mult, tp_mult, rr = self.suggested_sltp(state)
        return ModuleResult(
            self.name, 0.0, 0.0,
            f"Режим: {REGIMES[regime]} (ADX {adx_val:.0f}, наклон {slope:+.2f} ATR, BW {rank:.0f}%)",
            details={
                "regime": regime, "regime_label": REGIMES[regime],
                "adx": round(adx_val, 1), "ema_slope_atr": round(float(slope), 3),
                "bandwidth_rank_pct": round(rank, 1), "atr_pct": round(float(atr_pct), 3),
                "fit_long": _TREND_FIT[regime][0], "fit_short": _TREND_FIT[regime][1],
                "suggested_sl_atr_mult": sl_mult, "suggested_tp_atr_mult": tp_mult,
                "suggested_rr": rr,
            },
            ready=True,
        )

    @staticmethod
    def suggested_sltp(state: RegimeState) -> tuple[float, float, float]:
        """Рекомендованные множители ATR для SL/TP и целевой RR по режиму."""
        if state.regime in ("STRONG_UPTREND", "STRONG_DOWNTREND"):
            return 1.4, 4.0, 2.4
        if state.regime in ("UPTREND", "DOWNTREND"):
            return 1.2, 3.0, 2.0
        if state.regime == "RANGE":
            return 1.0, 1.8, 1.4
        if state.regime == "LOW_VOLATILITY":
            return 0.9, 2.0, 1.6
        if state.regime == "HIGH_VOLATILITY":
            return 1.8, 3.5, 1.8
        return 1.2, 2.5, 1.8
