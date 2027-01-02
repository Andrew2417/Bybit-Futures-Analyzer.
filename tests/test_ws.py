"""Интеграционные тесты WebSocket: авторизация и доставка событий без дублей."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from cma.config import AppConfig
from cma.events import Event, bus
from cma.server.app import create_app
from cma.server.service import EngineService


def test_ws_auth_and_single_delivery():
    with tempfile.TemporaryDirectory() as d:
        cfg = AppConfig()
        cfg.data.offline_demo = True
        cfg.data.db_url = f"sqlite+aiosqlite:///{d}/t.sqlite"
        cfg.data.cache_dir = f"{d}/cache"
        cfg.ml.models_dir = f"{d}/models"
        svc = EngineService(cfg, Path(d))
        with TestClient(create_app(svc)) as c:
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect("/ws"):
                    pass  # без токена соединение закрывается
            token = c.post("/api/auth/bootstrap",
                           json={"username": "admin", "password": "secret123"}).json()["token"]
            import asyncio

            loop = c.app.state.hub._loop
            with c.websocket_connect(f"/ws?token={token}") as ws:
                fut = asyncio.run_coroutine_threadsafe(
                    bus.publish(Event("signal.new", {"symbol": "TESTUSDT", "side": "LONG", "uniq": 42})),
                    loop)
                fut.result(timeout=5)
                seen = 0
                for _ in range(10):
                    msg = ws.receive_json()
                    if msg["type"] == "signal.new" and msg["payload"].get("symbol") == "TESTUSDT":
                        seen += 1
                        assert msg["payload"]["uniq"] == 42
                        break  # не должно прийти повторно
                assert seen == 1  # ровно одна доставка на клиента


def test_market_candles_grow_without_shrinking_cache():
    with tempfile.TemporaryDirectory() as d:
        cfg = AppConfig()
        cfg.data.offline_demo = True
        cfg.data.db_url = f"sqlite+aiosqlite:///{d}/t.sqlite"
        cfg.data.cache_dir = f"{d}/cache"
        cfg.ml.models_dir = f"{d}/models"
        with TestClient(create_app(EngineService(cfg, Path(d)))) as c:
            token = c.post("/api/auth/bootstrap",
                           json={"username": "admin", "password": "secret123"}).json()["token"]
            h = {"Authorization": f"Bearer {token}"}
            r50 = c.get("/api/market/candles/BTCUSDT/15m?bars=50", headers=h).json()
            r300 = c.get("/api/market/candles/BTCUSDT/15m?bars=300", headers=h).json()
            r50b = c.get("/api/market/candles/BTCUSDT/15m?bars=50", headers=h).json()
            assert len(r50["ts"]) == 50
            assert len(r300["ts"]) == 300
            assert len(r50b["ts"]) == 50
            assert int(r300["ts"][0]) < int(r50["ts"][0])
