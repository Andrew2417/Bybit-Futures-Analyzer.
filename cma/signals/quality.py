"""Расчёт итогового качества сигнала (раздел 7 ТЗ).

Строго разделяются (ТЗ):
1. p_direction   — вероятность правильного направления (калиброванная на истории);
2. ai_confidence — уверенность моделей (согласованность + сила голоса);
3. quality       — итоговый рейтинг качества сигнала в %, совокупность факторов;
4. historical_hit_rate — реальная статистика закрытых сигналов этого класса.

Итоговое качество = взвешенная сумма компонентов:
  probability (калиброванная вероятность направления) +
  agreement   (согласованность модулей) +
  regime_fit  (соответствие рыночному режиму) +
  rr          (риск/прибыль) +
  news        (результат новостной проверки).
Порог «Минимальное качество сигнала (%)» сравнивается именно с quality.
"""

from __future__ import annotations

import numpy as np

from ..config import AppConfig
from ..ensemble.engine import EnsembleDecision
from ..news.engine import NewsVerdict, VERDICT_ALLOWED, VERDICT_BLOCKED, VERDICT_CRITICAL, VERDICT_INSUFFICIENT


class SignalCalibrator:
    """Калибровка p_direction ансамбля по фактическим исходам сигналов.

    Накапливает (p_direction, correct) и строит reliability curve. Живёт
    в памяти движка; сервер периодически синхронизирует с БД.
    """

    def __init__(self, max_records: int = 1000) -> None:
        self.records: list[tuple[float, bool]] = []
        self.max_records = max_records
        self._bin_true: list[float] | None = None

    def record(self, p_direction: float, correct: bool) -> None:
        self.records.append((p_direction, correct))
        if len(self.records) > self.max_records:
            self.records = self.records[-self.max_records:]
        self._bin_true = None

    def fit(self) -> bool:
        if len(self.records) < 50:
            return False
        probs = np.array([p for p, _ in self.records])
        outs = np.array([1.0 if c else 0.0 for _, c in self.records])
        edges = np.linspace(0.5, 1.0, 6)
        centers, trues = [], []
        for b in range(5):
            m = (probs >= edges[b]) & (probs < edges[b + 1] if b < 4 else probs <= edges[b + 1])
            if m.sum() >= 5:
                centers.append(float((edges[b] + edges[b + 1]) / 2))
                trues.append(float(outs[m].mean()))
        if len(centers) >= 3:
            self._bin_true = trues
            self._bin_centers = centers  # type: ignore[attr-defined]
            return True
        return False

    def calibrate(self, p_direction: float) -> float:
        """Перевод сырой вероятности ансамбля в калиброванную по истории."""
        p = float(np.clip(p_direction, 0.5, 0.99))
        if self._bin_true is None:
            return p
        xs = np.array([0.5] + self._bin_centers + [1.0])  # type: ignore[attr-defined]
        ys = np.array([self._bin_true[0]] + self._bin_true + [self._bin_true[-1]])  # type: ignore[attr-defined]
        ys = np.maximum.accumulate(ys)
        return float(np.clip(np.interp(p, xs, ys), 0.5, 0.95))


def _rr_component(rr: float) -> float:
    """Risk/Reward → компонент качества (логистическое насыщение)."""
    return float(1.0 / (1.0 + np.exp(-2.0 * (rr - 1.6))))


def _news_component(verdict: str, score: float, direction: str) -> float:
    if verdict == VERDICT_ALLOWED:
        # подтверждение направлением — небольшой бонус
        if (direction == "LONG" and score > 0.3) or (direction == "SHORT" and score < -0.3):
            return 1.0
        return 0.85
    if verdict == VERDICT_INSUFFICIENT:
        return 0.55
    if verdict == VERDICT_BLOCKED or verdict == VERDICT_CRITICAL:
        return 0.0
    return 0.55


def compute_quality(
    decision: EnsembleDecision,
    news: NewsVerdict,
    rr: float,
    calibrator: SignalCalibrator,
    cfg: AppConfig,
    historical_hit_rate: float | None = None,
    p_tp: float | None = None,
) -> tuple[float, float, dict]:
    """Возвращает (quality 0..100, p_direction_calibrated, breakdown)."""
    p_cal = calibrator.calibrate(decision.p_direction_raw)

    w = cfg.quality.quality_weights
    components = {
        "probability": p_cal,
        "agreement": decision.agreement,
        "regime_fit": decision.regime_fit,
        "rr": _rr_component(rr),
        "news": _news_component(news.verdict, news.score, decision.direction),
    }
    total_w = sum(w.values()) or 1.0
    quality = sum(components[k] * w.get(k, 0.0) for k in components) / total_w * 100.0

    # Оценка вероятности успешной сделки: калиброванное направление +
    # прогноз достижения TP от Predictive AI (если доступен)
    if p_tp is not None:
        p_success = 0.6 * p_cal + 0.4 * float(p_tp)
    else:
        p_success = p_cal

    breakdown = {
        "components": {k: round(v, 3) for k, v in components.items()},
        "weights": {k: round(w.get(k, 0.0), 3) for k in components},
        "p_direction_calibrated": round(p_cal, 4),
        "p_success": round(p_success, 4),
        "ai_confidence": round(decision.ai_confidence, 4),
        "historical_hit_rate": round(historical_hit_rate, 4) if historical_hit_rate is not None else None,
        "note": "Качество сигнала — это рейтинг совокупных факторов, а не гарантированная вероятность прибыли; "
                "реальная статистика отображается отдельно (historical_hit_rate).",
    }
    return float(round(quality, 1)), p_cal, breakdown
