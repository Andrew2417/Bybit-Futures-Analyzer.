# CMA REST API & WebSocket — контракт клиент-сервер

Базовый URL: `http://<host>:8000` (за HTTPS см. [VPS.md](VPS.md)).
Все ответы — JSON. Формат ошибок: `{"detail": "..."}`.
Интерактивная спецификация: `/api/docs`, OpenAPI: `/api/openapi.json`.

Это **единый контракт** для веб-пульта (`cma/server/static/`) и будущего
Android-клиента: клиент не содержит бизнес-логики и не обращается напрямую
к Bybit или БД.

---

## 1. Авторизация и безопасность

Все `/api/*` требуют `Authorization: Bearer <token>`, кроме:

- `GET /api/health` — проверка состояния
- `POST /api/auth/bootstrap` — однократное создание первого администратора
- `POST /api/auth/login`
- `GET /api/auth/needs_bootstrap`
- `POST /api/auth/logout`

Токен: `base64(payload).hmac_sha256`, TTL из `server.session_ttl_hours` (по умолчанию 7 дней).
Хеш токена сохраняется в таблице `sessions` и может быть отозван.
Пароль: PBKDF2-HMAC-SHA256. Bootstrap заблокирован после создания первого пользователя.

| Метод | Путь | Тело / параметры | Ответ |
|---|---|---|---|
| GET | `/api/health` | — | `{"status":"ok","version":"0.1.0","offline_demo":false}` |
| GET | `/api/auth/needs_bootstrap` | — | `{"needs_bootstrap": bool}` |
| POST | `/api/auth/bootstrap` | `{"username","password"}` (≥8 симв.) | `{"token","expires_at"}` |
| POST | `/api/auth/login` | `{"username","password"}` | `{"token","expires_at","needs_bootstrap":false}` |
| POST | `/api/auth/logout` | Bearer | `{"ok":true}` |

---

## 2. Панель и рынок

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/dashboard` | `{"status":{...},"threshold":65,"mode_label":"...","modules":[...],"last_signals":[...],"news":[...],"equity":...,"daily_pnl":...,"open_positions":...}` |
| GET | `/api/market/tickers` | Тикеры всех доступных контрактов: `symbol,last_price,price_24h_change_pct,turnover_24h,funding_rate,open_interest,next_funding_ts` |
| GET | `/api/market/screener?limit=50` | Рейтинг инструментов 0..100: `symbol,price,change_24h_pct,turnover_24h,funding_rate,score,reasons` (исключает неликвидные пары) |
| GET | `/api/market/candles/{symbol}/{tf}?limit=200` | `"ts":[...],"open":[...],"high":[...],"low":[...],"close":[...],"volume":[...]` (по возрастанию) |

Таймфреймы: `1m 3m 5m 15m 30m 1h 2h 4h 6h 12h 1d 1w`.

---

## 3. Сигналы и качество

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/signals?status=&symbol=&limit=50` | Сохранённые сигналы (по убыванию `created_at`) |
| GET | `/api/signals/statuses` | Справочник статусов на русском (`STATUS_LABELS`) |
| POST | `/api/signals/scan` | Запустить скан watchlist по всем таймфреймам: `{"ok":true}` |

### Контракт сигнала

```json
{
  "id": "s-…", "symbol": "BTCUSDT", "pair": "BTC/USDT", "side": "LONG",
  "tf": "15m", "status": "CONFIRMED", "mode": "LIVE_TESTING",
  "price": 68120.5, "entry": 68100.0, "stop_loss": 67400.0, "take_profit": 69500.0,
  "rr": 2.0, "p_direction": 0.71, "p_tp": 0.63, "p_sl": 0.22,
  "ai_confidence": 0.78, "quality": 78.4, "historical_hit_rate": 0.58,
  "regime": "UPTREND", "regime_label": "Устойчивый восходящий тренд",
  "module_results": {}, "news_verdict": "ALLOWED", "news_summary": "...",
  "risk_verdict": "Одобрено: ...", "rationale": ["..."],
  "created_at": 1767300000000, "valid_until": 1767300900000,
  "executed_at": null, "closed_at": null, "trade_id": null, "pnl": null
}
```

Статусы: `PENDING` (Ожидает подтверждения), `CONFIRMED`, `REJECTED`, `EXECUTED`, `CLOSED`, `EXPIRED`.

**Разделение оценок (ТЗ §7):** `p_direction` — калиброванная вероятность направления,
`ai_confidence` — уверенность ансамбля, `quality` — итоговый рейтинг 0..100 %,
`historical_hit_rate` — реальная статистика успешности закрытых сделок.
Ни одна из первых трёх величин не выдаётся за доказанную вероятность прибыли.

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/quality` | Конфиг порогов: `threshold_global`, `threshold_long`, `threshold_short`, `thresholds_by_tf`, `thresholds_by_symbol`, `require_news_confirmation`, `quality_weights` |
| POST | `/api/quality` | Частичное обновление любого из полей выше |

Приоритет порога: `symbol > tf > side > global`. Новостной фильтр и Risk Engine
**не отключаются** изменением порога качества.

---

## 4. AI-модули, Ensemble, профили, статистика

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/modules` | Список модулей: `name,title,description,enabled,params,weight,stats` |
| POST | `/api/modules/{name}/toggle` | `{"enabled": bool}` — веса перераспределяются автоматически |
| POST | `/api/modules/{name}/params` | `{"params": {...}}` — параметры индикаторов/модуля |
| POST | `/api/modules/{name}/weight` | `{"weight": 0..5}`; `0` = исключить из голосования |
| GET | `/api/ensemble` | `{"config": {...}, "stats": {...}, "adaptive_multipliers": {...}}` |
| GET | `/api/stats` | `model_stats`, `ensemble_config`, `signals{confirmed,executed}`, `trades{total,wins,win_rate,total_pnl}` |
| GET | `/api/profiles` | Список сохранённых профилей |
| POST | `/api/profiles/{name}` | Сохранить текущую конфигурацию под именем |
| POST | `/api/profiles/{name}/activate` | Активировать профиль (применяется на ходу) |
| DELETE | `/api/profiles/{name}` | Удалить профиль |

Если активных модулей меньше `ensemble.min_active_modules` (по умолчанию 3),
сигнал не формируется. `regime` участвует в модуляции весов, но не голосует.

---

## 5. Новости

| Метод | Путь | Описание |
|---|---|---|
| GET | `/api/news?limit=50` | Новости: `url,source,title,summary,published_ts,source_weight,sentiment_score,macro,critical` |
| POST | `/api/news/fetch` | Принудительная загрузка RSS: `{"fetched": N, "total": N, "error": null\|str}` |

Вердикты: `ALLOWED`, `BLOCKED` (негатив для стороны), `INSUFFICIENT` (нет данных → `PENDING`),
`CRITICAL_PAUSE` (пауза открытия позиций на `critical_pause_minutes`).

---

## 6. Торговля и управление рисками

| Метод | Путь | Тело | Описание |
|---|---|---|---|
| POST | `/api/trading/mode` | `{"mode":"OFF\|LIVE_TESTING\|DEMO\|REAL"}` | Сменить режим |
| POST | `/api/trading/auto` | `{"enabled": bool}` | Вкл/выкл исполнение (анализ не останавливается) |
| POST | `/api/trading/stop` | — | Kill-switch: запрет новых позиций |
| POST | `/api/trading/resume` | — | Снять kill-switch |
| POST | `/api/trading/pause-analysis` | `{"enabled": bool}` | Пауза анализа (мониторинг позиций продолжается) |
| GET | `/api/trading/positions` | — | Открытые позиции + `unrealized_pnl` |
| POST | `/api/trading/positions/{symbol}/close` | — | Ручное закрытие |
| GET | `/api/trading/summary` | — | `mode,execution_enabled,equity,daily_pnl,kill_switch,open_positions,cooldown_until` |
| GET | `/api/history/trades?limit=100&mode=` | — | История закрытых сделок из БД |

---

## 7. Бэктест, ML, Bybit, сервер

| Метод | Путь | Описание |
|---|---|---|
| POST | `/api/backtest/run` | `{"symbol","tf","bars","initial_equity","fee_taker_bps","slippage_bps","funding_rate_avg","risk_per_trade_pct","max_open_positions","quality_threshold","warmup_bars","use_synthetic"}` → `BacktestResult` |
| GET | `/api/backtest/runs?limit=20` | История запусков |
| GET | `/api/backtest/runs/{run_id}` | Детали (кривая эквити, сделки) |
| POST | `/api/backtest/grid` | Оптимизация параметров (сетка, ограничение `max_runs`) |
| GET | `/api/ml/status` | Версии моделей по `(symbol, tf)` |
| POST | `/api/ml/train` | `{"symbol","tf","synthetic","bars"}` — обучение с валидацией |
| GET | `/api/ml/versions/{symbol}/{tf}` | История версий и метрики |
| GET | `/api/bybit/keys` | Список ключей (только `api_key_masked`) |
| POST | `/api/bybit/keys` | `{"label","network":"demo\|real","api_key","api_secret"}` — шифруется Fernet; ключи с правом вывода отклоняются (400) |
| DELETE | `/api/bybit/keys/{key_id}` | Удалить ключ |
| POST | `/api/bybit/test?key_id=` | Проверка подключения |
| GET | `/api/server/status` | Состояние движков, режим, equity, версия |
| GET | `/api/server/logs?lines=100` | Последние строки логов |
| GET | `/api/server/config` | Полная конфигурация (JSON) |
| POST | `/api/server/config` | Частичное обновление (глубокий merge) |
| POST | `/api/server/backup` | Резервная копия конфига и статистики в `data/backups/` |

---

## 8. WebSocket

Подключение: `wss://<host>/ws?token=<bearer_token>`.
Сервер рассылает события шины в реальном времени (каждое событие **один раз**
на подключённого клиента):

```json
{"type": "signal.new", "payload": {"id":"…","symbol":"BTCUSDT","side":"LONG","tf":"15m","status":"CONFIRMED","quality":78.4,…}, "ts": 1767300000000}
```

Типы событий: `signal.new`, `trade.open`, `trade.close`, `position.update`,
`risk.event`, `news.new`, `engine.status`, `notification.*`.

При обрыве клиент должен переподключаться с экспоненциальной задержкой
(веб-пульт реализует переподключение раз в 5 с).

---

## 9. Миграция клиента (Этап 1 → Этап 2)

Протокол не меняется при переносе с локального Android-движка на VPS:
Android-клиент переключается с локального `EngineService` на удалённый REST/WS
адрес. Набор эндпоинтов, форматы сигнала/сделки, профили и версии моделей
совместимы. Локальная БД переносится дампом JSON (см. [VPS.md](VPS.md)).
