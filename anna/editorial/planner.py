"""Planejador: distribui eventos verificados nos 5 slots respeitando pilares e pesos editoriais."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from .formats import GRADE, SlotSpec

# Teto diário por pilar, coerente com os pesos (IA 45 % ≈ até 3 de 5; demais ≈ até 2 de 5).
MAX_PER_PILLAR = {"ia": 3, "hardware": 2, "games": 2, "cripto": 2, "fronteira": 2}


@dataclass
class Assignment:
    spec: SlotSpec
    event_id: int
    pillar: str
    score: float
    off_grade: bool = False  # pilar fora da preferência do slot (fallback)


def verified_events(conn: sqlite3.Connection, batch_date: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM events WHERE batch_date=? AND status='verified' ORDER BY score DESC",
                        (batch_date,)).fetchall()


def _fit(spec: SlotSpec, ev: sqlite3.Row) -> float:
    """Afinidade evento×slot: preferência de pilar + o formato pede números/comparação?"""
    fc = json.loads(ev["factcheck"])
    pillar_rank = spec.pillars.index(ev["pillar"]) if ev["pillar"] in spec.pillars else None
    if pillar_rank is None:
        return -1
    numeric = sum(1 for c in fc["claims"] if c["status"] == "confirmed" and c["kind"] == "numero")
    # Cobertura confirmada é o melhor sinal de "notícia do dia": cada domínio além de 2 vale +6.
    bonus = 6.0 * max(0, len(fc.get("confirmed_domains", [])) - 2)
    if spec.key in ("carousel_deepdive", "post_viral"):
        bonus += 6 * min(numeric, 3)          # dado vira tabela/número grande
    if spec.key == "reel_radar":
        bonus += 8 if not fc.get("is_rumor") else -10
    if spec.key == "reel_tendencia":
        bonus += 4 * len(fc.get("confirmed_domains", [])) ** 0.5
    return ev["score"] + bonus - 3 * pillar_rank


def plan(conn: sqlite3.Connection, batch_date: str) -> list[Assignment]:
    # Replanejar é idempotente: eventos já planejados neste lote voltam ao pool.
    conn.execute("UPDATE events SET status='verified' WHERE batch_date=? AND status='planned'", (batch_date,))
    events = verified_events(conn, batch_date)
    from ..publish.flow import pillar_bonus  # realimentação: desempenho medido por pilar (±6 pontos, após 3+ posts)

    bonus = pillar_bonus(conn)
    used: set[int] = set()
    pillar_count: dict[str, int] = {}
    result: dict[str, Assignment] = {}
    # Slots mais restritos primeiro (15:30 só aceita hardware/games).
    for spec in sorted(GRADE, key=lambda s: len(s.pillars)):
        # Diversidade: cada peça já planejada no mesmo pilar custa 10 pontos.
        ranked = sorted(((_fit(spec, ev) + (bonus.get(ev["pillar"], 0.0) - 10 * pillar_count.get(ev["pillar"], 0) if _fit(spec, ev) >= 0 else 0), ev)
                         for ev in events if ev["id"] not in used), key=lambda x: x[0], reverse=True)
        pick = next(((f, ev) for f, ev in ranked if f >= 0 and pillar_count.get(ev["pillar"], 0) < MAX_PER_PILLAR.get(ev["pillar"], 2)), None)
        off = False
        if pick is None:  # sem evento do pilar preferido: usa o melhor restante e sinaliza na revisão
            rest = [ev for ev in events if ev["id"] not in used]
            if not rest:
                continue
            pick, off = (rest[0]["score"], rest[0]), True
        _, ev = pick
        used.add(ev["id"])
        pillar_count[ev["pillar"]] = pillar_count.get(ev["pillar"], 0) + 1
        result[spec.slot] = Assignment(spec, ev["id"], ev["pillar"], ev["score"], off)
    return [result[s.slot] for s in GRADE if s.slot in result]
