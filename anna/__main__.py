"""CLI: python -m anna <comando>"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
from pathlib import Path
import sys

from .config import settings


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_doctor(_: argparse.Namespace) -> int:
    from .llm.claude_cli import check_login

    checks = {}
    try:
        checks["claude_bin"] = settings.resolve_claude_bin()
        ok, msg = check_login()
        checks["claude_login"] = "ok" if ok else msg
    except FileNotFoundError as exc:
        checks["claude_bin"] = str(exc)
    try:
        from .config import find_tool
        checks["ffmpeg"] = find_tool("ffmpeg")
    except Exception as exc:
        checks["ffmpeg"] = f"ausente: {exc}"
    checks["db"] = str(settings.db_path)
    checks["timezone"] = str(settings.tz)
    _print(checks)
    return 0 if checks.get("claude_login") == "ok" else 1


def cmd_radar(a: argparse.Namespace) -> int:
    from .pipeline import default_batch_date, run_radar

    _print(run_radar(a.date or default_batch_date()))
    return 0


def cmd_factcheck(a: argparse.Namespace) -> int:
    from .pipeline import default_batch_date, run_factcheck

    _print(run_factcheck(a.date or default_batch_date()))
    return 0


def cmd_write(a: argparse.Namespace) -> int:
    from .pipeline import default_batch_date, export_batch, run_editorial

    d = a.date or default_batch_date()
    pieces = run_editorial(d)
    _print({"pieces": [(p["slot"], p["status"]) for p in pieces], "output": str(export_batch(d, pieces))})
    return 0


def cmd_batch(a: argparse.Namespace) -> int:
    from .pipeline import run_batch

    res = run_batch(a.date, skip_radar=a.skip_radar)
    _print(res)
    return 1 if "error" in res else 0


def cmd_status(a: argparse.Namespace) -> int:
    from .db import connect
    from .pipeline import default_batch_date

    d = a.date or default_batch_date()
    conn = connect()
    ev = conn.execute("SELECT status, COUNT(*) n FROM events WHERE batch_date=? GROUP BY status", (d,)).fetchall()
    pc = conn.execute("SELECT slot, format, status, pillar FROM pieces WHERE batch_date=? ORDER BY slot", (d,)).fetchall()
    calls = conn.execute("SELECT purpose, ok, duration_ms, error FROM llm_calls ORDER BY id DESC LIMIT 10").fetchall()
    _print({"batch_date": d, "events": {r["status"]: r["n"] for r in ev}, "pieces": [dict(r) for r in pc],
            "last_llm_calls": [dict(r) for r in calls]})
    return 0


def cmd_render(a: argparse.Namespace) -> int:
    """Fase 3: renderiza as peças roteirizadas do lote em arquivos finais (Reels MP4 + carrosséis JPEG)."""
    from .media.carousel import render_carousel
    from .media.reel import render_reel
    from .pipeline import default_batch_date

    d = a.date or default_batch_date()
    base = settings.output_dir / d
    results, failed = {}, 0
    for f in sorted((base / "pecas").glob("*.json")):
        if a.only and not any(o in f.stem for o in a.only.split(",")):
            continue
        piece = json.loads(f.read_text(encoding="utf-8"))
        if not piece.get("script"):
            results[f.stem] = "sem roteiro"
            continue
        out = base / "midia" / f.stem
        try:
            if piece["script"].get("format") == "reel":
                results[f.stem] = render_reel(piece, out)
            else:
                jpgs = render_carousel(piece, out, settings.handle)
                results[f.stem] = {"slides": len(jpgs), "ok": 2 <= len(jpgs) <= 10, "files": [str(j) for j in jpgs]}
        except Exception as exc:  # uma peça quebrada não derruba o lote
            logging.exception("render falhou: %s", f.stem)
            results[f.stem] = {"ok": False, "error": str(exc)[-800:]}
        failed += not results[f.stem].get("ok", False) if isinstance(results[f.stem], dict) else 0
    (base / "midia").mkdir(parents=True, exist_ok=True)
    (base / "midia" / "render_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    _print(results)
    return 1 if failed else 0


def cmd_daily(a: argparse.Namespace) -> int:
    from .publish.flow import run_daily

    _setup_file_log("daily")
    res = run_daily(a.date, skip_batch=a.skip_batch, force=a.force)
    _print(res)
    return 1 if res.get("errors") or "error" in res.get("batch", {}) else 0


def cmd_extra(a: argparse.Namespace) -> int:
    """Põe na fila uma peça extra de hoje; o próximo ciclo renderiza e manda para aprovação no Telegram."""
    from .db import connect
    from .publish.flow import request_extra

    conn = connect()
    print(request_extra(conn, slot=a.slot or None, at=a.at or None))
    conn.close()
    return 0


def cmd_tick(_: argparse.Namespace) -> int:
    from .publish.flow import run_tick

    _setup_file_log("tick")
    _print(run_tick())
    return 0


def cmd_work(_: argparse.Namespace) -> int:
    from .publish.flow import run_worker

    _setup_file_log("work")
    _print({"jobs_done": run_worker()})
    return 0


def cmd_review(a: argparse.Namespace) -> int:
    """Reenvia para revisão peças já renderizadas de um lote (sem gerar nada novo)."""
    from .publish.flow import run_daily

    _print(run_daily(a.date, skip_batch=True))
    return 0


def cmd_telegram_setup(_: argparse.Namespace) -> int:
    """Assistente: pede o token do bot (sem mostrar na tela), espera o seu /start e grava tudo no .env."""
    import getpass
    import os
    import time

    from .publish.telegram import Telegram, TelegramError

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Cole o token que o @BotFather te deu e aperte Enter (ele não aparece na tela, é normal):")
        token = getpass.getpass("Token: ").strip()
    try:
        bot = Telegram(token=token, chat_id="").call("getMe")
    except TelegramError as exc:
        print(f"Token recusado pelo Telegram ({exc}). Confira se copiou inteiro, no formato 123456789:AA...")
        return 1
    _set_env("TELEGRAM_BOT_TOKEN", token)
    print(f"\nToken OK: bot @{bot['username']}.")
    print(f"Agora, no Telegram, abra https://t.me/{bot['username']} , toque em INICIAR (ou envie /start).")
    print("Estou esperando sua mensagem (até 5 min)...")
    tg = Telegram(token=token, chat_id="")
    offset, deadline = None, time.time() + 300
    while time.time() < deadline:
        for up in tg.updates(offset, timeout=20):
            offset = up["update_id"] + 1
            chat = (up.get("message") or {}).get("chat") or {}
            if chat.get("type") == "private":
                chat_id, name = str(chat["id"]), chat.get("first_name") or chat.get("username") or ""
                _set_env("TELEGRAM_OWNER_CHAT_ID", chat_id)
                tg.updates(offset)  # confirma a leitura
                Telegram(token=token, chat_id=chat_id).send_text(
                    f"Λ ΛNNA.ai conectada. Olá, {name}! Só este chat controla o bot. /ajuda")
                print(f"\nPronto! Conectado ao chat de {name}. Token e chat gravados no arquivo .env.")
                return 0
    print("Não recebi o /start a tempo. Rode o comando de novo.")
    return 1


def cmd_ig_check(_: argparse.Namespace) -> int:
    """Valida o token do Instagram e mostra a conta e a cota de publicação (não publica nada)."""
    from .db import connect
    from .publish.flow import ig_client
    from .publish.r2 import R2

    ig = ig_client(connect())
    out: dict = {"instagram_configurado": ig.configured, "r2_configurado": R2().configured}
    if ig.configured:
        try:
            out["endereco_api"] = ig.host
            out["conta"] = ig.me()
            out["cota_24h"] = "{}/{}".format(*ig.publishing_quota())
            if ig.host == "graph.facebook.com":
                exp = ig.token_expiry()
                if not exp:
                    out["renovacao_token"] = "falta META_APP_ID e META_APP_SECRET (veja docs/05-setup-fase4.md)"
                else:
                    from datetime import datetime
                    out["token_expira"] = (datetime.fromtimestamp(exp["expira_em"]).strftime("%d/%m/%Y")
                                           if exp["expira_em"] else "não expira")
                    out["renovacao_token"] = "automática, toda semana"
        except Exception as exc:
            out["erro_instagram"] = str(exc)
            out["diagnostico_token"] = _token_shape(ig.token)
    if out["r2_configurado"]:
        try:
            out["r2_uso_mb"] = round(R2().used_bytes() / 1e6, 1)
        except Exception as exc:
            out["erro_r2"] = str(exc)
    _print(out)
    return 0 if "erro_instagram" not in out and "erro_r2" not in out else 1


def _token_shape(token: str) -> dict:
    """Descreve o formato do token sem revelar o valor (só tipo, tamanho e caracteres fora do padrão)."""
    token = token or ""
    if token.startswith("IGAA") or token.startswith("IGQ"):
        kind = "Instagram (correto para esta API)"
    elif token.startswith("EAA"):
        kind = "Facebook (usa graph.facebook.com)"
    else:
        kind = "desconhecido: não parece um token da Meta (copiou o App Secret ou outro campo?)"
    odd = sorted({"espaço" if c.isspace() else repr(c) for c in token if not (c.isalnum() or c in "-_")})
    return {"tipo": kind, "tamanho": len(token), "caracteres_estranhos": odd or "nenhum"}


def cmd_state(a: argparse.Namespace) -> int:
    """Nuvem: o banco (estado da operação) vive num bucket R2 PRIVADO entre uma execução e outra do GitHub Actions."""
    import os
    from datetime import date

    from .db import connect
    from .publish.r2 import R2

    bucket = os.getenv("R2_STATE_BUCKET", "anna-state").strip() or "anna-state"
    if bucket == (os.getenv("R2_BUCKET", "anna-media").strip() or "anna-media"):
        print("R2_STATE_BUCKET não pode ser o bucket público de mídia (o banco tem o token renovado do Instagram).")
        return 1
    from .publish.flow import dry_run

    # modo teste tem caderno próprio: não inicia o warm-up real nem conta como "primeira peça publicada"
    name = "anna-teste" if dry_run() else "anna"
    r2, db = R2(bucket=bucket), settings.db_path
    # Só envia o banco que foi baixado nesta mesma execução. Em 15/12/2026 a preparação da máquina falhou, o envio
    # rodou assim mesmo e gravou um banco vazio por cima do verdadeiro.
    marker = db.with_name("state_pulled.ok")
    if a.action == "pull":
        marker.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            db.with_name(db.name + suffix).unlink(missing_ok=True)
        found = r2.download(f"state/{name}.db", db)
        if not found and r2.client.list_objects_v2(Bucket=bucket, Prefix=f"state/backup/{name}-").get("KeyCount"):
            print(f"state/{name}.db sumiu, mas há backups: restaure um antes de continuar (nada foi alterado).")
            return 1
        marker.write_text(name, encoding="utf-8")
        _print({"state": "baixado" if found else "primeira execução: banco novo", "bucket": bucket, "caderno": name})
    else:
        if not marker.exists() or marker.read_text(encoding="utf-8") != name:
            print("estado não foi baixado nesta execução: envio cancelado para não sobrescrever o banco verdadeiro.")
            return 1
        conn = connect()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
        r2.put_private(db, f"state/{name}.db")
        r2.put_private(db, f"state/backup/{name}-{date.today():%d}.db")  # 31 cópias rotativas
        _print({"state": "enviado", "bucket": bucket, "caderno": name, "kb": round(db.stat().st_size / 1024)})
    return 0


SECRET_KEYS = ("CLAUDE_CODE_OAUTH_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID", "IG_ACCESS_TOKEN", "IG_USER_ID",
               "META_APP_ID", "META_APP_SECRET", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_PUBLIC_BASE_URL", "PEXELS_API_KEY",
               "TG_RELAY_URL", "RELAY_SECRET")


def _gh() -> str:
    found = shutil.which("gh")
    for cand in ([found] if found else []) + [r"C:\Program Files\GitHub CLI\gh.exe"]:
        if cand and Path(cand).exists():
            return cand
    raise FileNotFoundError("GitHub CLI não encontrado: winget install GitHub.cli")


def cmd_github_secrets(_: argparse.Namespace) -> int:
    """Copia os segredos preenchidos no .env para o GitHub Secrets do repositório (valores nunca aparecem na tela)."""
    import subprocess

    from dotenv import dotenv_values

    values = dotenv_values(settings.root / ".env")
    done, empty = [], []
    for key in SECRET_KEYS:
        val = (values.get(key) or "").strip()
        if not val:
            empty.append(key)
            continue
        proc = subprocess.run([_gh(), "secret", "set", key], input=val, text=True, capture_output=True, cwd=settings.root)
        if proc.returncode != 0:
            print(f"falhou {key}: {proc.stderr.strip()[:200]}")
            return 1
        done.append(key)
    _print({"enviados_ao_github": done, "ainda_vazios_no_env": empty})
    return 0


def cmd_relay_setup(_: argparse.Namespace) -> int:
    """Publica o relay na Cloudflare (relay/), liga o webhook do Telegram nele e envia os segredos ao GitHub.
    Pré-requisitos: GH_DISPATCH_TOKEN no .env e `npx wrangler@3 login` feito uma vez."""
    import os
    import re
    import secrets
    import subprocess

    import httpx
    from dotenv import dotenv_values

    from .publish.telegram import Telegram

    relay_dir = settings.root / "relay"
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        print("Node.js não encontrado (precisa do npx).")
        return 1

    run_env = dict(os.environ)
    avast = settings.root / "data" / "avast-root.pem"  # antivírus que inspeciona HTTPS: o Node precisa confiar na raiz dele
    if avast.exists():
        run_env["NODE_EXTRA_CA_CERTS"] = str(avast)

    def wr(*args: str, stdin: str | None = None, capture: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run([npx, "--yes", "wrangler@3", *args], cwd=relay_dir, input=stdin, text=True, env=run_env,
                              capture_output=capture, encoding="utf-8", errors="replace")

    env = dotenv_values(settings.root / ".env")
    gh_token = (env.get("GH_DISPATCH_TOKEN") or "").strip()
    if not gh_token:
        print("Falta GH_DISPATCH_TOKEN. Rode: python -m anna set GH_DISPATCH_TOKEN")
        return 1
    who = wr("whoami")
    if "You are logged in" not in who.stdout + who.stderr:
        print("Cloudflare sem login. Rode uma vez (abre o navegador): cd relay; npx wrangler@3 login")
        return 1

    # 1) KV onde ficam os cliques
    toml = relay_dir / "wrangler.toml"
    conf = toml.read_text(encoding="utf-8")
    if "PREENCHIDO_PELO_SETUP" in conf:
        out = wr("kv", "namespace", "create", "UPDATES")
        m = re.search(r'id\s*=\s*"([0-9a-f]{32})"', out.stdout + out.stderr)
        if not m:  # já existe: procura na lista
            lst = wr("kv", "namespace", "list")
            m = re.search(r'"id":\s*"([0-9a-f]{32})",\s*"title":\s*"anna-relay-UPDATES"', lst.stdout)
        if not m:
            print("Não consegui criar o KV:", (out.stdout + out.stderr)[-500:])
            return 1
        toml.write_text(conf.replace("PREENCHIDO_PELO_SETUP", m.group(1)), encoding="utf-8")

    # 2) publica e descobre a URL pública
    dep = wr("deploy")
    m = re.search(r"https://anna-relay\.[a-z0-9-]+\.workers\.dev", dep.stdout + dep.stderr)
    if dep.returncode != 0 or not m:
        print("Falha ao publicar o Worker:", (dep.stdout + dep.stderr)[-800:])
        print("Se a mensagem fala em subdomínio workers.dev: abra dash.cloudflare.com → Workers & Pages uma vez "
              "(isso cria o subdomínio) e rode este comando de novo.")
        return 1
    url = m.group(0)
    # 3) segredos do Worker
    relay_secret = (env.get("RELAY_SECRET") or "").strip() or secrets.token_urlsafe(32)
    hook_secret = (env.get("TG_WEBHOOK_SECRET") or "").strip() or secrets.token_urlsafe(32)
    for name, val in (("GH_TOKEN", gh_token), ("RELAY_SECRET", relay_secret), ("TG_WEBHOOK_SECRET", hook_secret)):
        put = wr("secret", "put", name, stdin=val)
        if put.returncode != 0:
            print(f"Falha ao gravar {name} no Worker:", put.stderr[-300:])
            return 1
    _set_env("TG_RELAY_URL", url)
    _set_env("RELAY_SECRET", relay_secret)
    _set_env("TG_WEBHOOK_SECRET", hook_secret)
    if httpx.get(f"{url}/health", timeout=20).status_code != 200:
        print("O Worker não respondeu em", url)
        return 1
    # 4) GitHub primeiro (o ciclo precisa saber ler do relay), depois o webhook do Telegram
    os.environ["TG_RELAY_URL"], os.environ["RELAY_SECRET"] = url, relay_secret
    if cmd_github_secrets(argparse.Namespace()) != 0:
        return 1
    Telegram().call("setWebhook", {"url": f"{url}/tg", "secret_token": hook_secret,
                                   "allowed_updates": ["message", "callback_query"]})
    info = Telegram().call("getWebhookInfo", {})
    _print({"relay": url, "webhook": info.get("url"), "pendentes": info.get("pending_update_count")})
    return 0


def cmd_set(a: argparse.Namespace) -> int:
    """Grava uma chave no .env pedindo o valor de forma oculta (não aparece na tela nem no histórico)."""
    import getpass

    key = a.key.strip().upper()
    print(f"Cole o valor de {key} e aperte Enter (não aparece na tela, é normal):")
    value = getpass.getpass(f"{key}: ").strip()
    if not value:
        print("Nada colado; nada mudou.")
        return 1
    _set_env(key, value)
    print(f"{key} gravado no .env ({len(value)} caracteres).")
    return 0


def _set_env(key: str, value: str) -> None:
    env = settings.root / ".env"
    if not env.exists():
        shutil.copy(settings.root / ".env.example", env)
    lines = env.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == key:
            comment = line.split("#", 1)[1] if "#" in line.split("=", 1)[1] else ""
            lines[i] = f"{key}={value}" + (f"   #{comment}" if comment else "")
            break
    else:
        lines.append(f"{key}={value}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _setup_file_log(name: str) -> None:
    from logging.handlers import RotatingFileHandler

    logs = settings.root / "data" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(logs / f"{name}.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(h)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # console do Windows (cp1252) não imprime Λ
    p = argparse.ArgumentParser(prog="anna", description="ΛNNA.ai — fábrica de conteúdo (Fases 2–4)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="checa Claude CLI logado, FFmpeg, banco").set_defaults(fn=cmd_doctor)
    for name, fn, hlp in (("radar", cmd_radar, "coleta fontes e monta eventos"),
                          ("factcheck", cmd_factcheck, "verifica eventos (regra de 2 fontes)"),
                          ("write", cmd_write, "planeja a grade e escreve os roteiros"),
                          ("status", cmd_status, "resumo do lote")):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("--date")
        sp.set_defaults(fn=fn)
    b = sub.add_parser("batch", help="lote completo: radar → fact-check → roteiros → output/")
    b.add_argument("--date")
    b.add_argument("--skip-radar", action="store_true")
    b.set_defaults(fn=cmd_batch)
    r = sub.add_parser("render", help="Fase 3: gera Reels MP4 e carrosséis JPEG do lote")
    r.add_argument("--date")
    r.add_argument("--only", help="filtra peças por trecho do nome, ex.: 08h30,12h00")
    r.set_defaults(fn=cmd_render)
    dl = sub.add_parser("daily", help="Fase 4: lote do dia + render (warm-up) + revisão no Telegram")
    dl.add_argument("--date")
    dl.add_argument("--skip-batch", action="store_true", help="não gera roteiros; usa o lote já existente")
    dl.add_argument("--force", action="store_true", help="refaz o lote mesmo se o do dia já foi feito")
    dl.set_defaults(fn=cmd_daily)
    rv = sub.add_parser("review", help="reenvia para revisão as peças de um lote já gerado")
    rv.add_argument("--date")
    rv.set_defaults(fn=cmd_review)
    ex = sub.add_parser("extra", help="libera mais uma peça hoje, acima do teto do warm-up (passa pela aprovação)")
    ex.add_argument("--slot", help="slot de origem, ex.: 08:30 (padrão: o primeiro vídeo disponível)")
    ex.add_argument("--at", help="horário de publicação, ex.: 12:00")
    ex.set_defaults(fn=cmd_extra)
    sub.add_parser("tick", help="ciclo de 5 min: Telegram, publicação no horário, métricas, manutenção").set_defaults(fn=cmd_tick)
    sub.add_parser("work", help="processa ajustes e trocas de pauta pedidos no Telegram").set_defaults(fn=cmd_work)
    sub.add_parser("telegram-setup", help="descobre e grava o seu chat_id (mande /start ao bot antes)").set_defaults(fn=cmd_telegram_setup)
    st = sub.add_parser("state", help="nuvem: baixa/sobe o banco do bucket R2 privado")
    st.add_argument("action", choices=("pull", "push"))
    st.set_defaults(fn=cmd_state)
    sub.add_parser("github-secrets", help="nuvem: copia os segredos do .env para o GitHub Secrets").set_defaults(fn=cmd_github_secrets)
    sub.add_parser("relay-setup", help="publica o relay da Cloudflare e liga o webhook do Telegram").set_defaults(
        fn=cmd_relay_setup)
    se = sub.add_parser("set", help="grava uma chave no .env sem mostrar o valor (ex.: anna set IG_ACCESS_TOKEN)")
    se.add_argument("key")
    se.set_defaults(fn=cmd_set)
    sub.add_parser("ig-check", help="valida token do Instagram, cota e R2 (não publica)").set_defaults(fn=cmd_ig_check)
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    for noisy in ("httpx", "trafilatura", "htmldate", "charset_normalizer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
