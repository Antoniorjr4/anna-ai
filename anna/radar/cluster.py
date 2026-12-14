"""Agrupa itens do radar em eventos (mesma notícia em fontes diferentes) e calcula o score de cada evento."""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..db import utcnow
from ..textutil import entities, jaccard, tokens
from .score import PILLAR_WEIGHTS, classify, viral_score


@dataclass
class Item:
    id: int
    domain: str
    tier: int
    pillar_hint: str | None
    url: str
    title: str
    summary: str
    published_at: datetime
    traction: float
    toks: set[str] = field(default_factory=set)
    ents: set[str] = field(default_factory=set)


@dataclass
class Event:
    items: list[Item]
    pillar: str = ""
    score: float = 0.0
    score_parts: dict[str, float] = field(default_factory=dict)

    @property
    def domains(self) -> list[str]:
        return sorted({i.domain for i in self.items})

    @property
    def lead(self) -> Item:
        """Item que dá título ao evento: melhor tier, depois o mais antigo (quem deu primeiro)."""
        return sorted(self.items, key=lambda i: (i.tier, i.published_at))[0]


def similar(a: Item, b: Item) -> bool:
    """Mesmo evento? Combina sobreposição de tokens do título e de entidades (nomes, modelos, siglas)."""
    j = jaccard(a.toks, b.toks)
    shared_ents = a.ents & b.ents
    strong = {e for e in shared_ents if any(c.isdigit() for c in e) or len(e) >= 5}
    if j >= 0.45:
        return True
    if j >= 0.25 and len(shared_ents) >= 2:
        return True
    if len(strong) >= 2 and j >= 0.15:
        return True
    return False


def load_items(conn: sqlite3.Connection, hours: int) -> list[Item]:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    rows = conn.execute("SELECT * FROM items WHERE published_at >= ? AND source_key != 'curiosidades' ORDER BY published_at", (since,)).fetchall()
    out = []
    for r in rows:
        it = Item(r["id"], r["domain"], r["tier"], r["pillar_hint"], r["url"], r["title"], r["summary"] or "",
                  datetime.fromisoformat(r["published_at"]), r["traction"] or 0.0)
        it.toks = set(tokens(it.title))
        it.ents = entities(it.title)
        out.append(it)
    return out


def cluster(items: list[Item]) -> list[Event]:
    """Agrupamento guloso com ligação média: um item só entra num grupo se for similar à maioria dos membros.

    Evita o efeito cadeia do union-find (A~B, B~C, C~D ⇒ A e D no mesmo evento sem relação)."""
    groups: list[list[Item]] = []
    index: dict[str, set[int]] = defaultdict(set)  # token/entidade → grupos que o contêm
    for it in sorted(items, key=lambda i: (i.tier, i.published_at)):
        keys = it.toks | it.ents
        cand = Counter(g for k in keys for g in index[k])
        best, best_ratio = None, 0.0
        for g, shared in cand.most_common(15):
            if shared < 2:
                continue
            members = groups[g]
            hits = sum(1 for m in members if similar(it, m))
            ratio = hits / len(members)
            if hits and ratio >= 0.5 and ratio > best_ratio:
                best, best_ratio = g, ratio
        if best is None:
            groups.append([it])
            best = len(groups) - 1
        else:
            groups[best].append(it)
        for k in keys:
            index[k].add(best)
    return [Event(g) for g in groups]


def pillar_deficits(conn: sqlite3.Connection, days: int = 7) -> dict[str, float]:
    """Pilares abaixo do peso-alvo nos últimos N dias ganham bônus (0..0.3)."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    rows = conn.execute("SELECT pillar, COUNT(*) n FROM pieces WHERE batch_date >= ? AND status != 'discarded' GROUP BY pillar",
                        (since,)).fetchall()
    total = sum(r["n"] for r in rows)
    if not total:
        return {p: 0.0 for p in PILLAR_WEIGHTS}
    share = {r["pillar"]: r["n"] / total for r in rows}
    return {p: max(0.0, min(0.3, (w - share.get(p, 0.0)))) for p, w in PILLAR_WEIGHTS.items()}


def recent_titles(conn: sqlite3.Connection, days: int = 14) -> list[set[str]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    rows = conn.execute(
        "SELECT e.title FROM pieces p JOIN events e ON e.id = p.event_id WHERE p.batch_date >= ? AND p.status != 'discarded'",
        (since,)).fetchall()
    return [set(tokens(r["title"])) for r in rows]


def score_events(conn: sqlite3.Connection, events: list[Event]) -> list[Event]:
    deficits = pillar_deficits(conn)
    history = recent_titles(conn)
    now = datetime.now(timezone.utc)
    for ev in events:
        lead = ev.lead
        text = " ".join(i.title + " " + i.summary[:300] for i in ev.items[:6])
        hints = Counter(i.pillar_hint for i in ev.items if i.pillar_hint)
        hint = hints.most_common(1)[0][0] if hints else None
        ev.pillar, pscores = classify(text, hint)
        rep = max((jaccard(lead.toks, h) for h in history), default=0.0)
        ev.score, ev.score_parts = viral_score(
            title=lead.title, summary=lead.summary, published_at=min(i.published_at for i in ev.items),
            n_domains=len(ev.domains), best_tier=min(i.tier for i in ev.items),
            traction=max(i.traction for i in ev.items), pillar_scores=pscores,
            pillar_deficit=deficits.get(ev.pillar, 0.0), repeat_similarity=rep, now=now,
        )
    events.sort(key=lambda e: e.score, reverse=True)
    return events


def build_events(conn: sqlite3.Connection, batch_date: str, hours: int) -> list[Event]:
    """Reconstrói os eventos candidatos do lote (idempotente por batch_date: apaga candidatos não verificados)."""
    conn.execute("DELETE FROM events WHERE batch_date=? AND status='candidate' AND track='noticia'", (batch_date,))
    known = {
        tuple(sorted(json.loads(r["item_ids"]))): r["id"]
        for r in conn.execute("SELECT id, item_ids FROM events WHERE batch_date=?", (batch_date,))
    }
    events = score_events(conn, cluster(load_items(conn, hours)))
    now = utcnow()
    for ev in events:
        ids = tuple(sorted(i.id for i in ev.items))
        if ids in known:
            continue
        conn.execute(
            "INSERT INTO events(batch_date, title, pillar, score, item_ids, domains, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?, 'candidate', ?, ?)",
            (batch_date, ev.lead.title, ev.pillar, round(ev.score, 2), json.dumps(list(ids)), json.dumps(ev.domains), now, now),
        )
    conn.commit()
    return events
