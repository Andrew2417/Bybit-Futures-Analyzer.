"""Исполнитель на Bybit (режимы DEMO и REAL, разделы 3.3/3.4 ТЗ).

Особенности:
- ордера Market с привязанными SL/TP (tpslMode=Full);
- защита от дублирования: asyncio.Lock на символ + проверка существующей
  позиции + уникальный orderLinkId на каждый ордер;
- перенос SL в безубыток и трейлинг через /v5/position/set-trading-stop;
- закрытие позиции рыночным reduce-only ордером;
- работа с UNIFIED-аккаунтом, маржа isolated/cross по конфигу.
"""

from __future__ import annotations

import asyncio
import time
import uuid

from ..bybit.rest import BybitRestClient, BybitAPIError
from ..logging_setup import get_logger
from ..risk.engine import RiskDecision

log = get_logger("trading.bybit")


class BybitExecutor:
    def __init__(self, client: BybitRestClient, leverage: int = 3,
                 margin_mode: str = "isolated") -> None:
        self.client = client
        self.leverage = leverage
        self.margin_mode = margin_mode
        self._locks: dict[str, asyncio.Lock] = {}
        self._open_symbols: set[str] = set()

    def _lock(self, symbol: str) -> asyncio.Lock:
        if symbol not in self._locks:
            self._locks[symbol] = asyncio.Lock()
        return self._locks[symbol]

    @staticmethod
    def _fmt_qty(qty: float) -> str:
        # Bybit принимает строку; не более 6 знаков после запятой
        return f"{qty:.6f}".rstrip("0").rstrip(".")

    @staticmethod
    def _fmt_price(p: float) -> str:
        return f"{p:.8g}"

    async def get_equity(self) -> tuple[float, float]:
        """(equity, available) в USDT."""
        try:
            data = await self.client.wallet_balance("UNIFIED")
            acc = (data.get("list") or [{}])[0]
            equity = float(acc.get("totalEquity", 0) or 0)
            available = float(acc.get("totalAvailableBalance", 0) or 0)
            return equity, available
        except BybitAPIError as e:
            log.error("Wallet balance недоступен: %s", e)
            return 0.0, 0.0

    async def get_positions(self) -> list[dict]:
        try:
            return await self.client.positions()
        except BybitAPIError as e:
            log.error("Positions недоступны: %s", e)
            return []

    async def open(self, symbol: str, side: str, qty: float, entry: float,
                   stop_loss: float, take_profit: float,
                   risk: RiskDecision | None = None) -> dict:
        """Открытие позиции с SL/TP. Возвращает ответ биржи."""
        async with self._lock(symbol):
            existing = [p for p in await self.get_positions()
                        if p.get("symbol") == symbol and float(p.get("size", 0)) > 0]
            if existing or symbol in self._open_symbols:
                raise RuntimeError(f"Позиция {symbol} уже существует — дублирование отклонено")
            leverage = risk.leverage if risk else self.leverage
            try:
                await self.client.set_leverage(symbol, max(leverage, 1), self.margin_mode)
            except BybitAPIError as e:
                # плечо уже установлено — не критично
                log.debug("set_leverage %s: %s", symbol, e)
            order_link_id = f"cma-{uuid.uuid4().hex[:16]}"
            bybit_side = "Buy" if side == "LONG" else "Sell"
            resp = await self.client.create_order(
                symbol=symbol, side=bybit_side, qty=self._fmt_qty(qty),
                order_type="Market",
                stop_loss=self._fmt_price(stop_loss),
                take_profit=self._fmt_price(take_profit),
                order_link_id=order_link_id,
            )
            self._open_symbols.add(symbol)
            log.info("Открыт ордер %s %s qty=%s SL=%s TP=%s (id=%s)",
                     symbol, bybit_side, qty, stop_loss, take_profit, resp.get("orderId"))
            return resp

    async def update_stop(self, symbol: str, side: str, new_sl: float,
                          take_profit: float | None = None) -> dict:
        bybit_side = "Buy" if side == "LONG" else "Sell"
        return await self.client.set_trading_stop(
            symbol=symbol, side=bybit_side,
            stop_loss=self._fmt_price(new_sl),
            take_profit=self._fmt_price(take_profit) if take_profit else None,
        )

    async def close(self, symbol: str) -> dict | None:
        async with self._lock(symbol):
            positions = [p for p in await self.get_positions()
                         if p.get("symbol") == symbol and float(p.get("size", 0)) > 0]
            if not positions:
                self._open_symbols.discard(symbol)
                return None
            p = positions[0]
            side_of_position = p.get("side", "Buy")
            qty = self._fmt_qty(float(p.get("size", 0)))
            resp = await self.client.close_position_market(symbol, side_of_position, qty)
            self._open_symbols.discard(symbol)
            log.info("Позиция %s закрыта (%s)", symbol, resp.get("orderId"))
            return resp

    async def close_all(self) -> list[str]:
        closed = []
        for p in await self.get_positions():
            if float(p.get("size", 0)) > 0:
                await self.close(p["symbol"])
                closed.append(p["symbol"])
        return closed
