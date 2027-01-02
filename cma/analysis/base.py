"""Базовые классы AI-модулей анализа и контекст рынка.

Каждый модуль (раздел 4 ТЗ) наследует BaseModule и возвращает ModuleResult —
оценку направления bias ∈ [-1, +1] (минус = SHORT, плюс = LONG) и уверенность
confidence ∈ [0, 1]. Модуль «не готов» (ready=False), если у него нет данных:
Ensemble честно исключает его из голосования, а не подставляет нули.

Контекст AnalysisContext содержит OHLCV-массивы и опциональные live-данные
(стакан, сделки, фьючерсная статистика). Индикаторный пак строится один раз
и переиспользуется всеми модулями (важно для производительности на телефоне).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from ..indicators import (
    adx as adx_i,
    atr as atr_i,
    bollinger,
    cci as cci_i,
    ema,
    ichimoku,
    mfi as mfi_i,
    macd as macd_i,
    obv as obv_i,
    psar,
    rsi as rsi_i,
    stoch,
    vwap_daily,
)
from ..market.types import FuturesSnapshot, OrderbookSnapshot, Trade

if TYPE_CHECKING:
    from ..config import AppConfig


@dataclass
class AnalysisContext:
    symbol: str
    tf: str
    ts: np.ndarray                     # open time, ms
    open_: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    turnover: np.ndarray
    orderbook: OrderbookSnapshot | None = None
    trades: list[Trade] | None = None
    futures: FuturesSnapshot | None = None
    config: "AppConfig | None" = None
    _pack: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def n(self) -> int:
        return int(self.close.size)

    @property
    def last_close(self) -> float:
        return float(self.close[-1])

    def indicator_pack(self) -> dict[str, Any]:
        """Ленивый расчёт общего набора индикаторов (кэш на контекст)."""
        if self._pack:
            return self._pack
        p: dict[str, Any] = {}
        c, h, l, v = self.close, self.high, self.low, self.volume
        p["atr14"] = atr_i(h, l, c, 14)
        p["ema20"] = ema(c, 20)
        p["ema50"] = ema(c, 50)
        p["ema200"] = ema(c, 200)
        p["rsi14"] = rsi_i(c, 14)
        p["macd"] = macd_i(c)
        p["bb"] = bollinger(c, 20, 2.0)
        p["adx"] = adx_i(h, l, c, 14)
        p["stoch"] = stoch(h, l, c, 14, 3)
        p["ichimoku"] = ichimoku(h, l, c)
        p["cci20"] = cci_i(h, l, c, 20)
        p["obv"] = obv_i(c, v)
        p["mfi14"] = mfi_i(h, l, c, v, 14)
        p["psar"] = psar(h, l)
        p["vwap"] = vwap_daily(self.ts, h, l, c, v)
        self._pack = p
        return p


@dataclass
class ModuleResult:
    module: str
    bias: float          # -1..+1
    confidence: float    # 0..1
    summary: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    ready: bool = True   # False => нет данных, исключить из голосования


class BaseModule:
    """Базовый класс аналитического AI-модуля."""

    name: str = "base"
    title: str = "Базовый модуль"
    description: str = ""
    default_params: dict[str, Any] = {}

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = dict(self.default_params)
        if params:
            self.params.update(params)

    def param(self, key: str, default: Any = None) -> Any:
        return self.params.get(key, default)

    def analyze(self, ctx: AnalysisContext) -> ModuleResult:  # pragma: no cover
        raise NotImplementedError

    def _require_bars(self, ctx: AnalysisContext, minimum: int = 60) -> ModuleResult | None:
        if ctx.n < minimum:
            return ModuleResult(self.name, 0.0, 0.0, summary=f"Недостаточно баров: {ctx.n} < {minimum}", ready=False)
        return None
