"""Калибровка вероятностей прогнозов на исторических данных (раздел 7 ТЗ).

BinnedCalibrator строит надёжностную кривую (reliability curve): вероятности
модели группируются в бины, для каждого бина считается фактическая частота
положительного исхода. На инференсе сырая вероятность проходит через
кусочно-линейную интерполяцию кривой. Это отделяет «уверенность модели» от
«реальной статистики попаданий» — система не выдаёт субъективную оценку AI
за доказанную вероятность прибыли.
"""

from __future__ import annotations

import json

import numpy as np


class BinnedCalibrator:
    N_BINS = 10

    def __init__(self) -> None:
        self.bin_centers: list[float] = []
        self.bin_true: list[float] = []
        self.fitted = False

    def fit(self, probs: np.ndarray, outcomes: np.ndarray) -> dict:
        probs = np.asarray(probs, float)
        outcomes = np.asarray(outcomes, float)
        mask = ~np.isnan(probs) & ~np.isnan(outcomes)
        probs, outcomes = probs[mask], outcomes[mask]
        if probs.size < 50:
            self.fitted = False
            return {"calibrated": False, "reason": "insufficient_samples", "n": int(probs.size)}
        edges = np.linspace(0, 1, self.N_BINS + 1)
        centers, trues = [], []
        for b in range(self.N_BINS):
            m = (probs >= edges[b]) & (probs < edges[b + 1] if b < self.N_BINS - 1 else probs <= edges[b + 1])
            if m.sum() >= 5:
                centers.append(float((edges[b] + edges[b + 1]) / 2))
                trues.append(float(outcomes[m].mean()))
        if len(centers) >= 3:
            self.bin_centers, self.bin_true = centers, trues
            self.fitted = True
        return {"calibrated": self.fitted, "bins": len(centers), "n": int(probs.size)}

    def transform(self, probs: np.ndarray) -> np.ndarray:
        probs = np.clip(np.asarray(probs, float), 1e-6, 1 - 1e-6)
        if not self.fitted:
            return probs
        xs = np.array([0.0] + self.bin_centers + [1.0])
        ys = np.array([self.bin_true[0]] + self.bin_true + [self.bin_true[-1]])
        # Монотонизация кривой (упрощённый pool-adjacent-violators)
        ys = np.maximum.accumulate(ys)
        out = np.interp(probs, xs, ys)
        return np.clip(out, 0.02, 0.98)

    def to_dict(self) -> dict:
        return {"bin_centers": self.bin_centers, "bin_true": self.bin_true, "fitted": self.fitted}

    @classmethod
    def from_dict(cls, d: dict) -> "BinnedCalibrator":
        c = cls()
        c.bin_centers = d.get("bin_centers", [])
        c.bin_true = d.get("bin_true", [])
        c.fitted = d.get("fitted", False)
        return c

    def save_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f)

    @classmethod
    def load_json(cls, path: str) -> "BinnedCalibrator":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
