"""Модуль 2. Price Action AI.

Структура рынка по свингам (HH/HL/LH/LL), BOS/CHoCH, уровни поддержки/
сопротивления, свечные модели, ложные пробои, импульсные движения.
"""

from __future__ import annotations

import numpy as np

from ..indicators import detect_false_breakout, impulse_bars, market_structure, support_resistance
from .base import AnalysisContext, BaseModule, ModuleResult


def _candle_patterns(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray,
                     atr_arr: np.ndarray, lookback: int = 3) -> list[dict]:
    """Распознавание базовых свечных моделей на последних закрытых барах."""
    out: list[dict] = []
    n = c.size
    for i in range(max(1, n - lookback), n):
        a = atr_arr[i] if i < atr_arr.size and not np.isnan(atr_arr[i]) else np.nan
        if np.isnan(a) or a <= 0:
            continue
        body = c[i] - o[i]
        rng = h[i] - l[i]
        if rng < 1e-12:
            continue
        upper_wick = h[i] - max(c[i], o[i])
        lower_wick = min(c[i], o[i]) - l[i]
        body_abs = abs(body)
        prev_body = c[i - 1] - o[i - 1]
        if body_abs / rng > 0.65 and rng > 1.2 * a:
            out.append({"bar": i, "pattern": "bullish_marubozu" if body > 0 else "bearish_marubozu", "dir": "up" if body > 0 else "down"})
        if prev_body < 0 and body > 0 and c[i] > o[i - 1] and o[i] < c[i - 1] and body_abs > abs(prev_body) * 1.1:
            out.append({"bar": i, "pattern": "bullish_engulfing", "dir": "up"})
        if prev_body > 0 and body < 0 and c[i] < o[i - 1] and o[i] > c[i - 1] and body_abs > abs(prev_body) * 1.1:
            out.append({"bar": i, "pattern": "bearish_engulfing", "dir": "down"})
        if lower_wick > 2 * body_abs and upper_wick < body_abs and rng > 0.8 * a:
            out.append({"bar": i, "pattern": "hammer", "dir": "up"})
        if upper_wick > 2 * body_abs and lower_wick < body_abs and rng > 0.8 * a:
            out.append({"bar": i, "pattern": "shooting_star", "dir": "down"})
        if body_abs / rng < 0.1:
            out.append({"bar": i, "pattern": "doji", "dir": "none"})
    return out


class PriceActionModule(BaseModule):
    name = "price_action"
    title = "Price Action AI"
    description = "Структура рынка, BOS/CHoCH, S/R, свечные модели, ложные пробои"

    default_params = {
        "swing_left": 3, "swing_right": 3,
        "sr_tol_atr": 0.6, "near_level_atr": 0.5,
        "false_break_wick_atr": 0.5,
        "event_freshness_bars": 20,   # учитываются события BOS/CHoCH моложе N баров
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        short = self._require_bars(ctx, minimum=120)
        if short:
            return short
        p = ctx.indicator_pack()
        atr_arr = p["atr14"]
        i = ctx.n - 1
        close = ctx.last_close
        sl = int(self.param("swing_left"))
        sr = int(self.param("swing_right"))

        votes: list[tuple[str, float, float]] = []
        notes: list[str] = []

        # Структура рынка по свингам
        ms = market_structure(ctx.close, ctx.high, ctx.low, sl, sr)
        if ms["trend"] == 1:
            votes.append(("structure_trend", 1.0, 1.2))
            notes.append("тренд вверх по свингам (HH/HL)")
        elif ms["trend"] == -1:
            votes.append(("structure_trend", -1.0, 1.2))
            notes.append("тренд вниз по свингам (LH/LL)")

        # Свежие BOS / CHoCH
        fresh = int(self.param("event_freshness_bars"))
        for ev in reversed(ms["events"]):
            age = i - ev["bar"]
            if age > fresh:
                break
            decay = 1.0 - age / (fresh + 1)
            w = 1.0 * decay
            d = 1.0 if ev["direction"] == "up" else -1.0
            votes.append((f'{ev["type"].lower()}_{ev["direction"]}', d, w))
            notes.append(f'{ev["type"]} {ev["direction"]} {age} баров назад')

        # Уровни S/R и позиция цены
        levels = support_resistance(ctx.high, ctx.low, atr_arr, float(self.param("sr_tol_atr")))
        near_atr = float(self.param("near_level_atr")) * (atr_arr[i] if not np.isnan(atr_arr[i]) else 1.0)
        nearest_res = [lv for lv in levels if lv["price"] > close + near_atr]
        nearest_sup = [lv for lv in levels if lv["price"] < close - near_atr]
        at_res = any(abs(lv["price"] - close) <= near_atr for lv in levels if lv["price"] > close)
        at_sup = any(abs(lv["price"] - close) <= near_atr for lv in levels if lv["price"] < close)
        if at_res:
            votes.append(("at_resistance", -0.6, 0.8))
            notes.append("цена у сопротивления")
        elif at_sup:
            votes.append(("at_support", 0.6, 0.8))
            notes.append("цена у поддержки")
        if nearest_res and ms["trend"] == 1 and (ctx.high[i] > nearest_res[0]["price"]):
            votes.append(("resistance_breakout", 0.5, 0.7))
            notes.append("пробой сопротивления в тренде вверх")

        # Ложные пробои
        fb = detect_false_breakout(ctx.high, ctx.low, ctx.close, levels, atr_arr,
                                   float(self.param("false_break_wick_atr")))
        for f in fb[-3:]:
            d = 1.0 if f["direction"] == "up" else -1.0
            votes.append(("false_breakout", d, 1.0))
            notes.append(f'ложный пробой уровня {f["level"]} → откат')

        # Свечные модели
        patterns = _candle_patterns(ctx.open_, ctx.high, ctx.low, ctx.close, atr_arr)
        for pt in patterns[-3:]:
            if pt["dir"] == "up":
                votes.append((pt["pattern"], 0.7, 0.5))
            elif pt["dir"] == "down":
                votes.append((pt["pattern"], -0.7, 0.5))
        if patterns:
            notes.append(f"модели: {', '.join(p_['pattern'] for p_ in patterns[-2:])}")

        # Импульсные бары
        impulses = impulse_bars(ctx.open_, ctx.high, ctx.low, ctx.close, atr_arr)
        for imp in impulses[-2:]:
            if i - imp["bar"] <= 5:
                d = 1.0 if imp["direction"] == "up" else -1.0
                votes.append(("impulse", d, 0.7))

        if not votes:
            return ModuleResult(self.name, 0.0, 0.2, "Явных структурных признаков нет", ready=True,
                                details={"levels": levels[:4]})

        total_w = sum(w for _, _, w in votes)
        net = sum(v * w for _, v, w in votes) / max(total_w, 1e-9)
        non_neutral = [v for _, v, _ in votes if v != 0]
        agreement = (sum(np.sign(v) == np.sign(net) for v in non_neutral) / max(len(non_neutral), 1)) if non_neutral else 0.0
        confidence = float(np.clip(0.55 * agreement + 0.45 * min(1.0, abs(net) * 2.0), 0, 1))
        return ModuleResult(self.name, float(np.clip(net, -1, 1)), confidence,
                            "Price Action: " + "; ".join(notes[:5]),
                            details={"levels": levels[:5], "patterns": patterns[-3:]})
