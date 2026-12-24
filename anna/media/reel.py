"""Reel 1080×1920: narração edge-tts por trecho (pausas encurtadas) → cards HTML animados capturados quadro a quadro
no Playwright → legendas ASS palavra a palavra → trilha própria com ducking → master −16 LUFS → H.264/AAC."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..config import find_tool, settings
from . import audio, character
from .captions import build_ass
from .carousel import PILLAR_TAGS
from .fonts import caption_fonts_dir
from .render import base_context, browser_page, env, lambda_svg, render_html
from .tts import Word, probe_duration, synthesize

log = logging.getLogger(__name__)
FPS = 30
ZONE_TOP = 560
CAPTURE_VIEWPORT = (1000, 2200)
BLOCK_MARKERS = ("access denied", "403 forbidden", "just a moment", "attention required", "captcha", "are you a robot",
                 "verify you are human", "enable javascript and cookies", "page not found")
OLD_LABEL = re.compile(r"\b(antes|anterior|antigo|old|previous|gera[cç][aã]o passada)\b", re.I)
HIDE_OVERLAYS_JS = """
() => {
  const sel = '[id*=cookie],[class*=cookie],[id*=consent],[class*=consent],[class*=gdpr],[id*=onetrust],[class*=onetrust],'
    + '[class*=newsletter],[class*=paywall],[class*=modal],[class*=popup],[id*=popup],[class*=overlay],[aria-modal=true],iframe';
  document.querySelectorAll(sel).forEach(e => e.style.setProperty('display','none','important'));
  for (const e of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(e);
    if (cs.position === 'fixed' || cs.position === 'sticky') e.style.setProperty('display','none','important');
  }
  document.documentElement.style.overflow = 'auto'; document.body.style.overflow = 'auto';
  const h = document.querySelector('article h1, main h1, h1');
  if (h) { const y = h.getBoundingClientRect().top + window.scrollY - 40; window.scrollTo(0, Math.max(0, y)); }
  return !!h;
}
"""


@dataclass
class Part:
    key: str
    text: str            # narração
    card: dict           # contexto do template
    audio: Path | None = None
    duration: float = 0.0
    words: list[Word] | None = None


# ---------------------------------------------------------------- dados dos cards
_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")


def _rows(data: list[str]) -> list[tuple[str, str]]:
    out = []
    for line in data:
        if ":" in line:
            k, v = line.split(":", 1)
            out.append((k.strip(), v.strip()))
    return out


def _bars(data: list[str]) -> list[dict]:
    bars = []
    for label, shown in _rows(data):
        m = _NUM.search(shown)
        if not m:
            return []
        bars.append({"label": label, "shown": shown, "value": float(m.group().replace(".", "").replace(",", "."))
                     if re.fullmatch(r"\d{1,3}(\.\d{3})+", m.group()) else float(m.group().replace(",", "."))})
    return bars


def _hi(labels: list[str]) -> int:
    """Índice em laranja (signal = novo/protagonista): o primeiro rótulo que não descreve o valor antigo."""
    return next((i for i, lb in enumerate(labels) if not OLD_LABEL.search(lb)), 0)


def restore_punct(words: list[Word], text: str) -> list[Word]:
    """O edge-tts devolve palavras sem pontuação; recoloca a pontuação final a partir do roteiro
    para as legendas quebrarem no fim de cada frase."""
    toks = re.findall(r"\S+", text)
    j = 0
    for w in words:
        key = w.text.strip().lower()
        for k in range(j, min(j + 4, len(toks))):
            if toks[k].lower().strip("\"'“”(").startswith(key[:3]):
                m = re.search(r"[.!?:;,…]+$", toks[k])
                if m and not w.text.endswith(m.group()):
                    w.text += m.group()
                j = k + 1
                break
    return words


def _domain(url: str) -> str:
    return re.sub(r"^www\.", "", httpx.URL(url).host or "")


# ---------------------------------------------------------------- mídia externa
def capture_source(url: str, dest: Path) -> Path | None:
    """Screenshot real da página-fonte (desktop), sem banners de cookie/overlays, rolada até o título."""
    if dest.exists() and dest.stat().st_size > 20_000:
        return dest
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": CAPTURE_VIEWPORT[0], "height": CAPTURE_VIEWPORT[1]}, locale="en-US",
                                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                           "Chrome/131.0 Safari/537.36")
            page = ctx.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_timeout(3000)
            head = (page.title() + " " + page.inner_text("body")[:600]).lower()
            if (resp and resp.status >= 400) or any(m in head for m in BLOCK_MARKERS):
                b.close()
                log.warning("captura bloqueada (%s): %s", resp.status if resp else "?", url)
                return None
            page.evaluate(HIDE_OVERLAYS_JS)
            page.wait_for_timeout(700)
            page.screenshot(path=str(dest), type="png")
            b.close()
    except Exception as exc:  # site fora do ar, bloqueio de bot etc.: cai no card tipográfico
        log.warning("captura falhou (%s): %s", url, exc)
        return None
    if dest.stat().st_size < 20_000:  # página em branco/bloqueio
        log.warning("captura descartada (quase vazia): %s", url)
        return None
    return dest


def pexels_photo(query: str, dest: Path) -> Path | None:
    key = os.getenv("PEXELS_API_KEY", "")
    if not key or not query:
        return None
    if dest.exists():
        return dest
    try:
        r = httpx.get("https://api.pexels.com/v1/search", params={"query": query, "orientation": "portrait", "per_page": 5},
                      headers={"Authorization": key}, timeout=20)
        r.raise_for_status()
        photos = r.json().get("photos", [])
        if not photos:
            return None
        img = httpx.get(photos[0]["src"]["large2x"], timeout=40, follow_redirects=True)
        img.raise_for_status()
        dest.write_bytes(img.content)
        return dest
    except Exception as exc:
        log.warning("pexels falhou (%s): %s", query, exc)
        return None


def _data_uri(path: Path) -> str:
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


# ---------------------------------------------------------------- montagem
KICKERS = {"data_card": "Os números", "chart_bars": "Comparação", "source_capture": "A fonte", "quote_card": "O que disseram",
           "headline_card": "Contexto", "closing": "E você?"}
UNITS = {"ghz", "mhz", "gb", "tb", "mb", "w", "nm", "fps", "%", "anos", "dias", "meses", "horas", "mil", "milhões", "bilhões",
         "protocolos", "pesquisadores", "tokens", "parâmetros", "dólares", "reais", "bits", "qubits", "vezes"}
MONTHS = {"janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"}
CAP_VIEW_W = 876          # largura útil da captura dentro do card
PAN_SPEED = 55            # px/s de rolagem lenta sobre a página-fonte
OUTRO_S = 1.3
OUTRO_LAMBDA = 240  # menor quando a tela final tem a frase de seguir embaixo


def _first_num(text: str) -> str:
    m = re.search(r"\S*\d\S*", text or "")
    return m.group().strip(".,;:!?") if m else ""


def _chips(words: list[Word], dur: float, exclude: str, limit: int = 3) -> list[dict]:
    """Números ditos na narração viram 'chips' que aparecem no instante em que são falados (texto literal do roteiro)."""
    out, seen = [], set()
    excl = exclude.lower()
    for k, w in enumerate(words):
        tok = w.text.strip(".,;:!?…\"'()")
        if not re.search(r"\d", tok) or w.start > dur - 0.4:
            continue
        nxt = words[k + 1].text.strip(".,;:!?…\"'()") if k + 1 < len(words) else ""
        has_unit = nxt.lower() in UNITS
        nxt2 = words[k + 2].text.strip(".,;:!?…\"'()") if k + 2 < len(words) else ""
        if nxt.lower() == "de" and nxt2.lower() in MONTHS:  # "2 de dezembro"
            nxt, has_unit = f"de {nxt2}", True
        if not tok[0].isdigit() or (len(tok) == 1 and not has_unit):  # "9" solto ou "Core 9" não informam nada sozinhos
            continue
        label = f"{tok} {nxt}" if has_unit else tok
        if label.lower() in seen or label.lower() in excl:
            continue
        seen.add(label.lower())
        out.append({"text": label, "t": round(max(0.15, w.start - 0.05), 2)})
        if len(out) == limit:
            break
    return out


def _word_time(words: list[Word], value: str, default: float) -> float:
    num = _first_num(value)
    key = (num or value.split()[0] if value.split() else "").lower()[:4]
    for w in words:
        if key and w.text.lower().startswith(key):
            return max(0.15, w.start - 0.1)
    return default


def _captures(piece: dict, work: Path, limit: int = 3) -> list[dict]:
    fc = piece["factcheck"]
    urls = [fc.get("primary_source_url")] + [x["url"] for x in fc.get("sources", [])]
    out = []
    for n, url in enumerate(dict.fromkeys(u for u in urls if u), 1):
        if len(out) == limit or n > limit + 3:
            break
        shot = capture_source(url, work / f"capture_v2_{n}.png")
        if shot:
            out.append({"uri": _data_uri(shot), "domain": _domain(url), "h": _png_height(shot),
                        "bg": _data_uri(_blurred_bg(shot, work / f"bg_{n}.jpg"))})
    return out


def _blurred_bg(src: Path, dest: Path) -> Path:
    """Textura de fundo: página-fonte desfocada e escurecida UMA vez no FFmpeg (blur em CSS por quadro é lento)."""
    if not dest.exists():
        _ffrun(["-i", str(src.resolve()), "-vf", "crop=iw:min(ih\\,iw*1.81):0:0,scale=1160:2100,gblur=sigma=9,"
                "eq=brightness=-0.12:saturation=0.65", "-q:v", "4", str(dest.resolve())], src.parent, "bg")
    return dest


def _png_height(path: Path) -> int:
    with path.open("rb") as f:
        head = f.read(24)
    return int.from_bytes(head[20:24], "big")


def _parts(piece: dict, work: Path) -> list[Part]:
    s, fc = piece["script"], piece["factcheck"]
    caps = _captures(piece, work)
    common = {"tag": PILLAR_TAGS.get(piece["pillar"], ""), "rumor": fc.get("is_rumor"), "lower_third": s["lower_third"],
              "zone_top": ZONE_TOP}
    bg = lambda i: caps[i % len(caps)]["bg"] if caps else ""  # noqa: E731
    parts = [Part("00_hook", s["hook"]["spoken"],
                  {**common, "mode": "hook", "text": s["hook"]["on_screen"], "highlight": s["cover"]["highlight_word"], "bgcap": bg(0)})]
    cap_used = 0
    anna = anna_style(piece)
    for i, b in enumerate(s["beats"], 1):
        v = b["visual"]
        kind = v["kind"]
        card = {**common, "mode": "beat", "kind": kind, "headline": b["on_screen"], "highlight": _first_num(b["on_screen"]),
                "text": b["narration"], "bgcap": bg(i), "data": v["data"]}
        if kind == "keys":
            keys = character.parse_keys(v["data"])
            if anna and keys:
                card.update(keys=keys, kb=character.keyboard(keys), bgcap="")
            else:  # sem a personagem, o atalho vira um card tipográfico
                card.update(kind="typographic", headline=" + ".join(keys) or b["on_screen"])
        elif kind == "data_card":
            card.update(rows=_rows(v["data"]), card_title=b["on_screen"], headline="")
            if not card["rows"]:
                card["kind"] = "typographic"
        elif kind == "chart_bars":
            card["bars"] = _bars(v["data"])
            if not card["bars"]:
                card.update(kind="data_card", rows=_rows(v["data"]), card_title=b["on_screen"])
        elif kind == "source_capture":
            if caps:
                c = caps[cap_used % len(caps)]
                cap_used += 1
                card.update(capture=c["uri"], capture_domain=c["domain"], cap_h=c["h"], bgcap="")
            else:
                card["kind"] = "typographic"
        elif kind == "broll":
            photo = pexels_photo(v.get("query", ""), work / f"broll_{i}.jpg")
            if photo:
                card["bg"] = _data_uri(photo)
        if card.get("rows"):
            card["hi"] = _hi([r[0] for r in card["rows"]])
        if card.get("bars"):
            card["hi"] = _hi([x["label"] for x in card["bars"]])
        card["kicker"] = KICKERS.get(card["kind"], "")
        if anna:
            card["pose"] = b.get("pose") if b.get("pose") in character.POSES else ""
        parts.append(Part(f"{i:02d}_beat", b["narration"], card))
    parts.append(Part(f"{len(parts):02d}_closing", s["closing_line"],
                      {**common, "mode": "closing", "text": s["closing_line"], "kicker": KICKERS["closing"], "bgcap": bg(len(parts))}))
    promise = promise_for(piece)
    if promise:  # tela final falada: o motivo para seguir
        parts.append(Part(f"{len(parts):02d}_follow", promise, {**common, "mode": "outro", "promise": promise, "lam_outro": lambda_svg(OUTRO_LAMBDA),
                                                                 "handle": settings.handle}))
    if bot_style(piece):
        bot_moves(parts)
    if anna:
        beats = [p for p in parts if p.card["mode"] == "beat"]
        for k, p in enumerate(parts):
            c = p.card
            c.update(anna=True, lower_third="")
            if not c.get("pose"):
                c["pose"] = character.default_pose(c["mode"], c.get("kind", ""), k, bool(beats) and p is beats[-1])
    return parts


def anna_style(piece: dict) -> bool:
    from ..editorial.formats import spec_for

    spec = spec_for(piece.get("format", ""))
    return bool(spec and spec.style == "anna" and character.available())


# Λ-bot: x (borda esquerda, px) por trecho; ela anda de um ponto ao outro e aponta o conteúdo acima.
BOT_HOME = 390
BOT_STOPS = (60, 620, 250, 700, 120, 470)


def bot_moves(parts: list[Part]) -> None:
    """Posições da mascote em cada trecho: cai no gancho, anda e aponta nos trechos, acena no fim."""
    x = BOT_HOME
    for k, p in enumerate(parts):
        mode = p.card["mode"]
        x1 = BOT_HOME if mode in ("hook", "closing", "outro") else BOT_STOPS[(k - 1) % len(BOT_STOPS)]
        wt = 0.0 if mode == "hook" else round(min(1.1, abs(x1 - x) / 650 + 0.35), 2) if x1 != x else 0.0
        p.card.update(mascot=True, lower_third="", mx0=x, mx1=x1, mwt=wt, msteps=max(1, round(wt / 0.36)),
                      mflip=x1 < x, mpose={"hook": "drop", "closing": "wave", "outro": "wave"}.get(mode, "point"))
        x = x1


def bot_style(piece: dict) -> bool:
    from ..editorial.formats import spec_for

    spec = spec_for(piece.get("format", ""))
    return bool(spec and spec.style == "mascote")


def promise_for(piece: dict) -> str:
    """Frase final: com a história de amanhã já escolhida, anuncia ela; senão, o pedido de seguir do formato."""
    from ..editorial.formats import spec_for

    spec = spec_for(piece.get("format", ""))
    teaser = (piece.get("script", {}).get("next_teaser") or "").strip()
    if spec and spec.teaser and teaser:
        from ..editorial.writer import clean_teaser

        return f"Amanhã: {clean_teaser(teaser).rstrip('.')}. Segue a ΛNNA.ai pra não perder."
    return spec.promise if spec else ""


def _finalize(p: Part, start: float, total: float) -> None:
    """Completa o card com o que depende do áudio: duração, progresso, chips e tempos de revelação."""
    c, dur, words = p.card, p.duration + audio.GAP, p.words or []
    c.update(dur=round(dur, 3), prog0=round(start / total * 100, 2), prog1=round((start + dur) / total * 100, 2))
    visible = " ".join([c.get("headline", ""), c.get("text", "") if c["mode"] == "hook" else "",
                        " ".join(" ".join(r) for r in c.get("rows", [])), " ".join(x["shown"] for x in c.get("bars", []))])
    if c.get("kind") not in ("data_card", "chart_bars", "source_capture", "keys") and c["mode"] != "closing":
        c["chips"] = _chips(words, dur, visible if c["mode"] != "hook" else c.get("text", ""))
    if c.get("rows"):
        n = len(c["rows"])
        spread = [0.35 + k * min(0.5, max(0.2, dur * 0.55 / n)) for k in range(n)]
        times = [_word_time(words, r[1], spread[k]) for k, r in enumerate(c["rows"])]
        for k in range(1, n):  # mantém a ordem de cima para baixo
            times[k] = max(times[k], times[k - 1] + 0.15)
        c["rows"] = [(r[0], r[1], round(min(t, dur - 0.6), 2)) for r, t in zip(c["rows"], times)]
    if c.get("bars"):
        for k, b in enumerate(c["bars"]):
            b["t"] = round(min(_word_time(words, b["shown"], 0.3 + k * 0.6), dur - 1.0), 2)
    if c.get("anna"):
        if c.get("kind") == "keys" and c.get("keys"):
            times = character.key_times(c["keys"], words, dur)
            for row in c["kb"]:
                for key in row:
                    key["t"] = times[key["i"]] if key["i"] is not None else None
            c["ktimes"] = times
            c["anna_tl"] = {"keys": True, "dur": dur, "x": character.HOME_X, "times": times}
            c["poses"] = character.poses_for(["andando", "apontando", "comemorando"])
        else:
            c["anna_tl"] = character.timeline(c["pose"], dur, enter=c["mode"] == "hook")
            c["poses"] = character.poses_for([s["pose"] for s in c["anna_tl"]["segs"]])
    if c.get("capture"):
        shown_h = c["cap_h"] * CAP_VIEW_W / CAPTURE_VIEWPORT[0]
        view_h = 1050 - ZONE_TOP - 140
        c["cap_pan"] = int(max(0, min(shown_h - view_h, PAN_SPEED * dur)))


def _frames(page, cdp, html_doc: str, n: int, sink) -> None:
    page.set_content(html_doc, wait_until="load")
    page.wait_for_function("document.body.dataset.ready === '1'", timeout=15_000)
    page.evaluate("document.fonts.ready")
    for f in range(n):
        page.evaluate(f"window.seek({f / FPS:.4f})")
        shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 92, "optimizeForSpeed": True})
        sink.write(base64.b64decode(shot["data"]))


def _ffrun(args: list[str], cwd: Path, what: str) -> None:
    proc = subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-y", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg ({what}) falhou: {proc.stderr[-1500:]}")
    (cwd / f"ffmpeg_{what}.log").write_text(proc.stderr, encoding="utf-8")


def render_reel(piece: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "_work"
    work.mkdir(exist_ok=True)
    parts = _parts(piece, work)

    # 1) narração por trecho, sem silêncios mortos, + linha do tempo global das palavras
    words: list[Word] = []
    starts, t = [], 0.0
    for p in parts:
        seg = synthesize(p.key, p.text, work / "voz")
        raw = restore_punct(seg.words, p.text)
        p.duration, p.words = audio.tighten(seg.audio, raw, work / "voz" / f"{p.key}_tight.wav")
        p.audio = work / "voz" / f"{p.key}_tight.wav"
        real = probe_duration(p.audio)
        if abs(real - p.duration) > 0.03:  # legenda e fala precisam usar a mesma linha do tempo
            raise RuntimeError(f"{p.key}: áudio cortado tem {real:.3f} s, legendas esperam {p.duration:.3f} s")
        starts.append(t)
        if p.card["mode"] != "outro":  # a frase final já está escrita na tela; legenda por cima poluiria
            words += [Word(w.text, w.start + t, w.end + t) for w in p.words]
        t += p.duration + audio.GAP
    total = t + OUTRO_S
    for p, st in zip(parts, starts):
        _finalize(p, st, total)

    # 2) legendas, fontes e áudio
    pos_at = None
    if anna_style(piece):
        spans = [(st, st + p.duration + audio.GAP) for p, st in zip(parts, starts) if p.card.get("kind") == "keys"]
        pos_at = lambda t: (character.CAPTION_POS_KEYS if any(a <= t < b for a, b in spans)  # noqa: E731
                            else character.CAPTION_POS)
    build_ass(words, work / "captions.ass", pos_at)
    fonts = work / "fonts"
    shutil.rmtree(fonts, ignore_errors=True)
    shutil.copytree(caption_fonts_dir(), fonts)
    voice = audio.concat_voice([p.audio for p in parts], [p.duration for p in parts], OUTRO_S, work / "voice.wav")
    music = audio.make_music(total, work / "music.wav")
    loud_in = audio.mix_and_master(voice, music, work / "master.wav")

    # 3) quadros animados (Playwright, quadro a quadro) direto para o FFmpeg; codificação única
    bounds = [round(x * FPS) for x in starts] + [round((total - OUTRO_S) * FPS), round(total * FPS)]
    tpl = env.get_template("reel_card.html.j2")
    ctx = {**base_context(), "lam_wm": lambda_svg(56, mono="#ECEBE7")}
    log_f = (work / "ffmpeg_encode.log").open("w", encoding="utf-8", errors="replace")
    enc = subprocess.Popen([find_tool("ffmpeg"), "-hide_banner", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
                            "-i", "-", "-i", "master.wav",
                            "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p,subtitles=captions.ass:fontsdir=fonts", "-pix_fmt", "yuv420p", "-color_range", "tv", "-map", "0:v", "-map", "1:a",
                            "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "19", "-r", str(FPS),
                            "-g", str(FPS * 2), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest",
                            "-movflags", "+faststart", "../reel.mp4"], cwd=work, stdin=subprocess.PIPE, stderr=log_f)
    cover = out_dir / "cover.jpg"
    try:
        with browser_page(1080, 1920) as page:
            cdp = page.context.new_cdp_session(page)
            for p, f0, f1 in zip(parts, bounds, bounds[1:]):
                _frames(page, cdp, tpl.render(**ctx, **p.card), f1 - f0, enc.stdin)
            _frames(page, cdp, tpl.render(**ctx, mode="outro", zone_top=ZONE_TOP, dur=OUTRO_S,
                                          lam_outro=lambda_svg(OUTRO_LAMBDA if promise_for(piece) else 340),
                                          promise=promise_for(piece), handle=settings.handle, still=True,
                                          **({"mascot": True, "mx0": BOT_HOME, "mx1": BOT_HOME, "mwt": 0, "msteps": 1,
                                              "mpose": "wave"} if bot_style(piece) else {}),
                                          **({"anna": True, "anna_tl": character.timeline("acenando", OUTRO_S, False),
                                              "poses": character.poses_for(["acenando"])} if anna_style(piece) else {})),
                    bounds[-1] - bounds[-2], enc.stdin)
            cov = piece["script"]["cover"]
            render_html(page, tpl.render(**ctx, mode="cover", zone_top=ZONE_TOP, title=cov["title"], highlight=cov["highlight_word"],
                                         tag=PILLAR_TAGS.get(piece["pillar"], ""), bgcap=parts[0].card.get("bgcap")),
                        work / "cover.png", cover)
    finally:
        enc.stdin.close()
        rc = enc.wait()
        log_f.close()
    if rc != 0:
        raise RuntimeError("ffmpeg (encode) falhou: " + (work / "ffmpeg_encode.log").read_text(encoding="utf-8")[-1500:])

    final = out_dir / "reel.mp4"
    qa = qa_reel(final, cover)
    qa["narration_s"] = round(sum(p.duration for p in parts), 2)
    qa["loudness_premaster"] = {"input_i": loud_in.get("input_i"), "input_tp": loud_in.get("input_tp")}
    qa["visual_kinds"] = [p.card.get("kind", p.card["mode"]) for p in parts]
    (out_dir / "qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2), encoding="utf-8")
    return qa


def probe(path: Path) -> dict:
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_entries",
                          "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,profile,pix_fmt",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def qa_reel(video: Path, cover: Path) -> dict:
    info = probe(video)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    dur = float(info["format"]["duration"])
    size_mb = int(info["format"]["size"]) / 1e6
    loud = audio.measure_loudness(video)
    checks = {
        "resolucao_1080x1920": (v["width"], v["height"]) == (1080, 1920),
        "fps_30": v["r_frame_rate"] in ("30/1", "30000/1000"),
        "h264_yuv420p": v["codec_name"] == "h264" and v.get("pix_fmt") == "yuv420p",
        "aac_48k": a["codec_name"] == "aac" and a["sample_rate"] == "48000",
        "duracao_15_90s": 15 <= dur <= 90,
        "tamanho_<100MB": size_mb < 100,
        "lufs_-16±1": loud["integrated_lufs"] is not None and abs(loud["integrated_lufs"] + 16) <= 1.0,
        "true_peak_<=-1": loud["true_peak_dbfs"] is not None and loud["true_peak_dbfs"] <= -1.0,
        "capa_existe": cover.exists() and cover.stat().st_size > 10_000,
    }
    return {"file": str(video), "duration_s": round(dur, 2), "size_mb": round(size_mb, 2), **loud,
            "checks": checks, "ok": all(checks.values())}
