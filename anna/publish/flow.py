"""Orquestração da Fase 4.

- `daily`: gera o lote (radar → fact-check → roteiros), renderiza só os slots liberados pelo warm-up e manda
  cada peça para revisão no Telegram com 4 botões: ✅ Aprovar · ✏️ Ajustar · 🔄 Trocar pauta · ❌ Descartar.
- `tick` (a cada 5 min): lê os cliques/respostas do Telegram, publica no horário o que foi APROVADO, expira o que
  passou do prazo, coleta métricas (+24 h/+72 h), renova o token e limpa o R2.
- `work`: processa em segundo plano os pedidos pesados (ajuste e troca de pauta: roteiro novo + render + nova revisão).

Nada é publicado sem o clique em ✅ Aprovar. A primeira peça da conta é sempre entregue para postagem manual.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from ..config import settings
from ..db import connect, kv_get, kv_set, log_transition, utcnow
from ..editorial.formats import GRADE
from .instagram import GraphError, Instagram
from .r2 import R2
from .telegram import Telegram, TelegramError
from .warmup import daily_cap, manual_first_pending, selected_slots, start_date

log = logging.getLogger(__name__)

LATE_LIMIT = timedelta(hours=3)        # aprovado com atraso: ainda publica até 3 h depois do slot
# Quanto o ciclo aceita esperar para cravar o minuto do slot. Local: 5 min. Nuvem: o job dispara ~20 min antes
# (o cron do GitHub atrasa) e espera até o horário exato.
EARLY_WAIT_S = int(os.getenv("ANNA_EARLY_WAIT_S", "300") or 300)
MAX_TRIES = 3
CAPTION_MAX, HASHTAG_MAX = 2200, 30
STATUS_PT = {"review": "aguardando revisão", "approved": "aprovada", "awaiting_feedback": "aguardando seu ajuste",
             "regenerating": "sendo refeita", "publishing": "publicando", "published": "publicada",
             "manual_pending": "aguardando postagem manual", "manual_done": "postada manualmente",
             "discarded": "descartada", "expired": "expirada", "failed": "falhou", "skipped_warmup": "fora do teto do warm-up"}


def dry_run() -> bool:
    return os.getenv("ANNA_DRY_RUN", "").strip().lower() in ("1", "true", "sim", "yes")


def now_local() -> datetime:
    return datetime.now(settings.tz)


def slot_datetime(batch_date: str, slot: str) -> datetime:
    h, m = map(int, slot.split(":"))
    return datetime.fromisoformat(batch_date).replace(hour=h, minute=m, tzinfo=settings.tz)


def hhmm(pub) -> str:
    """Horário real de publicação (a peça extra pode sair fora do horário do slot)."""
    return f"{datetime.fromisoformat(pub['scheduled_at']):%H:%M}"


def cb_token(pub) -> str:
    """Assina o botão com a peça (data + horário + id). Botão de outra peça com o mesmo número (por exemplo, do modo
    teste, cujo banco é outro) não vale."""
    import hashlib
    return hashlib.sha1(f"{pub['batch_date']}|{pub['slot']}|{pub['id']}".encode()).hexdigest()[:8]


def cb_data(action: str, pub) -> str:
    return f"{action}:{pub['id']}:{cb_token(pub)}"


def buttons(pub) -> list[list[tuple[str, str]]]:
    return [[("✅ Aprovar", cb_data("a", pub)), ("✏️ Ajustar", cb_data("j", pub))],
            [("🔄 Trocar pauta", cb_data("t", pub)), ("❌ Descartar", cb_data("d", pub))]]


# ------------------------------------------------------------------ travas (sem dependências; à prova de travamento)
@contextmanager
def lock(name: str, stale_s: float):
    path = settings.root / "data" / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and time.time() - path.stat().st_mtime > stale_s:
            path.unlink(missing_ok=True)  # processo anterior morreu sem liberar
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        yield False
        return
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield True
    finally:
        path.unlink(missing_ok=True)


# ------------------------------------------------------------------ registro das peças
def media_files(pub) -> tuple[list[Path], Path | None]:
    d = Path(pub["media_dir"])
    if pub["kind"] == "reel":
        return [d / "reel.mp4"], d / "cover.jpg"
    return sorted(d.glob("slide_*.jpg")), None


def local_media(pub) -> tuple[list[Path], Path | None]:
    """Garante os arquivos da peça no disco desta máquina. Na nuvem cada execução começa vazia: baixa a cópia do R2
    e, se não houver cópia, renderiza de novo a partir do roteiro guardado no banco."""
    files, cover = media_files(pub)
    if files and all(f.exists() for f in files):
        return files, cover
    staged = json.loads(pub["media_urls"]) if pub["media_urls"] else None
    if staged and staged.get("files"):
        d = Path(pub["media_dir"])
        d.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=120, follow_redirects=True) as http:
            for url in staged["files"] + ([staged["cover"]] if staged.get("cover") else []):
                r = http.get(url)
                r.raise_for_status()
                (d / url.rsplit("/", 1)[-1]).write_bytes(r.content)
    else:
        render_piece(load_piece(pub), Path(pub["media_dir"]))
    files, cover = media_files(pub)
    if not files or not all(f.exists() for f in files):
        raise RuntimeError(f"mídia da peça {pub['id']} indisponível")
    return files, cover


def load_piece(pub) -> dict:
    if pub["piece_json"]:  # na nuvem o arquivo some entre execuções; o banco guarda a peça
        return json.loads(pub["piece_json"])
    return json.loads(Path(pub["piece_file"]).read_text(encoding="utf-8"))


def register(conn, batch_date: str, piece: dict, piece_file: Path, media_dir: Path, status: str) -> int:
    s = piece["script"]
    now = utcnow()
    conn.execute(
        """INSERT INTO publications(batch_date, slot, format, kind, pillar, title, status, scheduled_at, media_dir, piece_file,
               caption, updated_at, piece_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(batch_date, slot) DO UPDATE SET format=excluded.format, kind=excluded.kind, pillar=excluded.pillar,
               title=excluded.title, status=excluded.status, media_dir=excluded.media_dir, piece_file=excluded.piece_file,
               caption=excluded.caption, error=NULL, container_id=NULL, updated_at=excluded.updated_at,
               piece_json=excluded.piece_json, media_urls=NULL, r2_keys='[]'""",
        (batch_date, piece["slot"], piece["format"], s["format"], piece["pillar"], piece["factcheck"]["title_pt"], status,
         slot_datetime(batch_date, piece["slot"]).isoformat(), str(media_dir), str(piece_file), s["caption"]["final_text"], now,
         json.dumps(piece, ensure_ascii=False)))
    pid = conn.execute("SELECT id FROM publications WHERE batch_date=? AND slot=?", (batch_date, piece["slot"])).fetchone()["id"]
    log_transition(conn, "publication", pid, None, status)
    conn.commit()
    return pid


def set_status(conn, pid: int, status: str, actor: str = "system", reason: str | None = None, **fields) -> None:
    old = conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"]
    cols = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE publications SET status=?, updated_at=?{', ' + cols if cols else ''} WHERE id=?",
                 (status, utcnow(), *fields.values(), pid))
    log_transition(conn, "publication", pid, old, status, actor=actor, reason=reason)
    conn.commit()


def stage_media(conn, pid: int, r2: R2 | None = None) -> bool:
    """Sobe a mídia para o R2 já na revisão, com prefixo aleatório (não adivinhável). Na nuvem, o job que publica
    roda em outra máquina e só precisa das URLs. Sem R2 configurado (modo local), sobe na hora de publicar."""
    r2 = r2 or R2()
    if not r2.configured:  # também em modo teste: na nuvem é o único lugar onde a mídia sobrevive entre execuções
        return False
    pub = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    files, cover = media_files(pub)
    prefix = f"{pub['batch_date']}/{pub['slot'].replace(':', 'h')}-{uuid.uuid4().hex}"
    keys, urls = [], []
    for f in files + ([cover] if cover and cover.exists() else []):
        keys.append(f"{prefix}/{f.name}")
        urls.append(r2.upload(f, keys[-1]))
    media = {"files": urls[:len(files)], "cover": urls[len(files)] if len(urls) > len(files) else None}
    conn.execute("UPDATE publications SET r2_keys=?, media_urls=? WHERE id=?", (json.dumps(keys), json.dumps(media), pid))
    conn.commit()
    return True


def release_media(conn, pid: int, r2: R2 | None = None) -> None:
    """Apaga do R2 a mídia de uma peça que não vai mais ao ar (descartada, expirada, refeita ou já publicada)."""
    pub = conn.execute("SELECT r2_keys FROM publications WHERE id=?", (pid,)).fetchone()
    keys = json.loads(pub["r2_keys"] or "[]") if pub else []
    if not keys:
        return
    r2 = r2 or R2()
    try:
        if r2.configured:
            r2.delete(keys)
        conn.execute("UPDATE publications SET r2_keys='[]', media_urls=NULL WHERE id=?", (pid,))
        conn.commit()
    except Exception as exc:
        log.warning("limpeza do R2 falhou (o sweep diário apaga): %s", exc)


def caption_problems(caption: str) -> list[str]:
    out = []
    if len(caption) > CAPTION_MAX:
        out.append(f"legenda com {len(caption)} caracteres (máx. {CAPTION_MAX})")
    if caption.count("#") > HASHTAG_MAX:
        out.append(f"mais de {HASHTAG_MAX} hashtags")
    return out


def review_text(pub, piece: dict) -> str:
    fc, lint = piece["factcheck"], piece["lint"]
    when = datetime.fromisoformat(pub["scheduled_at"])
    lines = [f"Λ {piece.get('label', pub['format'])} · {when:%d/%m} às {when:%H:%M}",
             f"Pilar: {pub['pillar']}" + (" · ⚠️ RUMOR (dito na peça)" if fc.get("is_rumor") else "")
             + (" · ⚠️ fora da grade preferida" if piece.get("off_grade") else ""),
             f"Pauta: {fc['title_pt']}",
             f"Fontes confirmadas: {' · '.join(fc['confirmed_domains'][:5])} (checado em {fc['checked_at']})",
             "Revisor automático: " + ("✅ passou" if lint["passed"] else "❌ " + "; ".join(lint["issues"][:4]))]
    if pub["feedback"]:
        lines.append(f"Ajuste aplicado: {pub['feedback'][:300]}")
    probs = caption_problems(pub["caption"])
    if probs:
        lines.append("⚠️ " + "; ".join(probs))
    lines += ["", "— LEGENDA —", pub["caption"], "",
              f"Se aprovar, publica às {when:%H:%M}" + (" (horário já passou: publica em até 5 min)" if when < now_local() else "") + "."]
    return "\n".join(lines)


def send_review(tg: Telegram, conn, pid: int) -> None:
    pub = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    piece = load_piece(pub)
    files, cover = media_files(pub)
    ids: list[int] = []
    head = f"{hhmm(pub)} · {piece.get('label', '')}"
    if pub["kind"] == "reel":
        ids.append(tg.send_video(files[0], head))
        if cover and cover.exists():
            ids.append(tg.send_photo(cover, "Capa do Reel"))
    else:
        ids += tg.send_album(files, head)
    ids.append(tg.send_text(review_text(pub, piece), buttons(pub)))
    set_status(conn, pid, "review", tg_message_ids=json.dumps(ids))


# ------------------------------------------------------------------ render (Fase 3) reaproveitado
def render_piece(piece: dict, media_dir: Path) -> None:
    from ..media.carousel import render_carousel
    from ..media.reel import render_reel

    if piece["script"]["format"] == "reel":
        qa = render_reel(piece, media_dir)
        if not qa["ok"]:
            raise RuntimeError("QA do Reel reprovou: " + ", ".join(k for k, v in qa["checks"].items() if not v))
    else:
        render_carousel(piece, media_dir, settings.handle)


# ------------------------------------------------------------------ daily
def run_daily(batch_date: str | None = None, skip_batch: bool = False, force: bool = False) -> dict:
    from ..pipeline import piece_stem, run_batch

    tg = Telegram()
    conn = connect()
    batch_date = batch_date or now_local().date().isoformat()
    summary: dict = {"batch_date": batch_date}
    if not skip_batch and not force and kv_get(conn, "daily_done") == batch_date:
        return {**summary, "skipped": "lote do dia já feito (use --force para refazer)"}
    if not skip_batch:
        res = run_batch(batch_date)
        summary["batch"] = {k: v for k, v in res.items() if k != "radar"}
        if "error" in res:
            _notify(tg, f"⛔ Lote de {batch_date} não foi gerado: {res['error']}")
            return summary
    pecas = settings.output_dir / batch_date / "pecas"
    pieces = {p["slot"]: (f, p) for f in sorted(pecas.glob("*.json")) for p in [json.loads(f.read_text(encoding="utf-8"))]}
    day = date.fromisoformat(batch_date)
    chosen = selected_slots(conn, day, list(pieces))
    summary["warmup"] = {"cap": daily_cap(conn, day), "start": start_date(conn).isoformat(), "slots": chosen}
    sent, errors = [], []
    for slot, (f, piece) in sorted(pieces.items()):
        media_dir = settings.output_dir / batch_date / "midia" / piece_stem(slot, piece["format"])
        if slot not in chosen:
            register(conn, batch_date, piece, f, media_dir, "skipped_warmup")
            continue
        try:
            render_piece(piece, media_dir)
            pid = register(conn, batch_date, piece, f, media_dir, "review")
            stage_media(conn, pid)
            if tg.configured:
                send_review(tg, conn, pid)
            sent.append(slot)
        except Exception as exc:  # uma peça quebrada não derruba as outras
            log.exception("peça %s falhou", slot)
            errors.append(f"{slot}: {str(exc)[:200]}")
    summary.update(sent=sent, errors=errors)
    cap = summary["warmup"]["cap"]
    msg = [f"Λ Lote de {day:%d/%m}: {len(sent)} peça(s) para revisar acima.",
           f"Warm-up: até {cap} publicação(ões) por dia" + (" (5 = ritmo completo)." if cap == 5 else f"; o teto sobe 1 por semana.")]
    if errors:
        msg.append("⚠️ Falhas: " + " | ".join(errors))
    digest = metrics_digest(conn)
    if digest:
        msg += ["", digest]
    _notify(tg, "\n".join(msg))
    kv_set(conn, "daily_done", batch_date)
    return summary


def _notify(tg: Telegram, text: str) -> None:
    log.info(text)
    if tg.configured:
        try:
            tg.send_text(text)
        except TelegramError as exc:
            log.warning("telegram: %s", exc)


# ------------------------------------------------------------------ Telegram: cliques e respostas
def handle_updates(tg: Telegram, conn) -> int:
    offset = int(kv_get(conn, "tg_offset", "0") or 0)
    updates = tg.updates(offset or None)
    log.info("telegram: offset=%s recebidos=%s", offset or None,
             [(u["update_id"], (u.get("callback_query") or {}).get("data") or "msg") for u in updates])
    for up in updates:
        kv_set(conn, "tg_offset", str(up["update_id"] + 1))  # confirma antes: um erro não repete a ação
        if not tg.is_owner(up):
            log.warning("update ignorado (não é o dono): %s", up.get("update_id"))
            continue
        try:
            if "callback_query" in up:
                _on_click(tg, conn, up["callback_query"])
            elif "message" in up and up["message"].get("text"):
                _on_text(tg, conn, up["message"])
        except Exception as exc:
            log.exception("falha ao tratar update")
            _notify(tg, f"⚠️ Erro ao processar seu comando: {str(exc)[:300]}")
    return len(updates)


def _on_click(tg: Telegram, conn, cq: dict) -> None:
    action, _, rest = (cq.get("data") or "").partition(":")
    raw, _, tok = rest.partition(":")
    pid = int(raw) if raw.isdigit() else 0
    pub = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    msg_id = (cq.get("message") or {}).get("message_id")
    if not pub or tok != cb_token(pub):
        tg.answer(cq["id"], "Botão antigo: use a mensagem mais recente dessa peça")
        return
    label = f"{hhmm(pub)} ({datetime.fromisoformat(pub['scheduled_at']):%d/%m})"
    if action == "m" and pub["status"] == "manual_pending":
        kv_set(conn, "first_manual_done", "1")
        set_status(conn, pid, "manual_done", actor="editor")
        tg.answer(cq["id"], "Registrado!")
        tg.edit_buttons(msg_id, None)
        tg.send_text(f"✅ {label} registrada como postada manualmente. A partir de agora, o que você aprovar é publicado sozinho.")
        return
    if pub["status"] != "review":
        tg.answer(cq["id"], f"Essa peça já está {STATUS_PT.get(pub['status'], pub['status'])}.")
        return
    tg.edit_buttons(msg_id, None)
    if action == "a":
        if manual_first_pending(conn):
            tg.answer(cq["id"], "Aprovada — primeira postagem é manual")
            set_status(conn, pid, "manual_pending", actor="editor", approved_at=utcnow())
            _send_manual_kit(tg, pub)
            return
        set_status(conn, pid, "approved", actor="editor", approved_at=utcnow())
        when = datetime.fromisoformat(pub["scheduled_at"])
        quando = f"às {when:%H:%M}" if when > now_local() else "nos próximos 5 minutos"
        tg.answer(cq["id"], "Aprovada")
        tg.send_text(f"✅ {label} aprovada. Publica {quando}." + (" (modo teste: não vai ao Instagram)" if dry_run() else ""))
    elif action == "j":
        set_status(conn, pid, "awaiting_feedback", actor="editor")
        kv_set(conn, "awaiting_feedback", str(pid))
        tg.answer(cq["id"], "Mande o ajuste")
        tg.send_text(f"✏️ O que ajustar em {label}? Responda com o pedido em texto (ex.: \"gancho mais forte, cite o preço no "
                     f"início\"). Eu reescrevo, renderizo e te mando de novo.", force_reply=True)
    elif action == "t":
        set_status(conn, pid, "regenerating", actor="editor", reason="trocar pauta")
        _enqueue(conn, {"pid": pid, "op": "replace"})
        tg.answer(cq["id"], "Trocando a pauta")
        tg.send_text(f"🔄 Trocando a pauta de {label} pelo próximo evento verificado. Leva ~10 min; te mando a nova versão.")
        spawn_worker()
    elif action == "d":
        set_status(conn, pid, "discarded", actor="editor")
        release_media(conn, pid)
        tg.answer(cq["id"], "Descartada")
        tg.send_text(f"❌ {label} descartada. Nada será publicado nesse horário.")


def _send_manual_kit(tg: Telegram, pub) -> None:
    tg.send_text("📲 Primeira peça da conta: publique MANUALMENTE pelo app do Instagram (recomendação de segurança do "
                 "warm-up). Separando os arquivos originais e a legenda para copiar…")
    try:
        files, cover = local_media(pub)
    except Exception as exc:
        tg.send_text(f"⚠️ Não consegui preparar os arquivos ({str(exc)[:200]}). Mande /kit para tentar de novo.")
        raise
    for f in files + ([cover] if cover and cover.exists() else []):
        tg.send_document(f)
    tg.send_text(pub["caption"])
    tg.send_text("Depois de postar, toque no botão:", [[("✅ Já publiquei", cb_data("m", pub))]])


def _on_text(tg: Telegram, conn, msg: dict) -> None:
    text = msg["text"].strip()
    waiting = kv_get(conn, "awaiting_feedback")
    if waiting and not text.startswith("/"):
        pid = int(waiting)
        kv_set(conn, "awaiting_feedback", "")
        set_status(conn, pid, "regenerating", actor="editor", reason="ajuste", feedback=text[:1500])
        _enqueue(conn, {"pid": pid, "op": "adjust", "feedback": text[:1500]})
        tg.send_text("✏️ Anotado. Reescrevendo e renderizando (~10 min); a nova versão chega aqui para aprovar.")
        spawn_worker()
        return
    cmd = text.split()[0].lower().split("@")[0]
    if cmd in ("/start", "/ajuda", "/help"):
        tg.send_text("Λ ΛNNA.ai — comandos:\n/status — peças de hoje e de amanhã\n/pausar — suspende as publicações\n"
                     "/retomar — volta a publicar\n/metricas — desempenho recente\n"
                     "/extra — mais um vídeo hoje (ou /extra 15:00 para escolher a hora)\n/kit — reenvia os arquivos da postagem manual\n\nNas peças, use os botões "
                     "✅ Aprovar · ✏️ Ajustar · 🔄 Trocar pauta · ❌ Descartar.")
    elif cmd == "/status":
        tg.send_text(status_text(conn))
    elif cmd == "/pausar":
        kv_set(conn, "paused", "1")
        tg.send_text("⏸ Publicações pausadas. Nada vai ao ar até /retomar.")
    elif cmd == "/retomar":
        kv_set(conn, "paused", "0")
        tg.send_text("▶️ Publicações retomadas.")
    elif cmd in ("/metricas", "/métricas"):
        tg.send_text(metrics_digest(conn, days=7) or "Ainda não há métricas (saem 24 h após cada publicação).")
    elif cmd == "/kit":
        pend = conn.execute("SELECT * FROM publications WHERE status='manual_pending' ORDER BY id DESC LIMIT 1").fetchone()
        if pend:
            _send_manual_kit(tg, pend)
        else:
            tg.send_text("Nenhuma peça aguardando postagem manual.")
    elif cmd == "/extra":
        args = text.split()[1:]
        tg.send_text(request_extra(conn, at=args[0] if args else None))
        spawn_worker()
    else:
        tg.send_text("Não entendi. Use /ajuda.")


# ------------------------------------------------------------------ peça extra (pedido explícito do dono, acima do teto)
EXTRA_LEAD = timedelta(minutes=40)  # tempo para renderizar, revisar e aprovar


def request_extra(conn, slot: str | None = None, at: str | None = None) -> str:
    """Libera mais uma peça já roteirizada hoje que ficou fora do teto do warm-up (vídeos primeiro) e a põe na fila
    de render. Ela passa pela revisão normal: só publica com ✅ Aprovar. Devolve o texto de resposta."""
    today = now_local().date().isoformat()
    rows = conn.execute("SELECT * FROM publications WHERE batch_date=? AND status='skipped_warmup' ORDER BY kind='reel' DESC, slot",
                        (today,)).fetchall()
    if slot:
        rows = [r for r in rows if r["slot"] == slot]
    if not rows:
        return "Não há mais peças prontas hoje para liberar como extra."
    pub, soon = rows[0], now_local() + EXTRA_LEAD
    when = slot_datetime(today, pub["slot"])
    if at:
        try:
            when = slot_datetime(today, at)
        except ValueError:
            return "Não entendi o horário. Use, por exemplo: /extra 15:00"
        if when <= now_local():
            return f"{at} já passou. Escolha um horário mais tarde hoje."
    elif when < soon:
        when = soon.replace(minute=soon.minute // 10 * 10, second=0, microsecond=0) + timedelta(minutes=10)
    set_status(conn, pub["id"], "regenerating", actor="editor", reason="peça extra", scheduled_at=when.isoformat())
    _enqueue(conn, {"pid": pub["id"], "op": "extra"})
    return f"➕ Preparando um extra para {when:%d/%m às %H:%M}: {pub['title']}. Em ~10 min chega aqui para você aprovar."


def status_text(conn) -> str:
    today = now_local().date()
    rows = conn.execute("SELECT * FROM publications WHERE batch_date IN (?, ?) ORDER BY batch_date, slot",
                        (today.isoformat(), (today + timedelta(days=1)).isoformat())).fetchall()
    lines = [f"Λ Status · warm-up: até {daily_cap(conn, today)}/dia" + (" · ⏸ PAUSADO" if kv_get(conn, "paused") == "1" else "")]
    for r in rows:
        extra = f" → {r['permalink']}" if r["permalink"] else (f" ({r['error'][:80]})" if r["error"] else "")
        lines.append(f"{datetime.fromisoformat(r['scheduled_at']):%d/%m %H:%M} · {r['title'][:60]} — "
                     f"{STATUS_PT.get(r['status'], r['status'])}{extra}")
    return "\n".join(lines) if rows else lines[0] + "\nNenhuma peça registrada para hoje ou amanhã."


# ------------------------------------------------------------------ fila de trabalhos pesados (ajuste/troca)
def _enqueue(conn, job: dict) -> None:
    jobs = json.loads(kv_get(conn, "jobs", "[]") or "[]")
    jobs.append(job)
    kv_set(conn, "jobs", json.dumps(jobs))


def spawn_worker() -> None:
    """Dispara `anna work` em processo separado para o tick nunca ficar preso num render de 5–10 min."""
    if os.getenv("ANNA_INLINE_WORKER"):
        run_worker()
        return
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    exe = sys.executable
    if exe.lower().endswith("python.exe") and Path(exe[:-10] + "pythonw.exe").exists():
        exe = exe[:-10] + "pythonw.exe"
    subprocess.Popen([exe, "-m", "anna", "work"], cwd=settings.root, creationflags=flags, close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def run_worker() -> int:
    from ..pipeline import regenerate_slot

    done = 0
    with lock("worker", stale_s=3600) as ok:
        if not ok:
            return 0
        tg = Telegram()
        conn = connect()
        while True:
            jobs = json.loads(kv_get(conn, "jobs", "[]") or "[]")
            if not jobs:
                break
            job = jobs.pop(0)
            kv_set(conn, "jobs", json.dumps(jobs))
            pub = conn.execute("SELECT * FROM publications WHERE id=?", (job["pid"],)).fetchone()
            if not pub or pub["status"] != "regenerating":
                continue
            try:
                if job["op"] == "extra":
                    piece = load_piece(pub)  # o roteiro já foi escrito e checado no lote do dia
                else:
                    piece = regenerate_slot(pub["batch_date"], pub["slot"], feedback=job.get("feedback"),
                                            replace=job["op"] == "replace")
                media_dir, piece_file = Path(pub["media_dir"]), Path(pub["piece_file"])  # mesmo slot → mesmo formato
                render_piece(piece, media_dir)
                release_media(conn, pub["id"])
                register(conn, pub["batch_date"], piece, piece_file, media_dir, "review")
                stage_media(conn, pub["id"])
                if job.get("feedback"):
                    conn.execute("UPDATE publications SET feedback=? WHERE id=?", (job["feedback"], pub["id"]))
                    conn.commit()
                if tg.configured:
                    send_review(tg, conn, pub["id"])
                done += 1
            except Exception as exc:
                log.exception("trabalho falhou: %s", job)
                if job["op"] == "extra":  # não existe versão anterior para voltar
                    set_status(conn, pub["id"], "skipped_warmup", reason=f"falha no extra: {exc}")
                    _notify(tg, f"⚠️ Não consegui montar o vídeo extra: {str(exc)[:300]}\nMande /extra para tentar de novo.")
                    continue
                set_status(conn, pub["id"], "review", reason=f"falha no {job['op']}: {exc}")
                _notify(tg, f"⚠️ Não consegui refazer {hhmm(pub)}: {str(exc)[:300]}\nA versão anterior continua valendo; "
                            "os botões dela seguem ativos.")
                if tg.configured:
                    try:
                        tg.send_text(review_text(conn.execute("SELECT * FROM publications WHERE id=?", (pub["id"],)).fetchone(),
                                                 load_piece(pub)), buttons(pub))
                    except Exception:
                        log.exception("reenvio da revisão falhou")
        conn.close()
    return done


# ------------------------------------------------------------------ publicação
def ig_client(conn) -> Instagram:
    return Instagram(token=kv_get(conn, "ig_token") or None)


def publish_one(conn, pub, ig: Instagram, r2: R2) -> None:
    """Usa a mídia já hospedada no R2 (ou sobe agora, no modo local), cria o container, espera FINISHED, publica e
    só então apaga do R2. Numa falha temporária a mídia fica para a próxima tentativa."""
    probs = caption_problems(pub["caption"])
    if probs:
        raise GraphError("legenda inválida: " + "; ".join(probs))
    staged = json.loads(pub["media_urls"]) if pub["media_urls"] else None
    if not staged:
        files, cover = media_files(pub)
        missing = [str(f) for f in files + ([cover] if cover else []) if not f.exists()]
        if missing or not files:
            raise GraphError(f"arquivos ausentes: {missing or 'nenhum slide'}")
    set_status(conn, pub["id"], "publishing")
    if dry_run():
        set_status(conn, pub["id"], "published", published_at=utcnow(), media_id=f"dry-{pub['id']}",
                   permalink=f"(teste) {pub['slot']}")
        return
    used, total = ig.publishing_quota()
    if used >= total:
        raise GraphError(f"limite de publicações da Meta atingido ({used}/{total} em 24 h)", transient=True)
    if not staged:
        stage_media(conn, pub["id"], r2)
        pub = conn.execute("SELECT * FROM publications WHERE id=?", (pub["id"],)).fetchone()
        staged = json.loads(pub["media_urls"] or "null")
        if not staged:
            raise GraphError("não consegui hospedar a mídia no R2")
    urls, cover_url = staged["files"], staged.get("cover")
    if pub["kind"] == "reel":
        container = ig.reel_container(urls[0], pub["caption"], cover_url)
    elif len(urls) == 1:
        container = ig.image_container(urls[0], caption=pub["caption"])
    else:
        children = []
        for u in urls:
            cid = ig.image_container(u, carousel_item=True)
            ig.wait_ready(cid, timeout_s=300, every_s=5)
            children.append(cid)
        container = ig.carousel_container(children, pub["caption"])
    conn.execute("UPDATE publications SET container_id=? WHERE id=?", (container, pub["id"]))
    conn.commit()
    ig.wait_ready(container, timeout_s=900 if pub["kind"] == "reel" else 300)
    media_id = ig.publish(container)
    link = ""
    try:
        link = ig.permalink(media_id)
    except GraphError:
        pass
    set_status(conn, pub["id"], "published", published_at=utcnow(), media_id=media_id, permalink=link, error=None)
    if pub["kind"] == "reel":
        crosspost_facebook(conn, pub, ig, urls[0])
    release_media(conn, pub["id"], r2)  # o Instagram e o Facebook já copiaram a mídia; nada fica no R2


def facebook_caption(caption: str) -> str:
    """No Facebook o @ do Instagram não vira link: o pedido de seguir aponta para a Página."""
    from ..config import settings

    return caption.replace(f"Segue a @{settings.handle}", "Segue a ΛNNA.ai").replace(f"@{settings.handle}", "ΛNNA.ai")


def crosspost_facebook(conn, pub, ig: Instagram, video_url: str) -> str | None:
    """Desligado por padrão (o dono preferiu não ligar a Página; FB_CROSSPOST=on reativa). Quando ligado, todo reel vai também para a Página.
    Falha aqui nunca derruba a publicação no Instagram; sem permissão de Página, avisa uma vez só."""
    if os.getenv("FB_CROSSPOST", "off").strip().lower() == "off":
        return None
    try:
        if not ig.facebook_page():
            if kv_get(conn, "fb_warned") != "1":
                kv_set(conn, "fb_warned", "1")
                _notify(Telegram(), "⚠️ O reel saiu só no Instagram: o acesso da Meta ainda não tem permissão da Página do "
                                    "Facebook. Peça ao Claude o passo a passo para liberar.")
            return None
        vid = ig.facebook_reel(video_url, facebook_caption(pub["caption"]))
        conn.execute("UPDATE publications SET fb_video_id=? WHERE id=?", (vid, pub["id"]))
        conn.commit()
        return vid
    except Exception as exc:
        log.warning("Facebook: %s", exc)
        _notify(Telegram(), f"⚠️ O reel saiu no Instagram, mas não no Facebook: {str(exc)[:200]}")
        return None


def publish_due(tg: Telegram, conn, ig: Instagram | None = None, r2: R2 | None = None, sleep=time.sleep) -> list[str]:
    now = now_local()
    out = []
    r2 = r2 or R2()
    # 1) peças não revisadas a tempo expiram (notícia velha não vai ao ar)
    for pub in conn.execute("SELECT * FROM publications WHERE status IN ('review','awaiting_feedback')").fetchall():
        if now > datetime.fromisoformat(pub["scheduled_at"]) + LATE_LIMIT:
            set_status(conn, pub["id"], "expired", reason="sem aprovação até 3 h após o horário")
            release_media(conn, pub["id"], r2)
            if tg.configured:
                for mid in json.loads(pub["tg_message_ids"] or "[]")[-1:]:
                    tg.edit_buttons(mid, None)
            _notify(tg, f"⌛ {hhmm(pub)} ({datetime.fromisoformat(pub['scheduled_at']):%d/%m}) expirou sem aprovação.")
    if kv_get(conn, "paused") == "1":
        return out
    ig = ig or ig_client(conn)
    for pub in conn.execute("SELECT * FROM publications WHERE status='approved' ORDER BY scheduled_at").fetchall():
        when = datetime.fromisoformat(pub["scheduled_at"])
        wait = (when - now_local()).total_seconds()
        if wait > EARLY_WAIT_S:
            continue
        if now_local() > when + LATE_LIMIT:
            set_status(conn, pub["id"], "expired", reason="aprovada, mas a publicação não aconteceu até 3 h após o horário")
            release_media(conn, pub["id"], r2)
            _notify(tg, f"⌛ {hhmm(pub)} expirou: não deu para publicar até 3 h depois do horário ({pub['error'] or 'sem erro registrado'}).")
            continue
        if not dry_run() and not (ig.configured and r2.configured):
            if kv_get(conn, f"warned_cfg:{pub['id']}") != "1":
                kv_set(conn, f"warned_cfg:{pub['id']}", "1")
                _notify(tg, f"⚠️ {hhmm(pub)} está aprovada, mas falta configurar " +
                        " e ".join(x for x, ok in (("Instagram (IG_ACCESS_TOKEN/IG_USER_ID)", ig.configured),
                                                    ("R2", r2.configured)) if not ok) + ". Guia: docs/05-setup-fase4.md")
            continue
        if wait > 0:
            sleep(wait)  # crava o horário exato do slot
        tries = int(kv_get(conn, f"tries:{pub['id']}", "0") or 0) + 1
        kv_set(conn, f"tries:{pub['id']}", str(tries))
        try:
            publish_one(conn, pub, ig, r2)
            fresh = conn.execute("SELECT * FROM publications WHERE id=?", (pub["id"],)).fetchone()
            _cta_track(conn, pub)
            _notify(tg, f"🚀 Publicado: {hhmm(pub)} · {pub['title'][:80]}\n{fresh['permalink'] or ''}")
            out.append(pub["slot"])
        except Exception as exc:
            transient = getattr(exc, "transient", False)
            if transient and tries < MAX_TRIES:
                set_status(conn, pub["id"], "approved", reason=f"tentativa {tries}: {exc}", error=str(exc)[:500])
                log.warning("publicação %s falhou (tentativa %d): %s", pub["slot"], tries, exc)
            else:
                set_status(conn, pub["id"], "failed", reason=str(exc)[:500], error=str(exc)[:500])
                release_media(conn, pub["id"], r2)
                _notify(tg, f"⛔ Falhou a publicação de {hhmm(pub)}: {str(exc)[:400]}")
    return out


# ------------------------------------------------------------------ métricas (+24 h e +72 h) e realimentação
def collect_metrics(conn, ig: Instagram | None = None) -> int:
    ig = ig or ig_client(conn)
    if not ig.configured:
        return 0
    n = 0
    now = datetime.now(timezone.utc)
    rows = conn.execute("SELECT * FROM publications WHERE status='published' AND media_id NOT LIKE 'dry-%'").fetchall()
    for pub in rows:
        age = now - datetime.fromisoformat(pub["published_at"])
        for label, hours in (("24h", 24), ("72h", 72)):
            if age < timedelta(hours=hours) or age > timedelta(days=10):
                continue
            if conn.execute("SELECT 1 FROM metrics WHERE publication_id=? AND label=?", (pub["id"], label)).fetchone():
                continue
            try:
                data = ig.insights(pub["media_id"], pub["kind"] == "reel")
            except GraphError as exc:
                log.warning("métricas de %s: %s", pub["media_id"], exc)
                continue
            conn.execute("INSERT INTO metrics(publication_id, media_id, label, data, taken_at) VALUES (?,?,?,?,?)",
                         (pub["id"], pub["media_id"], label, json.dumps(data), utcnow()))
            conn.commit()
            n += 1
    return n


def engagement_score(m: dict) -> float:
    """Pontua o que o algoritmo mais valoriza: salvamentos e compartilhamentos valem 3, comentários 2, curtidas 1,
    tudo relativo ao alcance."""
    reach = max(1.0, float(m.get("reach") or 0))
    return (3 * (m.get("saved") or 0) + 3 * (m.get("shares") or 0) + 2 * (m.get("comments") or 0) + (m.get("likes") or 0)) / reach


def pillar_bonus(conn, days: int = 30, min_posts: int = 3) -> dict[str, float]:
    """Realimentação do planejador: pilares que engajam acima da média da conta ganham até +6 pontos; abaixo, até −6.
    Só entra em vigor com pelo menos 3 publicações medidas por pilar (evita decidir por acaso)."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = conn.execute("""SELECT p.pillar, m.data FROM metrics m JOIN publications p ON p.id = m.publication_id
                           WHERE m.label='72h' AND m.taken_at >= ?""", (since,)).fetchall()
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(r["pillar"], []).append(engagement_score(json.loads(r["data"])))
    allv = [v for vs in by.values() for v in vs]
    if not allv:
        return {}
    mean = sum(allv) / len(allv) or 1e-9
    return {p: max(-6.0, min(6.0, 8.0 * (sum(vs) / len(vs) / mean - 1))) for p, vs in by.items() if len(vs) >= min_posts}


def metrics_digest(conn, days: int = 1) -> str:
    since = (datetime.now(timezone.utc) - timedelta(days=days + 3)).isoformat()
    rows = conn.execute("""SELECT p.slot, p.title, p.batch_date, m.label, m.data FROM metrics m
                           JOIN publications p ON p.id = m.publication_id WHERE m.taken_at >= ? ORDER BY m.taken_at DESC""",
                        (since,)).fetchall()
    if not rows:
        return ""
    lines = ["📊 Métricas recentes:"]
    for r in rows[:10]:
        d = json.loads(r["data"])
        lines.append(f"{r['batch_date'][8:]}/{r['batch_date'][5:7]} {r['slot']} (+{r['label']}): "
                     f"{d.get('views') or 0} views · alcance {d.get('reach') or 0} · {d.get('saved') or 0} salv. · "
                     f"{d.get('shares') or 0} comp. · {d.get('comments') or 0} coment. — {r['title'][:40]}")
    bonus = pillar_bonus(conn)
    if bonus:
        lines.append("Ajuste do planejador por pilar: " + ", ".join(f"{k} {v:+.1f}" for k, v in sorted(bonus.items())))
    return "\n".join(lines)


# ------------------------------------------------------------------ teste do pedido de seguir (CTA)
CTA_TEST_SIZE = 4
CTA_MARK = "Segue a @"   # a legenda dos vídeos do teste termina com o pedido direto


def _cta_state(conn) -> dict:
    return json.loads(kv_get(conn, "cta_test", "{}") or "{}")


def cta_test_start(conn, ig: Instagram | None = None) -> dict:
    """Anota o ponto de partida: seguidores agora e os últimos 4 reels antes do teste (base de comparação)."""
    st = _cta_state(conn)
    if st:
        return st
    ig = ig or ig_client(conn)
    base = [r["id"] for r in conn.execute("SELECT id FROM publications WHERE status='published' AND kind='reel' "
                                           "ORDER BY published_at DESC LIMIT ?", (CTA_TEST_SIZE,))]
    st = {"started_at": utcnow(), "followers0": int(ig.me().get("followers_count") or 0), "baseline": base, "ids": []}
    kv_set(conn, "cta_test", json.dumps(st))
    return st


def _cta_track(conn, pub) -> None:
    st = _cta_state(conn)
    if st and not st.get("done") and pub["kind"] == "reel" and CTA_MARK in (pub["caption"] or "") \
            and len(st["ids"]) < CTA_TEST_SIZE and pub["id"] not in st["ids"]:
        st["ids"].append(pub["id"])
        if len(st["ids"]) == CTA_TEST_SIZE:
            st["published_at"] = utcnow()
        kv_set(conn, "cta_test", json.dumps(st))


def _views(conn, ids: list[int]) -> list[int]:
    out = []
    for pid in ids:
        row = conn.execute("SELECT data FROM metrics WHERE publication_id=? AND label='24h'", (pid,)).fetchone()
        if row:
            out.append(int(json.loads(row["data"]).get("views") or 0))
    return out


def cta_test_report(tg: Telegram, conn, ig: Instagram | None = None) -> str | None:
    """Quando os 4 vídeos do teste tiverem 24 h de métricas, manda o resultado no Telegram (uma vez)."""
    st = _cta_state(conn)
    if not st or st.get("done") or len(st.get("ids", [])) < CTA_TEST_SIZE or dry_run():
        return None
    test_views = _views(conn, st["ids"])
    if len(test_views) < CTA_TEST_SIZE:
        return None  # ainda faltam as métricas de +24 h
    ig = ig or ig_client(conn)
    now_f = int(ig.me().get("followers_count") or 0)
    gained, views = now_f - st["followers0"], sum(test_views)
    base_views = _views(conn, st.get("baseline", []))
    days = max(1, (datetime.now(timezone.utc) - datetime.fromisoformat(st["started_at"])).days)
    lines = ["🧪 Resultado do teste do pedido de seguir (4 vídeos com \"Segue a ΛNNA.ai…\")",
             f"Seguidores: {st['followers0']} → {now_f} ({gained:+d} em {days} dia(s)).",
             f"Visualizações dos 4 vídeos (24 h): {views}" + (f" · antes do teste, 4 vídeos tinham {sum(base_views)}" if base_views else "") + ".",
             f"Conversão: {gained / views * 1000:.1f} seguidor(es) a cada 1.000 visualizações." if views else "Conversão: sem visualizações.",
             "Referência antes do teste: +5 seguidores em 2 dias (17 → 19/12), sem pedido direto.",
             "", "O pedido continua nos vídeos. Para voltar ao slogan, é só pedir no Claude."]
    text = "\n".join(lines)
    st.update(done=True, followers1=now_f, test_views=test_views, base_views=base_views)
    kv_set(conn, "cta_test", json.dumps(st))
    _notify(tg, text)
    return text


# ------------------------------------------------------------------ manutenção: token e R2
def maintain(tg: Telegram, conn) -> None:
    ig = ig_client(conn)
    last = kv_get(conn, "ig_token_refreshed_at")
    if ig.configured and not dry_run() and (not last or datetime.now(timezone.utc) - datetime.fromisoformat(last) > timedelta(days=7)):
        try:
            never_expires = ig.host == "graph.facebook.com" and ig.token_expiry().get("expira_em") == 0
        except Exception:
            never_expires = False
        try:
            if never_expires:  # trocar um token que não expira por um de 60 dias só pioraria
                kv_set(conn, "ig_token_refreshed_at", utcnow())
                return _sweep_r2(conn)
            token, expires = ig.refresh_token()
            kv_set(conn, "ig_token", token)
            kv_set(conn, "ig_token_refreshed_at", utcnow())
            log.info("token do Instagram renovado (expira em %d dias)", expires // 86400)
        except GraphError as exc:
            if kv_get(conn, "warned_token_day") != date.today().isoformat():
                kv_set(conn, "warned_token_day", date.today().isoformat())
                _notify(tg, f"⚠️ Não consegui renovar o token do Instagram: {exc}. Se ele vencer, gere outro (docs/05-setup-fase4.md).")
    _sweep_r2(conn)


def _sweep_r2(conn) -> None:
    r2 = R2()
    last_sweep = kv_get(conn, "r2_sweep_at")
    if r2.configured and not dry_run() and (not last_sweep or datetime.now(timezone.utc) - datetime.fromisoformat(last_sweep) > timedelta(hours=24)):
        try:
            n = r2.sweep(48)
            kv_set(conn, "r2_sweep_at", utcnow())
            if n:
                log.info("R2: %d sobra(s) apagada(s)", n)
        except Exception as exc:
            log.warning("sweep do R2: %s", exc)


# ------------------------------------------------------------------ tick
def run_tick() -> dict:
    with lock("tick", stale_s=900) as ok:
        if not ok:
            return {"skipped": "outro tick em andamento"}
        tg = Telegram()
        conn = connect()
        out: dict = {}
        if tg.configured:
            try:
                out["bot"] = tg.call("getMe", {}).get("username")
                out["updates"] = handle_updates(tg, conn)
            except TelegramError as exc:
                out["telegram_error"] = str(exc)
        out["published"] = publish_due(tg, conn)
        try:
            out["metrics"] = collect_metrics(conn)
        except Exception as exc:
            log.warning("métricas: %s", exc)
        try:
            cta_test_report(tg, conn)
        except Exception as exc:
            log.warning("teste do CTA: %s", exc)
        maintain(tg, conn)
        if not dry_run() and not _cta_state(conn):
            try:
                cta_test_start(conn)
            except Exception as exc:
                log.warning("início do teste do CTA: %s", exc)
        if json.loads(kv_get(conn, "jobs", "[]") or "[]") and not (settings.root / "data" / "worker.lock").exists():
            spawn_worker()  # trabalho pendente de um worker que caiu
        conn.close()
        return out
