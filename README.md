# CMA — Crypto Market Analyzer & Automated Trader

Автономная интеллектуальная торговая система для бессрочных USDT-фьючерсов Bybit:
гибридный AI Ensemble из 9 аналитических модулей, обязательный новостной фильтр,
независимый Risk Management Engine, четыре изолированных режима работы, бэктест
без look-ahead bias, самообучение моделей с версионированием, REST API + WebSocket
веб-пульт управления и Android-клиент (`CMA-android.apk`, WebView + JS-мост поверх
того же API).

> **Приоритет:** качество решений, достоверность прогнозов, сохранение капитала,
> стабильность. Оценка качества сигнала — это рейтинг факторов, а не доказанная
> вероятность прибыли; реальная статистика отображается отдельно.

## Быстрый старт

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# Локальный запуск с синтетическими данными (без сети и ключей Bybit):
python -m cma serve --offline-demo --port 8000
# Открыть http://localhost:8000, создать администратора (логин/пароль ≥ 8 символов)

# Реальный запуск (данные Bybit):
python -m cma serve --port 8000
# Затем добавить API-ключ в разделе «API Bybit» (без права вывода средств)

# Бэктест и обучение из CLI:
python -m cma backtest --symbol BTCUSDT --tf 15m --bars 1000
python -m cma train --symbol BTCUSDT --tf 15m
```

Тесты: `python -m pytest -q`

## Мобильный клиент (Android)

`CMA-android.apk` — готовый APK-клиент (minSdk 26 / Android 8+, подписан, ~37 КБ):
пульт CMA в WebView, экран выбора адреса Backend, JS-мост `window.CMA` для JWT и
уведомлений, foreground-пульс `/api/health` каждые 15 секунд.

```bash
adb install -r CMA-android.apk     # или скопировать файл на телефон
# при первом запуске: http://<ip-сервера>:8000 либо https://<домен-VPS>
python scripts/build_apk.py        # пересборка APK из scripts/android/*.smali
```

Клиент не дублирует бизнес-логику: расчёты, ключи Bybit и история остаются на
Backend. Подробности и ограничения — [docs/ANDROID.md](docs/ANDROID.md).

## Четыре режима (изолированы)

| Режим | Данные | Исполнение | Комиссии / Funding |
|---|---|---|---|
| `LIVE_TESTING` | Bybit (реальные) | виртуальное | да, симуляция |
| `DEMO` | Bybit Demo Trading | реальные на демо-счёте | биржевые |
| `REAL` | Bybit Mainnet | реальные на основном счёте | биржевые |
| `OFF` | анализ работает | исполнение отключено | — |

Kill-switch (`/api/trading/stop`) мгновенно запрещает новые позиции, не останавливая
анализ; пауза анализа (`/api/trading/pause-analysis`) не останавливает мониторинг
позиций и Risk Engine.

## Архитектура

```
Bybit API ──► BybitConnector ──► MarketDataEngine ──► AnalysisContext
                                       │                    │
                          (кэш свечей, OCR/OHLCV)   ModuleRegistry (9 модулей)
                                                            │
                                  EnsembleEngine ◄──────────┘  (адаптивные веса)
                                       │                  ▲
                            NewsEngine (фильтр)     ModelStats (реальная статистика)
                                       │                  │
                        SignalGenerationEngine ──► Quality (калибровка, 0..100%)
                                       │
                              RiskEngine (гейты, сайзинг)
                                       │
                     TradingManager ───┴──► PaperExecutor | BybitExecutor
                                       │
                    SQLite / PostgreSQL ◄──► REST API + WebSocket ──► Web UI / Android
```

**Два этапа развёртывания:**

1. **Этап 1 (Android):** клиент `CMA-android.apk` (WebView + JS-мост) работает с
   Backend по REST/WS; путь «весь конвейер на устройстве» (Python в Termux/Pydroid,
   ONNX Runtime / TFLite) описан в [docs/ANDROID.md](docs/ANDROID.md).
2. **Этап 2 (VPS Ubuntu):** CMA Backend работает автономно от смартфона,
   PostgreSQL + Redis + Docker + HTTPS; Android-приложение становится удалённым
   пультом через тот же REST/WS контракт — см. [docs/VPS.md](docs/VPS.md).

Бизнес-логика не дублируется между клиентом и сервером: `EngineService` — единственная
точка композиции всех движков, а UI и CLI лишь вызывают её методы.

## Документация

- [docs/API.md](docs/API.md) — REST API, WebSocket, авторизация, контракт сигнала
- [docs/VPS.md](docs/VPS.md) — развёртывание на Ubuntu, Docker, PostgreSQL, HTTPS, миграция БД, бэкапы
- [docs/ANDROID.md](docs/ANDROID.md) — APK-клиент: сборка, установка, JS-мост, foreground-пульс; локальный запуск на устройстве и оптимизация моделей
- [docs/MODULES.md](docs/MODULES.md) — описание каждого аналитического и сервисного модуля

## Безопасность

- Пароли: PBKDF2-HMAC-SHA256; API-ключи Bybit: Fernet + мастер-ключ (`CMA_MASTER_KEY`),
  маскирование в API. Ключи с правом вывода средств отклоняются.
- Bearer-токены HMAC-SHA256 с отзывом через таблицу сессий; bootstrap администратора
  доступен только один раз.
- Web UI не содержит секретов и не хранит бизнес-логику.
