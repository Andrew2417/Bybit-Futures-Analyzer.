# CMA Backend на VPS (Linux Ubuntu) — Этап 2

После переноса сервер работает **автономно**: все аналитические и торговые
процессы выполняются на VPS даже при выключенном смартфоне или отсутствии
интернета на устройстве. Android-приложение — только удалённый пульт
(REST + WebSocket, см. [API.md](API.md)).

---

## 1. Требования к VPS

- Ubuntu 22.04/24.04 LTS, 2+ vCPU, 2+ GB RAM (для GRU/GBDT и 10 пар), 20+ GB SSD
- Открытые порты: 22 (SSH), 443 (HTTPS); порт 8000 **не открывать наружу** — только через reverse proxy
- User `cma`, Python 3.11+, Docker + Compose (рекомендуемый путь) или systemd

---

## 2. Установка (Docker Compose)

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
sudo usermod -aG docker $USER && newgrp docker

git clone <репозиторий> /opt/cma && cd /opt/cma
cp .env.example .env        # задать CMA_MASTER_KEY, POSTGRES_PASSWORD, домен
docker compose -f docker/docker-compose.yml --env-file .env up -d --build
docker compose -f docker/docker-compose.yml logs -f cma
```

Compose-файл `docker/docker-compose.yml` (build context `..`) поднимает: `cma` (backend + UI), `postgres:16`,
`redis:7` (кэш/очередь уведомлений), `caddy` (автоматический HTTPS).

Переменные окружения:
- `CMA_MASTER_KEY` — 32+ байт в hex для Fernet-шифрования API-ключей (обязательно; без него ключ генерируется в `data/master.key` и должен быть забэкапен)
- `CMA_DB_URL=postgresql+asyncpg://cma:<pass>@postgres:5432/cma`
- `CMA_CONFIG_PATH=/opt/cma/data/config.json`

---

## 3. Установка без Docker (systemd + PostgreSQL)

```bash
sudo apt install -y python3.11-venv postgresql redis-server nginx certbot python3-certbot-nginx
sudo -u postgres psql -c "CREATE USER cma WITH PASSWORD 'strong-password';"
sudo -u postgres psql -c "CREATE DATABASE cma OWNER cma;"

cd /opt/cma
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

export CMA_MASTER_KEY="$(openssl rand -hex 32)"
export CMA_DB_URL="postgresql+asyncpg://cma:strong-password@127.0.0.1:5432/cma"
python -m cma serve --host 127.0.0.1 --port 8000
```

Пример `/etc/systemd/system/cma.service`:

```ini
[Unit]
Description=CMA Crypto Market Analyzer
After=network-online.target postgresql.service redis.service
Wants=network-online.target

[Service]
Type=simple
User=cma
WorkingDirectory=/opt/cma
Environment=CMA_MASTER_KEY=<hex>
Environment=CMA_DB_URL=postgresql+asyncpg://cma:<pass>@127.0.0.1:5432/cma
ExecStart=/opt/cma/.venv/bin/python -m cma serve --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5
MemoryMax=2G
CPUQuota=180%

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now cma
sudo journalctl -u cma -f
```

### HTTPS (nginx + Certbot)

```nginx
server {
    listen 80;
    server_name cma.example.com;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";   # WebSocket
        proxy_read_timeout 3600s;
        client_max_body_size 10m;
    }
}
```

```bash
sudo certbot --nginx -d cma.example.com
```

---

## 4. Миграция локальной БД (Android → PostgreSQL)

Схема SQLite и PostgreSQL одинакова (ORM `cma/storage/models.py`), а перенос
данных выполняется через JSON-дамп, чтобы не зависеть от диалекта:

1. На локальном устройстве: `POST /api/server/backup` → `data/backups/cma_backup_*.json`
   (конфиг, профили, статистика моделей). Для истории сигналов/сделок — выгрузка
   таблиц `signals`, `trades`, `model_stats`, `predictions`, `news_items`, `profiles`.
2. Скопировать `config.json`, `master.key` (или задать тот же `CMA_MASTER_KEY`),
   каталог `models/` (версии ML-моделей) и дамп на VPS.
3. На VPS задать `CMA_DB_URL=postgresql+asyncpg://...` и запустить сервер:
   `init_db()` создаст таблицы и применит реестр миграций `cma/storage/database.py`.
4. Загрузить дамп в PostgreSQL; проверить `GET /api/stats` и `GET /api/ml/status`.
5. Сохранить тот же `CMA_MASTER_KEY` — иначе зашифрованные API-ключи не расшифруются.

Модели совместимы между версиями: `ModelStore` хранит
`{models_dir}/{SYMBOL}_{TF}/v{N}/` с `meta.json` и `active.json`; новая версия
продвигается только при улучшении AUC на валидации не менее чем на
`promote_min_improvement` (0.02).

---

## 5. Безопасность и эксплуатация

- **Авторизация:** создайте администратора сразу после первого запуска
  (`/api/auth/bootstrap` доступен один раз). Пароль ≥ 8 символов, PBKDF2.
- **API-ключи Bybit:** только `read` + `trade`, **без вывода средств**
  (`validate_bybit_key_permissions` отклоняет `withdraw/withdrawal/wallet_transfer`).
  Хранятся в Fernet-шифровании, в API возвращается только маска.
- **HTTPS обязателен** для удалённого доступа; WebSocket использует `wss://`.
- **CORS:** ограничить `server.cors_origins` доменом пульта.
- **Мониторинг:** `GET /api/health`, `GET /api/server/status`, `GET /api/server/logs`,
  событийная шина `engine.status`; `Restart=always` (systemd) или `restart: unless-stopped` (Docker).
- **Резервное копирование:** `POST /api/server/backup` + ежедневный `pg_dump`
  + копия `master.key` и `models/` в защищённое хранилище.
- **Изоляция режимов:** `LIVE_TESTING`, `DEMO`, `REAL` используют раздельное
  состояние исполнения; для `REAL` рекомендуется отдельный ключ с лимитом и
  включённый kill-switch (`/api/trading/stop`).

---

## 6. Проверка после развёртывания

```bash
curl https://cma.example.com/api/health
# авторизация, скан, проверка сигналов:
curl -H "Authorization: Bearer <token>" https://cma.example.com/api/dashboard
curl -X POST -H "Authorization: Bearer <token>" https://cma.example.com/api/signals/scan
python -m pytest -q
```
