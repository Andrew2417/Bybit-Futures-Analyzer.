"""Единая настройка логирования CMA.

Формат: время | уровень | компонент | сообщение. Файл опционален (logs/).
"""

import logging
import logging.handlers
import os
import sys

_CONFIGURED = False

_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def setup_logging(level: str = "INFO", log_dir: str | None = None) -> None:
    """Инициализировать корневое логирование CMA. Повторные вызовы безопасны."""
    global _CONFIGURED
    root = logging.getLogger("cma")
    if _CONFIGURED:
        root.setLevel(level.upper())
        return

    root.setLevel(level.upper())
    root.propagate = False

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(console)

    if log_dir:
        try:
            os.makedirs(log_dir, exist_ok=True)
            fh = logging.handlers.RotatingFileHandler(
                os.path.join(log_dir, "cma.log"), maxBytes=5_000_000, backupCount=5, encoding="utf-8"
            )
            fh.setFormatter(logging.Formatter(_FORMAT))
            root.addHandler(fh)
        except OSError:  # pragma: no cover - недоступная файловая система
            root.warning("Не удалось открыть файл логов в %s", log_dir)

    # Приглушить шум сторонних библиотек
    for noisy in ("httpx", "httpcore", "websockets", "uvicorn.access", "aiosqlite"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"cma.{name}")
