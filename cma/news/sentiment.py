"""Сентимент-анализ новостей CMA.

Лексиконный анализатор, заточенный под криптовалютную повестку: взвешенные
термины (бычьи/медвежьи), фразовые правила (ETF approval, rate hike...),
обработка отрицаний, определение макро-событий и критических событий.

Это реальный (не заглушечный) анализатор: он работает офлайн, детерминирован
и пригоден для мобильного исполнения. Для более глубкого понимания контекста
архитектура допускает подключение локальных LLM/трансформеров (см. docs/),
интерфейс analyze() менять не потребуется.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Веса sentiment: положительные — бычье давление, отрицательные — медвежье.
LEXICON: dict[str, float] = {
    # бычьи
    "rally": 1.2, "surge": 1.2, "soar": 1.2, "soars": 1.2, "jump": 0.8, "jumps": 0.8,
    "gain": 0.7, "gains": 0.7, "rise": 0.6, "rises": 0.6, "climb": 0.6, "climbs": 0.6,
    "all-time high": 1.6, "ath": 1.0, "record high": 1.4, "breakout": 1.0,
    "accumulate": 0.7, "accumulation": 0.7, "inflow": 0.9, "inflows": 0.9,
    "bullish": 1.0, "upside": 0.6, "upgrade": 0.6, "upgraded": 0.6,
    "adoption": 0.8, "institutional": 0.5, "etf approval": 1.6, "approved": 0.8,
    "approval": 0.8, "partnership": 0.6, "launch": 0.5, "launches": 0.5,
    "integration": 0.4, "halving": 0.6, "demand": 0.5, "recovery": 0.7, "rebounds": 0.8,
    "rebound": 0.7, "short squeeze": 1.2, "milestone": 0.5, "mainstream": 0.5,
    "buying": 0.5, "buy the dip": 0.6, "strong": 0.4, "higher": 0.4, "rose": 0.6,
    "surges": 1.0, "spikes": 0.8, "spike": 0.7, "jumped": 0.8, "soaring": 1.2,
    "tops": 0.6, "whale buying": 1.0, "accumulating": 0.7, "bullrun": 1.3, "bull run": 1.3,
    # медвежьи
    "crash": -1.6, "crashes": -1.6, "plunge": -1.4, "plunges": -1.4, "dump": -1.0,
    "dumps": -1.0, "drop": -0.7, "drops": -0.7, "fall": -0.6, "falls": -0.6,
    "sink": -0.8, "sinks": -0.8, "decline": -0.7, "slide": -0.8, "slump": -1.0,
    "hack": -1.5, "hacked": -1.6, "hacker": -1.0, "exploit": -1.3, "exploited": -1.4,
    "stolen": -1.3, "breach": -1.2, "fraud": -1.4, "lawsuit": -0.9, "sues": -1.0,
    "sued": -1.0, "ban": -1.3, "banned": -1.3, "bans": -1.2, "crackdown": -1.2,
    "liquidation": -0.8, "liquidations": -0.8, "liquidated": -0.8, "cascade": -0.9,
    "outflow": -0.9, "outflows": -0.9, "sell-off": -1.0, "selloff": -1.0, "sell-off": -1.0,
    "selling": -0.5, "whale selling": -1.0, "fear": -0.6, "fud": -0.7, "bankruptcy": -1.6,
    "insolvent": -1.6, "default": -1.3, "subpoena": -1.0, "investigation": -0.9,
    "charges": -0.9, "guilty": -1.2, "manipulation": -0.9, "delist": -1.0,
    "delisting": -1.0, "halt": -0.8, "halted": -0.9, "frozen": -0.8, "bearish": -1.0,
    "downgrade": -0.7, "warning": -0.5, "bubble": -0.6, "unwind": -0.7, "capitulation": -1.0,
    "losses": -0.6, "loss": -0.6, "lower": -0.4, "fell": -0.7, "tumbles": -1.0,
    "plummet": -1.5, "flash crash": -1.8, "depeg": -1.5, "depegged": -1.6,
    "withdrawal issues": -1.2, "outage": -1.0, "exchange down": -1.3,
}

# Фразовые правила с повышенным весом (проверяются до лексикона)
PHRASE_RULES: list[tuple[str, float]] = [
    ("etf approval", 1.6), ("etf approved", 1.6), ("spot etf", 0.8),
    ("rate hike", -1.0), ("rate cut", 1.0), ("rate cuts", 1.0),
    ("interest rate", -0.3), ("fed holds", 0.2), ("hawkish", -0.8), ("dovish", 0.8),
    ("inflation data", -0.2), ("cpi", -0.2), ("fomc", -0.2),
    ("sec lawsuit", -1.3), ("sec sues", -1.3), ("regulatory approval", 1.2),
    ("liquidation cascade", -1.4), ("mass liquidations", -1.2),
    ("whale accumulation", 1.0), ("whale dump", -1.2), ("exchange hack", -1.8),
    ("stablecoin depeg", -1.7), ("bank run", -1.6), ("insolvency", -1.7),
]

NEGATORS = {"not", "no", "never", "without", "denies", "denied", "fails", "failed",
            "failure", "unlikely", "reject", "rejects", "rejected", "postponed", "delay", "delayed"}

CRITICAL_PATTERNS = [
    "flash crash", "exchange hack", "exchange down", "stablecoin depeg",
    "bank run", "insolvency", "withdrawal halt", "withdrawals halted",
    "national emergency", "war declared", "nuclear", "default", "bankruptcy",
    "hack stolen", "exploit drained", "depegged",
]

MACRO_PATTERNS = ["fed", "fomc", "interest rate", "rate hike", "rate cut", "cpi",
                  "inflation", "recession", "gdp", "jobs report", "nonfarm",
                  "treasury", "ecb", "central bank", "tariff", "powell"]

_TOKEN_RE = re.compile(r"[a-z0-9$%&'\-]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _phrase_in(tokens: list[str], phrase: str) -> bool:
    parts = phrase.split()
    n = len(parts)
    for i in range(len(tokens) - n + 1):
        if tokens[i:i + n] == parts:
            return True
    return False


@dataclass
class SentimentResult:
    score: float                      # агрегированный score (-3..3 примерно)
    positive_hits: list[str] = field(default_factory=list)
    negative_hits: list[str] = field(default_factory=list)
    macro: bool = False               # макроэкономическое событие
    critical: bool = False            # критическое событие (запрет новых позиций)
    matched: bool = False             # найдены сентимент-маркеры


def analyze_sentiment(title: str, summary: str = "") -> SentimentResult:
    text = f"{title}. {summary}".lower()
    tokens = _tokens(text)

    score = 0.0
    pos: list[str] = []
    neg: list[str] = []
    matched = False

    # Фразовые правила
    for phrase, weight in PHRASE_RULES:
        if _phrase_in(tokens, phrase):
            score += weight
            matched = True
            (pos if weight > 0 else neg).append(phrase)

    # Лексикон (слова и фразы) + отрицания в окне ±3 токена
    for term, weight in LEXICON.items():
        tparts = term.split()
        if not _phrase_in(tokens, term):
            continue
        idx = _find_phrase(tokens, tparts)
        w = weight
        if idx is not None:
            window = tokens[max(0, idx - 3): idx + len(tparts) + 3]
            if any(neg_ in window for neg_ in NEGATORS):
                w = -weight * 0.8
        score += w
        matched = True
        (pos if w > 0 else neg).append(term)

    # Нормировка по длине текста (насыщение)
    norm = 1.0 + 0.15 * max(0, len(tokens) - 120) / 60
    score = score / norm
    score = max(min(score, 3.0), -3.0)

    macro = any(_phrase_in(tokens, p) or (p in tokens) for p in MACRO_PATTERNS)
    critical = any(_phrase_in(tokens, p) for p in CRITICAL_PATTERNS)
    return SentimentResult(score=round(score, 3), positive_hits=pos[:6], negative_hits=neg[:6],
                           macro=macro, critical=critical, matched=matched)


def _find_phrase(tokens: list[str], parts: list[str]) -> int | None:
    n = len(parts)
    for i in range(len(tokens) - n + 1):
        if tokens[i:i + n] == parts:
            return i
    return None


# Ключевые слова инструментов: symbol -> паттерны в заголовке
SYMBOL_KEYWORDS: dict[str, list[str]] = {
    "BTCUSDT": ["bitcoin", "btc"],
    "ETHUSDT": ["ethereum", "ether", "eth"],
    "SOLUSDT": ["solana", "sol"],
    "BNBUSDT": ["binance coin", "bnb"],
    "XRPUSDT": ["ripple", "xrp"],
    "DOGEUSDT": ["dogecoin", "doge"],
    "ADAUSDT": ["cardano", "ada"],
    "TONUSDT": ["toncoin", "ton"],
    "TRXUSDT": ["tron", "trx"],
    "AVAXUSDT": ["avalanche", "avax"],
    "LINKUSDT": ["chainlink", "link"],
    "DOTUSDT": ["polkadot", "dot"],
    "LTCUSDT": ["litecoin", "ltc"],
    "MATICUSDT": ["polygon", "matic"],
    "ARBUSDT": ["arbitrum", "arb"],
    "OPUSDT": ["optimism", "op token", "optimism op"],
}


def symbol_relevance(symbol: str, title: str, summary: str = "") -> tuple[float, bool]:
    """Релевантность новости инструменту. Возвращает (вес 0..1, is_global_macro)."""
    text = f"{title}. {summary}".lower()
    keywords = SYMBOL_KEYWORDS.get(symbol, [])
    for kw in keywords:
        if kw in text:
            return 1.0, False
    # глобальная новость (макро/регуляция/биржи) — слабая релевантность всем
    if any(p in text for p in MACRO_PATTERNS) or any(p in text for p in CRITICAL_PATTERNS):
        return 0.5, True
    # общекрипто новости
    generic = ["crypto", "cryptocurrency", "bitcoin", "market", "exchange", "stablecoin",
               "altcoin", "blockchain", "defi"]
    for g in generic:
        if g in text:
            return 0.4, False
    return 0.0, False
