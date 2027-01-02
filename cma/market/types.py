"""Типы рыночных данных CMA.

Единые структуры, которыми обмениваются Market Data Engine, AI-модули,
Trade Execution и Backtest. Всё — plain dataclass'ы (легко сериализуются).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Candle:
    open_time: int  # ms UTC
    open: float
    high: float
    low: float
    close: float
    volume: float
    turnover: float = 0.0
    closed: bool = True  # бар закрыт (последний может быть незакрытым в live)


@dataclass
class OrderbookSnapshot:
    """Снимок стакана (базовые уровни до агрегации)."""

    ts: int  # ms
    bids: list[list[float]] = field(default_factory=list)  # [price, size], отсортированы по убыванию
    asks: list[list[float]] = field(default_factory=list)
    symbol: str = ""

    def best_bid(self) -> float:
        return self.bids[0][0] if self.bids else float("nan")

    def best_ask(self) -> float:
        return self.asks[0][0] if self.asks else float("nan")

    def mid(self) -> float:
        b, a = self.best_bid(), self.best_ask()
        return (b + a) / 2 if b == b and a == a else float("nan")


@dataclass
class Trade:
    """Публичная сделка (taker)."""

    ts: int
    price: float
    size: float
    side: str  # "Buy" | "Sell" — сторона агрессора
    symbol: str = ""


@dataclass
class FuturesSnapshot:
    """Фьючерсная статистика инструмента."""

    ts: int
    open_interest: float = float("nan")
    oi_change_pct_1h: float = float("nan")
    oi_change_pct_24h: float = float("nan")
    funding_rate: float = float("nan")            # текущая ставка (за 8ч)
    funding_prev: float = float("nan")
    long_short_ratio: float = float("nan")        # глобальный LSR (аккаунтов или позиций)
    basis_pct: float = float("nan")               # премия перпа к споту, %
    long_liquidations_24h: float = 0.0            # объём ликвидаций лонгов (USD, аппрокс.)
    short_liquidations_24h: float = 0.0


@dataclass
class TickerInfo:
    symbol: str
    last_price: float = float("nan")
    price_24h_change_pct: float = float("nan")
    turnover_24h: float = float("nan")
    volume_24h: float = float("nan")
    funding_rate: float = float("nan")
    open_interest: float = float("nan")
    next_funding_ts: int = 0
