"""CMA — Crypto Market Analyzer & Automated Trader.

Гибридная система анализа криптовалютного рынка и автоматической торговли
бессрочными USDT-фьючерсами (Bybit Perpetual).

Архитектура: модульные движки (Market Data, Indicators, AI-модули, Ensemble,
News, Signals, Risk, Execution, Backtest) поверх единого слоя данных.
Клиент (web/Android) общается с движком через REST + WebSocket (см. docs/API.md).
"""

__version__ = "0.1.0"
