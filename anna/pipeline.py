"""Orquestra o lote diário da Fase 2: radar → fact-check → planejamento → roteiros → arquivos de revisão."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import settings
from .db import connect, log_transition, utcnow
from .editorial.formats import GRADE, spec_for
from .editorial.planner import plan
from .editorial.writer import write_piece
from .factcheck.verify import verify_event
from .llm.claude_cli import NotLoggedIn
from .radar.cluster import build_events
from .radar.collect import collect
from .radar.score import DEALS
from .textutil import fold

log = logging.getLogger(__name__)
FACTCHECK_WORKERS = 3


def default_batch_date() -> str:
    now = datetime.now(settings.tz)
    return (now.date() + timedelta(days=1) if now.hour >= 21 else now.date()).isoformat()


def run_radar(batch_date: str) -> dict:
    conn = connect()
    report = collect(conn)
    hours = settings.lookback_hours
    events = build_events(conn, batch_date, hours)
    multi = sum(1 for e in events if len(e.domains) >= 2)
    if multi < 8 and hours < 72:  # fim de semana / dia fraco: amplia a janela
        hours = 72
        events = build_events(conn, batch_date, hours)
        multi = sum(1 for e in events if len(e.domains) >= 2)
    conn.close()
    return {"collect": report, "events": len(events), "multi_domain": multi, "lookback_hours": hours}


def _candidates(conn, batch_date: str, limit: int) -> list[int]:
    rows = conn.execute("SELECT id, title, pillar, score, domains FROM events WHERE batch_date=? AND status='candidate' AND track='noticia'",
                        (batch_date,)).fetchall()
    scored = []
    for r in rows:
        if DEALS.search(fold(r["title"])):
            continue
        n_dom = len(json.loads(r["domains"]))
        scored.append((r["score"] + (15 if n_dom >= 2 else 0), r["pillar"], r["id"]))
    scored.sort(reverse=True)
    picked = [i for _, _, i in scored[:limit]]
    # Garante variedade: pelo menos 2 candidatos de hardware/games.
    hw = [i for _, p, i in scored if p in ("hardware", "games") and i not in picked][:2]
    if sum(1 for _, p, i in scored[:limit] if p in ("hardware", "games")) < 2:
        picked = picked[: limit - len(hw)] + hw
    return picked


def _verify_one(event_id: int) -> tuple[int, dict]:
    conn = connect()
    try:
        return event_id, verify_event(conn, event_id)
    finally:
        conn.close()


def run_factcheck(batch_date: str, need: int = 7) -> dict:
    conn = connect()
    ids = _candidates(conn, batch_date, settings.max_factchecks_per_batch)
    conn.close()
    results: dict[int, dict] = {}
    verified = 0
    for wave_start in range(0, len(ids), FACTCHECK_WORKERS):
        wave = ids[wave_start: wave_start + FACTCHECK_WORKERS]
        with ThreadPoolExecutor(max_workers=FACTCHECK_WORKERS) as pool:
            for event_id, res in pool.map(_verify_one, wave):
                results[event_id] = res
                verified += res.get("status") == "verified"
                log.info("fact-check %s → %s", event_id, res.get("status"))
        if verified >= need:
            break
    return {"checked": len(results), "verified": verified,
            "by_event": {k: {"status": v.get("status"), "reason": v.get("reason")} for k, v in results.items()}}


def run_curiosities(batch_date: str, need: int = 6) -> dict:
    """Acha e checa pautas para o reel de curiosidade/dica. Uma falha aqui não derruba o lote: o slot usa uma notícia."""
    from .radar.curiosities import discover

    conn = connect()
    try:
        ids = discover(conn, batch_date)
    finally:
        conn.close()
    results: dict[int, dict] = {}
    for start in range(0, len(ids), FACTCHECK_WORKERS):
        with ThreadPoolExecutor(max_workers=FACTCHECK_WORKERS) as pool:
            results.update(pool.map(_verify_one, ids[start:start + FACTCHECK_WORKERS]))
        if sum(r.get("status") == "verified" for r in results.values()) >= need:
            break
    return {"found": len(ids), "checked": len(results), "verified": sum(r.get("status") == "verified" for r in results.values()),
            "by_event": {k: {"status": v.get("status"), "reason": v.get("reason")} for k, v in results.items()}}


def run_editorial(batch_date: str) -> list[dict]:
    conn = connect()
    assignments = plan(conn, batch_date)
    pieces = []
    for a in assignments:
        ev = conn.execute("SELECT * FROM events WHERE id=?", (a.event_id,)).fetchone()
        fc = json.loads(ev["factcheck"])
        log.info("roteirizando %s (%s) — %s", a.spec.slot, a.spec.key, fc["title_pt"])
        nxt = conn.execute("SELECT factcheck FROM events WHERE id=?", (a.next_event,)).fetchone() if a.next_event else None
        next_title = json.loads(nxt["factcheck"])["title_pt"] if nxt else None
        out = write_piece(a.spec, fc, a.event_id, next_title=next_title)
        if a.spec.teaser:  # sem história reservada, amanhã escolhe do zero (nunca repete a de hoje)
            if a.next_event:
                conn.execute("UPDATE events SET status='reserved', updated_at=? WHERE id=?", (utcnow(), a.next_event))
            conn.execute("INSERT INTO kv(key, value) VALUES ('next_story', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (str(a.next_event or ""),))
        status = "scripted" if out["lint"]["passed"] else "lint_failed"
        now = utcnow()
        conn.execute(
            """INSERT INTO pieces(batch_date, slot, format, event_id, pillar, status, script, lint, attempts, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(batch_date, slot) DO UPDATE SET format=excluded.format, event_id=excluded.event_id,
               pillar=excluded.pillar, status=excluded.status, script=excluded.script, lint=excluded.lint,
               attempts=excluded.attempts, updated_at=excluded.updated_at""",
            (batch_date, a.spec.slot, a.spec.key, a.event_id, a.pillar, status,
             json.dumps(out["script"], ensure_ascii=False), json.dumps(out["lint"], ensure_ascii=False), out["attempts"], now, now))
        piece_id = conn.execute("SELECT id FROM pieces WHERE batch_date=? AND slot=?", (batch_date, a.spec.slot)).fetchone()["id"]
        log_transition(conn, "piece", piece_id, "planned", status)
        conn.execute("UPDATE events SET status='planned', updated_at=? WHERE id=?", (now, a.event_id))
        conn.commit()
        pieces.append({"slot": a.spec.slot, "format": a.spec.key, "label": a.spec.label, "pillar": a.pillar,
                       "off_grade": a.off_grade, "event_id": a.event_id, "status": status, "factcheck": fc, **out})
    conn.close()
    return pieces


def piece_stem(slot: str, fmt: str) -> str:
    return f"{slot.replace(':', 'h')}_{fmt}"


def regenerate_slot(batch_date: str, slot: str, feedback: str | None = None, replace: bool = False) -> dict:
    """Refaz uma peça do lote. `feedback`: reescreve a mesma pauta com o pedido do editor (botão Ajustar).
    `replace`: troca a pauta pelo melhor evento verificado ainda não usado no lote (botão Trocar pauta)."""
    from .editorial.planner import _fit, verified_events

    conn = connect()
    row = conn.execute("SELECT * FROM pieces WHERE batch_date=? AND slot=?", (batch_date, slot)).fetchone()
    if not row:
        raise ValueError(f"sem peça para {batch_date} {slot}")
    # pelo formato: peças antigas podem estar num horário que hoje é de outro formato
    spec = spec_for(row["format"]) or next(s for s in GRADE if s.slot == slot)
    event_id, previous = row["event_id"], json.loads(row["script"] or "null")
    off_grade = False
    if replace:
        used = {r["event_id"] for r in conn.execute("SELECT event_id FROM pieces WHERE batch_date=?", (batch_date,))}
        pool = [ev for ev in verified_events(conn, batch_date, spec.track) if ev["id"] not in used]
        if not pool and spec.track != "noticia":  # acabaram as curiosidades checadas: procura outras
            run_curiosities(batch_date, need=1)
            pool = [ev for ev in verified_events(conn, batch_date, spec.track) if ev["id"] not in used]
        if not pool:
            raise ValueError("não há outro evento verificado disponível hoje para trocar a pauta")
        ranked = sorted(pool, key=lambda ev: _fit(spec, ev) if spec.track == "noticia" else ev["score"], reverse=True)
        best = ranked[0]
        off_grade = _fit(spec, best) < 0
        conn.execute("UPDATE events SET status='rejected', updated_at=? WHERE id=?", (utcnow(), event_id))
        log_transition(conn, "event", event_id, "planned", "rejected", actor="editor", reason="trocar pauta")
        event_id, previous, feedback = best["id"], None, None
    ev = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    fc = json.loads(ev["factcheck"])
    next_title = None
    if spec.teaser:  # refazer a história não muda a de amanhã, que já foi anunciada
        kv = conn.execute("SELECT value FROM kv WHERE key='next_story'").fetchone()
        nxt = conn.execute("SELECT factcheck FROM events WHERE id=?", (int(kv["value"]),)).fetchone() if kv and kv["value"] else None
        next_title = json.loads(nxt["factcheck"])["title_pt"] if nxt else None
    out = write_piece(spec, fc, event_id, feedback=feedback, previous=previous, next_title=next_title)
    status = "scripted" if out["lint"]["passed"] else "lint_failed"
    conn.execute("UPDATE pieces SET event_id=?, pillar=?, status=?, script=?, lint=?, attempts=?, updated_at=? WHERE id=?",
                 (event_id, ev["pillar"], status, json.dumps(out["script"], ensure_ascii=False),
                  json.dumps(out["lint"], ensure_ascii=False), out["attempts"], utcnow(), row["id"]))
    conn.execute("UPDATE events SET status='planned', updated_at=? WHERE id=?", (utcnow(), event_id))
    log_transition(conn, "piece", row["id"], row["status"], status, actor="editor",
                   reason="trocar pauta" if replace else f"ajuste: {(feedback or '')[:200]}")
    conn.commit()
    conn.close()
    piece = {"slot": slot, "format": spec.key, "label": spec.label, "pillar": ev["pillar"], "off_grade": off_grade,
             "event_id": event_id, "status": status, "factcheck": fc, **out}
    out_dir = settings.output_dir / batch_date / "pecas"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{piece_stem(slot, spec.key)}.json").write_text(json.dumps(piece, ensure_ascii=False, indent=2), encoding="utf-8")
    return piece


def export_batch(batch_date: str, pieces: list[dict]) -> Path:
    out_dir = settings.output_dir / batch_date
    (out_dir / "pecas").mkdir(parents=True, exist_ok=True)
    for p in pieces:
        name = f"{p['slot'].replace(':', 'h')}_{p['format']}.json"
        (out_dir / "pecas" / name).write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
    lote = {"batch_date": batch_date, "generated_at": datetime.now(settings.tz).isoformat(timespec="seconds"),
            "pieces": [{k: p[k] for k in ("slot", "format", "pillar", "status", "event_id")} | {
                "title": p["factcheck"]["title_pt"], "file": f"pecas/{p['slot'].replace(':', 'h')}_{p['format']}.json"}
                for p in pieces]}
    (out_dir / "lote.json").write_text(json.dumps(lote, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "LOTE.md").write_text(render_markdown(batch_date, pieces), encoding="utf-8")
    return out_dir


def render_markdown(batch_date: str, pieces: list[dict]) -> str:
    lines = [f"# ΛNNA.ai — Lote {batch_date}", "",
             f"Gerado em {datetime.now(settings.tz):%d/%m/%Y %H:%M} BRT · {len(pieces)} peças · "
             f"{sum(p['status'] == 'scripted' for p in pieces)} aprovadas no revisor automático", ""]
    for p in pieces:
        fc, s = p["factcheck"], p["script"]
        lines += [f"## {p['slot']} — {p['label']}", "",
                  f"**Pauta:** {fc['title_pt']}  ", f"**Pilar:** {p['pillar']}"
                  + (" ⚠️ fora da grade preferida" if p["off_grade"] else "")
                  + f" · **Rumor:** {'sim' if fc['is_rumor'] else 'não'} · **Checado em:** {fc['checked_at']}  ",
                  f"**Revisor automático:** {'✅ passou' if p['lint']['passed'] else '❌ ' + '; '.join(p['lint']['issues'])}"
                  f" ({p['attempts']} rodada(s))", ""]
        if s["format"] == "reel":
            lines += [f"**Gancho (tela):** {s['hook']['on_screen']}  ", f"**Gancho (fala):** {s['hook']['spoken']}", ""]
            for b in s["beats"]:
                lines.append(f"- `{b['seconds']:>4.1f}s` [{b['visual']['kind']}] {b['narration']}"
                             + (f" — *tela:* {b['on_screen']}" if b["on_screen"] else ""))
            lines += [f"- **Fecho:** {s['closing_line']}", f"- **Lower third:** {s['lower_third']}", ""]
        else:
            for i, sl in enumerate(s["slides"], 1):
                extra = f" · **{sl['big_number']}**" if sl.get("big_number") else ""
                lines.append(f"{i}. *({sl['type']})* **{sl['title']}**{extra}" + (f" — {sl['body']}" if sl["body"] else ""))
                if sl.get("table"):
                    t = sl["table"]
                    lines += ["", "   | " + " | ".join(t["headers"]) + " |", "   |" + "---|" * len(t["headers"])]
                    lines += ["   | " + " | ".join(r) + " |" for r in t["rows"]]
                    lines.append("")
                if sl.get("bars"):
                    lines.append("   " + " · ".join(f"{b['label']}: {b['value']:g} {b['unit']} ({b['role']})" for b in sl["bars"]))
            lines.append("")
        lines += [f"**Capa:** {s['cover']['title']} (laranja: *{s['cover']['highlight_word']}*)", "",
                  "**Legenda final:**", "", "```", s["caption"]["final_text"], "```", "", "**Afirmações confirmadas (2+ fontes):**", ""]
        for c in fc["claims"]:
            if c["status"] == "confirmed":
                lines.append(f"- `{c['id']}` {c['text']} — {', '.join(c['domains'])}")
        lines += ["", "**Fontes:** " + " · ".join(f"[{s_['domain']}]({s_['url']})" for s_ in fc["sources"]), "", "---", ""]
    return "\n".join(lines)


def run_batch(batch_date: str | None = None, skip_radar: bool = False) -> dict:
    batch_date = batch_date or default_batch_date()
    summary: dict = {"batch_date": batch_date}
    if not skip_radar:
        summary["radar"] = run_radar(batch_date)
    try:
        summary["factcheck"] = run_factcheck(batch_date)
        try:
            summary["curiosities"] = run_curiosities(batch_date)
        except NotLoggedIn:
            raise
        except Exception as exc:
            log.exception("busca de curiosidades falhou")
            summary["curiosities"] = {"error": str(exc)[:300]}
        pieces = run_editorial(batch_date)
    except NotLoggedIn as exc:
        summary["error"] = str(exc)
        return summary
    summary["pieces"] = [{"slot": p["slot"], "status": p["status"], "title": p["factcheck"]["title_pt"]} for p in pieces]
    summary["output_dir"] = str(export_batch(batch_date, pieces))
    if len(pieces) < len(GRADE):
        summary["warning"] = f"só {len(pieces)} de {len(GRADE)} slots preenchidos: poucos eventos verificados"
    return summary


def today() -> str:
    return date.today().isoformat()
