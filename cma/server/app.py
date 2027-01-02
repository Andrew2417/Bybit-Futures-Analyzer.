"""CMA Server: REST API + WebSocket + SPA-интерфейс.

REST — управление и данные; WebSocket — события в реальном времени.
Контракт API общий для web-UI и будущего Android-клиента (docs/API.md).

Безопасность: авторизация Bearer-токеном (кроме /api/health и /api/auth/*),
API-ключи Bybit хранятся зашифрованными, ключи с правом вывода средств не
принимаются. CORS ограничен списком из конфига.
"""

import asyncio
import json
import secrets as pysecrets
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..backtest.engine import BacktestEngine, BacktestParams
from ..backtest.synthetic import synthetic_ohlcv
from ..config import TF_LABELS, config_from_json, config_to_json
from ..crypto.secrets import SecretsVault, mask_secret, validate_bybit_key_permissions
from ..events import Event, bus
from ..logging_setup import get_logger
from ..ml.training import train_for_symbol
from ..news.engine import VERDICT_ALLOWED, VERDICT_BLOCKED, VERDICT_CRITICAL, VERDICT_INSUFFICIENT
from ..signals.models import STATUS_LABELS
from .auth import AuthService
from .service import EngineService
from .ws import WSHub

log = get_logger("server.app")

STATIC_DIR = Path(__file__).parent / "static"


def create_app(svc: EngineService) -> FastAPI:
    app = FastAPI(title="CMA — Crypto Market Analyzer", version="0.1.0",
                  docs_url="/api/docs", openapi_url="/api/openapi.json")
    hub = WSHub()
    app.state.svc = svc
    app.state.hub = hub
    app.state.auth = None  # инициализируется в startup (нужен session_factory)

    cfg = svc.cfg
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.server.cors_origins or [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ---------------- жизненный цикл ----------------

    @app.on_event("startup")
    async def _startup() -> None:
        await svc.start()
        auth = AuthService(svc.session_factory,
                           svc.cfg.server.jwt_secret or secrets_secret(svc),
                           svc.cfg.server.session_ttl_hours)
        app.state.auth = auth
        loop = asyncio.get_running_loop()
        hub.bind_loop(loop)

        async def _log_events(event: Event) -> None:
            svc.logs_tail.append(f"{time.strftime('%H:%M:%S')} {event.type} {json.dumps(event.payload, default=str)[:200]}")
            del svc.logs_tail[:-500]

        bus.subscribe(None, _log_events)

    @app.on_event("shutdown")
    async def _shutdown() -> None:
        await svc.stop()

    def secrets_secret(service: EngineService) -> str:
        p = service.base_dir / "data" / "jwt.secret"
        if service.cfg.server.jwt_secret:
            return service.cfg.server.jwt_secret
        if p.exists():
            return p.read_text().strip()
        s = pysecrets.token_hex(32)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(s)
        return s

    # ---------------- auth helpers ----------------

    PUBLIC_PATHS = {"/api/health", "/api/auth/bootstrap", "/api/auth/login", "/", "/index.html"}

    @app.middleware("http")
    async def _auth_middleware(request: Request, call_next):
        path = request.url.path
        if svc.cfg.server.auth_enabled and path.startswith("/api/") and path not in PUBLIC_PATHS \
                and not path.startswith("/api/auth/"):
            try:
                await app.state.auth.require_user(request)
            except HTTPException:
                return JSONResponse(status_code=401, content={"detail": "Требуется авторизация"})
        return await call_next(request)

    def auth(request: Request) -> AuthService:
        return app.state.auth

    # ---------------- health / auth ----------------

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "version": "0.1.0", "mode": svc.cfg.trading.mode,
                "offline_demo": svc.cfg.data.offline_demo, "ts": int(time.time() * 1000)}

    class LoginBody(BaseModel):
        username: str
        password: str

    @app.post("/api/auth/bootstrap")
    async def bootstrap(body: LoginBody):
        await app.state.auth.bootstrap(body.username, body.password)
        token, expires = await app.state.auth.login(body.username, body.password)
        return {"token": token, "expires_at": expires}

    @app.post("/api/auth/login")
    async def login(body: LoginBody):
        token, expires = await app.state.auth.login(body.username, body.password)
        return {"token": token, "expires_at": expires, "needs_bootstrap": False}

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            await app.state.auth.logout(auth_header[7:])
        return {"ok": True}

    @app.get("/api/auth/needs_bootstrap")
    async def needs_bootstrap():
        return {"needs_bootstrap": not await app.state.auth.has_users()}

    # ---------------- dashboard ----------------

    @app.get("/api/dashboard")
    async def dashboard(request: Request):
        st = svc.status()
        dash = {
            "status": st,
            "threshold": svc.cfg.quality.threshold_global,
            "mode_label": {"OFF": "Остановлено", "LIVE_TESTING": "Тестирование в реальном времени",
                           "DEMO": "Демо-счёт Bybit", "REAL": "Реальная торговля"}.get(svc.cfg.trading.mode, ""),
            "modules": [{"name": m.name, "title": m.title, "enabled": m.name in svc.registry.enabled}
                        for m in svc.registry.modules.values()],
            "last_signals": [s.to_dict() for s in list(svc._last_signals.values())[-10:]],
            "news": [
                {"title": it.title[:140], "url": it.url, "source": it.source.split("//")[-1].split("/")[0],
                 "ts": it.published_ts}
                for it in svc.news.items[:8]
            ],
        }
        # Equity: для paper — виртуальный капитал + unrealized; для биржи — из API
        if svc.trading:
            dash["equity"] = svc.trading.state.equity
            dash["daily_pnl"] = svc.trading.state.daily_pnl
            dash["open_positions"] = len(svc.trading.state.open_positions)
        return dash

    # ---------------- market ----------------

    @app.get("/api/market/tickers")
    async def market_tickers(symbol: str | None = None):
        tickers = await svc.market.get_tickers(symbol)
        return [t.__dict__ for t in tickers]

    @app.get("/api/market/screener")
    async def market_screener(top: int = 15):
        return await svc.screener.screen(svc.cfg.trading.min_liquidity_turnover_24h, top)

    @app.get("/api/market/candles/{symbol}/{tf}")
    async def market_candles(symbol: str, tf: str, bars: int = 300):
        if tf not in TF_LABELS:
            raise HTTPException(400, f"Неподдерживаемый таймфрейм: {tf}")
        data = await svc.market.get_history(symbol, tf, min(max(bars, 50), 1500))
        return {"symbol": symbol, "tf": tf,
                "ts": data["ts"].tolist(), "open": data["open"].tolist(),
                "high": data["high"].tolist(), "low": data["low"].tolist(),
                "close": data["close"].tolist(), "volume": data["volume"].tolist()}

    # ---------------- signals ----------------

    @app.get("/api/signals")
    async def signals_list(request: Request, status: str | None = None,
                           symbol: str | None = None, limit: int = 50):
        from sqlalchemy import desc, select

        from ..storage.models import SignalRow

        out = []
        async with svc.session_factory() as s:
            q = select(SignalRow).order_by(desc(SignalRow.created_at)).limit(min(limit, 200))
            rows = (await s.execute(q)).scalars().all()
            for r in rows:
                if status and r.status != status:
                    continue
                if symbol and r.symbol != symbol:
                    continue
                out.append({c.name: getattr(r, c.name) for c in SignalRow.__table__.columns})
        return out

    @app.get("/api/signals/statuses")
    async def signal_statuses():
        return STATUS_LABELS

    @app.post("/api/signals/scan")
    async def signals_scan(request: Request):
        """Ручное сканирование (вне расписания)."""
        await svc._analyze_once()
        return {"ok": True}

    # ---------------- AI-модули ----------------

    @app.get("/api/modules")
    async def modules_list():
        return [
            {"name": m.name, "title": m.title, "description": m.description,
             "enabled": name in svc.registry.enabled, "params": m.params,
             "weight": svc.cfg.ensemble.module_weights.get(m.name, 0.0),
             "stats": svc.model_stats.stats(m.name)}
            for name, m in svc.registry.modules.items()
        ]

    class ToggleBody(BaseModel):
        enabled: bool

    @app.post("/api/modules/{name}/toggle")
    async def module_toggle(name: str, body: ToggleBody):
        svc.registry.set_enabled(name, body.enabled)
        bus.publish_nowait(Event("engine.status", {"module_toggled": name, "enabled": body.enabled}))
        return {"ok": True, "enabled": name in svc.registry.enabled}

    class ParamsBody(BaseModel):
        params: dict

    @app.post("/api/modules/{name}/params")
    async def module_params(name: str, body: ParamsBody):
        svc.registry.set_params(name, body.params)
        return {"ok": True}

    class WeightBody(BaseModel):
        weight: float = Field(ge=0, le=5)

    @app.post("/api/modules/{name}/weight")
    async def module_weight(name: str, body: WeightBody):
        svc.cfg.ensemble.module_weights[name] = body.weight
        return {"ok": True}

    @app.get("/api/ensemble")
    async def ensemble_info():
        return {
            "config": svc.cfg.ensemble.model_dump(),
            "stats": svc.model_stats.all_stats(),
            "adaptive_multipliers": {name: svc.model_stats.adaptive_multiplier(
                name, svc.cfg.ensemble.adaptive_floor, svc.cfg.ensemble.adaptive_ceiling)
                for name in svc.registry.modules},
        }

    # ---------------- качество сигналов / профили ----------------

    @app.get("/api/quality")
    async def quality_get():
        return svc.cfg.quality.model_dump()

    @app.post("/api/quality")
    async def quality_set(body: dict):
        try:
            new_q = svc.cfg.quality.model_copy(update=body)
        except Exception as e:
            raise HTTPException(400, f"Некорректные настройки: {e}")
        svc.cfg.quality = new_q
        return {"ok": True, "quality": new_q.model_dump()}

    @app.get("/api/profiles")
    async def profiles_list():
        from sqlalchemy import select

        from ..storage.models import ProfileRow

        async with svc.session_factory() as s:
            rows = (await s.execute(select(ProfileRow))).scalars().all()
            return [{"id": r.id, "name": r.name, "is_active": r.is_active,
                     "created_at": r.created_at} for r in rows]

    @app.post("/api/profiles/{name}")
    async def profile_save(name: str, body: dict | None = None):
        from sqlalchemy import select, update

        from ..storage.models import ProfileRow

        cfg_json = body if body else config_to_json(svc.cfg)
        async with svc.session_factory() as s:
            res = await s.execute(select(ProfileRow).where(ProfileRow.name == name))
            row = res.scalar_one_or_none()
            if row:
                row.config_json = cfg_json
            else:
                s.add(ProfileRow(name=name, config_json=cfg_json, created_at=int(time.time() * 1000)))
            await s.commit()
        return {"ok": True}

    @app.post("/api/profiles/{name}/activate")
    async def profile_activate(name: str):
        from sqlalchemy import select, update

        from ..storage.models import ProfileRow

        async with svc.session_factory() as s:
            res = await s.execute(select(ProfileRow).where(ProfileRow.name == name))
            row = res.scalar_one_or_none()
            if not row:
                raise HTTPException(404, "Профиль не найден")
            await s.execute(update(ProfileRow).values(is_active=False))
            row.is_active = True
            new_cfg = config_from_json(row.config_json)
            await s.commit()
        svc.apply_config(new_cfg)
        return {"ok": True}

    @app.delete("/api/profiles/{name}")
    async def profile_delete(name: str):
        from sqlalchemy import delete

        from ..storage.models import ProfileRow

        async with svc.session_factory() as s:
            await s.execute(delete(ProfileRow).where(ProfileRow.name == name))
            await s.commit()
        return {"ok": True}

    # ---------------- news ----------------

    @app.get("/api/news")
    async def news_list(limit: int = 30):
        return [{"title": it.title, "url": it.url, "source": it.source,
                 "published_ts": it.published_ts, "summary": it.summary[:400],
                 "weight": it.source_weight}
                for it in svc.news.items[:min(limit, 100)]]

    @app.post("/api/news/fetch")
    async def news_fetch():
        n = await svc.news.fetch_all()
        return {"fetched": n, "total": len(svc.news.items), "error": svc.news.last_fetch_error}

    # ---------------- trading ----------------

    class ModeBody(BaseModel):
        mode: str

    @app.post("/api/trading/mode")
    async def trading_mode(body: ModeBody):
        try:
            svc.trading.set_mode(body.mode)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "mode": svc.trading.mode}

    class AutoBody(BaseModel):
        enabled: bool

    @app.post("/api/trading/auto")
    async def trading_auto(body: AutoBody):
        svc.cfg.trading.auto_trade_enabled = body.enabled
        bus.publish_nowait(Event("engine.status", {"auto_trade": body.enabled}))
        return {"ok": True}

    @app.post("/api/trading/stop")
    async def trading_stop():
        """Мгновенная остановка автоматической торговли (анализ продолжается)."""
        svc.trading.stop_trading()
        return {"ok": True, "mode": "OFF"}

    @app.post("/api/trading/resume")
    async def trading_resume():
        svc.trading.resume_trading()
        return {"ok": True, "mode": svc.trading.mode}

    @app.post("/api/trading/pause-analysis")
    async def trading_pause_analysis(body: AutoBody):
        svc.analysis_running = body.enabled
        return {"ok": True, "analysis_running": svc.analysis_running}

    @app.get("/api/trading/positions")
    async def trading_positions():
        positions = await svc.trading._open_positions()
        prices = svc.last_prices
        return [{**p.__dict__,
                 "unrealized_pnl": round((1 if p.side == "LONG" else -1) *
                                         (prices.get(p.symbol, p.entry_price) - p.entry_price) * p.qty, 4)}
                for p in positions]

    @app.post("/api/trading/positions/{symbol}/close")
    async def trading_close(symbol: str):
        res = await svc.trading.close_position(symbol)
        if res is None:
            raise HTTPException(404, "Позиция не найдена")
        return {"ok": True, **res}

    @app.get("/api/trading/summary")
    async def trading_summary():
        return svc.trading.summary()

    # ---------------- history ----------------

    @app.get("/api/history/trades")
    async def history_trades(limit: int = 100, mode: str | None = None):
        from sqlalchemy import desc, select

        from ..storage.models import TradeRow

        async with svc.session_factory() as s:
            q = select(TradeRow).order_by(desc(TradeRow.opened_at)).limit(min(limit, 500))
            rows = (await s.execute(q)).scalars().all()
            out = []
            for r in rows:
                if mode and r.mode != mode:
                    continue
                out.append({c.name: getattr(r, c.name) for c in TradeRow.__table__.columns})
            return out

    # ---------------- backtest ----------------

    class BacktestBody(BaseModel):
        symbol: str = "BTCUSDT"
        tf: str = "1h"
        bars: int = 1500
        start_ts: int | None = None
        end_ts: int | None = None
        initial_equity: float = 10_000.0
        fee_taker_bps: float = 5.5
        slippage_bps: float = 2.0
        funding_rate_avg: float = 0.0001
        risk_per_trade_pct: float = 1.0
        max_open_positions: int = 3
        quality_threshold: float | None = None
        warmup_bars: int = 230
        use_synthetic: bool = False   # тест на синтетике (для демо без сети)

    @app.post("/api/backtest/run")
    async def backtest_run(body: BacktestBody):
        if body.tf not in TF_LABELS:
            raise HTTPException(400, f"Неподдерживаемый таймфрейм: {body.tf}")
        if body.use_synthetic:
            data = synthetic_ohlcv(body.bars, tf_ms=TF_MINUTES_MS[body.tf], seed=body.symbol.__hash__() % 1000)
        else:
            data = await svc.market.get_history(body.symbol, body.tf, body.bars)
        engine = BacktestEngine(svc.cfg, svc.registry, svc.news)
        params = BacktestParams(
            symbol=body.symbol, tf=body.tf, initial_equity=body.initial_equity,
            fee_taker_bps=body.fee_taker_bps, slippage_bps=body.slippage_bps,
            funding_rate_avg=body.funding_rate_avg,
            risk_per_trade_pct=body.risk_per_trade_pct,
            max_open_positions=body.max_open_positions,
            quality_threshold=body.quality_threshold, warmup_bars=body.warmup_bars,
        )
        result = await asyncio.to_thread(engine.run, data, params)
        # сохранить в БД
        from ..storage.models import BacktestRunRow

        async with svc.session_factory() as s:
            s.add(BacktestRunRow(id=result.run_id, symbol=body.symbol, tf=body.tf,
                                 start_ts=int(data["ts"][0]), end_ts=int(data["ts"][-1]),
                                 status="DONE", params_json=params.__dict__,
                                 metrics_json=result.metrics.to_dict(),
                                 equity_curve=result.equity_curve[:: max(1, len(result.equity_curve) // 500)],
                                 trades_json=result.trades[:200],
                                 created_at=int(time.time() * 1000)))
            await s.commit()
        return result.to_dict()

    @app.get("/api/backtest/runs")
    async def backtest_runs(limit: int = 20):
        from sqlalchemy import desc, select

        from ..storage.models import BacktestRunRow

        async with svc.session_factory() as s:
            rows = (await s.execute(select(BacktestRunRow)
                                    .order_by(desc(BacktestRunRow.created_at)).limit(min(limit, 100))
                                    )).scalars().all()
            return [{c.name: getattr(r, c.name) for c in BacktestRunRow.__table__.columns
                     if c.name != "trades_json"} for r in rows]

    @app.get("/api/backtest/runs/{run_id}")
    async def backtest_run_detail(run_id: str):
        from sqlalchemy import select

        from ..storage.models import BacktestRunRow

        async with svc.session_factory() as s:
            res = await s.execute(select(BacktestRunRow).where(BacktestRunRow.id == run_id))
            r = res.scalar_one_or_none()
            if not r:
                raise HTTPException(404, "Запуск не найден")
            return {c.name: getattr(r, c.name) for c in BacktestRunRow.__table__.columns}

    class GridBody(BacktestBody):
        grid: dict[str, list] = Field(default_factory=lambda: {"quality_threshold": [55, 65, 75]})

    @app.post("/api/backtest/grid")
    async def backtest_grid(body: GridBody):
        if body.use_synthetic:
            data = synthetic_ohlcv(body.bars, tf_ms=TF_MINUTES_MS[body.tf], seed=42)
        else:
            data = await svc.market.get_history(body.symbol, body.tf, body.bars)
        engine = BacktestEngine(svc.cfg, svc.registry, svc.news)
        base = BacktestParams(symbol=body.symbol, tf=body.tf, initial_equity=body.initial_equity,
                              fee_taker_bps=body.fee_taker_bps, slippage_bps=body.slippage_bps,
                              warmup_bars=body.warmup_bars)
        return await asyncio.to_thread(engine.grid_search, data, base, body.grid)

    # ---------------- ML ----------------

    @app.get("/api/ml/status")
    async def ml_status():
        out = {"models": [], "dirs": str(svc.model_store.models_dir)}
        for symbol in svc.cfg.trading.symbols:
            for tf in svc.cfg.trading.timeframes:
                out["models"].append({
                    "symbol": symbol, "tf": tf,
                    "active_version": svc.model_store.active_version(symbol, tf),
                })
        return out

    class TrainBody(BaseModel):
        symbol: str
        tf: str
        bars: int = 4000
        use_synthetic: bool = False

    @app.post("/api/ml/train")
    async def ml_train(body: TrainBody):
        async def loader(symbol, tf, bars):
            if body.use_synthetic:
                return synthetic_ohlcv(body.bars, tf_ms=TF_MINUTES_MS[body.tf], seed=body.symbol.__hash__() % 997 + 3)
            return await svc.market.get_history(symbol, tf, bars)

        report = await train_for_symbol(body.symbol, body.tf, loader, svc.cfg, svc.model_store)
        if report.promoted:
            bundle = svc.model_store.load_active(body.symbol, body.tf)
            if bundle:
                svc.predictive_module.bundles[(body.symbol, body.tf)] = bundle
        return {"symbol": report.symbol, "tf": report.tf, "version": report.version,
                "promoted": report.promoted, "reason": report.reason,
                "metrics": report.metrics, "samples_train": report.samples_train,
                "samples_val": report.samples_val, "duration_s": report.duration_s}

    @app.get("/api/ml/versions/{symbol}/{tf}")
    async def ml_versions(symbol: str, tf: str):
        return svc.model_store.list_versions(symbol, tf)

    # ---------------- API ключи Bybit ----------------

    class KeyBody(BaseModel):
        label: str
        network: str = "demo"
        api_key: str
        api_secret: str
        permissions: list[str] = Field(default_factory=lambda: ["trade", "read"])

    @app.get("/api/bybit/keys")
    async def bybit_keys():
        from sqlalchemy import select

        from ..storage.models import BybitKeyRow

        async with svc.session_factory() as s:
            rows = (await s.execute(select(BybitKeyRow))).scalars().all()
            return [{"id": r.id, "label": r.label, "network": r.network,
                     "api_key_masked": r.api_key_masked, "permissions": r.permissions,
                     "created_at": r.created_at} for r in rows]

    @app.post("/api/bybit/keys")
    async def bybit_keys_add(body: KeyBody):
        bad = validate_bybit_key_permissions(body.permissions)
        if bad:
            raise HTTPException(400, f"Ключи с разрешением {bad} не принимаются: торговому боту запрещён вывод средств")
        from ..storage.models import BybitKeyRow

        vault = svc.vault
        key_id = uuid.uuid4().hex[:12]
        async with svc.session_factory() as s:
            s.add(BybitKeyRow(
                id=key_id, label=body.label, network=body.network,
                api_key_encrypted=vault.encrypt(body.api_key),
                api_secret_encrypted=vault.encrypt(body.api_secret),
                api_key_masked=mask_secret(body.api_key),
                permissions=body.permissions, created_at=int(time.time() * 1000)))
            await s.commit()
        return {"ok": True, "id": key_id}

    @app.delete("/api/bybit/keys/{key_id}")
    async def bybit_keys_delete(key_id: str):
        from sqlalchemy import delete

        from ..storage.models import BybitKeyRow

        async with svc.session_factory() as s:
            await s.execute(delete(BybitKeyRow).where(BybitKeyRow.id == key_id))
            await s.commit()
        return {"ok": True}

    @app.post("/api/bybit/test")
    async def bybit_test(key_id: str):
        from sqlalchemy import select

        from ..bybit.rest import BybitAPIError, BybitCredentials, BybitRestClient
        from ..storage.models import BybitKeyRow

        async with svc.session_factory() as s:
            res = await s.execute(select(BybitKeyRow).where(BybitKeyRow.id == key_id))
            row = res.scalar_one_or_none()
        if not row:
            raise HTTPException(404, "Ключ не найден")
        vault = svc.vault
        base_url = ("https://api.bybit.com" if row.network == "mainnet"
                    else "https://api-demo.bybit.com" if row.network == "demo"
                    else "https://api-testnet.bybit.com")
        creds = BybitCredentials(vault.decrypt(row.api_key_encrypted),
                                 vault.decrypt(row.api_secret_encrypted))
        client = BybitRestClient(base_url, creds)
        try:
            data = await client.wallet_balance()
            await client.close()
            return {"ok": True, "equity": data.get("list", [{}])[0].get("totalEquity")}
        except BybitAPIError as e:
            try:
                await client.close()
            except Exception:  # noqa: BLE001
                pass
            return {"ok": False, "error": str(e)}

    # ---------------- stats ----------------

    @app.get("/api/stats")
    async def stats():
        from sqlalchemy import func, select

        from ..storage.models import SignalRow, TradeRow

        out = {"model_stats": svc.model_stats.all_stats(),
               "ensemble_config": svc.cfg.ensemble.model_dump()}
        if svc.session_factory:
            async with svc.session_factory() as s:
                confirmed = (await s.execute(select(func.count()).select_from(SignalRow)
                                             .where(SignalRow.status.in_(["CONFIRMED", "EXECUTED", "CLOSED"])))).scalar() or 0
                executed = (await s.execute(select(func.count()).select_from(SignalRow)
                                            .where(SignalRow.status.in_(["EXECUTED", "CLOSED"])))).scalar() or 0
                wins = (await s.execute(select(func.count()).select_from(TradeRow)
                                        .where(TradeRow.pnl > 0))).scalar() or 0
                total = (await s.execute(select(func.count()).select_from(TradeRow))).scalar() or 0
                pnl_sum = (await s.execute(select(func.coalesce(func.sum(TradeRow.pnl), 0.0)))).scalar() or 0.0
                out["signals"] = {"confirmed": confirmed, "executed": executed}
                out["trades"] = {"total": total, "wins": wins,
                                 "win_rate": wins / total if total else None,
                                 "total_pnl": round(float(pnl_sum), 2)}
        return out

    # ---------------- server admin ----------------

    @app.get("/api/server/status")
    async def server_status():
        return svc.status()

    @app.get("/api/server/logs")
    async def server_logs(lines: int = 100):
        return {"lines": svc.logs_tail[-lines:]}

    @app.get("/api/server/config")
    async def server_config():
        return config_to_json(svc.cfg)

    @app.post("/api/server/config")
    async def server_config_set(body: dict):
        try:
            new_cfg = config_from_json(body)
        except Exception as e:
            raise HTTPException(400, f"Некорректная конфигурация: {e}")
        # критичные для текущего процесса поля не меняются на ходу
        new_cfg.data.db_url = svc.cfg.data.db_url
        new_cfg.server.port = svc.cfg.server.port
        svc.apply_config(new_cfg)
        return {"ok": True}

    @app.post("/api/server/backup")
    async def server_backup():
        """Резервная копия: конфиг + профили + сигналы/сделки в JSON."""
        backup_dir = svc.base_dir / "data" / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = backup_dir / f"cma_backup_{stamp}.json"
        payload = {"ts": int(time.time() * 1000), "config": config_to_json(svc.cfg),
                   "model_stats": svc.model_stats.all_stats()}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "path": str(path)}

    # ---------------- WebSocket ----------------

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket, token: str = ""):
        if svc.cfg.server.auth_enabled:
            user = await app.state.auth.ws_user(ws)
            if not user:
                await ws.close(code=4001)
                return
        await hub.connect(ws)
        try:
            while True:
                # клиент может пинговать; входящие сообщения игнорируются
                await ws.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(ws)

    # ---------------- SPA ----------------

    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")

    return app


TF_MINUTES_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
    "1h": 3_600_000, "2h": 7_200_000, "4h": 14_400_000, "6h": 21_600_000,
    "12h": 43_200_000, "1d": 86_400_000, "1w": 604_800_000,
}
