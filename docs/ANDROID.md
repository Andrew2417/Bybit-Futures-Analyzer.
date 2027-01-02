# CMA на Android (Этап 1) и перенос на VPS (Этап 2)

## 1. Принцип совместимости

Бизнес-логика CMA целиком написана на Python в пакете `cma/` и **не зависит
от интерфейса**. Один и тот же `EngineService` работает:

- локально на Android (все движки в одном процессе, SQLite, локальные модели);
- на VPS (тот же процесс, PostgreSQL, REST + WebSocket);
- в автономном демо (`--offline-demo`, синтетические данные, без сети).

Android-клиент на Этапе 1 — тонкая оболочка над локальным движком (например,
Python-бэкенд в Termux/Pydroid или нативный UI, вызывающий локальный REST/WS
на том же контракте [API.md](API.md)). На Этапе 2 тот же клиент переключается
на удалённый адрес VPS без изменения экранов и форматов данных.

## 2. Локальное выполнение на устройстве

| Подсистема | Реализация в CMA |
|---|---|
| Индикаторы (14) | чистый `numpy`, без pandas — низкий расход RAM |
| ML-модели | `HistGradientBoosting` (sklearn) / XGBoost / LightGBM, `joblib` |
| Нейросеть | TinyGRU (numpy, веса в `.npz`), инференс на CPU |
| Хранение | SQLite (`aiosqlite`), `data/cma.sqlite` |
| Конфиг/профили | `data/config.json`, таблица `profiles` |
| Секреты | Fernet + PBKDF2, `master.key` в защищённом каталоге приложения |
| Сеть | `httpx.AsyncClient`, пагинация kline, кэш свечей |

Минимальные требования: Android 10+, 4 GB RAM, Python 3.11 (Termux:
`pkg install python numpy` + `pip install -r requirements.txt`).
Для веб-пульта локально: `python -m cma serve --offline-demo` или без флага
(реальные данные Bybit; ключи не нужны для чтения рынка и LIVE_TESTING).

## 3. Оптимизация под мобильные устройства

1. **Ограничить набор пар и таймфреймов** в `trading.symbols` / `trading.timeframes`
   (по умолчанию 3 пары × 2 ТФ). Каждый дополнительный symbol|tf умножает
   нагрузку на индикаторы и ансамбль.
2. **Окно истории**: `data.keep_candles_bars=3000`, `market.build_context(bars=400)`.
   Индикаторы рассчитываются инкрементально на одном пакете (`IndicatorPack`).
3. **Адаптивный интервал**: `analysis_interval_sec` (20 с в демо / 60 с в бою),
  ценовой цикл (price loop) 5–10 с; анализ запускается только при закрытии нового бара.
4. **Модели**: `ml.train_samples=600`, `gru_hidden=16`, `gru_epochs=6` —
   обучение на устройстве по расписанию (`retrain_interval_hours=24`) либо
   перенос обученных файлов `models/` с VPS/ПК (формат совместим).
5. **Путь к ONNX Runtime / TFLite**: экспорт `GBDTClassifier`/`TinyGRU`
   через ONNX (`skl2onnx` / `torch.onnx`) и замена инференса в
   `cma/ml/predictive.py`; контракт `ModelBundle.predict()` остаётся прежним,
   поэтому ансамбль и калибратор качества не меняются. На Android используется
   `onnxruntime-mobile` (или TFLite с квантованием INT8 для GRU).

## 4. Фоновый режим и ресурсы

Android ограничивает фоновые процессы (Doze, App Standby). Рекомендации:

- `FOREGROUND_SERVICE` с постоянным уведомлением «CMA работает» + `WAKE_LOCK`;
- `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` (пользовательское разрешение);
- `android:usesCleartextTraffic="false"`, сетевая безопасность (network_security_config) для HTTPS;
- при уходе в Doze: сервис сохраняет состояние в SQLite и продолжает
  мониторинг позиций по REST при пробуждении; critical SL/TP лучше держать
  на бирже (Bybit исполняет SL/TP на стороне сервера);
- контроль: `adb shell dumpsys meminfo`, `top -n 1`, расход трафика —
  `kline_fetch_limit=1000`, кэш свечей в БД исключает повторную загрузку.

## 5. Четыре режима на устройстве

`LIVE_TESTING` (реальные котировки, виртуальные сделки с комиссиями/проскальзыванием/funding),
`DEMO` (Bybit Demo Trading), `REAL` (Bybit Mainnet), `OFF` (только анализ).
Режимы изолированы; `kill-switch` и `pause-analysis` работают одинаково
локально и на VPS.

## 6. Перенос на VPS

См. [VPS.md](VPS.md): переносится `config.json`, `master.key`, каталог `models/`
и дамп истории; после этого смартфон работает как удалённый пульт, а торговый
процесс более не зависит от него.
