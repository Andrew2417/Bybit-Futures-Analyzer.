"""Bybit v5 API Connector — REST-клиент (публичный и приватный).

Реализован по официальной спецификации Bybit API v5:
- публичные данные: инструменты, свечи, тикеры, OI, funding, LSR, сделки, стакан;
- приватные: кошелёк, позиции, ордера (market/limit), SL/TP, торговый стоп,
  перенос SL (set-trading-stop), закрытие позиции;
- подпись: HMAC-SHA256(timestamp + api_key + recv_window + query|body);
- режимы: mainnet / demo (api-demo.bybit.com) / testnet.

Клиент не содержит торговых решений — только транспорт и строгая валидация
ответов. Все методы async (httpx), пригодны для мобильных устройств.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ..logging_setup import get_logger

log = get_logger("bybit.rest")

INTERVAL_MAP = {
    "1m": "1", "3m": "3", "5m": "5", "15m": "15", "30m": "30",
    "1h": "60", "2h": "120", "4h": "240", "6h": "360", "12h": "720",
    "1d": "D", "1w": "W",
}


class BybitAPIError(Exception):
    def __init__(self, ret_code: int, ret_msg: str) -> None:
        super().__init__(f"Bybit API error {ret_code}: {ret_msg}")
        self.ret_code = ret_code
        self.ret_msg = ret_msg


@dataclass
class BybitCredentials:
    api_key: str = ""
    api_secret: str = ""


class BybitRestClient:
    def __init__(self, base_url: str = "https://api.bybit.com",
                 credentials: BybitCredentials | None = None,
                 recv_window_ms: int = 5000,
                 timeout_s: float = 10.0,
                 client: httpx.AsyncClient | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.creds = credentials or BybitCredentials()
        self.recv_window = recv_window_ms
        self.timeout = timeout_s
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def close(self) -> None:
        await self._client.aclose()

    # ---------------- подпись ----------------

    def _sign(self, timestamp_ms: int, payload: str) -> str:
        msg = f"{timestamp_ms}{self.creds.api_key}{self.recv_window}{payload}"
        return hmac.new(self.creds.api_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()

    def _auth_headers(self, payload: str) -> dict[str, str]:
        ts = int(time.time() * 1000)
        return {
            "X-BAPI-API-KEY": self.creds.api_key,
            "X-BAPI-TIMESTAMP": str(ts),
            "X-BAPI-RECV-WINDOW": str(self.recv_window),
            "X-BAPI-SIGN": self._sign(ts, payload),
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, path: str, params: dict | None = None,
                       authed: bool = False) -> dict[str, Any]:
        params = params or {}
        if method == "GET":
            query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
            url = f"{self.base_url}{path}" + (f"?{query}" if query else "")
            headers = self._auth_headers(query) if authed else {}
            resp = await self._client.get(url, headers=headers)
        else:
            body = json.dumps(params, separators=(",", ":"))
            headers = self._auth_headers(body) if authed else {"Content-Type": "application/json"}
            url = f"{self.base_url}{path}"
            resp = await self._client.request(method, url, headers=headers, content=body if authed else None,
                                              json=None if authed else params)
        if resp.status_code != 200:
            raise BybitAPIError(resp.status_code, f"HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        ret_code = int(data.get("retCode", -1))
        if ret_code != 0:
            raise BybitAPIError(ret_code, str(data.get("retMsg", "unknown")))
        return data.get("result", {})

    # ---------------- публичные данные ----------------

    async def instruments_info(self, symbol: str | None = None) -> list[dict]:
        params = {"category": "linear"}
        if symbol:
            params["symbol"] = symbol
        out = []
        cursor = ""
        while True:
            if cursor:
                params["cursor"] = cursor
            result = await self._request("GET", "/v5/market/instruments-info", params)
            out.extend(result.get("list", []))
            cursor = result.get("nextPageCursor", "")
            if not cursor or not result.get("list"):
                break
        return out

    async def kline(self, symbol: str, interval: str, limit: int = 200,
                    start_ms: int | None = None, end_ms: int | None = None) -> list[list]:
        """Свечи Bybit: [openTime, open, high, low, close, volume, turnover].
        Bybit возвращает в порядке убывания — нормализуем к возрастанию."""
        iv = INTERVAL_MAP.get(interval)
        if iv is None:
            raise ValueError(f"Неподдерживаемый интервал: {interval}")
        params: dict[str, Any] = {"category": "linear", "symbol": symbol,
                                  "interval": iv, "limit": min(limit, 1000)}
        if start_ms:
            params["start"] = int(start_ms)
        if end_ms:
            params["end"] = int(end_ms)
        result = await self._request("GET", "/v5/market/kline", params)
        rows = result.get("list", [])
        return sorted(rows, key=lambda r: int(r[0]))

    async def tickers(self, symbol: str | None = None) -> list[dict]:
        params = {"category": "linear"}
        if symbol:
            params["symbol"] = symbol
        result = await self._request("GET", "/v5/market/tickers", params)
        return result.get("list", [])

    async def orderbook(self, symbol: str, limit: int = 200) -> dict:
        result = await self._request("GET", "/v5/market/orderbook",
                                     {"category": "linear", "symbol": symbol, "limit": limit})
        return result

    async def recent_trades(self, symbol: str, limit: int = 500) -> list[dict]:
        result = await self._request("GET", "/v5/market/recent-trade",
                                     {"category": "linear", "symbol": symbol, "limit": min(limit, 1000)})
        return result.get("list", [])

    async def open_interest_history(self, symbol: str, interval: str = "1h", limit: int = 30) -> list[dict]:
        # intervalTime: 5min|15min|30min|1h|4h|1d
        it = {"1m": "5min", "15m": "15min", "1h": "1h", "4h": "4h", "1d": "1d"}.get(interval, "1h")
        result = await self._request("GET", "/v5/market/open-interest",
                                     {"category": "linear", "symbol": symbol,
                                      "intervalTime": it, "limit": min(limit, 200)})
        return result.get("list", [])

    async def funding_history(self, symbol: str, limit: int = 8) -> list[dict]:
        result = await self._request("GET", "/v5/market/funding/history",
                                     {"category": "linear", "symbol": symbol, "limit": min(limit, 200)})
        return result.get("list", [])

    async def long_short_ratio(self, symbol: str, period: str = "1h", limit: int = 30) -> list[dict]:
        result = await self._request("GET", "/v5/market/account-ratio",
                                     {"category": "linear", "symbol": symbol,
                                      "period": period, "limit": min(limit, 500)})
        return result.get("list", [])

    # ---------------- приватные ----------------

    def require_credentials(self) -> None:
        if not self.creds.api_key or not self.creds.api_secret:
            raise BybitAPIError(-1, "API-ключи не настроены")

    async def wallet_balance(self, account_type: str = "UNIFIED") -> dict:
        self.require_credentials()
        return await self._request("GET", "/v5/account/wallet-balance",
                                   {"accountType": account_type}, authed=True)

    async def positions(self, symbol: str | None = None) -> list[dict]:
        self.require_credentials()
        if symbol:
            params = {"category": "linear", "symbol": symbol}
        else:
            params = {"category": "linear", "settleCoin": "USDT"}
        result = await self._request("GET", "/v5/position/list", params, authed=True)
        return result.get("list", [])

    async def set_leverage(self, symbol: str, leverage: int, margin_mode: str = "isolated") -> dict:
        """Установка плеча (set-leverage); режим маржи — отдельным вызовом switch-isolated."""
        self.require_credentials()
        await self._request("POST", "/v5/position/set-leverage",
                            {"category": "linear", "symbol": symbol,
                             "buyLeverage": str(leverage), "sellLeverage": str(leverage)},
                            authed=True)
        return await self._request("POST", "/v5/position/switch-isolated",
                                   {"category": "linear", "symbol": symbol,
                                    "isolatedMargin": "1" if margin_mode == "isolated" else "0",
                                    "buyLeverage": str(leverage), "sellLeverage": str(leverage)},
                                   authed=True)

    async def create_order(self, *, symbol: str, side: str, qty: str,
                           order_type: str = "Market", price: str | None = None,
                           stop_loss: str | None = None, take_profit: str | None = None,
                           reduce_only: bool = False, order_link_id: str | None = None) -> dict:
        self.require_credentials()
        params: dict[str, Any] = {
            "category": "linear", "symbol": symbol, "side": side,
            "orderType": order_type, "qty": str(qty),
            "timeInForce": "GTC" if order_type == "Limit" else "IOC",
            "positionIdx": 0,
        }
        if price is not None and order_type == "Limit":
            params["price"] = str(price)
        if stop_loss:
            params["stopLoss"] = str(stop_loss)
        if take_profit:
            params["takeProfit"] = str(take_profit)
            params["tpslMode"] = "Full"
            params["tpOrderType"] = "Market"
            params["slOrderType"] = "Market"
        if reduce_only:
            params["reduceOnly"] = True
        if order_link_id:
            params["orderLinkId"] = order_link_id
        return await self._request("POST", "/v5/order/create", params, authed=True)

    async def cancel_all_orders(self, symbol: str) -> dict:
        self.require_credentials()
        return await self._request("POST", "/v5/order/cancel-all",
                                   {"category": "linear", "symbol": symbol}, authed=True)

    async def set_trading_stop(self, *, symbol: str, side: str,
                               stop_loss: str | None = None,
                               take_profit: str | None = None) -> dict:
        """Обновление SL/TP по позиции (перенос в безубыток, трейлинг)."""
        self.require_credentials()
        params: dict[str, Any] = {"category": "linear", "symbol": symbol,
                                  "positionIdx": 0, "tpslMode": "Full"}
        if stop_loss:
            params["stopLoss"] = str(stop_loss)
            params["slOrderType"] = "Market"
        if take_profit:
            params["takeProfit"] = str(take_profit)
            params["tpOrderType"] = "Market"
        return await self._request("POST", "/v5/position/set-trading-stop", params, authed=True)

    async def close_position_market(self, symbol: str, side_of_position: str, qty: str) -> dict:
        """Закрытие позиции рыночным ордером в противоположную сторону."""
        self.require_credentials()
        opposite = "Sell" if side_of_position == "Buy" else "Buy"
        return await self.create_order(symbol=symbol, side=opposite, qty=str(qty),
                                       order_type="Market", reduce_only=True)
