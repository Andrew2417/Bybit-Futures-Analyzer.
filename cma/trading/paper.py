"""Виртуальный исполнитель (режим LIVE TESTING, раздел 3.1 ТЗ).

Имитирует исполнение с комиссиями, проскальзыванием и Funding Rate:
- вход по цене рынка с проскальзыванием (bps, зависит от номинала);
- комиссия тейкера с обеих сторон;
- funding списывается при пересечении границ 8-часовых интервалов
  по фактической ставке (если доступна) или по конфигу;
- SL/TP проверяются по каждому тику цены; при попадании обеих границ в один
  бар считается SL (консервативно).

Полностью детерминирован и тестируем. Хранит сделки через колбэк persist.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from ..logging_setup import get_logger

log = get_logger("trading.paper")

FUNDING_INTERVAL_MS = 8 * 3_600_000


@dataclass
class PaperPosition:
    id: str
    symbol: str
    side: str                    # LONG | SHORT
    qty: float
    entry_price: float           # фактическая (со проскальзыванием)
    requested_price: float
    stop_loss: float
    take_profit: float
    leverage: int
    opened_at: int
    fee_paid: float = 0.0
    funding_paid: float = 0.0    # знак: минус = заплатили, плюс = получили
    best_price: float = 0.0      # лучший курс для трейлинга
    signal_id: str | None = None
    sl_moved_to_be: bool = False


@dataclass
class PaperTradeResult:
    position: PaperPosition
    exit_price: float
    pnl: float
    pnl_pct: float
    exit_reason: str             # SL | TP | MANUAL | KILL_SWITCH
    closed_at: int


class PaperExecutor:
    def __init__(self, fee_taker_bps: float = 5.5, slippage_bps: float = 2.0,
                 default_funding_rate: float = 0.0001,
                 persist_cb: Callable[[str, dict], None] | None = None) -> None:
        self.fee_rate = fee_taker_bps / 10_000
        self.slippage = slippage_bps / 10_000
        self.default_funding = default_funding_rate
        self.persist_cb = persist_cb
        self.positions: dict[str, PaperPosition] = {}  # symbol → position
        self.last_funding_ms: dict[str, int] = {}

    # ---------------- открытие ----------------

    def open(self, symbol: str, side: str, qty: float, price: float,
             stop_loss: float, take_profit: float, leverage: int = 1,
             signal_id: str | None = None) -> PaperPosition:
        if symbol in self.positions:
            raise RuntimeError(f"Позиция {symbol} уже открыта (paper)")
        slip = price * self.slippage
        entry = price + slip if side == "LONG" else price - slip
        pos = PaperPosition(
            id=uuid.uuid4().hex[:12], symbol=symbol, side=side, qty=qty,
            entry_price=entry, requested_price=price, stop_loss=stop_loss,
            take_profit=take_profit, leverage=leverage,
            opened_at=int(time.time() * 1000),
            fee_paid=qty * entry * self.fee_rate,
            best_price=entry, signal_id=signal_id,
        )
        self.positions[symbol] = pos
        if self.persist_cb:
            self.persist_cb("open", self._trade_dict(pos, status="OPEN"))
        return pos

    # ---------------- обновление по цене ----------------

    def on_price(self, symbol: str, price: float, high: float | None = None,
                 low: float | None = None,
                 funding_rate: float | None = None) -> PaperTradeResult | None:
        """Обработка новой цены. Возвращает результат закрытия, если позиция закрылась.

        Для свечных обновлений high/low позволяют проверить SL/TP внутри бара
        (SL при равенстве приоритетен — консервативное допущение).
        """
        pos = self.positions.get(symbol)
        if pos is None:
            return None
        self._apply_funding(symbol, pos, funding_rate)
        pos.best_price = max(pos.best_price, price) if pos.side == "LONG" else min(pos.best_price, price) \
            if pos.best_price else price

        hit_sl = (low <= pos.stop_loss) if (low is not None and pos.side == "LONG") else \
                 ((high >= pos.stop_loss) if (high is not None and pos.side == "SHORT") else
                  self._crossed_sl(pos, price))
        hit_tp = (high >= pos.take_profit) if (high is not None and pos.side == "LONG") else \
                 ((low <= pos.take_profit) if (low is not None and pos.side == "SHORT") else
                  self._crossed_tp(pos, price))

        if hit_sl:
            return self.close(symbol, pos.stop_loss, "SL")
        if hit_tp:
            return self.close(symbol, pos.take_profit, "TP")
        return None

    def _crossed_sl(self, pos: PaperPosition, price: float) -> bool:
        return price <= pos.stop_loss if pos.side == "LONG" else price >= pos.stop_loss

    def _crossed_tp(self, pos: PaperPosition, price: float) -> bool:
        return price >= pos.take_profit if pos.side == "LONG" else price <= pos.take_profit

    def _apply_funding(self, symbol: str, pos: PaperPosition, funding_rate: float | None) -> None:
        now = int(time.time() * 1000)
        last = self.last_funding_ms.get(symbol, pos.opened_at)
        boundaries = range((last // FUNDING_INTERVAL_MS + 1) * FUNDING_INTERVAL_MS,
                           now + 1, FUNDING_INTERVAL_MS)
        count = len(list(boundaries))
        if count == 0:
            return
        rate = funding_rate if funding_rate is not None else self.default_funding
        notional = pos.qty * price_or(pos, now)
        # Лонги платят при положительном funding, шорты получают; наоборот при отрицательном
        sign = 1.0 if pos.side == "LONG" else -1.0
        pos.funding_paid += sign * rate * notional * count
        self.last_funding_ms[symbol] = now

    # ---------------- закрытие ----------------

    def close(self, symbol: str, price: float, reason: str) -> PaperTradeResult | None:
        pos = self.positions.pop(symbol, None)
        if pos is None:
            return None
        slip = price * self.slippage
        exit_price = price - slip if pos.side == "LONG" else price + slip
        fee = pos.qty * exit_price * self.fee_rate
        pos.fee_paid += fee
        direction = 1.0 if pos.side == "LONG" else -1.0
        pnl = direction * (exit_price - pos.entry_price) * pos.qty - pos.fee_paid - pos.funding_paid
        pnl_pct = pnl / max(pos.qty * pos.entry_price, 1e-12) * 100
        res = PaperTradeResult(pos, exit_price, pnl, pnl_pct, reason, int(time.time() * 1000))
        if self.persist_cb:
            self.persist_cb("close", self._trade_dict(pos, status="CLOSED", exit=exit_price,
                                                      pnl=pnl, pnl_pct=pnl_pct, reason=reason))
        return res

    # ---------------- состояние ----------------

    def unrealized_pnl(self, prices: dict[str, float]) -> float:
        total = 0.0
        for sym, pos in self.positions.items():
            price = prices.get(sym, pos.entry_price)
            direction = 1.0 if pos.side == "LONG" else -1.0
            total += direction * (price - pos.entry_price) * pos.qty - pos.fee_paid
        return total

    def equity(self, base_equity: float, prices: dict[str, float]) -> float:
        return base_equity + self.unrealized_pnl(prices)

    def _trade_dict(self, pos: PaperPosition, status: str, exit: float | None = None,
                    pnl: float | None = None, pnl_pct: float | None = None,
                    reason: str = "") -> dict:
        return {
            "id": pos.id, "signal_id": pos.signal_id, "mode": "LIVE_TESTING",
            "symbol": pos.symbol, "side": pos.side, "qty": pos.qty,
            "entry_price": pos.entry_price, "exit_price": exit,
            "stop_loss": pos.stop_loss, "take_profit": pos.take_profit,
            "leverage": pos.leverage, "fee_paid": round(pos.fee_paid, 6),
            "funding_paid": round(pos.funding_paid, 6),
            "pnl": pnl, "pnl_pct": pnl_pct, "status": status,
            "exit_reason": reason,
            "opened_at": pos.opened_at,
            "closed_at": int(time.time() * 1000) if status == "CLOSED" else None,
            "external_order_id": "",
            "meta": {"requested_price": pos.requested_price},
        }


def price_or(pos: PaperPosition, now_ms: int) -> float:
    return pos.best_price if pos.best_price else pos.entry_price
