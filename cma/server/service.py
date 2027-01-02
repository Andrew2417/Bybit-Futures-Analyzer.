"""EngineService — сборка и жизненный цикл всех движков CMA.

Единственная точка композиции: конфиг, БД, Bybit-клиент, Market Data Engine,
модули анализа, Ensemble, новости, сигнальный движок, Risk, Trading Manager,
уведомления, ML-хранилище и фоновые циклы. Используется и сервером (REST/WS),
и CLI — клиент (web/Android) никогда не дублирует бизнес-логику.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from pathlib import Path
from typing import Any

from ..analysis.registry import ModuleRegistry
from ..backtest.engine import BacktestEngine
from ..config import AppConfig, config_to_json
from ..crypto.secrets import SecretsVault
from ..ensemble.engine import EnsembleEngine
from ..ensemble.stats import ModelStats
from ..events import Event, bus
from ..logging_setup import get_logger
from ..market.data_engine import MarketDataEngine
from ..market.screener import InstrumentScreener
from ..ml.predictive import PredictiveModule
from ..ml.training import ModelStore
from ..news.engine import NewsEngine
from ..risk.engine import RiskEngine
from ..signals.generator import SignalGenerationEngine
from ..signals.models import STATUS_CONFIRMED, STATUS_EXECUTED, STATUS_EXPIRED, Signal
from ..signals.quality import SignalCalibrator
from ..storage.database import init_db, make_session_factory
from ..trading.bybit_exec import BybitExecutor
from ..trading.manager import TradingManager
from ..trading.paper import PaperExecutor
from ..bybit.rest import BybitCredentials, BybitRestClient
from ..bybit.mock_client import MockBybitClient

log = get_logger("service")


class EngineService:
    def __init__(self, cfg: AppConfig, base_dir: Path) -> None:
        self.cfg = cfg
        self.base_dir = Path(base_dir)
        self.session_factory = None
        self.engine = None
        self.client = None
        self.market: MarketDataEngine | None = None
        self.screener: InstrumentScreener | None = None
        self.registry = ModuleRegistry()
        self.model_stats = ModelStats(window=cfg.ensemble.adaptive_window)
        self.ensemble = EnsembleEngine(cfg.ensemble, self.model_stats)
        self.calibrator = SignalCalibrator()
        self.news = NewsEngine(cfg.news)
        self.risk = RiskEngine(cfg.risk)
        self.paper = PaperExecutor(fee_taker_bps=cfg.trading.fee_taker_bps,
                                   slippage_bps=cfg.trading.entry_slippage_bps)
        self.bybit_exec: BybitExecutor | None = None
        self.trading: TradingManager | None = None
        self.generator: SignalGenerationEngine | None = None
        self.model_store = ModelStore(Path(cfg.ml.models_dir))
        self.vault = SecretsVault(self.base_dir / "data" / "master.key")
        self.predictive_module = PredictiveModule(None)
        self.registry.modules[self.predictive_module.name] = self.predictive_module
        self.registry.enabled.add("predictive")

        self.last_prices: dict[str, float] = {}
        self.last_closed_bar: dict[str, int] = {}
        self.logs_tail: list[str] = []
        self._tasks: list[asyncio.Task] = []
        self.analysis_running = True
        self._last_signals: dict[str, Signal] = {}
        # Реальная история закрытых сделок для расчёта исторического hit-rate
        self._closed_history: deque[dict] = deque(maxlen=2000)

    # ---------------- жизненный цикл ----------------

    async def start(self) -> None:
        Path(self.cfg.data.cache_dir or "data").mkdir(exist_ok=True, parents=True)
        self.engine = await init_db(self.cfg.db_url_resolved(self.base_dir), self.base_dir)
        self.session_factory = make_session_factory(self.engine)

        self.client = self._make_client()
        self.market = MarketDataEngine(self.cfg, self.client, self.session_factory)
        self.screener = InstrumentScreener(self.market)
        creds = getattr(self.client, "creds", None)
        if (not self.cfg.data.offline_demo
                and self.cfg.bybit.network in {"demo", "mainnet", "testnet"}
                and creds is not None and creds.api_key):
            self.bybit_exec = BybitExecutor(self.client, self.cfg.trading.leverage,
                                            self.cfg.trading.margin_mode)
        self.trading = TradingManager(
            self.cfg, self.risk, self.paper, self.bybit_exec,
            persist_trade=self._persist_trade_open,
            close_trade=self._persist_trade_close,
        )
        self.generator = SignalGenerationEngine(
            self.registry, self.ensemble, self.news, self.cfg,
            calibrator=self.calibrator,
            history_cb=self._signal_history_hit_rate,
        )
        # Применить активный Predictive-бандл
        self._load_predictive_bundles()

        await self.market.load_instruments()
        notif = NotificationEngineHolder(self)
        await notif.start()

        self._tasks += [
            asyncio.create_task(self._price_loop(), name="price_loop"),
            asyncio.create_task(self._analysis_loop(), name="analysis_loop"),
            asyncio.create_task(self._news_loop(), name="news_loop"),
            asyncio.create_task(self._maintenance_loop(), name="maintenance_loop"),
        ]
        # Новости не должны блокировать старт сервера (RSS может быть недоступен).
        if not self.cfg.data.offline_demo and self.cfg.news.enabled:
            self._tasks.append(asyncio.create_task(self._fetch_news_safe(), name="initial_news"))
        bus.publish_nowait(Event("engine.status", {"status": "started", "mode": self.cfg.trading.mode,
                                                   "offline_demo": self.cfg.data.offline_demo}))
        log.info("CMA Engine запущен (режим %s, offline_demo=%s)",
                 self.cfg.trading.mode, self.cfg.data.offline_demo)

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks.clear()
        if self.client:
            await self.client.close()
        if self.engine:
            await self.engine.dispose()
        bus.publish_nowait(Event("engine.status", {"status": "stopped"}))
        log.info("CMA Engine остановлен")

    def _make_client(self):
        if self.cfg.data.offline_demo:
            return MockBybitClient()
        creds = BybitCredentials()  # ключи подключаются через UI/API (хранятся зашифрованно)
        return BybitRestClient(self.cfg.bybit.rest_url(), creds,
                               self.cfg.bybit.recv_window_ms, self.cfg.bybit.request_timeout_s)

    def _load_predictive_bundles(self) -> None:
        loaded = 0
        for symbol in self.cfg.trading.symbols:
            for tf in self.cfg.trading.timeframes:
                bundle = self.model_store.load_active(symbol, tf)
                if bundle:
                    self.predictive_module.bundles[(symbol, tf)] = bundle
                    loaded += 1
        if loaded:
            self.predictive_module.bundle = next(iter(self.predictive_module.bundles.values()))
            log.info("Загружено Predictive-бандлов: %d", loaded)

    # ---------------- утилиты ----------------

    def signal_history_hit_rate(self, symbol: str, tf: str, side: str, _q: float) -> float | None:
        if not self.session_factory:
            return None
        return None  # заполняется асинхронно в maintenance_loop из БД (см. /api/stats)

    async def _persist_trade_open(self, trade: dict) -> None:
        from ..storage.models import TradeRow

        if not self.session_factory:
            return
        async with self.session_factory() as s:
            s.add(TradeRow(**{k: trade.get(k) for k in
                              ("id", "signal_id", "mode", "symbol", "side", "qty", "entry_price",
                               "stop_loss", "take_profit", "leverage", "status", "opened_at",
                               "exit_reason", "external_order_id", "meta")}))
            await s.commit()

    async def _persist_trade_close(self, trade_id: str, patch: dict) -> None:
        pass  # закрывается через update в мониторинге (см. ниже)

    async def _persist_signal(self, signal: Signal) -> None:
        from sqlalchemy import select, update

        from ..storage.models import SignalRow

        if not self.session_factory:
            return
        d = signal.to_dict()
        d["mfe_pct"] = d.pop("max_favorable_excursion_pct", None)
        d["mae_pct"] = d.pop("max_adverse_excursion_pct", None)
        async with self.session_factory() as s:
            exists = await s.execute(select(SignalRow).where(SignalRow.id == signal.id))
            if exists.scalar_one_or_none():
                await s.execute(update(SignalRow).where(SignalRow.id == signal.id).values(**d))
            else:
                s.add(SignalRow(**d))
            await s.commit()

    # ---------------- фоновые циклы ----------------

    async def _price_loop(self) -> None:
        interval = 5.0 if self.cfg.data.offline_demo else 10.0
        while True:
            try:
                symbols = set(self.cfg.trading.symbols)
                if self.cfg.trading.scan_mode == "top_volume" and self.screener:
                    try:
                        symbols.update(await self.screener.top_symbols(self.cfg.trading.scan_top_n))
                    except Exception as e:  # noqa: BLE001
                        log.debug("Screener недоступен: %s", e)
                tickers = await self.market.get_tickers()
                prices = {t.symbol: t.last_price for t in tickers if t.last_price == t.last_price}
                funding = {t.symbol: t.funding_rate for t in tickers}
                if prices:
                    self.last_prices.update({s: prices[s] for s in symbols if s in prices})
                    self.trading.note_prices(self.last_prices)
                    closed = await self.trading.monitor_positions(
                        self.last_prices,
                        funding_rates={s: funding.get(s) for s in symbols if s in funding},
                    )
                    for c in closed:
                        await self._on_trade_closed(c)
                    bus.publish_nowait(Event("position.update", {
                        "prices": {s: prices[s] for s in symbols if s in prices},
                        "equity": self.trading.state.equity,
                    }))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("price_loop: %s", e)
            await asyncio.sleep(interval)

    async def _analysis_loop(self) -> None:
        while True:
            try:
                if self.cfg.trading.analysis_enabled and self.analysis_running:
                    await self._analyze_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("analysis_loop: %s", e)
            await asyncio.sleep(20.0 if self.cfg.data.offline_demo else 60.0)

    async def _analyze_once(self) -> None:
        pairs = [(s, tf) for s in self.cfg.trading.symbols for tf in self.cfg.trading.timeframes]
        for symbol, tf in pairs:
            try:
                ctx = await self.market.build_context(symbol, tf, bars=400)
                if ctx.n < 220:
                    continue
                last_bar = int(ctx.ts[-1])
                key = f"{symbol}|{tf}"
                if self.last_closed_bar.get(key) == last_bar:
                    continue  # бар ещё не закрылся
                self.last_closed_bar[key] = last_bar
                signal, decision = self.generator.generate(ctx)
                if signal is None:
                    continue
                self._last_signals[key] = signal
                await self._persist_signal(signal)
                bus.publish_nowait(Event("signal.new", {
                    "id": signal.id, "symbol": signal.symbol, "side": signal.side,
                    "tf": signal.tf, "status": signal.status, "quality": signal.quality,
                    "p_direction": signal.p_direction, "price": signal.price,
                    "entry": signal.entry, "stop_loss": signal.stop_loss,
                    "take_profit": signal.take_profit, "regime": signal.regime_label,
                    "news": signal.news_verdict,
                }))
                if signal.status == STATUS_CONFIRMED and self.trading.execution_enabled:
                    risk_decision = await self.trading.execute_signal(signal)
                    if risk_decision.approved:
                        signal.status = STATUS_EXECUTED
                        await self._persist_signal(signal)
            except Exception as e:  # noqa: BLE001
                log.warning("Анализ %s|%s: %s", symbol, tf, e)

    async def _fetch_news_safe(self) -> None:
        try:
            await self.news.fetch_all()
        except Exception as e:  # noqa: BLE001
            log.warning("Первая загрузка новостей не удалась: %s", e)

    async def _news_loop(self) -> None:
        interval = max(self.cfg.news.fetch_interval_minutes, 1) * 60
        if self.cfg.data.offline_demo:
            interval = 3600  # в демо-режиме сеть недоступна
        while True:
            await asyncio.sleep(interval)
            if self.news.config.enabled and not self.cfg.data.offline_demo:
                fresh = await self.news.fetch_all()
                if fresh:
                    for it in self.news.items[:fresh]:
                        bus.publish_nowait(Event("news.new", {"title": it.title, "url": it.url}))

    async def _maintenance_loop(self) -> None:
        while True:
            try:
                now = int(time.time() * 1000)
                for key, sig in list(self._last_signals.items()):
                    if sig.status == STATUS_CONFIRMED and sig.valid_until and sig.valid_until < now:
                        sig.status = STATUS_EXPIRED
                        await self._persist_signal(sig)
                        bus.publish_nowait(Event("signal.update", {"id": sig.id, "status": sig.status}))
                # синхронизация статистики модулей в БД
                await self._sync_model_stats()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("maintenance_loop: %s", e)
            await asyncio.sleep(30)

    async def _sync_model_stats(self) -> None:
        if not self.session_factory:
            return
        from sqlalchemy import delete

        from ..storage.models import ModelStatsRow

        all_stats = self.model_stats.all_stats()
        try:
            async with self.session_factory() as s:
                await s.execute(delete(ModelStatsRow))
                for name, st in all_stats.items():
                    s.add(ModelStatsRow(module=name, predictions=st.get("predictions", 0),
                                        resolved=st.get("resolved", 0),
                                        hit_rate=st.get("hit_rate", 0.0),
                                        precision_up=st.get("precision_up", 0.0),
                                        recall_up=st.get("recall_up", 0.0),
                                        f1_up=st.get("f1_up", 0.0),
                                        win_rate=st.get("win_rate", 0.0),
                                        avg_return=st.get("avg_return", 0.0),
                                        profit_factor=st.get("profit_factor", 0.0),
                                        updated_at=int(time.time() * 1000)))
                await s.commit()
        except Exception as e:  # noqa: BLE001
            log.debug("Статистика модулей не сохранена: %s", e)

    def _signal_history_hit_rate(self, symbol: str, tf: str, direction: str,
                                 quality: float = 0.0) -> float | None:
        """Реальная историческая доля прибыльных сделок по symbol/side (и quality, если задан).

        Отделена от субъективной оценки AI: см. раздел 7 ТЗ.
        """
        matches = [r for r in self._closed_history
                   if r.get("symbol") == symbol and r.get("side") == direction
                   and (not tf or not r.get("tf") or r.get("tf") == tf)
                   and (quality <= 0 or (r.get("quality") or 0) >= quality - 10)
                   and r.get("pnl") is not None]
        if len(matches) < 5:
            return None
        wins = sum(1 for r in matches if r["pnl"] > 0)
        return round(wins / len(matches), 4)

    async def _on_trade_closed(self, closed: dict) -> None:
        self._closed_history.append({
            "symbol": closed.get("symbol"), "side": closed.get("side"),
            "tf": closed.get("tf"), "quality": closed.get("quality"),
            "pnl": closed.get("pnl"), "reason": closed.get("reason"),
        })
        if not self.session_factory:
            return
        from sqlalchemy import select, update

        from ..storage.models import TradeRow

        try:
            async with self.session_factory() as s:
                res = await s.execute(select(TradeRow).where(TradeRow.id == closed.get("trade_id", "")))
                row = res.scalar_one_or_none()
                if row:
                    row.status = "CLOSED"
                    row.pnl = closed.get("pnl")
                    row.exit_price = closed.get("exit_price")
                    row.exit_reason = closed.get("reason", "")
                    row.closed_at = int(time.time() * 1000)
                    await s.commit()
        except Exception as e:  # noqa: BLE001
            log.debug("Закрытие сделки не записано: %s", e)

    # ---------------- конфиг ----------------

    def apply_config(self, new_cfg: AppConfig) -> None:
        self.cfg = new_cfg
        self.ensemble.config = new_cfg.ensemble
        self.risk.cfg = new_cfg.risk
        self.news.config = new_cfg.news
        self.paper.fee_rate = new_cfg.trading.fee_taker_bps / 10_000
        self.paper.slippage = new_cfg.trading.entry_slippage_bps / 10_000
        self.model_stats.window = new_cfg.ensemble.adaptive_window
        log.info("Конфигурация применена (профиль обновлён)")

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.cfg.trading.mode,
            "analysis_enabled": self.cfg.trading.analysis_enabled and self.analysis_running,
            "auto_trade": self.cfg.trading.auto_trade_enabled,
            "offline_demo": self.cfg.data.offline_demo,
            "bybit_configured": bool(self.cfg.data.offline_demo) or bool(self.client.creds.api_key) if self.client else False,
            "symbols": self.cfg.trading.symbols,
            "timeframes": self.cfg.trading.timeframes,
            "threshold": self.cfg.quality.threshold_global,
            "news_items": len(self.news.items),
            "news_last_fetch": self.news.last_fetch_ts,
            "news_critical_until": self.news.critical_until_ts,
            "trading": self.trading.summary() if self.trading else {},
            "last_prices": dict(list(self.last_prices.items())[:30]),
            "version": "0.1.0",
        }


class NotificationEngineHolder:
    """Холдер, чтобы не тащить цикл импортов: подписка NotificationEngine на шину."""

    def __init__(self, svc: EngineService) -> None:
        from ..notifications.engine import NotificationEngine

        self.engine = NotificationEngine(svc.cfg.notifications, svc.session_factory)

    async def start(self) -> None:
        await self.engine.start()
