"""Модуль 3. Volume Analysis AI.

Объёмы, Volume Profile (POC/VA), дельта-объём и CVD (аппроксимация по телу
свечи или точная по тейкер-сделкам), аномальные объёмы, подтверждение пробоев.
"""

from __future__ import annotations

import numpy as np

from .base import AnalysisContext, BaseModule, ModuleResult


def kline_delta(close: np.ndarray, open_: np.ndarray, high: np.ndarray,
                low: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """Дельта-объём по свечам: доля объёма, отнесённая к покупателям,
    оценивается по позиции тела свечи в диапазоне (классическая аппроксимация)."""
    rng = np.maximum(high - low, 1e-12)
    body_pos = (close - open_) / rng          # -1..+1
    delta = volume * body_pos
    return np.clip(delta, -volume, volume)


class VolumeAnalysisModule(BaseModule):
    name = "volume"
    title = "Volume Analysis AI"
    description = "Объёмы, Volume Profile, CVD, аномалии, подтверждение пробоев"

    default_params = {
        "profile_bars": 200,          # окно Volume Profile
        "profile_bins": 24,
        "anomaly_z": 2.0,
        "cvd_slope_bars": 20,
        "obv_slope_bars": 20,
        "breakout_window": 20,
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        short = self._require_bars(ctx, minimum=80)
        if short:
            return short
        p = ctx.indicator_pack()
        i = ctx.n - 1
        close = ctx.last_close
        votes: list[tuple[str, float, float]] = []
        notes: list[str] = []

        # Аномальный объём
        v = ctx.volume
        win = min(100, max(20, ctx.n // 2))
        v_mean = float(np.nanmean(v[-win:-1])) if ctx.n > 2 else float("nan")
        v_std = float(np.nanstd(v[-win:-1])) if ctx.n > 2 else float("nan")
        z = (v[i] - v_mean) / v_std if v_std > 1e-12 else 0.0
        anomaly = z >= float(self.param("anomaly_z"))

        # CVD: точный по сделкам, если есть, иначе по свечам
        if ctx.trades:
            cvd = sum((t.size if t.side.lower() == "buy" else -t.size) for t in ctx.trades)
            source = "trades"
        else:
            delta = kline_delta(ctx.close, ctx.open_, ctx.high, ctx.low, v)
            bars = int(self.param("cvd_slope_bars"))
            cvd = float(np.nansum(delta[-bars:]))
            source = "kline_approx"
        votes.append(("cvd_slope", 1.0 if cvd > 0 else -1.0, 0.9))
        notes.append(f"CVD {('растёт' if cvd > 0 else 'падает')} ({source})")

        # OBV наклон
        obv = p["obv"]
        bars = int(self.param("obv_slope_bars"))
        if ctx.n > bars:
            obv_slope = obv[i] - obv[i - bars]
            price_slope = close - ctx.close[i - bars]
            if np.sign(obv_slope) == np.sign(price_slope):
                votes.append(("obv_confirms", 1.0 if price_slope > 0 else -1.0, 0.8))
                notes.append("OBV подтверждает цену")
            else:
                votes.append(("obv_divergence", -1.0 * np.sign(price_slope), 0.7))
                notes.append("дивергенция OBV и цены")

        # Volume Profile: POC и value area
        nb = int(self.param("profile_bars"))
        nb = min(nb, ctx.n)
        pb = min(ctx.n, nb)
        highs, lows, vols = ctx.high[-pb:], ctx.low[-pb:], v[-pb:]
        bins = int(self.param("profile_bins"))
        lo, hi = float(np.nanmin(lows)), float(np.nanmax(highs))
        if hi > lo:
            edges = np.linspace(lo, hi, bins + 1)
            bin_v = np.zeros(bins)
            for bi in range(bins):
                mask_lo = lows >= edges[bi]
                mask_hi = highs <= edges[bi + 1]
                inside = mask_lo & mask_hi
                rng = highs - lows
                overlap = np.where(inside, np.maximum(np.minimum(highs, edges[bi + 1]) - np.maximum(lows, edges[bi]), 0), 0) / np.maximum(rng, 1e-12)
                bin_v[bi] = float(np.nansum(vols * overlap))
            poc_idx = int(np.argmax(bin_v))
            poc = (edges[poc_idx] + edges[poc_idx + 1]) / 2
            total = bin_v.sum()
            va_lo, va_hi = None, None
            if total > 0:
                order = np.argsort(bin_v)[::-1]
                cum, acc = 0.0, 0.7 * total
                chosen = sorted(order[: max(1, int(bins * 0.7))])
                va_lo, va_hi = float(edges[chosen[0]]), float(edges[chosen[-1] + 1])
            if close > poc:
                votes.append(("price_above_poc", 0.8, 0.8))
                notes.append(f"цена выше POC {poc:.4g}")
            else:
                votes.append(("price_below_poc", -0.8, 0.8))
                notes.append(f"цена ниже POC {poc:.4g}")
        else:
            poc, va_lo, va_hi = None, None, None

        # Подтверждение пробоя объёмом
        w = int(self.param("breakout_window"))
        if ctx.n > w:
            hh = float(np.nanmax(ctx.high[-w:-1]))
            ll = float(np.nanmin(ctx.low[-w:-1]))
            if close > hh and z > 1.0:
                votes.append(("breakout_up_volume", 1.0, 1.1))
                notes.append("пробой максимума с высоким объёмом")
            elif close < ll and z > 1.0:
                votes.append(("breakout_down_volume", -1.0, 1.1))
                notes.append("пробой минимума с высоким объёмом")
            elif (close > hh or close < ll) and z < 0:
                notes.append("пробой без объёмного подтверждения")

        if anomaly:
            notes.append(f"аномальный объём (z={z:.1f})")

        total_w = sum(wt for _, _, wt in votes)
        net = sum(val * wt for _, val, wt in votes) / max(total_w, 1e-9)
        non_neutral = [val for _, val, _ in votes if val != 0]
        agreement = (sum(np.sign(val) == np.sign(net) for val in non_neutral) / max(len(non_neutral), 1)) if non_neutral else 0.0
        confidence = float(np.clip(0.5 * agreement + 0.5 * min(1.0, abs(net) * 2.0) + (0.1 if anomaly else 0), 0, 1))
        return ModuleResult(self.name, float(np.clip(net, -1, 1)), confidence,
                            "Объёмы: " + "; ".join(notes[:5]),
                            details={"volume_z": round(z, 2), "anomaly": anomaly, "poc": poc,
                                     "value_area": [va_lo, va_hi], "cvd": cvd, "cvd_source": source})
