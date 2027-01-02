"""Конфигурация CMA.

Все настройки системы собраны в AppConfig (pydantic). Профили настроек
(см. раздел 6 ТЗ) хранятся в БД как сериализованные JSON-копии AppConfig,
активный профиль применяется через ConfigService с уведомлением подписчиков.

Совместимость локальной (Android/Termux) и серверной версий обеспечивается тем,
что и клиент, и сервер оперируют одной и той же схемой конфигурации.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

# Поддерживаемые таймфреймы Bybit v5 (минуты) и их REST-интервалы
TF_MINUTES = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
    "1h": 60, "2h": 120, "4h": 240, "6h": 360, "12h": 720,
    "1d": 1440, "1w": 10080,
}
TF_LABELS = list(TF_MINUTES.keys())


class BybitConfig(BaseModel):
    """Подключение к Bybit v5."""

    base_url: str = "https://api.bybit.com"
    ws_public_url: str = "wss://stream.bybit.com/v5/public/linear"
    # Demo Trading окружение Bybit (отдельный base URL)
    demo_base_url: str = "https://api-demo.bybit.com"
    demo_ws_public_url: str = "wss://stream-demo.bybit.com/v5/public/linear"
    testnet_base_url: str = "https://api-testnet.bybit.com"
    recv_window_ms: int = 5000
    request_timeout_s: float = 10.0
    max_kline_limit: int = 1000
    # Канал подключения: mainnet / demo / testnet. Реальные средства — только mainnet.
    network: str = "mainnet"

    @field_validator("network")
    @classmethod
    def _check_network(cls, v: str) -> str:
        if v not in {"mainnet", "demo", "testnet"}:
            raise ValueError("network должен быть mainnet|demo|testnet")
        return v

    def rest_url(self) -> str:
        if self.network == "demo":
            return self.demo_base_url
        if self.network == "testnet":
            return self.testnet_base_url
        return self.base_url

    def ws_url(self) -> str:
        if self.network == "demo":
            return self.demo_ws_public_url
        return self.ws_public_url


class DataConfig(BaseModel):
    """Источник рыночных данных и кэш."""

    # Автономный демо-режим: данные идут от встроенного мок-сервера Bybit
    # (cma/bybit/mock.py). Это тестовая подстановка для разработки/CI/офлайн-проверки
    # интерфейса — НЕ реальные рыночные данные и никогда не используется для торговли.
    offline_demo: bool = False
    cache_dir: str = "data"
    db_url: str = ""  # пусто => sqlite+aiosqlite:///<cache_dir>/cma.sqlite
    kline_fetch_limit: int = 1000
    keep_candles_bars: int = 3000  # сколько баров держать в памяти на пару symbol/tf


class TradingConfig(BaseModel):
    """Торговые параметры."""

    # OFF | LIVE_TESTING | DEMO | REAL
    mode: str = "LIVE_TESTING"
    symbols: list[str] = Field(default_factory=lambda: ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    timeframes: list[str] = Field(default_factory=lambda: ["15m", "1h"])
    leverage: int = 3
    margin_mode: str = "isolated"  # isolated | cross
    position_mode: str = "one_way"  # one_way | hedge (реализован one_way)
    auto_trade_enabled: bool = True          # исполнение сигналов
    analysis_enabled: bool = True            # анализ работает даже при отключённом исполнении
    scan_mode: str = "watchlist"             # watchlist | top_volume
    scan_top_n: int = 10                     # сколько ликвидных инструментов сканировать в top_volume
    min_liquidity_turnover_24h: float = 20_000_000.0  # отсечение неликвидных пар
    entry_slippage_bps: float = 2.0          # ожидаемое проскальзывание (bps) для оценки
    fee_taker_bps: float = 5.5               # комиссия тейкера Bybit linear (bps)
    fee_maker_bps: float = 2.0

    @field_validator("mode")
    @classmethod
    def _check_mode(cls, v: str) -> str:
        if v not in {"OFF", "LIVE_TESTING", "DEMO", "REAL"}:
            raise ValueError("mode должен быть OFF|LIVE_TESTING|DEMO|REAL")
        return v


class RiskConfig(BaseModel):
    """Risk Management Engine (раздел 10 ТЗ)."""

    risk_per_trade_pct: float = 1.0        # риск на сделку, % от капитала
    max_open_positions: int = 3
    daily_loss_limit_pct: float = 5.0      # стоп на день
    max_drawdown_pct: float = 15.0         # глобальный kill-switch
    max_leverage: int = 10
    min_rr: float = 1.2                    # минимальный Risk/Reward
    min_notional: float = 5.0              # минимальный номинал ордера Bybit
    max_notional_pct_equity: float = 50.0
    cooldown_after_loss_minutes: int = 0   # пауза после убыточной сделки
    move_sl_to_be_at_rr: float = 1.0       # перенос SL в безубыток при достижении 1R (0 = выкл)
    trailing_stop_atr_mult: float = 0.0    # трейлинг по ATR (0 = выкл)
    close_positions_on_kill: bool = False  # закрывать позиции при срабатывании kill-switch


class EnsembleConfig(BaseModel):
    """AI Ensemble Engine (раздел 5 ТЗ)."""

    # Базовые веса модулей. Отключение модуля -> нормировка по активным.
    module_weights: dict[str, float] = Field(default_factory=lambda: {
        "technical": 1.0, "price_action": 1.0, "volume": 0.8, "order_flow": 0.7,
        "futures": 0.8, "volatility": 0.5, "predictive": 1.2,
    })
    min_active_modules: int = 3            # ниже — сигналы блокируются
    merge_algorithm: str = "weighted_vote" # weighted_vote | majority | confidence_weighted
    sigmoid_gain: float = 6.0              # крутизна перевода net-голоса в вероятность
    adaptive_weights: bool = True
    adaptive_window: int = 100             # сколько последних прогнозов учитывать
    adaptive_floor: float = 0.6            # границы адаптивного множителя
    adaptive_ceiling: float = 1.6


class QualityConfig(BaseModel):
    """Порог качества сигналов (раздел 7 ТЗ). 0..100."""

    threshold_global: float = 65.0
    threshold_long: float = 0.0            # 0 => использовать global
    threshold_short: float = 0.0
    # per-timeframe и per-symbol пороги: {"15m": 70, "BTCUSDT": 75}
    thresholds_by_tf: dict[str, float] = Field(default_factory=dict)
    thresholds_by_symbol: dict[str, float] = Field(default_factory=dict)
    require_news_confirmation: bool = True  # INSUFFICIENT-новости не дают исполнять сигнал
    quality_weights: dict[str, float] = Field(default_factory=lambda: {
        "probability": 0.45, "agreement": 0.20, "regime_fit": 0.10,
        "rr": 0.10, "news": 0.15,
    })


class NewsConfig(BaseModel):
    """News & Event Analysis Engine (модуль 9 ТЗ)."""

    enabled: bool = True
    fetch_interval_minutes: int = 10
    max_age_hours: float = 24.0            # учёт свежести новостей
    block_score: float = -1.5              # итоговый сентимент ниже => блок сигнала
    neutral_score: float = 0.15            # |score| ниже => «недостаточно данных»
    critical_pause_minutes: int = 120      # пауза при критическом событии
    sources: list[str] = Field(default_factory=lambda: [
        "https://www.coindesk.com/arc/outboundfeeds/rss/",
        "https://cointelegraph.com/rss",
        "https://decrypt.co/feed",
        "https://cryptoslate.com/feed/",
        "https://bitcoinmagazine.com/feed",
    ])


class NotificationConfig(BaseModel):
    webhook_url: str = ""                  # произвольный HTTP-хук (POST JSON)
    telegram_bot_token: str = ""           # опционально; вводится в UI
    telegram_chat_id: str = ""
    levels: list[str] = Field(default_factory=lambda: ["signal", "trade", "risk", "system"])


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    auth_enabled: bool = True
    jwt_secret: str = ""                   # пусто => генерируется и сохраняется в data/
    session_ttl_hours: int = 24 * 7
    cors_origins: list[str] = Field(default_factory=list)


class MLConfig(BaseModel):
    """Обучение Predictive AI (разделы 4/13 ТЗ)."""

    models_dir: str = "models"
    seq_len: int = 32
    horizon_bars: int = 8                  # горизонт прогноза в барах
    tp_atr_mult: float = 2.0               # барьеры для разметки и расчёта SL/TP
    sl_atr_mult: float = 1.0
    retrain_interval_hours: int = 24
    min_train_samples: int = 600
    validation_fraction: float = 0.2
    gru_epochs: int = 6                    # эпохи обучения numpy-GRU
    gru_hidden: int = 16
    random_seed: int = 42
    # Переобучение никогда не заменяет рабочую модель без проверки (раздел 13 ТЗ)
    promote_min_improvement: float = 0.02  # требуется +2% метрики качества на валидации


class AppConfig(BaseModel):
    """Полная конфигурация CMA. Сериализуется в профиль настроек."""

    bybit: BybitConfig = Field(default_factory=BybitConfig)
    data: DataConfig = Field(default_factory=DataConfig)
    trading: TradingConfig = Field(default_factory=TradingConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    ensemble: EnsembleConfig = Field(default_factory=EnsembleConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
    news: NewsConfig = Field(default_factory=NewsConfig)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    ml: MLConfig = Field(default_factory=MLConfig)

    # ---------- утилиты ----------

    def db_url_resolved(self, base_dir: Path) -> str:
        if self.data.db_url:
            return self.data.db_url
        sqlite_path = Path(self.data.cache_dir) / "cma.sqlite"
        if not sqlite_path.is_absolute():
            sqlite_path = base_dir / sqlite_path
        return f"sqlite+aiosqlite:///{sqlite_path}"

    def threshold_for(self, symbol: str, tf: str, side: str) -> float:
        """Резолвинг порога качества: symbol > tf > side > global."""
        q = self.quality
        v = q.thresholds_by_symbol.get(symbol)
        if v is not None:
            return float(v)
        v = q.thresholds_by_tf.get(tf)
        if v is not None:
            return float(v)
        if side.upper() == "LONG" and q.threshold_long > 0:
            return float(q.threshold_long)
        if side.upper() == "SHORT" and q.threshold_short > 0:
            return float(q.threshold_short)
        return float(q.threshold_global)


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def config_from_json(payload: dict[str, Any]) -> AppConfig:
    """Построить конфиг из JSON (частичные данных допускаются — глубокий merge)."""
    return AppConfig.model_validate(_deep_merge(config_to_json(AppConfig()), payload))


def config_to_json(cfg: AppConfig) -> dict[str, Any]:
    return json.loads(cfg.model_dump_json())
