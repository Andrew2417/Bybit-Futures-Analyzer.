"""Тесты Notification Engine: уровни, маппинг событий, запись в БД."""

from __future__ import annotations

from cma.config import NotificationConfig
from cma.events import Event
from cma.notifications.engine import NotificationEngine
from cma.storage.database import init_db, make_session_factory
from cma.storage.models import NotificationRow


async def test_notification_levels_and_persistence(tmp_path):
    cfg = NotificationConfig(levels=["signal", "trade", "risk", "system"])
    eng = NotificationEngine(cfg)
    engine = await init_db(f"sqlite+aiosqlite:///{tmp_path}/n.sqlite", tmp_path)
    eng.session_factory = make_session_factory(engine)
    await eng.start()
    try:
        await eng.on_event(Event("signal.new", {"symbol": "BTCUSDT", "side": "LONG", "quality": 80}))
        await eng.on_event(Event("risk.event", {"kind": "LOSS", "symbol": "ETHUSDT", "pnl": -12}))
        async with eng.session_factory() as s:
            rows = (await s.execute(__import__("sqlalchemy").select(NotificationRow))).scalars().all()
        assert len(rows) == 2
        assert {r.level for r in rows} == {"signal", "risk"}
    finally:
        await engine.dispose()


def test_render_event():
    title, body = NotificationEngine._render(
        Event("trade.open", {"symbol": "BTCUSDT", "side": "LONG", "qty": 0.5}))
    assert "BTCUSDT" in title and "LONG" in title
    assert "0.5" in body
