"""Модуль 6. Volatility AI.

Историческая волатильность, ATR, расширение/сжатие диапазона, волатильностные
импульсы, squeeze-детекция. Модуль даёт направленный голос только при
волатильностных импульсах/пробоях сжатия; в остальном — модификатор
уверенности и риск-метрики (передаются в ensemble в details).
"""

from __future__ import annotations

import numpy as np

from .base import AnalysisContext, BaseModule, ModuleResult


class VolatilityModule(BaseModule):
    name = "volatility"
    title = "Volatility AI"
    description = "HV/ATR, расширение и сжатие волатильности, squeeze, импульсы"

    default_params = {
        "hv_window": 24,
        "atr_baseline_window": 100,
        "expansion_threshold": 1.4,     # ATR / baseline
        "squeeze_percentile": 20.0,     # percentile BB bandwidth
        "bb_bandwidth_window": 120,
        "impulse_range_mult": 1.5,
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        short = self._require_bars(ctx, minimum=140)
        if short:
            return short
        p = ctx.indicator_pack()
        i = ctx.n - 1
        details: dict = {}
        votes: list[tuple[str, float, float]] = []
        notes: list[str] = []

        atr_arr = p["atr14"]
        atr_now = atr_arr[i]
        if np.isnan(atr_now):
            return ModuleResult(self.name, 0.0, 0.0, "ATR недоступен", ready=False)

        bw_window = int(self.param("atr_baseline_window"))
        atr_base = float(np.nanmedian(atr_arr[-bw_window:]))
        expansion = atr_now / max(atr_base, 1e-12)
        details["atr_expansion_ratio"] = round(float(expansion), 2)
        details["atr_pct"] = round(float(atr_now / ctx.last_close * 100), 3)

        # Историческая волатильность (std лог-доходностей, %)
        w = int(self.param("hv_window"))
        rets = np.diff(np.log(ctx.close[-(w + 1):]))
        hv = float(np.nanstd(rets) * 100) if rets.size > 5 else float("nan")
        details["hv_pct"] = round(hv, 3) if not np.isnan(hv) else None

        # Расширение / сжатие
        if expansion >= float(self.param("expansion_threshold")):
            notes.append(f"расширение волатильности x{expansion:.1f}")
            vol_expansion = True
        elif expansion < 0.75:
            notes.append(f"сжатие волатильности x{expansion:.1f}")
            vol_expansion = False
        else:
            vol_expansion = False

        # BB bandwidth percentile (squeeze)
        bb = p["bb"]
        bw = bb["bandwidth"]
        win = min(int(self.param("bb_bandwidth_window")), ctx.n)
        bw_hist = bw[-win:]
        valid = bw_hist[~np.isnan(bw_hist)]
        squeeze = False
        if valid.size > 30:
            pct = float(np.percentile(valid, np.linspace(0, 100, valid.size)))  # placeholder (не используется)
            rank = float(np.searchsorted(np.sort(valid), bw[i]) / valid.size * 100)
            details["bb_bandwidth_rank_pct"] = round(rank, 1)
            if rank < float(self.param("squeeze_percentile")):
                squeeze = True
                notes.append("Bollinger squeeze — сжатие перед импульсом")

        # Squeeze + направленный бар => пробой сжатия
        rng = ctx.high[i] - ctx.low[i]
        body = ctx.close[i] - ctx.open_[i]
        if squeeze and rng > float(self.param("impulse_range_mult")) * atr_base and abs(body) > 0.5 * rng:
            d = 1.0 if body > 0 else -1.0
            votes.append(("squeeze_breakout", d, 1.2))
            notes.append("пробой сжатия " + ("вверх" if d > 0 else "вниз"))

        # Волатильностный импульс: сильный бар на расширении
        elif vol_expansion and rng > float(self.param("impulse_range_mult")) * atr_base and abs(body) > 0.55 * rng:
            d = 1.0 if body > 0 else -1.0
            votes.append(("vol_impulse", d, 0.9))
            notes.append("импульс на расширении волатильности " + ("вверх" if d > 0 else "вниз"))

        # Серия расширяющихся диапазонов в одну сторону
        if ctx.n >= 4 and vol_expansion:
            dirs = np.sign(ctx.close[-3:] - ctx.open_[-3:])
            if len(set(dirs)) == 1 and dirs[0] != 0:
                votes.append(("expansion_trend", float(dirs[0]), 0.5))
                notes.append("расширяющиеся бары в одну сторону")

        details["vol_expansion"] = vol_expansion
        details["squeeze"] = squeeze

        if not votes:
            return ModuleResult(self.name, 0.0, 0.15,
                                "Волатильность без направленного сигнала; " + "; ".join(notes) if notes else "Волатильность стабильна",
                                ready=True, details=details)

        total_w = sum(wt for _, _, wt in votes)
        net = sum(val * wt for _, val, wt in votes) / max(total_w, 1e-9)
        confidence = float(np.clip(0.4 * min(1.0, abs(net) * 1.5) + 0.3 * float(expansion), 0, 0.9))
        return ModuleResult(self.name, float(np.clip(net, -1, 1)), confidence,
                            "Волатильность: " + "; ".join(notes[:4]), details=details)
