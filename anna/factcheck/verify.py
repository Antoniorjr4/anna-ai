"""Fact-check com regra de 2 fontes independentes.

Divisão de responsabilidades:
- Claude (via `claude -p`, com WebSearch/WebFetch liberados) lê as fontes, extrai afirmações atômicas e
  cita trechos LITERAIS como evidência; se o radar só tem 1 domínio, procura uma 2ª fonte independente.
- Python decide: confere cada citação como substring do texto baixado por nós. Afirmação só é
  `confirmed` com evidência verificada em ≥ 2 domínios independentes. O LLM nunca carimba nada sozinho.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..config import settings
from ..db import set_event_status
from ..llm.claude_cli import NotLoggedIn, run_structured
from ..textutil import jaccard, quote_in_text, registrable_domain, shingles
from .fetch import fetch_many, fetch_text

log = logging.getLogger(__name__)

MAX_SOURCES = 6
MAX_CHARS_PER_SOURCE = 7000


# ---------- contrato com o LLM ----------

class EvidenceOut(BaseModel):
    source: str = Field(description="ID da fonte fornecida (ex.: 'S2') OU URL completa de uma fonte extra encontrada na busca")
    quote: str = Field(description="Trecho copiado LITERALMENTE da fonte, no idioma original, 12 a 300 caracteres")


class ClaimOut(BaseModel):
    text_pt: str = Field(description="Afirmação atômica em português, sem adjetivos, sem opinião")
    kind: Literal["numero", "fato", "data", "citacao"]
    core: bool = Field(description="true se é o fato central do evento")
    evidence: list[EvidenceOut]


class ExtraSourceOut(BaseModel):
    url: str
    why_independent: str


class FactcheckOut(BaseModel):
    same_event_source_ids: list[str] = Field(description="IDs das fontes fornecidas que tratam do MESMO evento central")
    event_title_pt: str = Field(description="Título factual em PT-BR, até 90 caracteres")
    context_pt: str = Field(description="2 a 4 frases de contexto em PT-BR usando só o que está nas fontes")
    pillar: Literal["ia", "hardware", "games", "cripto", "fronteira"]
    is_rumor: bool = Field(description="true se o fato central é vazamento, rumor ou 'segundo pessoas próximas'")
    primary_source_url: str = Field(description="URL da fonte primária oficial (anúncio, paper, repo) ou string vazia")
    extra_sources: list[ExtraSourceOut] = Field(description="Fontes encontradas na busca web (vazio se não precisou)")
    claims: list[ClaimOut] = Field(description="3 a 8 afirmações atômicas")
    risk_notes: str = Field(description="Riscos editoriais: claims de fabricante, números não comparáveis, conflito entre fontes")


SYSTEM = """Você é o verificador de fatos da ΛNNA.ai, uma editora técnica brasileira sobre IA, hardware, games e
infraestrutura cripto. Sua função é extrair afirmações verificáveis e as evidências LITERAIS que as sustentam.

Regras invioláveis:
1. Cada evidência `quote` precisa ser uma cópia EXATA, caractere por caractere, de um trecho contínuo da fonte
   (idioma original). Não traduza, não resuma, não junte trechos. Um programa vai conferir com busca de substring;
   citação inexata é descartada.
2. Afirmações são atômicas e neutras: um fato por item. Números, datas e nomes exatamente como na fonte.
3. Sempre que possível, cite o MESMO fato em fontes de domínios diferentes — é isso que confirma a afirmação.
4. Se menos de duas fontes fornecidas (de domínios diferentes) tratam do evento central, use WebSearch para achar
   uma fonte independente e confiável (de preferência a fonte primária oficial), leia com WebFetch e cite-a pela URL
   completa em `source`. Nunca invente URL.
5. Benchmarks e números divulgados pelo próprio fabricante devem ser escritos como "segundo a <empresa>".
6. Vazamento, rumor, "fontes próximas" ou "reportedly" ⇒ is_rumor=true.
7. Não inclua nenhuma informação que não esteja nas fontes. Nada de conhecimento prévio."""


def _event_sources(conn: sqlite3.Connection, event_row: sqlite3.Row) -> list[dict]:
    ids = json.loads(event_row["item_ids"])
    rows = conn.execute(f"SELECT * FROM items WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    best: dict[str, sqlite3.Row] = {}
    for r in sorted(rows, key=lambda r: (r["tier"], r["published_at"])):
        best.setdefault(r["domain"], r)  # 1 item por domínio
    chosen = list(best.values())[:MAX_SOURCES]
    texts = fetch_many([r["url"] for r in chosen])
    sources = []
    for i, r in enumerate(chosen, 1):
        fetched = texts[r["url"]]
        body = fetched["text"] if fetched["ok"] else ""
        full = "\n".join(x for x in (r["title"], r["summary"] or "", body) if x)
        sources.append({"id": f"S{i}", "url": r["url"], "domain": r["domain"], "tier": r["tier"], "title": r["title"],
                        "published_at": r["published_at"], "text": full, "fetched": fetched["ok"]})
    return _drop_syndicated(sources)


def _drop_syndicated(sources: list[dict]) -> list[dict]:
    """Remove cópias (texto quase idêntico em domínios diferentes): não contam como fontes independentes."""
    kept: list[dict] = []
    for s in sources:
        sh = shingles(s["text"])
        dup = next((k for k in kept if sh and jaccard(sh, k["_sh"]) > 0.6), None)
        if dup:
            dup.setdefault("syndicated_copies", []).append(s["domain"])
            continue
        s["_sh"] = sh
        kept.append(s)
    for k in kept:
        k.pop("_sh", None)
    return kept


def _prompt(event_row: sqlite3.Row, sources: list[dict]) -> str:
    parts = [f"EVENTO CANDIDATO (título do radar): {event_row['title']}\n",
             "FONTES COLETADAS PELO RADAR (cada uma com ID):\n"]
    for s in sources:
        parts.append(f"=== {s['id']} · {s['domain']} · tier {s['tier']} · publicado {s['published_at']}\n"
                     f"URL: {s['url']}\n{s['text'][:MAX_CHARS_PER_SOURCE]}\n")
    domains = {s["domain"] for s in sources}
    if len(domains) < settings.min_independent_sources:
        parts.append("\nATENÇÃO: só há 1 domínio. Busque uma 2ª fonte independente antes de extrair as afirmações.\n")
    parts.append("\nExtraia 3 a 8 afirmações com evidências literais. Prefira números concretos e o fato central.")
    return "\n".join(parts)


def verify_event(conn: sqlite3.Connection, event_id: int) -> dict:
    ev = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    sources = _event_sources(conn, ev)
    if not any(s["fetched"] for s in sources) and all(len(s["text"]) < 300 for s in sources):
        result = {"status": "quarantined", "reason": "nenhuma fonte com texto legível"}
        set_event_status(conn, event_id, "quarantined", result["reason"], {"sources": _public(sources), **result})
        return result

    try:
        out = run_structured(purpose=f"factcheck:{event_id}", system=SYSTEM, prompt=_prompt(ev, sources),
                             output=FactcheckOut, tools=["WebSearch", "WebFetch"])
    except NotLoggedIn:
        raise
    except Exception as exc:
        result = {"status": "error", "reason": str(exc)[:300]}
        log.warning("fact-check %s falhou: %s", event_id, exc)
        return result

    by_id = {s["id"]: s for s in sources}
    extra_urls = sorted({e.source for c in out.claims for e in c.evidence if e.source.startswith("http")})
    extra_texts = fetch_many(extra_urls) if extra_urls else {}
    claims = []
    for n, c in enumerate(out.claims, 1):
        ev_list = []
        for e in c.evidence:
            if e.source in by_id:
                src = by_id[e.source]
                url, domain, text = src["url"], src["domain"], src["text"]
            elif e.source.startswith("http"):
                fetched = extra_texts.get(e.source) or fetch_text(e.source)
                url, domain, text = e.source, registrable_domain(fetched["final_url"]), fetched["text"]
            else:
                continue
            ev_list.append({"source": e.source, "url": url, "domain": domain, "quote": e.quote,
                            "verified": bool(text) and quote_in_text(e.quote, text)})
        verified_domains = sorted({x["domain"] for x in ev_list if x["verified"]})
        status = ("confirmed" if len(verified_domains) >= settings.min_independent_sources
                  else "single_source" if verified_domains else "unverified")
        claims.append({"id": f"C{n}", "text": c.text_pt, "kind": c.kind, "core": c.core, "status": status,
                       "domains": verified_domains, "evidence": ev_list})

    confirmed = [c for c in claims if c["status"] == "confirmed"]
    passed = len(confirmed) >= 2 and any(c["core"] for c in confirmed)
    checked_at = datetime.now(settings.tz).strftime("%d/%m/%Y %H:%M BRT")
    all_domains = sorted({d for c in confirmed for d in c["domains"]})
    fc = {
        "status": "verified" if passed else "quarantined",
        "reason": None if passed else f"{len(confirmed)} afirmação(ões) confirmada(s) em 2+ fontes; núcleo confirmado: "
                                      f"{any(c['core'] for c in confirmed)}",
        "checked_at": checked_at,
        "title_pt": out.event_title_pt,
        "context_pt": out.context_pt,
        "pillar": out.pillar,
        "is_rumor": out.is_rumor,
        "primary_source_url": out.primary_source_url or None,
        "risk_notes": out.risk_notes,
        "confirmed_domains": all_domains,
        "sources": _public(sources) + [{"id": u, "url": u, "domain": registrable_domain(u), "extra": True}
                                       for u in extra_urls],
        "claims": claims,
    }
    if passed:
        conn.execute("UPDATE events SET pillar=? WHERE id=?", (out.pillar, event_id))
    set_event_status(conn, event_id, fc["status"], fc["reason"], fc)
    conn.commit()
    return fc


def _public(sources: list[dict]) -> list[dict]:
    return [{k: v for k, v in s.items() if k != "text"} for s in sources]
