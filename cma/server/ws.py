"""WebSocket-хаб CMA: трансляция событий движка клиентам (signals, trades,
positions, news, engine.status). Это контракт для Android-клиента (docs/API.md).
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict

from fastapi import WebSocket, WebSocketDisconnect

from ..events import Event, bus
from ..logging_setup import get_logger

log = get_logger("server.ws")


class WSHub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, set[str]] = defaultdict(set)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribed = False
        self._handler = self._on_event

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket, topics: set[str] | None = None) -> None:
        await ws.accept()
        self.clients[ws] = topics or set()
        # Подписка на шину — один раз на хаб, а не на каждого клиента:
        # иначе каждое событие рассылалось бы N раз при N клиентах.
        if not self._subscribed:
            bus.subscribe(None, self._handler)
            self._subscribed = True

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)
        if not self.clients and self._subscribed:
            bus.unsubscribe(self._handler)
            self._subscribed = False

    async def _on_event(self, event: Event) -> None:
        if not self.clients:
            return
        message = json.dumps({"type": event.type, "payload": event.payload, "ts": event.payload.get("ts")},
                             ensure_ascii=False, default=str)
        dead = []
        for ws in list(self.clients.keys()):
            try:
                await ws.send_text(message)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)
