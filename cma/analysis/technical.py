"""Модуль 1. Technical Analysis AI.

Совокупный голос по классическим индикаторам: тренд (EMA-стек, Ichimoku,
PSAR, VWAP), импульс (MACD, RSI, Stoch, CCI, MFI), волатильность/канал
(Bollinger), сила тренда (ADX/DI). Каждый индикатор даёт голос -1/0/+1
с собственным весом; итог нормируется. Перекупленность/перепроданность
интерпретируются контекстно (в сильном трендовом ADX — как продолжение,
в слабом — как откат).
"""

from __future__ import annotations

import numpy as np

from .base import AnalysisContext, BaseModule, ModuleResult


class TechnicalAnalysisModule(BaseModule):
    name = "technical"
    title = "Technical Analysis AI"
    description = "Тренд, импульс, перекупленность/перепроданность, точки входа по 14 индикаторам"

    default_params = {
        "adx_trend_threshold": 22.0,
        "overbought": 70.0,
        "oversold": 30.0,
        "trend_weight": 1.0,
        "momentum_weight": 1.0,
        "channel_weight": 0.6,
        "strength_weight": 0.8,
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        short = self._require_bars(ctx, minimum=210)
        if short:
            return short
        p = ctx.indicator_pack()
        i = ctx.n - 1
        close = ctx.last_close
        votes: list[tuple[str, float, float]] = []  # (индикатор, голос, вес)

        tw = float(self.param("trend_weight"))
        mw = float(self.param("momentum_weight"))
        cw = float(self.param("channel_weight"))
        sw = float(self.param("strength_weight"))

        # --- Тренд ---
        ema20, ema50, ema200 = p["ema20"][i], p["ema50"][i], p["ema200"][i]
        if not np.isnan(ema20) and not np.isnan(ema50):
            votes.append(("ema_stack", 1.0 if ema20 > ema50 else -1.0, tw))
        if not np.isnan(ema200):
            votes.append(("price_vs_ema200", 1.0 if close > ema200 else -1.0, tw))
        ich = p["ichimoku"]
        span_a, span_b = ich["span_a"][i], ich["span_b"][i]
        if not np.isnan(span_a) and not np.isnan(span_b):
            top, bot = max(span_a, span_b), min(span_a, span_b)
            if close > top:
                votes.append(("ichimoku_cloud", 1.0, tw))
            elif close < bot:
                votes.append(("ichimoku_cloud", -1.0, tw))
            else:
                votes.append(("ichimoku_cloud", 0.0, tw))
        tk, kj = ich["tenkan"][i], ich["kijun"][i]
        if not np.isnan(tk) and not np.isnan(kj):
            votes.append(("tenkan_kijun", 1.0 if tk > kj else -1.0, mw))
        psar_trend = p["psar"]["trend"][i]
        if psar_trend != 0:
            votes.append(("psar", float(psar_trend), tw * 0.7))
        vwap = p["vwap"][i]
        if not np.isnan(vwap):
            votes.append(("price_vs_vwap", 1.0 if close > vwap else -1.0, tw * 0.6))

        # --- Импульс ---
        macd = p["macd"]
        if not np.isnan(macd["macd"][i]) and not np.isnan(macd["signal"][i]):
            m = macd["macd"][i]
            v = 0.0
            if m > macd["signal"][i]:
                v = 1.0 if m > 0 else 0.6   # бычий кросс сильнее выше нуля
            elif m < macd["signal"][i]:
                v = -1.0 if m < 0 else -0.6
            votes.append(("macd", v, mw))
        rsi = p["rsi14"][i]
        if not np.isnan(rsi):
            adx_val = p["adx"]["adx"][i]
            strong = not np.isnan(adx_val) and adx_val > float(self.param("adx_trend_threshold"))
            if strong:
                # в сильном тренде перекупленность не разворот, а подтверждение
                votes.append(("rsi", 1.0 if rsi > 50 else -1.0, mw))
            else:
                if rsi > float(self.param("overbought")):
                    votes.append(("rsi", -0.6, mw * 0.8))
                elif rsi < float(self.param("oversold")):
                    votes.append(("rsi", 0.6, mw * 0.8))
                else:
                    votes.append(("rsi", 1.0 if rsi > 50 else -1.0, mw * 0.5))
        st = p["stoch"]
        k, d = st["k"][i], st["d"][i]
        if not np.isnan(k) and not np.isnan(d):
            if k > 80:
                votes.append(("stoch", -0.5, mw * 0.6))
            elif k < 20:
                votes.append(("stoch", 0.5, mw * 0.6))
            else:
                votes.append(("stoch", 1.0 if k > d else -1.0, mw * 0.6))
        cci = p["cci20"][i]
        if not np.isnan(cci):
            if cci > 100:
                votes.append(("cci", -0.4, mw * 0.4))
            elif cci < -100:
                votes.append(("cci", 0.4, mw * 0.4))
            else:
                votes.append(("cci", 1.0 if cci > 0 else -1.0, mw * 0.4))
        mfi = p["mfi14"][i]
        if not np.isnan(mfi):
            votes.append(("mfi", 1.0 if mfi > 50 else -1.0, mw * 0.5))

        # --- Канал/волатильность ---
        bb = p["bb"]
        pct_b = bb["pct_b"][i]
        if not np.isnan(pct_b):
            if pct_b > 1.0:
                votes.append(("bollinger", -0.5, cw))   # за верхней границей
            elif pct_b < 0.0:
                votes.append(("bollinger", 0.5, cw))    # под нижней
            elif pct_b > 0.8:
                votes.append(("bollinger", 0.3, cw * 0.5))
            elif pct_b < 0.2:
                votes.append(("bollinger", -0.3, cw * 0.5))

        # --- Сила тренда ---
        adx_v = p["adx"]
        plus, minus, adx_val = adx_v["plus_di"][i], adx_v["minus_di"][i], adx_v["adx"][i]
        if not np.isnan(adx_val) and not np.isnan(plus) and not np.isnan(minus):
            if adx_val > float(self.param("adx_trend_threshold")):
                votes.append(("adx_direction", 1.0 if plus > minus else -1.0, sw))
            else:
                votes.append(("adx_direction", 0.0, sw * 0.3))

        if not votes:
            return ModuleResult(self.name, 0.0, 0.0, "Нет данных индикаторов", ready=False)

        total_w = sum(w for _, _, w in votes)
        net = sum(v * w for _, v, w in votes) / max(total_w, 1e-9)
        non_neutral = [v for _, v, _ in votes if v != 0]
        agreement = (sum(np.sign(v) == np.sign(net) for v in non_neutral) / max(len(non_neutral), 1)) if non_neutral else 0.0
        confidence = float(np.clip(0.5 * agreement + 0.5 * min(1.0, abs(net) * 2.0), 0, 1))

        bullish = [k for k, v, _ in votes if v > 0.2]
        bearish = [k for k, v, _ in votes if v < -0.2]
        summary = (
            f"Голос {net:+.2f}; бычьи: {', '.join(bullish) or '—'}; "
            f"медвежьи: {', '.join(bearish) or '—'}"
        )
        return ModuleResult(
            self.name, float(np.clip(net, -1, 1)), confidence, summary,
            details={"votes": {k: v for k, v, _ in votes}, "rsi": float(rsi) if not np.isnan(rsi) else None,
                     "adx": float(adx_val) if not np.isnan(adx_val) else None},
        )
