"""Coleta do Radar: RSS/Atom + Hacker News (Algolia). Só conteúdo público, com User-Agent identificado."""
from __future__ import annotations

import asyncio
import calendar
import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import feedparser
import httpx
import yaml

from ..config import settings
from ..db import utcnow
from ..textutil import canonical_url, registrable_domain, strip_html, title_key

log = logging.getLogger(__name__)


@dataclass
class Source:
    key: str
    kind: str
    tier: int
    pillar: str | None
    url: str
    max_items: int = 40


@dataclass
class RawItem:
    source_key: str
    domain: str
    tier: int
    pillar_hint: str | None
    url: str
    title: str
    summary: str
    lang: str
    published_at: datetime
    traction: float = 0.0


def load_sources() -> list[Source]:
    data = yaml.safe_load(settings.sources_file.read_text(encoding="utf-8"))
    return [Source(**s) for s in data["sources"]]


def _known_tiers(sources: list[Source]) -> dict[str, int]:
    tiers: dict[str, int] = {}
    for s in sources:
        if s.kind == "rss":
            d = registrable_domain(s.url)
            tiers[d] = min(tiers.get(d, 9), s.tier)
    return tiers


def _entry_time(entry: Any) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        t = entry.get(attr)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


_HREF_RE = re.compile(r'href="(https?://[^"]+)"')


def _reddit_link(entry: Any) -> str | None:
    """Num post de link do Reddit, o artigo real está no conteúdo ('[link]')."""
    content = " ".join(c.get("value", "") for c in entry.get("content", [])) or entry.get("summary", "")
    for href in _HREF_RE.findall(content):
        dom = registrable_domain(href)
        if dom not in {"reddit.com", "redd.it", "redditmedia.com", "redditstatic.com"}:
            return href
    return None


def _guess_lang(text: str) -> str:
    pt = len(re.findall(r"\b(não|são|também|está|você|para|com|uma|dos|das|que)\b", text.lower()))
    return "pt" if pt >= 2 else "en"


def parse_rss(source: Source, body: bytes, tiers: dict[str, int], since: datetime) -> list[RawItem]:
    feed = feedparser.parse(body)
    items: list[RawItem] = []
    for entry in feed.entries[: source.max_items]:
        title = strip_html(entry.get("title", ""))
        link = entry.get("link", "")
        if not title or not link:
            continue
        published = _entry_time(entry) or datetime.now(timezone.utc)
        if published < since:
            continue
        summary = strip_html(entry.get("summary", ""))[:1200]
        url, tier, domain = link, source.tier, registrable_domain(link)
        if domain == "reddit.com":
            real = _reddit_link(entry)
            if real:
                url, domain = real, registrable_domain(real)
                tier = tiers.get(domain, 3)
        items.append(RawItem(source.key, domain, tier, source.pillar, url, title, summary,
                             _guess_lang(title + " " + summary), published))
    return items


def parse_hn(source: Source, payload: dict[str, Any], tiers: dict[str, int], since: datetime) -> list[RawItem]:
    items: list[RawItem] = []
    for hit in payload.get("hits", []):
        url, title = hit.get("url"), hit.get("title")
        if not url or not title:
            continue  # Ask HN / Show HN sem link externo
        published = datetime.fromtimestamp(hit.get("created_at_i", 0), tz=timezone.utc)
        if published < since:
            continue
        domain = registrable_domain(url)
        items.append(RawItem(source.key, domain, tiers.get(domain, 3), None, url, title, "", "en", published,
                             traction=float(hit.get("points") or 0)))
    return items


async def _fetch(client: httpx.AsyncClient, source: Source) -> tuple[Source, bytes | None, str | None]:
    try:
        r = await client.get(source.url)
        r.raise_for_status()
        return source, r.content, None
    except Exception as exc:  # rede/HTTP: registra e segue
        return source, None, f"{type(exc).__name__}: {str(exc)[:160]}"


async def fetch_all(sources: list[Source]) -> list[tuple[Source, bytes | None, str | None]]:
    limits = httpx.Limits(max_connections=12)
    headers = {"User-Agent": settings.user_agent, "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, */*"}
    async with httpx.AsyncClient(timeout=settings.http_timeout_s, follow_redirects=True, headers=headers, limits=limits) as client:
        return await asyncio.gather(*(_fetch(client, s) for s in sources))


def collect(conn: sqlite3.Connection, lookback_hours: int | None = None) -> dict[str, Any]:
    """Coleta todas as fontes e grava itens novos. Retorna relatório por fonte."""
    import json

    sources = load_sources()
    tiers = _known_tiers(sources)
    since = datetime.now(timezone.utc) - timedelta(hours=lookback_hours or settings.lookback_hours)
    results = asyncio.run(fetch_all(sources))
    report: dict[str, Any] = {"ok": {}, "failed": {}, "new_items": 0}
    for source, body, err in results:
        if err or body is None:
            report["failed"][source.key] = err
            continue
        try:
            if source.kind == "hn":
                raw = parse_hn(source, json.loads(body), tiers, since)
            else:
                raw = parse_rss(source, body, tiers, since)
        except Exception as exc:
            report["failed"][source.key] = f"parse: {exc}"
            continue
        new = 0
        for it in raw:
            cur = conn.execute(
                """INSERT OR IGNORE INTO items(source_key, domain, tier, pillar_hint, url, canonical_url, title, summary,
                   lang, published_at, fetched_at, traction, title_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (it.source_key, it.domain, it.tier, it.pillar_hint, it.url, canonical_url(it.url), it.title, it.summary,
                 it.lang, it.published_at.replace(microsecond=0).isoformat(), utcnow(), it.traction, title_key(it.title)),
            )
            if cur.rowcount:
                new += 1
            elif it.traction:
                conn.execute("UPDATE items SET traction=MAX(traction, ?) WHERE canonical_url=?",
                             (it.traction, canonical_url(it.url)))
        report["ok"][source.key] = {"parsed": len(raw), "new": new}
        report["new_items"] += new
    conn.commit()
    return report
