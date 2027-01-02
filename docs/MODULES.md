# Модули CMA — описание и контракт

Все модули анализа реализуют `BaseModule` (`cma/analysis/base.py`) и возвращают
`ModuleResult(module, bias ∈ [-1, 1], confidence ∈ [0, 1], summary, details, ready)`.
`ready=False` исключает модуль из голосования. Каждый результат содержит
причинные признаки (только бары ≤ текущему), что исключает look-ahead bias.

Контракт `AnalysisContext` (`cma/analysis/base.py`) объединяет OHLCV, turnover,
конфиг и ленивый кэш `IndicatorPack`, переиспользуемый между модулями и барами
бэктеста.

## Аналитические модули (Hybrid AI Ensemble)

| # | `name` | Название | Что анализирует |
|---|---|---|---|
| 1 | `technical` | Technical Analysis AI | 14 индикаторов: RSI, MACD, EMA, SMA, Bollinger Bands, ATR, ADX, Stochastic, VWAP (дневной/скользящий), Ichimoku, CCI, OBV, MFI, Parabolic SAR. Тренд, импульс, перекупленность/перепроданность, точки входа |
| 2 | `price_action` | Price Action AI | Свечные модели, HH/HL/LH/LL, Break of Structure, Change of Character, support/resistance, локальные экстремумы, ложные пробои, импульсные бары |
| 3 | `volume` | Volume Analysis AI | Объёмы, Volume Profile, дельта и CVD, покупательское/продавательское давление, аномальные объёмы,Volume-подтверждение пробоев |
| 4 | `order_flow` | Order Flow AI | Стакан (bid/ask), depth, дисбаланс, крупные заявки, изменение ликвидности, агрессия тейкеров, зоны ликвидаций (из доступных публичных данных v5) |
| 5 | `futures` | Futures Market AI | Open Interest и его изменение, Funding Rate, Long/Short Ratio, ликвидации, позиционирование, спот/фьючерсный спред |
| 6 | `volatility` | Volatility AI | Историческая волатильность, ATR, изменение диапазона, волатильностные импульсы, расширение/сжатие (squeeze) |
| 7 | `regime` | Market Regime AI | Сильный аптренд/даунтренд, боковик, высокая/низкая волатильность, переходные состояния. Возвращает `fit_long`, `fit_short`, `suggested_sl/tp_atr_mult`, `suggested_rr`; **не голосует** в ансамбле, а модулирует веса и SL/TP |
| 8 | `predictive` | Predictive AI | Признаки (29 причинных фич) → ансамбль GBDT (XGBoost/LightGBM/HistGB), TinyGRU (numpy `.npz`), статистические модели. Прогноз `p_long`, `p_tp`, `p_sl`, ожидаемой амплитуды; бандлы версионируются по `(symbol, tf)` |
| 9 | `news` (News & Event Analysis Engine) | Newsfeed RSS + sentiment + significance + decay + source weights; макро/проектные события, критические события → пауза. Обязательный фильтр: `ALLOWED / BLOCKED / INSUFFICIENT / CRITICAL_PAUSE` |

## Сервисные движки

| Модуль | Файл | Ответственность |
|---|---|---|
| Event Bus | `cma/events.py` | Асинхронная шина (`publish`, `publish_nowait`, `subscribe`) для WebSocket и уведомлений |
| Config | `cma/config.py` | Pydantic-модели всех разделов, `threshold_for` (symbol > tf > side > global), JSON-сериализация с глубоким merge |
| Indicator Library | `cma/indicators/` | Чистый numpy, каузальные индикаторы и структура рынка |
| Data Engine | `cma/market/data_engine.py` | Пагинированная загрузка kline, кэш в БД, тикеры, стакан, OI/funding, сборка `AnalysisContext` |
| Screener | `cma/market/screener.py` | Рейтинг инструментов 0..100 с отсечением неликвидных пар |
| Bybit Connector | `cma/bybit/rest.py` | Подпись v5 `HMAC_SHA256(secret, ts+key+recv_window+payload)`, REST-методы; `mock.py`/`mock_client.py` — синтетический test double для `--offline-demo` |
| Ensemble Engine | `cma/ensemble/engine.py` | Нормировка весов, адаптивные множители по `ModelStats`, модуляция режимом, `weighted_vote`/`majority`/`confidence_weighted`, probabilities LONG/SHORT, agreement, ai_confidence |
| Model Stats | `cma/ensemble/stats.py` | Скользящее окно прогнозов: n, hit-rate, precision/recall/F1, win rate, avg return, profit factor, адаптивный множитель |
| Quality / Calibrator | `cma/signals/quality.py` | `BinnedCalibrator` + `compute_quality`: probability .45, agreement .20, regime .10, RR .10, news .15 → 0..100 %. Отдельно возвращает `historical_hit_rate` |
| Signal Generator | `cma/signals/generator.py` | Новостной фильтр → SL/TP по ATR и структуре → RR → калибровка → порог качества → статус (`PENDING/CONFIRMED/REJECTED`), антиспам 3 бара |
| Risk Engine | `cma/risk/engine.py` | Kill-switch, cooldown, дублирование/лимит позиций, валидность SL/TP, min RR, сайзинг по риску + lot step, плечо, номинал, запас до ликвидации, BE/trailing |
| Trading Manager | `cma/trading/manager.py` | Исполнение в 4 режимах, мониторинг SL/TP, BE/trailing, funding, неблокирующие колбэки БД |
| Paper Executor | `cma/trading/paper.py` | Taker 5.5 bps, slippage 2 bps/сторона, funding каждые 8 ч, SL приоритетнее TP на том же баре |
| Bybit Executor | `cma/trading/bybit_exec.py` | Реальные ордера, SL/TP, последиспозиции, защита от дублей |
| Backtest Engine | `cma/backtest/engine.py` | Сигнал на закрытии бара `i`, вход по `open[i+1] ± slippage`; SL до TP, funding на границах 8 ч, BE/trailing, TIMEOUT > 400 баров, `grid_search` |
| Model Store & Training | `cma/ml/training.py` | Хронологический train/valid split, triple barrier, версии `v{N}`, продвижение только при AUC ≥ incumbent + 0.02 |
| Storage | `cma/storage/` | SQLAlchemy async ORM (SQLite / PostgreSQL), реестр миграций `schema_version` |
| Notifications | `cma/notifications/engine.py` | Уровни `signal/trade/risk/system`, запись в БД, webhook, Telegram |
| Server | `cma/server/` | `EngineService` (композиция + 4 фоновых цикла), `AuthService`, `WSHub`, `create_app` (REST + WS + SPA) |
| Crypto | `cma/crypto/secrets.py` | Fernet + `master.key`, PBKDF2 пароли, запрет прав вывода

## Конфигурация модулей

Включение/отключение, параметры индикаторов, веса, таймфреймы и профили
управляются через `/api/modules/*`, `/api/quality`, `/api/profiles` и
`/api/server/config`. Отключённый модуль не влияет на остальные: веса
перераспределяются, а при числе активных модулей ниже `min_active_modules`
сигнал блокируется.
