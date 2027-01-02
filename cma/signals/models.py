"""Модель торгового сигнала (раздел 9 ТЗ).

Сигнал содержит полный набор полей ТЗ: инструмент, направление, цены,
SL/TP/RR, вероятности, уверенность AI, итоговое качество в %, режим рынка,
результаты всех нейросетей, новостную проверку, обоснование и срок действия.

Статусы: PENDING (Ожидает подтверждения) → CONFIRMED (Подтверждён) →
EXECUTED (Исполнен) → CLOSED (Закрыт); REJECTED (Отклонён), EXPIRED (Истёк).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

STATUS_PENDING = "PENDING"
STATUS_CONFIRMED = "CONFIRMED"
STATUS_REJECTED = "REJECTED"
STATUS_EXECUTED = "EXECUTED"
STATUS_CLOSED = "CLOSED"
STATUS_EXPIRED = "EXPIRED"

STATUS_LABELS = {
    "PENDING": "Ожидает подтверждения",
    "CONFIRMED": "Подтверждён",
    "REJECTED": "Отклонён",
    "EXECUTED": "Исполнен",
    "CLOSED": "Закрыт",
    "EXPIRED": "Истёк",
}


@dataclass
class Signal:
    id: str
    symbol: str
    side: str                       # LONG | SHORT
    tf: str
    status: str = STATUS_PENDING
    mode: str = "LIVE_TESTING"      # режим, в котором сформирован сигнал
    pair: str = ""                  # человекочитаемое имя пары

    # Цены
    price: float = 0.0              # цена на момент формирования
    entry: float = 0.0              # предполагаемая цена входа
    stop_loss: float = 0.0
    take_profit: float = 0.0
    rr: float = 0.0

    # Оценки (разделяются явно — ТЗ раздел 7)
    p_direction: float = 0.0        # вероятность правильного направления (калиброванная)
    p_tp: float | None = None       # вероятность достижения TP (Predictive AI)
    p_sl: float | None = None
    ai_confidence: float = 0.0      # уверенность моделей
    quality: float = 0.0            # итоговое качество сигнала, 0..100
    historical_hit_rate: float | None = None   # реальная статистика похожих сигналов

    # Контекст
    regime: str = ""
    regime_label: str = ""
    module_results: dict[str, Any] = field(default_factory=dict)
    news_verdict: str = ""
    news_summary: str = ""
    news_score: float = 0.0
    risk_verdict: str = ""
    rationale: list[str] = field(default_factory=list)

    # Жизненный цикл
    created_at: int = 0             # ms
    updated_at: int = 0
    valid_until: int = 0
    executed_at: int | None = None
    closed_at: int | None = None
    trade_id: str | None = None
    pnl: float | None = None

    # Фактический результат (для сравнения прогноза и рынка — ТЗ 3.1)
    predicted_direction_correct: bool | None = None
    max_favorable_excursion_pct: float | None = None
    max_adverse_excursion_pct: float | None = None

    @staticmethod
    def create(symbol: str, side: str, tf: str, mode: str, validity_bars: int = 6,
               tf_minutes: int = 15) -> "Signal":
        now = int(time.time() * 1000)
        return Signal(
            id=uuid.uuid4().hex[:12],
            symbol=symbol,
            pair=f"{symbol} (USDT Perpetual)",
            side=side,
            tf=tf,
            mode=mode,
            created_at=now,
            updated_at=now,
            valid_until=now + validity_bars * tf_minutes * 60_000,
        )

    def __post_init__(self) -> None:
        if not self.pair:
            self.pair = f"{self.symbol} (USDT Perpetual)"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return _json_safe(d)


def _json_safe(obj: Any) -> Any:
    """Привести numpy-скаляры и прочие несериализуемые значения к JSON-типам."""
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if hasattr(obj, "item") and callable(obj.item) and type(obj).__module__.startswith("numpy"):
        return _json_safe(obj.item())
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Signal":
        d = dict(d)
        d.pop("pair", None)
        return cls(**d)

    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)
