"""Внутренняя шина событий CMA.

Движки публикуют события (сигнал, сделка, позиция, новость, риск-событие,
статус модуля) — серверный WebSocket-хаб и Notification Engine подписаны на них.
Шина синхронная in-process, callback'и выполняются через asyncio.create_task
если текущий контекст — корутина, иначе синхронно.
"""

from __future__ import annotations

import asyncio
import inspect
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Event:
    type: str                       # signal.new, signal.update, trade.open, trade.close,
                                    # position.update, risk.event, news.new, engine.status, ...
    payload: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[Event], Any | Awaitable[Any]]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)
        self._wildcards: list[Handler] = []

    def subscribe(self, event_type: str | None, handler: Handler) -> None:
        """event_type=None — подписка на все события."""
        if event_type is None:
            self._wildcards.append(handler)
        else:
            self._handlers[event_type].append(handler)

    def unsubscribe(self, handler: Handler) -> None:
        self._wildcards = [h for h in self._wildcards if h is not handler]
        for k in self._handlers:
            self._handlers[k] = [h for h in self._handlers[k] if h is not handler]

    async def publish(self, event: Event) -> None:
        handlers = list(self._handlers.get(event.type, [])) + list(self._wildcards)
        for h in handlers:
            try:
                result = h(event)
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — шина не должна ронять публикатора
                import logging

                logging.getLogger("cma.events").exception("Ошибка обработчика события %s", event.type)

    def publish_nowait(self, event: Event) -> None:
        """Публикация из синхронного кода: планирует публикацию в активном loop."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.publish(event))


bus = EventBus()
