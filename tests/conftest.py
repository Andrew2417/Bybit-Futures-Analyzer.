"""Общие фикстуры CMA: конфиг, синтетические данные, реестр модулей."""

from __future__ import annotations

import numpy as np
import pytest

from cma.analysis.base import AnalysisContext
from cma.analysis.registry import ModuleRegistry
from cma.backtest.synthetic import synthetic_ohlcv
from cma.config import AppConfig


@pytest.fixture()
def cfg() -> AppConfig:
    c = AppConfig()
    c.data.offline_demo = True
    c.quality.require_news_confirmation = False
    return c


@pytest.fixture()
def ohlcv() -> dict[str, np.ndarray]:
    return synthetic_ohlcv(n=300, tf_ms=15 * 60 * 1000, seed=42)


@pytest.fixture()
def ctx(cfg, ohlcv) -> AnalysisContext:
    return AnalysisContext(
        symbol="BTCUSDT", tf="15m",
        ts=ohlcv["ts"], open_=ohlcv["open"], high=ohlcv["high"],
        low=ohlcv["low"], close=ohlcv["close"], volume=ohlcv["volume"],
        turnover=ohlcv["turnover"], config=cfg,
    )


@pytest.fixture()
def registry() -> ModuleRegistry:
    return ModuleRegistry()
