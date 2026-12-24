"""Revisor automático (determinístico). Reprova clichês, limites de design, ritmo e números sem evidência."""
from __future__ import annotations

import re
from datetime import datetime

from ..textutil import extract_numbers, fold, number_supported, word_count
from .formats import WPM_MAX, WPM_MIN, SlotSpec
from .schemas import CarouselScript, ReelScript

BANNED = [
    "fala galera", "fala, galera", "constante evolucao", "prepare-se", "preparem-se", "a revolucao chegou",
    "voce nao vai acreditar", "ninguem esta falando", "acabou de mudar tudo", "mudou tudo", "insano", "insana",
    "game changer", "divisor de aguas", "salva ai", "salve ai", "comenta eu quero", "compartilha com 3",
    "nao esqueca de seguir", "link na bio", "se inscreva", "deixa o like", "surreal", "bombastic", "chocante",
    "sem precedentes", "nunca antes visto", "em um mundo", "no mundo de hoje", "cada vez mais",
]
CRYPTO_FINANCE = [
    "vai subir", "vai cair", "preco-alvo", "preco alvo", "oportunidade de compra", "hora de comprar", "compre ",
    "venda ", "lucro garantido", "retorno garantido", "to the moon", "valorizar", "investir agora",
]


def _all_text_reel(s: ReelScript) -> list[tuple[str, str]]:
    out = [("hook.spoken", s.hook.spoken), ("hook.on_screen", s.hook.on_screen), ("closing_line", s.closing_line),
           ("cover.title", s.cover.title), ("caption.first_line", s.caption.first_line), ("caption.body", s.caption.body),
           ("caption.cta", s.caption.cta)]
    for i, b in enumerate(s.beats):
        out += [(f"beats[{i}].narration", b.narration), (f"beats[{i}].on_screen", b.on_screen)]
        out += [(f"beats[{i}].visual.data", " | ".join(b.visual.data))]
    return out


def _all_text_carousel(s: CarouselScript) -> list[tuple[str, str]]:
    out = [("cover.title", s.cover.title), ("caption.first_line", s.caption.first_line), ("caption.body", s.caption.body),
           ("caption.cta", s.caption.cta)]
    for i, sl in enumerate(s.slides):
        out += [(f"slides[{i}].title", sl.title), (f"slides[{i}].body", sl.body), (f"slides[{i}].big_number", sl.big_number)]
        if sl.table:
            out.append((f"slides[{i}].table", " | ".join(sl.table.headers + [c for r in sl.table.rows for c in r])))
        if sl.bars:
            out.append((f"slides[{i}].bars", " | ".join(f"{b.label} {b.value:g} {b.unit}" for b in sl.bars)))
    return out


def allowed_numbers(fc: dict) -> set[str]:
    nums: set[str] = set()
    for c in fc["claims"]:
        if c["status"] != "confirmed":
            continue
        nums |= extract_numbers(c["text"])
        for e in c["evidence"]:
            if e["verified"]:
                nums |= extract_numbers(e["quote"])
    return nums


def _free_number(n: str) -> bool:
    """Números que não precisam de fonte: contagens pequenas e o ano corrente/vizinhos."""
    try:
        v = float(n)
    except ValueError:
        return False
    year = datetime.now().year
    return (v.is_integer() and 0 <= v <= 10) or v in (year - 1, year, year + 1)


def _check_numbers(fields: list[tuple[str, str]], fc: dict) -> list[str]:
    allowed = allowed_numbers(fc)
    issues = []
    for name, text in fields:
        if name.startswith("caption.") and name != "caption.first_line" and name != "caption.body":
            continue
        for n in extract_numbers(text):
            if not _free_number(n) and not number_supported(n, allowed):
                issues.append(f"{name}: o número '{n}' não aparece em nenhuma afirmação confirmada — remova ou use um número confirmado")
    return issues


def _check_banned(fields: list[tuple[str, str]], pillar: str) -> list[str]:
    issues = []
    for name, text in fields:
        t = fold(text)
        for b in BANNED:
            if b in t:
                issues.append(f"{name}: expressão proibida '{b}'")
        if pillar == "cripto":
            for b in CRYPTO_FINANCE:
                if b in t + " ":
                    issues.append(f"{name}: linguagem de recomendação financeira '{b.strip()}' (proibido no pilar cripto)")
    return issues


OPEN_QUESTION = re.compile(r"\b(o que (voce|vc) acha|qual (e|seria) (a )?sua opiniao|argumento|por que\b|como voce|comenta)")


def question_problem(cta: str) -> str | None:
    """A pergunta precisa ser respondida num toque: sim ou não, ou uma escolha entre duas opções."""
    f = fold(cta)
    if "?" not in cta:
        return "caption.cta precisa terminar numa pergunta (sim ou não, ou escolha entre duas opções)"
    q = f[:f.rindex("?")].rsplit(".", 1)[-1]
    if OPEN_QUESTION.search(q) or not re.search(r"\b(sim|nao)\b|\bou\b", q):
        return ("caption.cta: a pergunta exige pensar. Use sim ou não (\"Você esperaria horas, sim ou não?\") ou duas "
                "opções (\"Doom ou GoldenEye?\")")
    return None


def _check_caption(s: ReelScript | CarouselScript) -> list[str]:
    c = s.caption
    issues = []
    if (q := question_problem(c.cta)):
        issues.append(q)
    if len(c.first_line) > 125:
        issues.append(f"caption.first_line tem {len(c.first_line)} caracteres (máx. 125)")
    if not 3 <= len(c.hashtags) <= 5:
        issues.append(f"caption.hashtags: {len(c.hashtags)} hashtags (use 3 a 5)")
    for h in c.hashtags:
        if not re.fullmatch(r"#[0-9A-Za-zÀ-ÿ_]+", h):
            issues.append(f"caption.hashtags: '{h}' inválida (sem espaços, começa com #)")
    if s.cover.highlight_word and fold(s.cover.highlight_word) not in fold(s.cover.title):
        issues.append("cover.highlight_word não está no cover.title")
    if len(s.cover.highlight_word.split()) > 1:
        issues.append("cover.highlight_word deve ser UMA palavra")
    if len(s.cover.title) > 48:
        issues.append(f"cover.title tem {len(s.cover.title)} caracteres (máx. 48)")
    return issues


def _check_claims_used(ids: list[str], fc: dict) -> list[str]:
    confirmed = {c["id"] for c in fc["claims"] if c["status"] == "confirmed"}
    bad = [i for i in ids if i not in confirmed]
    issues = [f"claims_used cita '{i}', que não é afirmação confirmada" for i in bad]
    if not ids:
        issues.append("claims_used vazio: cite os IDs das afirmações confirmadas usadas")
    return issues


def lint_reel(s: ReelScript, spec: SlotSpec, fc: dict) -> list[str]:
    issues: list[str] = []
    lo, hi = spec.seconds
    spoken = " ".join([s.hook.spoken] + [b.narration for b in s.beats] + [s.closing_line])
    words = word_count(spoken)
    min_w, max_w = int(WPM_MIN * lo / 60 * 0.95), int(WPM_MAX * hi / 60 * 1.05)
    if not min_w <= words <= max_w:
        issues.append(f"narração com {words} palavras; para {lo}–{hi} s use entre {min_w} e {max_w}")
    est = words / ((WPM_MIN + WPM_MAX) / 2) * 60
    if not lo * 0.9 <= est <= hi * 1.1:
        issues.append(f"duração estimada pela fala {est:.0f} s fora de {lo}–{hi} s")
    if len(s.hook.on_screen.split()) > 7:
        issues.append(f"hook.on_screen com {len(s.hook.on_screen.split())} palavras (máx. 7)")
    if len(s.hook.spoken.split()) > 14:
        issues.append(f"hook.spoken com {len(s.hook.spoken.split())} palavras (máx. 12–14)")
    if not 4 <= len(s.beats) <= 8:
        issues.append(f"{len(s.beats)} trechos (use 4 a 8)")
    for i, b in enumerate(s.beats):
        if len(b.on_screen.split()) > 6:
            issues.append(f"beats[{i}].on_screen com mais de 6 palavras")
        long_sent = [x for x in re.split(r"[.!?]+", b.narration) if len(x.split()) > 18]
        if long_sent:
            issues.append(f"beats[{i}].narration tem frase com {len(long_sent[0].split())} palavras (máx. ~14)")
    closing = fold(s.closing_line).strip(" ?.!")
    for i, b in enumerate(s.beats):
        if closing and closing in fold(b.narration):
            issues.append(f"beats[{i}].narration repete a closing_line (seria falada duas vezes): tire do trecho")
    kinds = {b.visual.kind for b in s.beats}
    if not kinds & {"data_card", "chart_bars", "keys"}:
        issues.append("nenhum trecho com data_card ou chart_bars")
    for i, b in enumerate(s.beats):
        if b.visual.kind == "keys" and not 1 <= len(b.visual.data) <= 6:
            issues.append(f"beats[{i}]: keys precisa de 1 a 6 teclas em visual.data")
    fields = _all_text_reel(s)
    issues += _check_banned(fields, spec_pillar(fc))
    issues += _check_numbers(fields, fc)
    issues += _check_caption(s)
    issues += _check_claims_used(s.claims_used, fc)
    if fc.get("is_rumor") and "rumor" not in fold(spoken) and "vazamento" not in fold(spoken):
        issues.append("pauta é rumor/vazamento: diga 'rumor' ou 'vazamento' na narração")
    return issues


def lint_carousel(s: CarouselScript, spec: SlotSpec, fc: dict) -> list[str]:
    issues: list[str] = []
    lo, hi = spec.slides
    if not lo <= len(s.slides) <= hi:
        issues.append(f"{len(s.slides)} slides (use {lo} a {hi})")
    if s.slides and s.slides[0].type != "cover":
        issues.append("slides[0] precisa ser type='cover'")
    for i, sl in enumerate(s.slides):
        limit = 48 if sl.type == "cover" else 60
        if len(sl.title) > limit:
            issues.append(f"slides[{i}].title tem {len(sl.title)} caracteres (máx. {limit})")
        if len(sl.body) > 220:
            issues.append(f"slides[{i}].body tem {len(sl.body)} caracteres (máx. 220)")
        if sl.big_number and len(sl.big_number) > 6:
            issues.append(f"slides[{i}].big_number '{sl.big_number}' passa de 6 caracteres")
        if sl.type == "table" and not (sl.table and sl.table.rows):
            issues.append(f"slides[{i}] type=table sem tabela")
        if sl.type == "bars" and not (sl.bars and 2 <= len(sl.bars) <= 5):
            issues.append(f"slides[{i}] type=bars precisa de 2 a 5 barras")
        if sl.bars and len({b.unit for b in sl.bars}) > 1:
            issues.append(f"slides[{i}].bars com unidades diferentes")
        if sl.highlight_word and fold(sl.highlight_word) not in fold(sl.title):
            issues.append(f"slides[{i}].highlight_word não está no título")
    if spec.key == "carousel_deepdive" and not any(sl.type in ("table", "bars") for sl in s.slides):
        issues.append("deep dive precisa de pelo menos 1 slide de tabela ou barras")
    if spec.key == "post_viral" and not any(sl.type == "big_number" or sl.big_number for sl in s.slides):
        issues.append("post viral precisa de um big_number")
    fields = _all_text_carousel(s)
    issues += _check_banned(fields, spec_pillar(fc))
    issues += _check_numbers(fields, fc)
    issues += _check_caption(s)
    issues += _check_claims_used(s.claims_used, fc)
    if fc.get("is_rumor") and not any("rumor" in fold(t) or "vazamento" in fold(t) for _, t in fields):
        issues.append("pauta é rumor/vazamento: deixe isso explícito em algum slide")
    return issues


def spec_pillar(fc: dict) -> str:
    return fc.get("pillar", "")
