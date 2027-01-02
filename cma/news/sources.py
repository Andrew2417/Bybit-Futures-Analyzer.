"""Источники новостей CMA: RSS/Atom-фиды + разбор без внешних зависимостей.

Работает в live-режимах (требует интернет). В бэктесте исторический новостной
фон НЕ воспроизводится — модуль честно возвращает вердикт INSUFFICIENT с
пометкой (см. NewsEngine.verdict). Никаких синтетических «новостей».
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime

import httpx

from ..logging_setup import get_logger

log = get_logger("news.sources")

# Вес доверия источникам (проверенные крипто-СМИ → агрегаторы)
SOURCE_WEIGHTS: dict[str, float] = {
    "coindesk.com": 0.9,
    "cointelegraph.com": 0.8,
    "decrypt.co": 0.8,
    "cryptoslate.com": 0.7,
    "bitcoinmagazine.com": 0.8,
    "theblock.co": 0.9,
    "reuters.com": 1.0,
    "bloomberg.com": 1.0,
}

_TAG_CLEAN = re.compile(r"<[^>]+>")


@dataclass
class NewsItem:
    source: str
    title: str
    url: str
    published_ts: int  # ms UTC
    summary: str = ""
    source_weight: float = 0.5
    extra: dict = field(default_factory=dict)


def source_weight_for(source_url: str) -> float:
    for domain, w in SOURCE_WEIGHTS.items():
        if domain in source_url:
            return w
    return 0.5


def _clean_html(text: str) -> str:
    return _TAG_CLEAN.sub(" ", (text or "")).replace("&amp;", "&").replace("&lt;", "<") \
        .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'").strip()


def _parse_ts(value: str | None) -> int:
    if not value:
        return 0
    try:
        return int(parsedate_to_datetime(value).timestamp() * 1000)
    except (ValueError, TypeError):
        pass
    # ISO
    try:
        from datetime import datetime, timezone

        iso = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except (ValueError, TypeError):
        return 0


def parse_feed(xml_text: str, source_url: str, limit: int = 40) -> list[NewsItem]:
    """Разбор RSS 2.0 / Atom. Устойчив к битым фидам (возвращает [] при ошибке)."""
    items: list[NewsItem] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    w = source_weight_for(source_url)

    # RSS 2.0
    for it in root.iter("item"):
        title = _clean_html(it.findtext("title") or "")
        link = (it.findtext("link") or "").strip()
        desc = _clean_html(it.findtext("description") or "")[:600]
        ts = _parse_ts(it.findtext("pubDate") or it.findtext(
            "{http://purl.org/dc/elements/1.1/}date"))
        if title and link:
            items.append(NewsItem(source=source_url, title=title, url=link,
                                  published_ts=ts or 0, summary=desc, source_weight=w))
        if len(items) >= limit:
            return items

    # Atom
    for it in root.findall("atom:entry", ns) or root.findall("entry"):
        title = _clean_html(it.findtext("atom:title", namespaces=ns) or it.findtext("title") or "")
        link_el = it.find("atom:link", ns) or it.find("link")
        link = (link_el.get("href") if link_el is not None else "") or ""
        desc = _clean_html(it.findtext("atom:summary", namespaces=ns)
                           or it.findtext("summary") or it.findtext("content") or "")[:600]
        ts = _parse_ts(it.findtext("atom:updated", namespaces=ns) or it.findtext("updated"))
        if title and link:
            items.append(NewsItem(source=source_url, title=title, url=link,
                                  published_ts=ts or 0, summary=desc, source_weight=w))
        if len(items) >= limit:
            break
    return items


async def fetch_feed(client: httpx.AsyncClient, url: str, limit: int = 40) -> list[NewsItem]:
    """Загрузка одного фида. Ошибка сети не роняет общий сбор."""
    try:
        resp = await client.get(url, timeout=15.0, follow_redirects=True,
                                headers={"User-Agent": "CMA/0.1 (+news reader)"})
        resp.raise_for_status()
        return parse_feed(resp.text, url, limit)
    except Exception as e:  # noqa: BLE001 — сеть/битый фид
        log.warning("Фид недоступен %s: %s", url, e)
        return []
