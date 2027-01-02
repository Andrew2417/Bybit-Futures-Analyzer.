"""Screener торговых инструментов (раздел 8 ТЗ).

Автоматическое получение доступных контрактов Bybit USDT Perpetual, отсечение
неликвидных пар, рейтинг перспективных инструментов (обороты, импульс, экстремумы
funding). Используется в режиме сканирования top_volume и в разделе «Обзор рынка».
"""

from __future__ import annotations

import math
import time

import numpy as np

from ..logging_setup import get_logger
from .data_engine import MarketDataEngine

log = get_logger("market.screener")


class InstrumentScreener:
    def __init__(self, engine: MarketDataEngine) -> None:
        self.engine = engine

    async def screen(self, min_turnover_24h: float = 20_000_000.0,
                     top_n: int = 15) -> list[dict]:
        """Рейтинг инструментов: ликвидность + импульс + информативность funding.

        Возвращает список словарей: symbol, price, change_24h, turnover, funding,
        score, reasons. Score 0..100 — субъективный рейтинг ликвидности/активности,
        НЕ вероятность прибыли.
        """
        tickers = await self.engine.get_tickers()
        if not tickers:
            return []

        liquid = [t for t in tickers if t.turnover_24h == t.turnover_24h
                  and t.turnover_24h >= min_turnover_24h and t.last_price == t.last_price]
        if not liquid:
            liquid = sorted([t for t in tickers if t.turnover_24h == t.turnover_24h],
                            key=lambda t: t.turnover_24h, reverse=True)[:top_n]

        turnover_max = max(t.turnover_24h for t in liquid) or 1.0
        results = []
        for t in liquid:
            momentum = abs(t.price_24h_change_pct) if t.price_24h_change_pct == t.price_24h_change_pct else 0.0
            liq_score = math.log10(max(t.turnover_24h, 10)) / math.log10(max(turnover_max, 10))
            fund = t.funding_rate if t.funding_rate == t.funding_rate else 0.0
            fund_extremity = min(abs(fund) / 0.0008, 1.0)
            score = 100 * (0.4 * liq_score + 0.4 * min(momentum / 8.0, 1.0) + 0.2 * fund_extremity)
            reasons = []
            if momentum > 4:
                reasons.append(f"импульс {t.price_24h_change_pct:+.1f}% за 24ч")
            if abs(fund) > 0.0005:
                reasons.append(f"экстремальный funding {fund:.4%}")
            if t.turnover_24h > 5e8:
                reasons.append("высокий оборот")
            results.append({
                "symbol": t.symbol, "price": t.last_price,
                "change_24h_pct": round(t.price_24h_change_pct, 2) if t.price_24h_change_pct == t.price_24h_change_pct else None,
                "turnover_24h": t.turnover_24h,
                "funding_rate": t.funding_rate,
                "open_interest": t.open_interest,
                "score": round(score, 1),
                "reasons": reasons,
            })
        results.sort(key=lambda r: -r["score"])
        return results[:top_n]

    async def top_symbols(self, scan_top_n: int = 10,
                          min_turnover: float = 20_000_000.0) -> list[str]:
        """Символы для сканирования в режиме top_volume."""
        ranked = await self.screen(min_turnover, top_n=scan_top_n)
        return [r["symbol"] for r in ranked]
