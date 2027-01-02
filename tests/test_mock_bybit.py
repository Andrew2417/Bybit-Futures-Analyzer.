"""Тесты синтетического мок-клиента Bybit (offline_demo)."""

from __future__ import annotations

import pytest

from cma.bybit.mock import TF_MS, _tf_ms
from cma.bybit.mock_client import MockBybitClient
from cma.config import TF_MINUTES


@pytest.mark.parametrize("tf", list(TF_MINUTES))
def test_tf_ms_matches_config(tf):
    assert _tf_ms(tf) == TF_MINUTES[tf] * 60_000
    assert TF_MS[tf] == TF_MINUTES[tf] * 60_000


async def test_kline_and_tickers():
    client = MockBybitClient()
    rows = await client.kline("BTCUSDT", "15m", limit=100)
    assert len(rows) == 100
    ts = [int(r[0]) for r in rows]
    assert ts == sorted(ts)
    assert all(float(r[4]) > 0 for r in rows)
    tickers = await client.tickers()
    assert len(tickers) >= 3
    assert any(t["symbol"] == "BTCUSDT" for t in tickers)
