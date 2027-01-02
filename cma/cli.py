"""CLI CMA: запуск сервера, обучение моделей, бэктест.

    python -m cma serve [--offline-demo] [--port 8000]
    python -m cma train --symbol BTCUSDT --tf 1h [--synthetic]
    python -m cma backtest --symbol BTCUSDT --tf 1h --bars 1500 [--synthetic]

--offline-demo включает автономный демо-режим: синтетические данные вместо
Bybit, торговля только виртуальная. Явно помечено в интерфейсе как демо.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from .config import AppConfig
from .logging_setup import setup_logging


def load_config(base_dir: Path) -> AppConfig:
    p = base_dir / "data" / "config.json"
    cfg = AppConfig()
    if p.exists():
        try:
            cfg = AppConfig.model_validate(json.loads(p.read_text(encoding="utf-8")))
        except Exception as e:  # noqa: BLE001
            print(f"Предупреждение: config.json повреждён ({e}), используются значения по умолчанию")
    # Переменные окружения VPS/Docker имеют приоритет над config.json
    if os.getenv("CMA_DB_URL"):
        cfg.data.db_url = os.environ["CMA_DB_URL"]
    # CMA_MASTER_KEY читается напрямую SecretsVault (Fernet); здесь не переопределяем jwt_secret
    return cfg


def save_config(base_dir: Path, cfg: AppConfig) -> None:
    p = base_dir / "data" / "config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(json.loads(cfg.model_dump_json()), ensure_ascii=False, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser("cma", description="CMA — Crypto Market Analyzer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Запустить сервер CMA (REST+WS+UI)")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--offline-demo", action="store_true",
                         help="Автономный демо-режим (синтетические данные, без сети)")
    p_serve.add_argument("--no-auth", action="store_true", help="Отключить авторизацию (только локально)")

    p_train = sub.add_parser("train", help="Обучить Predictive AI для пары")
    p_train.add_argument("--symbol", required=True)
    p_train.add_argument("--tf", required=True)
    p_train.add_argument("--synthetic", action="store_true", help="Обучить на синтетике (тест конвейера)")
    p_train.add_argument("--bars", type=int, default=4000)

    p_bt = sub.add_parser("backtest", help="Запустить бэктест")
    p_bt.add_argument("--symbol", required=True)
    p_bt.add_argument("--tf", required=True)
    p_bt.add_argument("--bars", type=int, default=1500)
    p_bt.add_argument("--synthetic", action="store_true")
    p_bt.add_argument("--threshold", type=float, default=None)
    p_bt.add_argument("--risk", type=float, default=1.0, help="риск на сделку, %%")

    args = parser.parse_args(argv)
    base_dir = Path.cwd()
    cfg = load_config(base_dir)
    setup_logging("INFO", log_dir=str(base_dir / "logs"))

    if args.cmd == "serve":
        if args.offline_demo:
            cfg.data.offline_demo = True
            # в демо-режиме новости недоступны и не должны блокировать сигналы
            cfg.quality.require_news_confirmation = False
            cfg.trading.mode = "LIVE_TESTING"
            cfg.trading.symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
            cfg.trading.timeframes = ["15m", "1h"]
        cfg.server.port = args.port
        cfg.server.host = args.host
        if args.no_auth:
            cfg.server.auth_enabled = False
        save_config(base_dir, cfg)

        import uvicorn

        from .server.app import create_app
        from .server.service import EngineService

        svc = EngineService(cfg, base_dir)
        app = create_app(svc)
        uvicorn.run(app, host=cfg.server.host, port=cfg.server.port, log_level="info")
        return 0

    if args.cmd == "train":
        from .ml.training import ModelStore, train_for_symbol
        from .server.service import EngineService

        async def run_train():
            svc = EngineService(cfg, base_dir)
            from .storage.database import init_db, make_session_factory

            svc.engine = await init_db(cfg.db_url_resolved(base_dir), base_dir)
            svc.session_factory = make_session_factory(svc.engine)
            svc.client = svc._make_client()
            svc.market = __import__("cma.market.data_engine", fromlist=["MarketDataEngine"]).MarketDataEngine(cfg, svc.client)

            async def loader(symbol, tf, bars):
                if args.synthetic:
                    from .backtest.synthetic import synthetic_ohlcv

                    return synthetic_ohlcv(args.bars, seed=args.symbol.__hash__() % 997 + 3)
                return await svc.market.get_history(symbol, tf, bars)

            report = await train_for_symbol(args.symbol, args.tf, loader, cfg, ModelStore(Path(cfg.ml.models_dir)))
            print(json.dumps({"symbol": report.symbol, "tf": report.tf, "version": report.version,
                              "promoted": report.promoted, "reason": report.reason,
                              "metrics": report.metrics, "duration_s": report.duration_s},
                             ensure_ascii=False, indent=2))

        asyncio.run(run_train())
        return 0

    if args.cmd == "backtest":
        from .analysis.registry import ModuleRegistry
        from .backtest.engine import BacktestEngine, BacktestParams
        from .news.engine import NewsEngine
        from .server.service import EngineService

        async def run_bt():
            svc = EngineService(cfg, base_dir)
            svc.client = svc._make_client()
            from .market.data_engine import MarketDataEngine

            svc.market = MarketDataEngine(cfg, svc.client)
            if args.synthetic:
                from .backtest.synthetic import synthetic_ohlcv

                data = synthetic_ohlcv(args.bars, seed=args.symbol.__hash__() % 1000 + 5)
            else:
                data = await svc.market.get_history(args.symbol, args.tf, args.bars)
            engine = BacktestEngine(cfg, ModuleRegistry(), NewsEngine(cfg.news))
            params = BacktestParams(symbol=args.symbol, tf=args.tf, risk_per_trade_pct=args.risk,
                                    quality_threshold=args.threshold, warmup_bars=230)
            res = engine.run(data, params)
            print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2)[:8000])

        asyncio.run(run_bt())
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
