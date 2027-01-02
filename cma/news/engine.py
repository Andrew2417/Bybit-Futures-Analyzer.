"""News & Event Analysis Engine — модуль 9 ТЗ.

Обязательный фильтр торговых сигналов:
- собирает новости из RSS-источников;
- считает сентимент, релевантность инструменту, значимость и свежесть;
- проверяет каждое потенциальное направление сделки (LONG/SHORT) и выдаёт
  вердикт ALLOWED / BLOCKED / INSUFFICIENT / CRITICAL_PAUSE;
- при критическом событии временно запрещает открытие новых позиций.

Правила (по ТЗ):
- LONG разрешён, если новости нейтральны или положительны для лонга;
- SHORT разрешён, если новости нейтральны или положительны для шорта;
- новости с негативным влиянием на позицию БЛОКИРУЮТ сигнал;
- при недостатке новостных данных сигнал получает статус «Не подтверждён»;
- при критических событиях открытие новых позиций запрещается на паузу.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..config import NewsConfig
from ..logging_setup import get_logger
from .sentiment import analyze_sentiment, symbol_relevance
from .sources import NewsItem, fetch_feed

log = get_logger("news.engine")

VERDICT_ALLOWED = "ALLOWED"
VERDICT_BLOCKED = "BLOCKED"
VERDICT_INSUFFICIENT = "INSUFFICIENT"
VERDICT_CRITICAL = "CRITICAL_PAUSE"


@dataclass
class NewsVerdict:
    verdict: str
    score: float = 0.0                 # агрегированный сентимент (-3..3)
    relevant_items: int = 0
    critical_item: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


class NewsEngine:
    def __init__(self, config: NewsConfig, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.client = client
        self.items: list[NewsItem] = []       # последние собранные новости
        self.last_fetch_ts: int = 0
        self.last_fetch_error: str | None = None
        self.critical_until_ts: int = 0       # пауза новых позиций
        self._seen_urls: set[str] = set()

    # ---------------- сбор ----------------

    async def fetch_all(self) -> int:
        """Загрузить все источники; возвращает число новых новостей."""
        if not self.config.enabled:
            return 0
        client = self.client or httpx.AsyncClient()
        owned = self.client is None
        try:
            results = []
            for url in self.config.sources:
                results.append(await fetch_feed(client, url))
            fresh: list[NewsItem] = []
            for feed_items in results:
                for it in feed_items:
                    if it.url not in self._seen_urls:
                        self._seen_urls.add(it.url)
                        fresh.append(it)
            # ограничение памяти
            self.items = (fresh + self.items)[:800]
            self.last_fetch_ts = int(time.time() * 1000)
            self.last_fetch_error = None if any(results) else "источники недоступны"
            if owned:
                await client.aclose()
            return len(fresh)
        except Exception as e:  # noqa: BLE001
            self.last_fetch_error = str(e)
            if owned:
                await client.aclose()
            return 0

    # ---------------- анализ ----------------

    def _fresh_relevant(self, symbol: str) -> list[dict]:
        """Свежие релевантные новости инструмента с весами."""
        now_ms = int(time.time() * 1000)
        max_age_ms = self.config.max_age_hours * 3_600_000
        half_life_ms = max_age_ms / 3.0
        out: list[dict] = []
        for it in self.items:
            age_ms = max(now_ms - (it.published_ts or self.last_fetch_ts), 0)
            if age_ms > max_age_ms:
                continue
            relevance, is_macro = symbol_relevance(symbol, it.title, it.summary)
            if relevance <= 0:
                continue
            s = analyze_sentiment(it.title, it.summary)
            decay = math.exp(-age_ms / half_life_ms)
            impact = abs(s.score) * it.source_weight * relevance * decay
            out.append({
                "item": it, "sentiment": s, "relevance": relevance, "decay": decay,
                "impact": impact, "macro": is_macro,
                "signed": s.score * it.source_weight * relevance * decay,
            })
        return out

    def verdict(self, symbol: str, direction: str) -> NewsVerdict:
        """Вердикт новостного фильтра для направления по инструменту."""
        if not self.config.enabled:
            return NewsVerdict(VERDICT_INSUFFICIENT, summary="Новостной модуль отключён пользователем")

        now_ms = int(time.time() * 1000)
        if self.critical_until_ts > now_ms:
            return NewsVerdict(VERDICT_CRITICAL, critical_item="активная пауза после критического события",
                               summary=f"Критическое событие: открытие позиций запрещено до "
                                       f"{time.strftime('%H:%M:%S', time.localtime(self.critical_until_ts / 1000))}")

        if not self.items:
            return NewsVerdict(
                VERDICT_INSUFFICIENT,
                summary="Новостные данные отсутствуют" + (f" ({self.last_fetch_error})" if self.last_fetch_error else ""),
                details={"error": self.last_fetch_error},
            )

        relevant = self._fresh_relevant(symbol)

        # Критические события — глобальный запрет
        for r in relevant:
            if r["sentiment"].critical:
                self.critical_until_ts = now_ms + self.config.critical_pause_minutes * 60_000
                return NewsVerdict(
                    VERDICT_CRITICAL,
                    critical_item=r["item"].title,
                    summary=f"Критическое событие: «{r['item'].title[:80]}…» — новые позиции запрещены на "
                            f"{self.config.critical_pause_minutes} мин",
                )

        if not relevant:
            return NewsVerdict(VERDICT_INSUFFICIENT,
                               summary=f"Нет релевантных новостей по {symbol} за последние "
                                       f"{self.config.max_age_hours:.0f} ч")

        score = sum(r["signed"] for r in relevant)
        n = len(relevant)
        # нормировка по количеству: важные события не размываются массой мелочи
        score = score / max(1.0, math.sqrt(n))

        strong = [r for r in relevant if r["impact"] > 0.5]
        details = {
            "items": [
                {"title": r["item"].title[:120], "score": r["sentiment"].score,
                 "impact": round(r["impact"], 3), "age_h": round(r["item"].published_ts and
                    (time.time() * 1000 - r["item"].published_ts) / 3_600_000 or 0, 1)}
                for r in sorted(relevant, key=lambda x: -x["impact"])[:8]
            ],
            "strong_events": [r["item"].title[:120] for r in strong[:3]],
        }

        is_long = direction.upper() == "LONG"
        if is_long and score <= self.config.block_score:
            return NewsVerdict(VERDICT_BLOCKED, score, n, details=details,
                               summary=f"Медвежий новостной фон ({score:+.2f}) блокирует LONG")
        if not is_long and score >= -self.config.block_score:
            return NewsVerdict(VERDICT_BLOCKED, score, n, details=details,
                               summary=f"Бычий новостной фон ({score:+.2f}) блокирует SHORT")
        if abs(score) < self.config.neutral_score:
            return NewsVerdict(VERDICT_INSUFFICIENT, score, n, details=details,
                               summary=f"Новостной сигнал слабый ({score:+.2f}); данных недостаточно для подтверждения")

        tone = "бычий" if score > 0 else "медвежий"
        ok = (is_long and score > 0) or (not is_long and score < 0)
        return NewsVerdict(
            VERDICT_ALLOWED, score, n, details=details,
            summary=f"Новостной фон {tone} ({score:+.2f}), "
                    f"{'подтверждает' if ok else 'нейтрален к'} {direction}; учтено новостей: {n}",
        )

    def clear_critical(self) -> None:
        self.critical_until_ts = 0
