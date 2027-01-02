"""Интеграционные тесты REST API (FastAPI TestClient, offline-demo)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cma.config import AppConfig
from cma.server.app import create_app
from cma.server.service import EngineService


@pytest.fixture()
def client(tmp_path):
    cfg = AppConfig()
    cfg.data.offline_demo = True
    cfg.data.db_url = f"sqlite+aiosqlite:///{tmp_path}/test.sqlite"
    cfg.data.cache_dir = str(tmp_path / "cache")
    cfg.ml.models_dir = str(tmp_path / "models")
    cfg.quality.require_news_confirmation = False
    svc = EngineService(cfg, tmp_path)
    app = create_app(svc)
    with TestClient(app) as c:
        yield c


def test_health_no_auth(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_auth_required(client):
    r = client.get("/api/dashboard")
    assert r.status_code == 401


def test_bootstrap_and_login(client):
    r = client.get("/api/auth/needs_bootstrap")
    assert r.json()["needs_bootstrap"] is True
    r = client.post("/api/auth/bootstrap", json={"username": "admin", "password": "secret123"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert token
    # повторный bootstrap запрещён
    r2 = client.post("/api/auth/bootstrap", json={"username": "x", "password": "secret123"})
    assert r2.status_code == 403
    # доступ с токеном
    r3 = client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"})
    assert r3.status_code == 200
    assert "status" in r3.json()
    assert "mode" in r3.json()["status"]


def test_login_wrong_password(client):
    client.post("/api/auth/bootstrap", json={"username": "admin", "password": "secret123"})
    r = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_modules_endpoints(client):
    token = client.post("/api/auth/bootstrap",
                        json={"username": "admin", "password": "secret123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    mods = client.get("/api/modules", headers=h).json()
    assert len(mods) >= 7
    name = mods[0]["name"]
    r = client.post(f"/api/modules/{name}/toggle", json={"enabled": False}, headers=h)
    assert r.status_code == 200
    r = client.post(f"/api/modules/{name}/toggle", json={"enabled": True}, headers=h)
    assert r.status_code == 200


def test_quality_endpoint(client):
    token = client.post("/api/auth/bootstrap",
                        json={"username": "admin", "password": "secret123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    q = client.get("/api/quality", headers=h).json()
    assert "threshold_global" in q
    r = client.post("/api/quality", json={"threshold_global": 75}, headers=h)
    assert r.status_code == 200
    assert client.get("/api/quality", headers=h).json()["threshold_global"] == 75


def test_market_tickers(client):
    token = client.post("/api/auth/bootstrap",
                        json={"username": "admin", "password": "secret123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    r = client.get("/api/market/tickers", headers=h)
    assert r.status_code == 200
    assert len(r.json()) > 0


def test_trading_mode_switch(client):
    token = client.post("/api/auth/bootstrap",
                        json={"username": "admin", "password": "secret123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/trading/mode", json={"mode": "LIVE_TESTING"}, headers=h)
    assert r.status_code == 200
    assert client.get("/api/server/status", headers=h).json()["mode"] == "LIVE_TESTING"
    client.post("/api/trading/mode", json={"mode": "OFF"}, headers=h)


def test_backtest_endpoint(client):
    token = client.post("/api/auth/bootstrap",
                        json={"username": "admin", "password": "secret123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/backtest/run",
                    json={"symbol": "BTCUSDT", "tf": "15m", "bars": 300,
                          "use_synthetic": True}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert "metrics" in body
    assert body["metrics"]["n_trades"] >= 0
