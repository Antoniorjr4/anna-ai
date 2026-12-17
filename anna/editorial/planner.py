"""Planejador: distribui eventos verificados nos 5 slots respeitando pilares e pesos editoriais."""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, replace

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


def verified_events(conn: sqlite3.Connection, batch_date: str, track: str = "noticia") -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM events WHERE batch_date=? AND status='verified' AND track=? ORDER BY score DESC",
                        (batch_date, track)).fetchall()


# Receita medida na conta (dez/2026): reels com dinheiro, número concreto ou feito técnico no gancho tiveram 300–375
# visualizações ("faturou US$ 1,33 mi", "rodou Doom"); anúncio de recurso sem tensão ficou entre 3 e 9.
MONEY = re.compile(r"(us\$|r\$|€|£|\$\s?\d|\bd[oó]lar|\breais\b|\bmilh(ão|ões|ao|oes)\b|\bbilh(ão|ões|ao|oes)\b|"
                   r"\bmillion\b|\bbillion\b|fatur|receita|lucro|vend(eu|as)|revenue|sales)", re.I)
FEAT = re.compile(r"(do zero|from scratch|sozinh|solo|em \d+ (horas|dias|minutos)|recorde|record|roda(r|ndo)? doom|"
                  r"\bdoom\b|hack|falha|bug|vulnerab|apag|quebr|\d+\s?(%|x|vezes))", re.I)
FLAT = re.compile(r"\b(lança|lançou|lancamento|lançamento|anuncia|anunciou|apresenta|disponível|chega a[o]?s?|ganha "
                  r"(novo|nova|recurso)|libera|atualiza|fora do ar|instabilidade|adia)\b", re.I)


def hook_strength(fc: dict) -> float:
    """Quanto a pauta rende um gancho forte: dinheiro, números confirmados, feito técnico; anúncio morno perde pontos."""
    confirmed = [c["text"] for c in fc.get("claims", []) if c.get("status") == "confirmed"]
    text = " ".join([fc.get("title_pt", "")] + confirmed)
    numeric = sum(1 for c in fc.get("claims", []) if c.get("status") == "confirmed" and c.get("kind") == "numero")
    score = 10.0 * bool(MONEY.search(text)) + 8.0 * bool(FEAT.search(text)) + 2.0 * min(numeric, 4)
    if FLAT.search(fc.get("title_pt", "")) and score < 10:
        score -= 10.0   # lançamento/aviso sem número nem feito: o tipo que não segurou ninguém
    return score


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
    if spec.kind == "reel":
        bonus += hook_strength(fc)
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
    # Curiosidade/dica tem pautas próprias, já em ordem de força; sem nenhuma aprovada, o slot cai na disputa das notícias.
    for spec in (s for s in GRADE if s.track != "noticia"):
        own = sorted(verified_events(conn, batch_date, spec.track),
                     key=lambda ev: ev["score"] + hook_strength(json.loads(ev["factcheck"] or "{}")), reverse=True)
        if own:
            result[spec.slot] = Assignment(spec, own[0]["id"], own[0]["pillar"], own[0]["score"])
    # A notícia do dia (12:00, sempre publicada) escolhe primeiro; depois, os slots mais restritos.
    news = next(s for s in GRADE if s.key == "reel_tendencia")
    borrowed = {s.slot for s in GRADE if s.track != "noticia" and s.slot not in result}  # vira reel de notícia hoje
    rest_specs = [replace(news, slot=s.slot) if s.slot in borrowed else s for s in GRADE if s.slot not in result]
    for spec in sorted(rest_specs, key=lambda s: (s.slot != news.slot, s.slot not in borrowed, len(s.pillars))):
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
        result[spec.slot] = Assignment(spec, ev["id"], ev["pillar"], ev["score"], off or spec.slot in borrowed)
    return [result[s.slot] for s in GRADE if s.slot in result]
