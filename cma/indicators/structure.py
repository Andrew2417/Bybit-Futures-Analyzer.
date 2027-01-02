"""Price Action: свинги, структура рынка (HH/HL/LH/LL), BOS/CHoCH, уровни S/R,
ложные пробои, импульсные бары."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class SwingPoint:
    index: int
    price: float
    kind: str  # "high" | "low"


def swing_points(high: np.ndarray, low: np.ndarray, left: int = 3, right: int = 3) -> list[SwingPoint]:
    """Фрактальные свинги: пик подтверждён через `right` баров после него.

    Возвращает свинги в хронологическом порядке. Классификация точек
    становится известна на баре pivot_index + right (это учитывается в
    state-машине BOS/CHoCH — сигнал по подтверждённым свингам).
    """
    h = np.asarray(high, float)
    l = np.asarray(low, float)
    size = h.size
    points: list[SwingPoint] = []
    for i in range(left, size - right):
        window_h = h[i - left : i + right + 1]
        window_l = l[i - left : i + right + 1]
        if h[i] >= np.nanmax(window_h):
            points.append(SwingPoint(i, float(h[i]), "high"))
        elif l[i] <= np.nanmin(window_l):
            points.append(SwingPoint(i, float(l[i]), "low"))
    points.sort(key=lambda p: p.index)
    return points


def classify_swing_labels(points: list[SwingPoint]) -> list[tuple[SwingPoint, str]]:
    """Разметка свингов: HH/HL/LH/LL относительно предыдущего того же типа."""
    labeled: list[tuple[SwingPoint, str]] = []
    last_high: SwingPoint | None = None
    last_low: SwingPoint | None = None
    for p in points:
        if p.kind == "high":
            if last_high is not None:
                labeled.append((p, "HH" if p.price > last_high.price else "LH"))
            else:
                labeled.append((p, "?"))
            last_high = p
        else:
            if last_low is not None:
                labeled.append((p, "HL" if p.price > last_low.price else "LL"))
            else:
                labeled.append((p, "?"))
            last_low = p
    return labeled


def bos_choch(close: np.ndarray, high: np.ndarray, low: np.ndarray,
              left: int = 3, right: int = 3) -> dict[str, list]:
    """State-машина Break of Structure / Change of Character.

    Работает только по подтверждённым свингам (pivot + right баров) и по
    закрытиям баров — без подглядывания в будущее.

    Возвращает:
      events: [{bar, type: BOS|CHoCH, direction: up|down, level}]
      trend: массив тренд-состояния по барам (1 up, -1 down, 0 unknown)
    """
    c = np.asarray(close, float)
    size = c.size
    points = swing_points(high, low, left, right)
    # Момент подтверждения свинга = index + right
    confirmed_at = [(p.index + right, p) for p in points]

    events: list[dict] = []
    trend = np.zeros(size, dtype=int)
    cur = 0
    last_high: SwingPoint | None = None
    last_low: SwingPoint | None = None
    p_iter = list(confirmed_at)
    pi = 0

    for i in range(size):
        # обновить подтверждённые свинги к этому бару
        while pi < len(p_iter) and p_iter[pi][0] <= i:
            p = p_iter[pi][1]
            if p.kind == "high":
                last_high = p
            else:
                last_low = p
            pi += 1

        if last_high is not None and c[i] > last_high.price:
            etype = "BOS" if cur == 1 else ("CHoCH" if cur == -1 else "BOS")
            events.append({"bar": i, "type": etype, "direction": "up", "level": last_high.price})
            cur = 1
            last_high = None  # уровень отработан
        elif last_low is not None and c[i] < last_low.price:
            etype = "BOS" if cur == -1 else ("CHoCH" if cur == 1 else "BOS")
            events.append({"bar": i, "type": etype, "direction": "down", "level": last_low.price})
            cur = -1
            last_low = None
        trend[i] = cur
    return {"events": events, "trend": trend}


def market_structure(close: np.ndarray, high: np.ndarray, low: np.ndarray,
                     left: int = 3, right: int = 3) -> dict:
    """Сводка структуры рынка на последнем баре: тренд по свингам, последние
    HH/HL/LH/LL, последние события BOS/CHoCH."""
    points = swing_points(high, low, left, right)
    labeled = classify_swing_labels(points)
    bc = bos_choch(close, high, low, left, right)
    return {
        "trend": int(bc["trend"][-1]) if bc["trend"].size else 0,
        "swings": [
            {"index": p.index, "price": p.price, "kind": p.kind, "label": lbl}
            for p, lbl in labeled[-12:]
        ],
        "events": bc["events"][-6:],
    }


def support_resistance(high: np.ndarray, low: np.ndarray, atr_arr: np.ndarray,
                       tol_mult: float = 0.6, max_levels: int = 6,
                       left: int = 3, right: int = 3) -> list[dict]:
    """Кластеризация подтверждённых свингов в уровни поддержки/сопротивления.

    Сила уровня = количество касаний + вес свежести. tol = tol_mult * ATR на
    момент свинга (fallback — медиана ATR). Уровни — только исторические цены,
    без заглядывания вперёд.
    """
    points = swing_points(high, low, left, right)
    confirmed = [p for p in points if p.index + right < high.size]
    if not confirmed:
        return []
    atr_med = float(np.nanmedian(atr_arr[~np.isnan(atr_arr)])) if atr_arr.size else 1.0
    clusters: list[dict] = []
    for p in confirmed:
        tol = tol_mult * (atr_arr[p.index] if p.index < atr_arr.size and not np.isnan(atr_arr[p.index]) else atr_med)
        tol = max(tol, 1e-9)
        placed = False
        for cl in clusters:
            if abs(p.price - cl["price"]) / cl["price"] < tol / max(p.price, 1e-9) or abs(p.price - cl["price"]) < tol:
                total = cl["price"] * cl["touches"] + p.price
                cl["touches"] += 1
                cl["price"] = total / cl["touches"]
                cl["last_index"] = max(cl["last_index"], p.index)
                placed = True
                break
        if not placed:
            clusters.append({"price": p.price, "touches": 1, "last_index": p.index, "kind": p.kind})

    size = high.size
    for cl in clusters:
        recency = cl["last_index"] / max(size - 1, 1)  # 0..1, свежие выше
        cl["strength"] = cl["touches"] + recency
    clusters.sort(key=lambda cl: cl["strength"], reverse=True)
    return [
        {"price": round(cl["price"], 8), "touches": cl["touches"],
         "kind": cl["kind"], "strength": round(cl["strength"], 2)}
        for cl in clusters[:max_levels]
    ]


def detect_false_breakout(high: np.ndarray, low: np.ndarray, close: np.ndarray,
                          levels: list[dict], atr_arr: np.ndarray, wick_mult: float = 0.5) -> list[dict]:
    """Ложные пробои уровней: хвост за уровнем > wick_mult*ATR, закрытие обратно
    внутри уровня. Проверяется на последнем закрытом баре."""
    out: list[dict] = []
    i = high.size - 1
    if i < 1:
        return out
    atr_val = atr_arr[i] if i < atr_arr.size and not np.isnan(atr_arr[i]) else np.nan
    if np.isnan(atr_val):
        return out
    for lv in levels:
        price = lv["price"]
        # ложный пробой вверх
        if high[i] > price + wick_mult * atr_val and close[i] < price:
            out.append({"level": price, "direction": "down", "bar": i})
        # ложный пробой вниз
        elif low[i] < price - wick_mult * atr_val and close[i] > price:
            out.append({"level": price, "direction": "up", "bar": i})
    return out


def impulse_bars(open_: np.ndarray, high: np.ndarray, low: np.ndarray, close: np.ndarray,
                 atr_arr: np.ndarray, range_mult: float = 1.5, body_ratio: float = 0.6) -> list[dict]:
    """Импульсные бары: диапазон > range_mult*ATR и тело > body_ratio диапазона."""
    size = close.size
    out: list[dict] = []
    for i in range(1, size):
        a = atr_arr[i] if i < atr_arr.size else np.nan
        if np.isnan(a) or a < 1e-12:
            continue
        rng = high[i] - low[i]
        body = close[i] - open_[i]
        if rng > range_mult * a and abs(body) > body_ratio * rng:
            out.append({"bar": i, "direction": "up" if body > 0 else "down",
                        "range": float(rng), "atr": float(a)})
    return out
