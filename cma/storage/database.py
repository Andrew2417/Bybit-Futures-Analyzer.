"""Слой хранения CMA: async-движок SQLAlchemy + менеджер миграций.

SQLite (aiosqlite) — локальная/Android версия; PostgreSQL (asyncpg) — VPS.
URL БД задаётся в конфиге data.db_url. Миграции — нумерованные Python-функции
с записью версии в schema_version (перенос локальной БД на сервер описан в
docs/VPS.md: дамп JSON → импорт в PostgreSQL).
"""

from __future__ import annotations

import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from ..logging_setup import get_logger
from .models import Base, SchemaVersionRow

log = get_logger("storage")

MIGRATIONS: list[tuple[int, str, callable]] = []


def migration(version: int, name: str):
    def deco(fn):
        MIGRATIONS.append((version, name, fn))
        return fn

    return deco


async def _run_migrations(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for version, name, fn in sorted(MIGRATIONS):
            exists = await conn.execute(
                text("SELECT 1 FROM schema_version WHERE version = :v"), {"v": version})
            if exists.scalar():
                continue
            await fn(conn)
            await conn.execute(
                text("INSERT INTO schema_version (version, applied_at) VALUES (:v, :t)"),
                {"v": version, "t": int(time.time() * 1000)})
            log.info("Миграция %s применена", name)


async def init_db(db_url: str, base_dir: Path) -> AsyncEngine:
    """Создать/открыть БД и применить миграции."""
    if db_url.startswith("sqlite"):
        # извлечь путь и создать каталог
        raw = db_url.split("///")[-1]
        p = Path(raw)
        if not p.is_absolute():
            p = base_dir / p
        p.parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict = {}
    if db_url.startswith("sqlite"):
        kwargs = {"connect_args": {"timeout": 30}}
    engine = create_async_engine(db_url, echo=False, **kwargs)
    await _run_migrations(engine)
    return engine


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


# ---------------------------------------------------------------------------
# Миграции. Версия 1 создаётся через Base.metadata.create_all (базовая схема).
# Последующие версии — инкрементальные ALTER/INSERT.

@migration(1, "v1 base schema")
async def _m1(conn) -> None:
    # Базовая схема создана create_all; здесь можно выполнить data-fixes.
    return None
