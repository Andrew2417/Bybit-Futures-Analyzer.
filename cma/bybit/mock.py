"""Мок-сервер Bybit v5 — тестовая подстановка (test double).

НАЗНАЧЕНИЕ: интеграционное тестирование коннектора (unit/CI) и автономный
демо-режим интерфейса без доступа к сети (offline_demo=True). Генерирует
СИНТЕТИЧЕСКИЕ рыночные данные детерминированным процессом. Это НЕ реальные
рыночные данные; мок никогда не подключается к торговым исполнителям и
явно помечается в API/интерфейсе как «синтетика».

Реализует те же пути и форматы ответов, что и api.bybit.com (v5): kline,
tickers, orderbook, recent-trade, open-interest, funding/history,
account-ratio, instruments-info + приватные wallet-balance/position/order.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .rest import INTERVAL_MAP

TF_MS: dict[str, int] = {}
for _cma_tf, _bybit_iv in INTERVAL_MAP.items():
    _ms = 86_400_000 if _bybit_iv == "D" else (604_800_000 if _bybit_iv == "W"
                                                else int(_bybit_iv) * 60_000)
    TF_MS[_cma_tf] = _ms
    TF_MS[_bybit_iv] = _ms
TF_MS.update({"1d": 86_400_000, "1w": 604_800_000})


def _tf_ms(iv_key: str) -> int:
    """Интервал Bybit ('1','3','15','60','D','W') или CMA ('15m','1h','1d','1w')."""
    if iv_key in TF_MS:
        return TF_MS[iv_key]
    s = str(iv_key).strip().lower()
    if s == "d":
        return 86_400_000
    if s == "w":
        return 604_800_000
    if s.endswith("m"):
        return int(s[:-1]) * 60_000
    if s.endswith("h"):
        return int(s[:-1]) * 3_600_000
    return int(s) * 60_000


class SyntheticMarket:
    """Детерминированная геометрическая случайная цена с режимами и объёмами."""

    SYMBOLS: dict[str, float] = {
        "BTCUSDT": 68000.0, "ETHUSDT": 3500.0, "SOLUSDT": 165.0, "BNBUSDT": 590.0,
        "XRPUSDT": 0.62, "DOGEUSDT": 0.14, "ADAUSDT": 0.45, "AVAXUSDT": 28.0,
        "LINKUSDT": 14.5, "TONUSDT": 5.6, "TRXUSDT": 0.13, "DOTUSDT": 6.4,
        "LTCUSDT": 78.0, "MATICUSDT": 0.72, "ARBUSDT": 1.05, "OPUSDT": 2.1,
    }

    def __init__(self, seed: int = 7) -> None:
        self.rng = random.Random(seed)
        self.seed_price = dict(self.SYMBOLS)

    def candles(self, symbol: str, iv_key: str, start_ms: int, end_ms: int,
                limit: int = 1000) -> list[list]:
        step = _tf_ms(iv_key)
        base = self.seed_price.get(symbol, 100.0)
        # сид по символу и шагу — стабильные данные между запросами
        rng = random.Random(f"{symbol}|{iv_key}|{step}".__hash__())
        price = base
        vol_scale = 0.0009 if step >= 3_600_000 else 0.0012
        rows = []
        t0 = (start_ms // step) * step
        n_bars = min(int((end_ms - t0) // step), limit)
        # пропускаем «прогрев» истории: генерируем от базовой цены напрямую
        for i in range(n_bars):
            t = t0 + i * step
            drift = math.sin(i / 40.0) * vol_scale * 0.6
            shock = rng.gauss(0, vol_scale)
            regime = rng.random() < 0.03  # редкие импульсы
            ret = drift + shock * (3.0 if regime else 1.0)
            open_ = price
            close = max(price * (1 + ret), base * 0.2)
            rng_hl = abs(rng.gauss(0, vol_scale * 0.5)) * price
            high = max(open_, close) + rng_hl
            low = min(open_, close) - rng_hl
            volume = (rng.lognormvariate(0, 0.6)) * (800 if step >= 3_600_000 else 120) * (1 + 8 * abs(ret) * 100)
            turnover = volume * (open_ + close) / 2
            rows.append([str(t), f"{open_:.6g}", f"{high:.6g}", f"{max(low, 1e-9):.6g}",
                         f"{close:.6g}", f"{volume:.4f}", f"{turnover:.2f}"])
            price = close
        return rows

    def last_price(self, symbol: str, iv_key: str = "60") -> float:
        now = int(time.time() * 1000)
        rows = self.candles(symbol, iv_key, now - _tf_ms(iv_key) * 5, now, limit=5)
        return float(rows[-1][4]) if rows else self.seed_price.get(symbol, 100.0)


def build_mock_app(seed: int = 7) -> FastAPI:
    app = FastAPI(title="CMA Mock Bybit (SYNTHETIC DATA ONLY)")
    market = SyntheticMarket(seed)
    keys_seen: dict[str, str] = {}

    def ok(result: Any) -> dict:
        return {"retCode": 0, "retMsg": "OK", "result": result, "time": int(time.time() * 1000)}

    async def read_params(request: Request) -> dict:
        if request.method == "GET":
            return dict(request.query_params)
        try:
            body = await request.body()
            return json.loads(body) if body else {}
        except ValueError:
            return {}

    @app.get("/v5/market/instruments-info")
    async def instruments(symbol: str | None = None, category: str = "linear"):
        rows = []
        for sym, px in market.SYMBOLS.items():
            if symbol and sym != symbol:
                continue
            rows.append({
                "symbol": sym, "contractType": "LinearPerpetual", "status": "Trading",
                "baseCoin": sym.replace("USDT", ""), "quoteCoin": "USDT",
                "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001"},
                "leverageFilter": {"maxLeverage": "50"},
                "priceScale": 4 if px < 1 else 2,
            })
        return ok({"category": "linear", "list": rows, "nextPageCursor": ""})

    @app.get("/v5/market/kline")
    async def kline(symbol: str = "BTCUSDT", interval: str = "60",
                    start: int | None = None, end: int | None = None, limit: int = 200):
        end_ms = end or int(time.time() * 1000)
        start_ms = start or end_ms - _tf_ms(interval) * max(limit, 50) * 2
        rows = market.candles(symbol, interval, start_ms, end_ms, limit=min(limit, 1000))
        # Bybit отдаёт по убыванию — имитируем
        return ok({"category": "linear", "symbol": symbol, "list": list(reversed(rows))})

    @app.get("/v5/market/tickers")
    async def tickers(symbol: str | None = None):
        now = int(time.time() * 1000)
        rows = []
        for sym, px in market.SYMBOLS.items():
            if symbol and sym != symbol:
                continue
            last = market.last_price(sym)
            prev = market.candles(sym, "D", now - 90_000_000, now - 86_400_000, limit=1)
            prev_close = float(prev[0][4]) if prev else last
            chg = (last - prev_close) / max(prev_close, 1e-9) * 100
            funding = market.rng.uniform(-0.0006, 0.0008)
            rows.append({
                "symbol": sym, "lastPrice": f"{last:.6g}", "markPrice": f"{last:.6g}",
                "price24hPcnt": f"{chg / 100:.6f}",
                "turnover24h": f"{market.SYMBOLS[sym] * market.rng.uniform(5e5, 5e7):.0f}",
                "volume24h": "0", "fundingRate": f"{funding:.6f}",
                "nextFundingTime": str(now + 3_600_000),
                "openInterest": f"{last * 1000:.2f}", "openInterestValue": f"{last * 1000:.2f}",
            })
        return ok({"category": "linear", "list": rows})

    @app.get("/v5/market/orderbook")
    async def orderbook(symbol: str = "BTCUSDT", limit: int = 200):
        mid = market.last_price(symbol)
        tick = mid * 0.0002
        rng = random.Random(symbol.__hash__() + int(time.time() // 5))
        bids = [[f"{mid - tick * (i + 1):.6g}", f"{rng.uniform(0.5, 30):.4f}"] for i in range(min(limit, 50))]
        asks = [[f"{mid + tick * (i + 1):.6g}", f"{rng.uniform(0.5, 30):.4f}"] for i in range(min(limit, 50))]
        return ok({"s": symbol, "b": bids, "a": asks, "ts": int(time.time() * 1000)})

    @app.get("/v5/market/recent-trade")
    async def recent_trade(symbol: str = "BTCUSDT", limit: int = 500):
        rows = []
        rng = random.Random(symbol.__hash__() + int(time.time() // 3))
        px = market.last_price(symbol)
        now = int(time.time() * 1000)
        for i in range(min(limit, 500)):
            side = rng.choice(["Buy", "Sell"])
            rows.append({"symbol": symbol, "execId": f"mock{i}", "side": side,
                         "size": f"{rng.uniform(0.01, 4):.4f}",
                         "price": f"{px * (1 + rng.uniform(-0.0004, 0.0004)):.6g}",
                         "time": str(now - i * 900)})
        return ok({"category": "linear", "list": rows})

    @app.get("/v5/market/open-interest")
    async def open_interest(symbol: str = "BTCUSDT", intervalTime: str = "1h", limit: int = 30):
        step = {"5min": 300_000, "15min": 900_000, "30min": 1_800_000,
                "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}[intervalTime]
        rng = random.Random(symbol.__hash__())
        now = int(time.time() * 1000)
        oi = market.last_price(symbol) * 800
        rows = []
        for i in range(min(limit, 200)):
            ts = now - i * step
            rows.append({"symbol": symbol, "openInterest": f"{oi:.2f}",
                         "timestamp": str(ts // 1000)})
            oi *= (1 + rng.uniform(-0.01, 0.012))
        return ok({"category": "linear", "symbol": symbol, "list": list(reversed(rows))})

    @app.get("/v5/market/funding/history")
    async def funding_history(symbol: str = "BTCUSDT", limit: int = 8):
        rng = random.Random(symbol.__hash__())
        now = int(time.time() * 1000)
        rows = [{"symbol": symbol, "fundingRate": f"{rng.uniform(-0.0007, 0.0009):.6f}",
                 "fundingRateTimestamp": str(now - i * 28_800_000)}
                for i in range(min(limit, 200))]
        return ok({"category": "linear", "list": rows})

    @app.get("/v5/market/account-ratio")
    async def account_ratio(symbol: str = "BTCUSDT", period: str = "1h", limit: int = 30):
        rng = random.Random(symbol.__hash__())
        now = int(time.time() * 1000)
        rows = [{"symbol": symbol, "buyRatio": f"{rng.uniform(0.45, 0.62):.4f}",
                 "sellRatio": "0", "timestamp": str(now // 1000 - i * 3600)}
                for i in range(min(limit, 500))]
        return ok({"list": list(reversed(rows))})

    # ---------------- приватные (принимают любые ключи) ----------------

    @app.post("/v5/position/set-leverage")
    async def set_leverage(request: Request):
        return ok({})

    @app.post("/v5/position/switch-isolated")
    async def switch_isolated(request: Request):
        return ok({})

    @app.get("/v5/account/wallet-balance")
    async def wallet_balance(accountType: str = "UNIFIED", request: Request = None):
        return ok({"list": [{"totalEquity": "10000.00", "totalAvailableBalance": "8000.00",
                             "coin": [{"coin": "USDT", "walletBalance": "10000.00",
                                       "availableToWithdraw": "8000.00", "equity": "10000.00"}]}]})

    @app.get("/v5/position/list")
    async def position_list(symbol: str | None = None, settleCoin: str | None = None):
        return ok({"category": "linear", "list": []})

    @app.post("/v5/order/create")
    async def order_create(request: Request):
        params = await read_params(request)
        keys_seen[params.get("orderLinkId", "")] = params.get("symbol", "")
        return ok({"orderId": f"mock-{int(time.time() * 1000)}", "orderLinkId": params.get("orderLinkId", "")})

    @app.post("/v5/order/cancel-all")
    async def cancel_all(request: Request):
        return ok({})

    @app.post("/v5/position/set-trading-stop")
    async def set_trading_stop(request: Request):
        params = await read_params(request)
        return ok({})

    @app.exception_handler(Exception)
    async def all_errors(request: Request, exc: Exception):
        return JSONResponse(status_code=200, content={"retCode": -1, "retMsg": str(exc)})

    return app
