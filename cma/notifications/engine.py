"""Notification Engine (раздел 11/12 ТЗ).

Каналы: внутренние уведомления (БД + WebSocket), универсальный HTTP-webhook,
опциональный Telegram-бот. Подписан на шину событий; уровни фильтруются
конфигом (signal|trade|risk|system).
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from ..config import NotificationConfig
from ..events import Event, bus
from ..logging_setup import get_logger
from ..storage.models import NotificationRow

log = get_logger("notifications")

KIND_TO_LEVEL = {
    "signal.new": "signal", "trade.open": "trade", "trade.close": "trade",
    "risk.event": "risk", "engine.status": "system",
}


class NotificationEngine:
    def __init__(self, cfg: NotificationConfig, session_factory=None) -> None:
        self.cfg = cfg
        self.session_factory = session_factory

    async def start(self) -> None:
        bus.subscribe(None, self.on_event)

    async def on_event(self, event: Event) -> None:
        kind = event.type
        level = KIND_TO_LEVEL.get(kind, "system")
        if level not in self.cfg.levels:
            return
        title, body = self._render(event)
        await self._store(level, kind, title, body)
        await self._send_webhook(level, kind, title, body)
        await self._send_telegram(title, body)

    @staticmethod
    def _render(event: Event) -> tuple[str, str]:
        p = event.payload
        if event.type == "signal.new":
            side = "LONG" if p.get("side") == "LONG" else "SHORT"
            return (f"Сигнал {side} {p.get('symbol')} ({p.get('tf')})",
                    f"Качество {p.get('quality')}%, P(dir) {p.get('p_direction')}, статус {p.get('status')}")
        if event.type == "trade.open":
            return (f"Открыта позиция {p.get('side')} {p.get('symbol')}",
                    f"Режим {p.get('mode')}, qty {p.get('qty')}")
        if event.type == "trade.close":
            return (f"Позиция {p.get('symbol')} закрыта",
                    f"PnL {p.get('pnl')}, причина {p.get('reason')}")
        if event.type == "risk.event":
            return ("Риск-событие", str(p))
        return ("Статус CMA", str(p))

    async def _store(self, level: str, kind: str, title: str, body: str) -> None:
        if self.session_factory is None:
            return
        try:
            async with self.session_factory() as session:
                session.add(NotificationRow(ts=int(time.time() * 1000), level=level,
                                            kind=kind, title=title, body=body))
                await session.commit()
        except Exception as e:  # noqa: BLE001
            log.warning("Уведомление не сохранено: %s", e)

    async def _send_webhook(self, level: str, kind: str, title: str, body: str) -> None:
        if not self.cfg.webhook_url:
            return
        payload = {"level": level, "kind": kind, "title": title, "body": body,
                   "ts": int(time.time() * 1000)}
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(self.cfg.webhook_url, json=payload)
        except Exception as e:  # noqa: BLE001
            log.debug("Webhook не доставлен: %s", e)

    async def _send_telegram(self, title: str, body: str) -> None:
        if not self.cfg.telegram_bot_token or not self.cfg.telegram_chat_id:
            return
        url = f"https://api.telegram.org/bot{self.cfg.telegram_bot_token}/sendMessage"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(url, json={"chat_id": self.cfg.telegram_chat_id,
                                             "text": f"{title}\n{body}"})
        except Exception as e:  # noqa: BLE001
            log.debug("Telegram не доставлен: %s", e)
