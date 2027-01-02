# CMA на Android (Этап 1) и перенос на VPS (Этап 2)

## 0. Готовый APK-клиент (собран в репозитории)

В корне лежит `CMA-android.apk` (~37 КБ, `com.cma.analyzer` 1.0.0, minSdk 26 /
Android 8+, targetSdk 30, подписан отладочным ключом `.build_apk/cma-debug.jks`,
схемы подписи v2 + v3). Это полноценный Android-клиент CMA: WebView с тем же
веб-пультом, что отдаёт Backend, плюс нативная обвязка.

**Что умеет приложение**

| Компонент | Назначение |
|---|---|
| `CmaActivity` | WebView во весь экран, канал уведомлений `channel_cma`, двойное нажатие «Назад» для выхода |
| `CmaActivity$Bridge` | JS-мост `window.CMA`: `getServerUrl/setServerUrl`, `getToken/setToken`, `openExternal`, `notify`, `getDeviceInfo` — все ответы в JSON `{"ok":..,"value":..}` |
| `CmaActivity$Client` | при ошибке загрузки главного фрейма открывает экран ввода адреса Backend вместо пустой страницы ошибки |
| `CmaActivity$Chrome` | заголовок окна = заголовок страницы пульта |
| `CmaPulseService` + `$Pulse` | foreground-уведомление «CMA — мониторинг связи» и `GET <url>/api/health` каждые 15 с (таймаут 2 с) |

**Архитектурное ограничение (честно):** APK — это **клиент**, а не сервер.
Python-движки CMA (numpy/scikit-learn/pandas-free индикаторы, ML, Risk Engine)
физически не могут исполняться внутри APK: Android не содержит Python-рантайма,
а сборка APK здесь идёт без Gradle/Chaquopy. Поэтому все расчёты, ключи Bybit и
история сделок живут на Backend (VPS или ПК/сервер в локальной сети), а приложение
даёт доступ к тому же пульту с телефона. Никакой логики в клиенте не дублируется:
контракт — [API.md](API.md). Полный сценарий «сервер в кармане» описан в разделе 6.

**Установка**

```bash
# по USB (adb из android-tools) или просто скопировать файл на телефон
adb install -r CMA-android.apk
```

При первом запуске приложение просит адрес Backend, например
`http://192.168.1.100:8000` (телефон и сервер в одной сети) или
`https://cma.example.com` (VPS с HTTPS). Адрес и JWT-сессия сохраняются в
`SharedPreferences` (`cma_settings`), при недоступности сервера экран настройки
открывается снова. Кнопка «Назад» на экране пульта не закрывает приложение
случайно — нужно двойное нажатие.

**Сборка APK из исходников** (без Android SDK, только JDK + aapt2 + smali)

```bash
pip install jdk4py androguard
python scripts/fetch_apk_tools.py     # один раз: aapt2, android-33.jar, smali/baksmali, apksigner
python scripts/check_smali.py scripts/android   # статическая проверка регистров/ссылок
python scripts/build_apk.py           # -> CMA-android.apk (aapt2 + smali + apksigner)
```

Исходники клиента — `scripts/android/*.smali` и `cma/server/static/bridge.js`
(мост отдаётся Backend по `/bridge.js`, поэтому один и тот же файл работает и в
браузере, и внутри WebView). Проверки в тестах: `tests/test_android_client.py`,
`tests/js/bridge.test.mjs`. Каталог `.build_apk/` (инструменты, keystore, DEX) в
Git не хранится и пересоздаётся скриптами.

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
