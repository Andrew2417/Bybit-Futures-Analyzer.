"""Модуль 5. Futures Market AI.

Open Interest и его динамика, Funding Rate, Long/Short Ratio, ликвидации,
позиционирование участников. Классическая матрица «цена × OI» и контрарианские
оценки перегрева.

Модуль требует live-статистику фьючерсного рынка; при её отсутствии честно
возвращает ready=False (не влияет на голосование).
"""

from __future__ import annotations

import numpy as np

from .base import AnalysisContext, BaseModule, ModuleResult


class FuturesMarketModule(BaseModule):
    name = "futures"
    title = "Futures Market AI"
    description = "OI, Funding, Long/Short Ratio, ликвидации, позиционирование"

    default_params = {
        "funding_extreme": 0.0004,     # |funding| за 8ч, считающийся перегревом
        "lsr_extreme_high": 2.0,
        "lsr_extreme_low": 0.6,
        "oi_change_significant_pct": 0.5,  # % за час — значимое изменение OI
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        f = ctx.futures
        if f is None:
            return ModuleResult(self.name, 0.0, 0.0, "Фьючерсная статистика недоступна", ready=False)
        votes: list[tuple[str, float, float]] = []
        notes: list[str] = []
        details: dict[str, object] = {}

        # Матрица цена × OI (за последний час)
        price_chg = (ctx.close[-1] - ctx.close[-2]) / max(ctx.close[-2], 1e-12) if ctx.n >= 2 else 0.0
        oi_chg = f.oi_change_pct_1h
        if not np.isnan(oi_chg) and abs(oi_chg) > float(self.param("oi_change_significant_pct")):
            if price_chg > 0 and oi_chg > 0:
                votes.append(("price_up_oi_up", 0.7, 1.0)); notes.append("рост цены с ростом OI — новые лонги")
            elif price_chg < 0 and oi_chg > 0:
                votes.append(("price_dn_oi_up", -0.7, 1.0)); notes.append("падение цены с ростом OI — новые шорты")
            elif price_chg > 0 and oi_chg < 0:
                votes.append(("price_up_oi_dn", -0.4, 0.7)); notes.append("рост цены при падении OI — закрытие шортов, слабый импульс")
            elif price_chg < 0 and oi_chg < 0:
                votes.append(("price_dn_oi_dn", 0.4, 0.7)); notes.append("падение цены при падении OI — закрытие лонгов, возможное дно")
            details["oi_change_1h_pct"] = round(oi_chg, 3)
            details["oi_change_24h_pct"] = round(f.oi_change_pct_24h, 3) if not np.isnan(f.oi_change_pct_24h) else None

        # Funding Rate
        fr = f.funding_rate
        if not np.isnan(fr):
            details["funding_rate"] = fr
            extreme = float(self.param("funding_extreme"))
            if fr > extreme:
                votes.append(("funding_extreme_long", -0.7, 0.9)); notes.append(f"высокий funding {fr:.4%} — лонги перегреты")
            elif fr < -extreme:
                votes.append(("funding_extreme_short", 0.7, 0.9)); notes.append(f"отрицательный funding {fr:.4%} — шорты платят")
            else:
                votes.append(("funding_neutral", 0.0, 0.3))
        else:
            notes.append("funding неизвестен")

        # Long/Short Ratio (контрарианский при экстремумах)
        lsr = f.long_short_ratio
        if not np.isnan(lsr):
            details["long_short_ratio"] = round(lsr, 2)
            hi = float(self.param("lsr_extreme_high"))
            lo = float(self.param("lsr_extreme_low"))
            if lsr > hi:
                votes.append(("lsr_crowded_longs", -0.6, 0.8)); notes.append(f"LSR {lsr:.1f} — толпа в лонгах")
            elif lsr < lo:
                votes.append(("lsr_crowded_shorts", 0.6, 0.8)); notes.append(f"LSR {lsr:.1f} — толпа в шортах")

        # Ликвидации (краткосрочное давление)
        liq_l, liq_s = f.long_liquidations_24h, f.short_liquidations_24h
        if liq_l + liq_s > 0:
            details["liquidations_24h"] = {"long": liq_l, "short": liq_s}
            if liq_l > 3 * liq_s and liq_l > 0:
                votes.append(("long_liquidations", -0.5, 0.6)); notes.append("массовые ликвидации лонгов")
            elif liq_s > 3 * liq_l and liq_s > 0:
                votes.append(("short_liquidations", 0.5, 0.6)); notes.append("массовые ликвидации шортов")

        # Basis перп/спот
        if not np.isnan(f.basis_pct):
            details["basis_pct"] = round(f.basis_pct, 3)
            if f.basis_pct > 0.3:
                votes.append(("basis_premium", -0.3, 0.4)); notes.append(f"премия перпа {f.basis_pct:.2f}%")
            elif f.basis_pct < -0.3:
                votes.append(("basis_discount", 0.3, 0.4)); notes.append(f"дисконт перпа {f.basis_pct:.2f}%")

        if not votes:
            return ModuleResult(self.name, 0.0, 0.1, "Фьючерсные метрики нейтральны", ready=True,
                                details=details)

        total_w = sum(wt for _, _, wt in votes)
        net = sum(val * wt for _, val, wt in votes) / max(total_w, 1e-9)
        non_neutral = [val for _, val, _ in votes if val != 0]
        agreement = (sum(np.sign(val) == np.sign(net) for val in non_neutral) / max(len(non_neutral), 1)) if non_neutral else 0.0
        confidence = float(np.clip(0.55 * agreement + 0.45 * min(1.0, abs(net) * 2.0), 0, 1))
        return ModuleResult(self.name, float(np.clip(net, -1, 1)), confidence,
                            "Фьючерсы: " + "; ".join(notes[:5]), details=details)
