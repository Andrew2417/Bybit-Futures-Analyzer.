"""In-process мок-клиент Bybit (duck-typed заместитель BybitRestClient).

Используется ТОЛЬКО при offline_demo=True (CI, разработка, проверка интерфейса
без сети). Реализует те же методы, что и REST-клиент, но данные синтетические
(cma/bybit/mock.SyntheticMarket). Явно помечен как тестовая подстановка и не
может быть использован в DEMO/REAL режимах торговли — проверяется в TradingManager.
"""

from __future__ import annotations

import random
import time

from .mock import SyntheticMarket


class MockBybitClient:
    def __init__(self, seed: int = 7) -> None:
        self.market = SyntheticMarket(seed)
        self.balance = {"USDT": {"walletBalance": 10_000.0, "availableToWithdraw": 10_000.0, "equity": 10_000.0}}

    async def close(self) -> None:  # совместимость с интерфейсом REST-клиента
        return None

    # ---------- публичные ----------

    async def instruments_info(self, symbol: str | None = None) -> list[dict]:
        rows = []
        for sym, px in self.market.SYMBOLS.items():
            if symbol and sym != symbol:
                continue
            rows.append({
                "symbol": sym, "status": "Trading",
                "baseCoin": sym.replace("USDT", ""), "quoteCoin": "USDT",
                "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001"},
                "leverageFilter": {"maxLeverage": "50"},
            })
        return rows

    async def kline(self, symbol: str, interval: str, limit: int = 200,
                    start_ms: int | None = None, end_ms: int | None = None) -> list[list]:
        from .mock import _tf_ms

        end_ms = end_ms or int(time.time() * 1000)
        step = _tf_ms(interval)
        start_ms = start_ms or end_ms - step * max(limit, 50) * 2
        rows = self.market.candles(symbol, interval, start_ms, end_ms, limit=min(limit, 1000))
        return rows  # уже по возрастанию

    async def tickers(self, symbol: str | None = None) -> list[dict]:
        now = int(time.time() * 1000)
        rng = random.Random(symbol.__hash__() if symbol else 1)
        rows = []
        for sym in self.market.SYMBOLS:
            if symbol and sym != symbol:
                continue
            last = self.market.last_price(sym)
            rows.append({
                "symbol": sym, "lastPrice": f"{last:.6g}",
                "price24hPcnt": f"{rng.uniform(-0.05, 0.05):.6f}",
                "turnover24h": f"{self.market.SYMBOLS[sym] * rng.uniform(5e5, 5e7):.0f}",
                "volume24h": "0",
                "fundingRate": f"{rng.uniform(-0.0006, 0.0008):.6f}",
                "nextFundingTime": str(now + 3_600_000),
                "openInterest": f"{last * 1000:.2f}",
            })
        return rows

    async def orderbook(self, symbol: str, limit: int = 200) -> dict:
        mid = self.market.last_price(symbol)
        tick = mid * 0.0002
        rng = random.Random(symbol.__hash__() + int(time.time() // 5))
        n = min(limit, 50)
        bids = [[mid - tick * (i + 1), rng.uniform(0.5, 30)] for i in range(n)]
        asks = [[mid + tick * (i + 1), rng.uniform(0.5, 30)] for i in range(n)]
        return {"s": symbol, "b": [[f"{p:.6g}", f"{q:.4f}"] for p, q in bids],
                "a": [[f"{p:.6g}", f"{q:.4f}"] for p, q in asks], "ts": int(time.time() * 1000)}

    async def recent_trades(self, symbol: str, limit: int = 500) -> list[dict]:
        rng = random.Random(symbol.__hash__() + int(time.time() // 3))
        px = self.market.last_price(symbol)
        now = int(time.time() * 1000)
        return [{"symbol": symbol, "execId": f"m{i}", "side": rng.choice(["Buy", "Sell"]),
                 "size": f"{rng.uniform(0.01, 4):.4f}",
                 "price": f"{px * (1 + rng.uniform(-0.0004, 0.0004)):.6g}",
                 "time": str(now - i * 900)} for i in range(min(limit, 500))]

    async def open_interest_history(self, symbol: str, interval: str = "1h", limit: int = 30) -> list[dict]:
        rng = random.Random(symbol.__hash__())
        oi = self.market.last_price(symbol) * 800
        rows = []
        now = int(time.time() * 1000)
        for i in range(min(limit, 200)):
            rows.append({"symbol": symbol, "openInterest": f"{oi:.2f}",
                         "timestamp": str((now - i * 3_600_000) // 1000)})
            oi *= (1 + rng.uniform(-0.01, 0.012))
        return list(reversed(rows))

    async def funding_history(self, symbol: str, limit: int = 8) -> list[dict]:
        rng = random.Random(symbol.__hash__())
        now = int(time.time() * 1000)
        return [{"symbol": symbol, "fundingRate": f"{rng.uniform(-0.0007, 0.0009):.6f}",
                 "fundingRateTimestamp": str(now - i * 28_800_000)} for i in range(min(limit, 200))]

    async def long_short_ratio(self, symbol: str, period: str = "1h", limit: int = 30) -> list[dict]:
        rng = random.Random(symbol.__hash__())
        return [{"symbol": symbol, "buyRatio": f"{rng.uniform(0.45, 0.62):.4f}",
                 "sellRatio": "0", "timestamp": str(int(time.time()) - i * 3600)}
                for i in range(min(limit, 200))]

    # ---------- приватные ----------

    async def wallet_balance(self, account_type: str = "UNIFIED") -> dict:
        return {"list": [{"totalEquity": "10000.00", "totalAvailableBalance": "10000.00",
                          "coin": [{"coin": "USDT", "walletBalance": "10000.00", "equity": "10000.00"}]}]}

    async def positions(self, symbol: str | None = None) -> list[dict]:
        return []

    async def set_leverage(self, symbol: str, leverage: int, margin_mode: str = "isolated") -> dict:
        return {}

    async def create_order(self, **kwargs) -> dict:
        return {"orderId": f"mock-{int(time.time() * 1000)}", "orderLinkId": kwargs.get("order_link_id", "")}

    async def cancel_all_orders(self, symbol: str) -> dict:
        return {}

    async def set_trading_stop(self, **kwargs) -> dict:
        return {}

    async def close_position_market(self, symbol: str, side_of_position: str, qty: str) -> dict:
        return {"orderId": f"mock-close-{int(time.time() * 1000)}"}
