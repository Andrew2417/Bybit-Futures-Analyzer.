"""Статистика эффективности AI-модулей (раздел 5 ТЗ) и адаптивные веса.

Каждый прогноз модуля логируется (направление, уверенность, факт) и
агрегируется в скользящем окне: количество прогнозов, процент правильных,
Precision/Recall/F1 по классу «up», Win Rate, средняя доходность, Profit
Factor. На основе hit-rate Ensemble пересчитывает адаптивные множители
весов (в границах adaptive_floor..adaptive_ceiling из конфига).

Хранение: в памяти (для бэктеста) + опциональная синхронизация в БД сервером.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

import numpy as np


@dataclass
class PredictionRecord:
    ts: int                 # ms
    module: str
    symbol: str
    tf: str
    predicted_up: bool
    confidence: float
    correct: bool | None = None   # None — исход ещё неизвестен
    pnl: float | None = None      # доходность сделки по прогнозу (для PF/avg)


class ModelStats:
    def __init__(self, window: int = 100, min_predictions: int = 20) -> None:
        self.window = window
        self.min_predictions = min_predictions
        self._by_module: dict[str, deque[PredictionRecord]] = {}

    def record(self, module: str, symbol: str, tf: str, predicted_up: bool,
               confidence: float, correct: bool | None = None, pnl: float | None = None,
               ts: int | None = None) -> None:
        rec = PredictionRecord(ts or int(time.time() * 1000), module, symbol, tf,
                               predicted_up, confidence, correct, pnl)
        dq = self._by_module.setdefault(module, deque(maxlen=self.window))
        dq.append(rec)

    def resolve(self, module: str, n_from_end: int, correct: bool, pnl: float | None = None,
                ts: int | None = None) -> None:
        """Отметить исход у прогноза модуля (когда он стал известен).

        Если задан ts — ищется (с конца) неразрешённая запись с этим ts:
        это запись, сделанная при открытии позиции, а не самая свежая.
        Иначе разрешается запись n_from_end с конца.
        """
        dq = self._by_module.get(module)
        if not dq:
            return
        rec = None
        if ts is not None:
            for r in reversed(dq):
                if r.ts == ts and r.correct is None:
                    rec = r
                    break
        elif len(dq) >= n_from_end > 0:
            rec = dq[-n_from_end]
        if rec is not None:
            rec.correct = correct
            if pnl is not None:
                rec.pnl = pnl

    def stats(self, module: str) -> dict:
        dq = self._by_module.get(module)
        if not dq:
            return {"module": module, "predictions": 0}
        recs = [r for r in dq if r.correct is not None]
        n = len(recs)
        out: dict = {"module": module, "predictions": len(dq), "resolved": n}
        if n == 0:
            return out
        tp = sum(1 for r in recs if r.predicted_up and r.correct)
        fp = sum(1 for r in recs if r.predicted_up and not r.correct)
        fn = sum(1 for r in recs if not r.predicted_up and r.correct)
        tn = sum(1 for r in recs if not r.predicted_up and not r.correct)
        hit_rate = (tp + tn) / n
        precision = tp / max(tp + fp, 1)
        recall = tp / max(tp + fn, 1)
        f1 = 2 * precision * recall / max(precision + recall, 1e-9)
        pnls = [r.pnl for r in recs if r.pnl is not None]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        gross_win = sum(wins)
        gross_loss = -sum(losses)
        out.update({
            "hit_rate": round(hit_rate, 4),
            "precision_up": round(precision, 4),
            "recall_up": round(recall, 4),
            "f1_up": round(f1, 4),
            "win_rate": round(len(wins) / max(len(pnls), 1), 4),
            "avg_return": round(float(np.mean(pnls)) if pnls else 0.0, 6),
            "profit_factor": round(gross_win / gross_loss, 3) if gross_loss > 0 else (3.0 if gross_win > 0 else 0.0),
            "last_ts": recs[-1].ts,
        })
        return out

    def all_stats(self) -> dict[str, dict]:
        return {m: self.stats(m) for m in self._by_module}

    def adaptive_multiplier(self, module: str, floor: float = 0.6,
                            ceiling: float = 1.6, expected_hit_rate: float = 0.5) -> float:
        """Множитель веса модуля по его фактической эффективности."""
        s = self.stats(module)
        if s.get("resolved", 0) < self.min_predictions:
            return 1.0
        ratio = s["hit_rate"] / expected_hit_rate
        return float(np.clip(ratio, floor, ceiling))

    def reset(self) -> None:
        self._by_module.clear()
