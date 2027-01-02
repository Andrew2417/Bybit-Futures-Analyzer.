"""Market Data Engine — единый источник рыночных данных для всех движков.

- загрузка и кэширование свечей (память + БД);
- сборка AnalysisContext для аналитических модулей (свечи + стакан + сделки +
  фьючерсная статистика);
- тикеры и каталог инструментов.

При offline_demo=True использует MockBybitClient (синтетика, помечена как
демо-данные); в рабочих режимах — реальный REST-клиент Bybit v5.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from ..analysis.base import AnalysisContext
from ..bybit.rest import BybitRestClient
from ..config import AppConfig, TF_MINUTES
from ..logging_setup import get_logger
from ..market.types import FuturesSnapshot, OrderbookSnapshot, TickerInfo, Trade

log = get_logger("market")


class MarketDataEngine:
    def __init__(self, cfg: AppConfig, client: BybitRestClient, session_factory=None) -> None:
        self.cfg = cfg
        self.client = client
        self.session_factory = session_factory
        self._cache: dict[str, dict[str, Any]] = {}     # key symbol|tf → arrays dict
        self._instruments: list[dict] = []
        self._tickers_ts: dict[str, int] = {}

    # ---------------- инструменты ----------------

    async def load_instruments(self) -> list[dict]:
        try:
            rows = await self.client.instruments_info()
        except Exception as e:  # noqa: BLE001
            log.warning("Не удалось получить каталог инструментов: %s", e)
            return self._instruments
        self._instruments = [r for r in rows if r.get("status") == "Trading"]
        return self._instruments

    def instruments(self) -> list[dict]:
        return self._instruments

    # ---------------- свечи ----------------

    def _cache_key(self, symbol: str, tf: str) -> str:
        return f"{symbol}|{tf}"

    async def get_history(self, symbol: str, tf: str, bars: int = 500) -> dict[str, np.ndarray]:
        """Свечи по возрастанию времени. Кэш в памяти + догрузка хвоста с API."""
        key = self._cache_key(symbol, tf)
        cached = self._cache.get(key)
        tf_ms = TF_MINUTES[tf] * 60_000
        now = int(time.time() * 1000)

        if cached is None or cached["ts"].size == 0:
            cached = await self._fetch_range(symbol, tf, now - bars * tf_ms, now, bars)
            self._cache[key] = cached
        else:
            # Догрузка более ранней истории, если запрошено больше баров, чем в кэше
            miss = bars - cached["ts"].size
            if miss > 0:
                oldest = int(cached["ts"][0])
                older = await self._fetch_range(symbol, tf, oldest - (miss + 5) * tf_ms,
                                                oldest, miss + 5)
                cached = _merge(older, cached)
            # Догрузка хвоста при устаревании последнего бара
            if cached["ts"][-1] + tf_ms * 2 < now:
                fresh = await self._fetch_range(symbol, tf, int(cached["ts"][-1]),
                                                now, max(10, bars // 20))
                cached = _merge(cached, fresh)
            self._cache[key] = cached

        data = self._cache[key]
        if data["ts"].size > bars:
            # Возвращаем срез, не сокращая общий кэш истории
            ts = data["ts"][-bars:]
            data = {k: (v[-bars:] if isinstance(v, np.ndarray) and v.size == data["ts"].size else v)
                    for k, v in data.items()}
            data["ts"] = ts
        return data

    async def _fetch_range(self, symbol: str, tf: str, start_ms: int, end_ms: int,
                           limit: int) -> dict[str, np.ndarray]:
        all_rows: list[list] = []
        cursor_start = start_ms
        tf_ms = TF_MINUTES[tf] * 60_000
        max_limit = self.cfg.data.kline_fetch_limit
        for _ in range(12):  # предохранитель циклов
            rows = await self.client.kline(symbol, tf, limit=max_limit,
                                           start_ms=cursor_start, end_ms=end_ms)
            if not rows:
                break
            all_rows = rows + all_rows
            first_ts = int(rows[0][0])
            if len(rows) < max_limit or first_ts <= start_ms + tf_ms:
                break
            cursor_start = first_ts - tf_ms  # догрузка назад
        if not all_rows:
            raise RuntimeError(f"Нет данных свечей для {symbol} {tf}")
        rows = all_rows[-limit:] if limit > 0 else all_rows
        arrs = {
            "ts": np.array([int(r[0]) for r in rows], dtype=np.int64),
            "open": np.array([float(r[1]) for r in rows]),
            "high": np.array([float(r[2]) for r in rows]),
            "low": np.array([float(r[3]) for r in rows]),
            "close": np.array([float(r[4]) for r in rows]),
            "volume": np.array([float(r[5]) for r in rows]),
            "turnover": np.array([float(r[6]) if len(r) > 6 and r[6] else 0.0 for r in rows]),
        }
        return arrs

    async def persist_candles(self, symbol: str, tf: str, data: dict[str, np.ndarray]) -> None:
        """Сохранение свечей в БД (кэш истории для бэктестов без повторных запросов)."""
        if self.session_factory is None:
            return
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        from ..storage.models import CandleRow

        rows = []
        for i in range(data["ts"].size):
            rows.append(dict(symbol=symbol, tf=tf, open_time=int(data["ts"][i]),
                             open=float(data["open"][i]), high=float(data["high"][i]),
                             low=float(data["low"][i]), close=float(data["close"][i]),
                             volume=float(data["volume"][i]), turnover=float(data["turnover"][i])))
        try:
            async with self.session_factory() as session:
                for r in rows[-500:]:
                    stmt = sqlite_insert(CandleRow).values(**r)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["symbol", "tf", "open_time"],
                        set_={c: getattr(stmt.excluded, c) for c in
                              ("open", "high", "low", "close", "volume", "turnover")})
                    await session.execute(stmt)
                await session.commit()
        except Exception as e:  # noqa: BLE001
            log.warning("Кэш свечей в БД недоступен: %s", e)

    # ---------------- тикеры ----------------

    async def get_tickers(self, symbol: str | None = None) -> list[TickerInfo]:
        try:
            rows = await self.client.tickers(symbol)
        except Exception as e:  # noqa: BLE001
            log.warning("Тикеры недоступны: %s", e)
            return []
        out = []
        for r in rows:
            out.append(TickerInfo(
                symbol=r.get("symbol", ""),
                last_price=float(r.get("lastPrice", "nan") or "nan"),
                price_24h_change_pct=float(r.get("price24hPcnt", "nan") or "nan") * 100,
                turnover_24h=float(r.get("turnover24h", "nan") or "nan"),
                volume_24h=float(r.get("volume24h", "nan") or "nan"),
                funding_rate=float(r.get("fundingRate", "nan") or "nan"),
                open_interest=float(r.get("openInterest", "nan") or "nan"),
                next_funding_ts=int(r.get("nextFundingTime", 0) or 0),
            ))
        return out

    # ---------------- фьючерсная статистика ----------------

    async def futures_snapshot(self, symbol: str, tf: str) -> FuturesSnapshot:
        snap = FuturesSnapshot(ts=int(time.time() * 1000))
        try:
            tickers = await self.get_tickers(symbol)
            if tickers:
                t = tickers[0]
                snap.funding_rate = t.funding_rate
                snap.open_interest = t.open_interest
            oi_hist = await self.client.open_interest_history(symbol, "1h", 30)
            if len(oi_hist) >= 2:
                values = [float(x["openInterest"]) for x in oi_hist]
                snap.oi_change_pct_1h = (values[-1] - values[-2]) / max(abs(values[-2]), 1e-9) * 100
                if len(values) >= 25:
                    snap.oi_change_pct_24h = (values[-1] - values[-25]) / max(abs(values[-25]), 1e-9) * 100
            funding = await self.client.funding_history(symbol, 3)
            if funding:
                snap.funding_prev = float(funding[0].get("fundingRate", "nan") or "nan")
            lsr = await self.client.long_short_ratio(symbol, "1h", 2)
            if lsr:
                buy = float(lsr[-1].get("buyRatio", "nan") or "nan")
                sell = float(lsr[-1].get("sellRatio", "nan") or 0)
                if buy == buy and buy > 0 and sell > 0:
                    snap.long_short_ratio = buy / sell
        except Exception as e:  # noqa: BLE001
            log.debug("Фьючерсная статистика %s неполная: %s", symbol, e)
        return snap

    # ---------------- контекст анализа ----------------

    async def build_context(self, symbol: str, tf: str, bars: int = 400,
                            live: bool = True) -> AnalysisContext:
        data = await self.get_history(symbol, tf, max(bars, 220))
        ctx = AnalysisContext(
            symbol=symbol, tf=tf,
            ts=data["ts"], open_=data["open"], high=data["high"], low=data["low"],
            close=data["close"], volume=data["volume"], turnover=data["turnover"],
            config=self.cfg,
        )
        if live:
            try:
                book = await self.client.orderbook(symbol, 200)
                ctx.orderbook = OrderbookSnapshot(
                    ts=int(book.get("ts", 0) or time.time() * 1000),
                    bids=[[float(p), float(q)] for p, q in book.get("b", [])],
                    asks=[[float(p), float(q)] for p, q in book.get("a", [])],
                    symbol=symbol,
                )
            except Exception as e:  # noqa: BLE001
                log.debug("Стакан %s недоступен: %s", symbol, e)
            try:
                trades_raw = await self.client.recent_trades(symbol, 300)
                ctx.trades = [Trade(ts=int(t.get("time", 0)), price=float(t["price"]),
                                    size=float(t.get("size", 0)), side=t.get("side", ""),
                                    symbol=symbol) for t in trades_raw]
            except Exception as e:  # noqa: BLE001
                log.debug("Сделки %s недоступны: %s", symbol, e)
            try:
                ctx.futures = await self.futures_snapshot(symbol, tf)
            except Exception as e:  # noqa: BLE001
                log.debug("Фьючерсная статистика %s недоступна: %s", symbol, e)
        return ctx


def _merge(old: dict[str, np.ndarray], new: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    if old is None or old["ts"].size == 0:
        return new
    if new is None or new["ts"].size == 0:
        return old
    start_ts = new["ts"][0]
    mask = old["ts"] < start_ts
    merged = {}
    for k in old:
        if k == "ts":
            merged[k] = np.concatenate([old["ts"][mask], new["ts"]])
        else:
            merged[k] = np.concatenate([old[k][mask], new[k]])
    return merged
