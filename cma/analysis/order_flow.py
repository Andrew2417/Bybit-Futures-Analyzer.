"""Модуль 4. Order Flow AI.

Стакан заявок и дисбаланс Bid/Ask, крупные заявки, агрессивные покупки/
продажи (тейкер-сделки), CVD по сделкам, оценка ликвидности.

Данные стакана/сделок доступны только в live-режимах. В бэктесте модуль
работает в честном режиме аппроксимации по свечам (тейк-правило) и явно
помечает это в details.source — никаких выдуманных стаканов.
"""

from __future__ import annotations

import numpy as np

from ..market.types import OrderbookSnapshot
from .base import AnalysisContext, BaseModule, ModuleResult


class OrderFlowModule(BaseModule):
    name = "order_flow"
    title = "Order Flow AI"
    description = "Стакан, дисбаланс Bid/Ask, агрессия тейкеров, крупные заявки"

    default_params = {
        "book_depth_levels": 25,
        "imbalance_threshold": 0.25,
        "large_trade_percentile": 97.0,
        "taker_ratio_window": 200,   # сделок
    }

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:
        votes: list[tuple[str, float, float]] = []
        notes: list[str] = []
        details: dict = {}

        book = ctx.orderbook
        trades = ctx.trades

        # ---- Стакан ----
        if book is not None and book.bids and book.asks:
            depth = int(self.param("book_depth_levels"))
            bids = book.bids[:depth]
            asks = book.asks[:depth]
            bid_vol = float(sum(x[1] for x in bids))
            ask_vol = float(sum(x[1] for x in asks))
            imb = (bid_vol - ask_vol) / max(bid_vol + ask_vol, 1e-12)
            details["book_imbalance"] = round(imb, 3)
            details["bid_volume"] = bid_vol
            details["ask_volume"] = ask_vol
            thr = float(self.param("imbalance_threshold"))
            if imb > thr:
                votes.append(("bid_imbalance", min(1.0, imb / 0.5), 1.0))
                notes.append(f"перевес покупателей в стакане ({imb:+.0%})")
            elif imb < -thr:
                votes.append(("ask_imbalance", max(-1.0, imb / 0.5), 1.0))
                notes.append(f"перевес продавцов в стакане ({imb:+.0%})")
            # крупные заявки (выше медианы уровня в разы)
            all_sizes = [x[1] for x in book.bids[:50]] + [x[1] for x in book.asks[:50]]
            med = float(np.median(all_sizes)) if all_sizes else 0.0
            big_bids = sum(x[1] for x in bids if x[1] > 5 * med and med > 0)
            big_asks = sum(x[1] for x in asks if x[1] > 5 * med and med > 0)
            if big_bids > 2 * big_asks and big_bids > 0:
                votes.append(("large_bids", 0.5, 0.6))
                notes.append("крупные биды")
            elif big_asks > 2 * big_bids and big_asks > 0:
                votes.append(("large_asks", -0.5, 0.6))
                notes.append("крупные аски")
            details["spread_bps"] = round((book.best_ask() - book.best_bid()) / max(book.mid(), 1e-12) * 1e4, 1)

        # ---- Сделки (агрессия) ----
        if trades:
            window = int(self.param("taker_ratio_window"))
            recent = trades[-window:]
            buy_v = sum(t.size for t in recent if t.side.lower() == "buy")
            sell_v = sum(t.size for t in recent if t.side.lower() == "sell")
            total = buy_v + sell_v
            if total > 0:
                ratio = buy_v / total  # 0..1
                details["taker_buy_ratio"] = round(ratio, 3)
                if ratio > 0.58:
                    votes.append(("taker_aggression", 1.0, 0.9))
                    notes.append(f"агрессивные покупки ({ratio:.0%})")
                elif ratio < 0.42:
                    votes.append(("taker_aggression", -1.0, 0.9))
                    notes.append(f"агрессивные продажи ({1 - ratio:.0%})")
            sizes = np.array([t.size for t in recent], float)
            if sizes.size >= 30:
                p_q = float(np.percentile(sizes, float(self.param("large_trade_percentile"))))
                big_buy = sum(t.size for t in recent if t.size >= p_q and t.side.lower() == "buy")
                big_sell = sum(t.size for t in recent if t.size >= p_q and t.side.lower() == "sell")
                if big_buy > big_sell * 1.5 and big_buy > 0:
                    votes.append(("large_trades", 0.7, 0.7))
                    notes.append("крупные покупки тейкерами")
                elif big_sell > big_buy * 1.5 and big_sell > 0:
                    votes.append(("large_trades", -0.7, 0.7))
                    notes.append("крупные продажи тейкерами")
            details["trades_analyzed"] = len(recent)
            details["source"] = "live_trades+orderbook" if book else "live_trades"

        # ---- Fallback по свечам (бэктест/нет live-данных) ----
        if not votes:
            if ctx.n < 50:
                return ModuleResult(self.name, 0.0, 0.0, "Нет стакана/сделок и недостаточно свечей", ready=False)
            rng = np.maximum(ctx.high - ctx.low, 1e-12)
            body_frac = (ctx.close - ctx.open_) / rng  # -1..1
            buy_proxy = ctx.volume * np.clip((1 + body_frac) / 2, 0, 1)
            sell_proxy = ctx.volume - buy_proxy
            look = min(30, ctx.n - 1)
            ratio = float(np.nansum(buy_proxy[-look:]) / max(float(np.nansum(ctx.volume[-look:])), 1e-12))
            details["taker_buy_ratio"] = round(ratio, 3)
            details["source"] = "kline_approximation"
            if ratio > 0.55:
                votes.append(("kline_aggression", 0.8, 0.5))
                notes.append(f"аппроксимация агрессии по свечам: покупатели {ratio:.0%}")
            elif ratio < 0.45:
                votes.append(("kline_aggression", -0.8, 0.5))
                notes.append(f"аппроксимация агрессии по свечам: продавцы {1 - ratio:.0%}")
            else:
                return ModuleResult(self.name, 0.0, 0.15, "Агрессия тейкеров нейтральна (аппроксимация по свечам)",
                                    ready=True, details=details)

        total_w = sum(wt for _, _, wt in votes)
        net = sum(val * wt for _, val, wt in votes) / max(total_w, 1e-9)
        non_neutral = [val for _, val, _ in votes if val != 0]
        agreement = (sum(np.sign(val) == np.sign(net) for val in non_neutral) / max(len(non_neutral), 1)) if non_neutral else 0.0
        confidence = float(np.clip(0.6 * agreement + 0.4 * min(1.0, abs(net) * 2.0), 0, 1))
        return ModuleResult(self.name, float(np.clip(net, -1, 1)), confidence,
                            "Order Flow: " + "; ".join(notes[:5]), details=details)
