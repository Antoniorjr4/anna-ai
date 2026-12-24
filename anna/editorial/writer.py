"""Roteirista: gera o roteiro com o Claude, passa no revisor automático e reescreve até 2 vezes."""
from __future__ import annotations

import json
import logging

from ..llm.claude_cli import run_structured
from .formats import SlotSpec
from .lint import lint_carousel, lint_reel
from .prompts import fix_prompt, system_prompt, write_prompt
from .schemas import CarouselScript, ReelScript

log = logging.getLogger(__name__)
MAX_REWRITES = 2

CRYPTO_DISCLAIMER = "Conteúdo informativo. Não é recomendação de investimento."


def write_piece(spec: SlotSpec, fc: dict, event_id: int, feedback: str | None = None, previous: dict | None = None,
                next_title: str | None = None) -> dict:
    """Escreve o roteiro. Com `feedback` (botão Ajustar no Telegram), reescreve o roteiro anterior seguindo o pedido
    do editor-chefe, sem afrouxar nenhuma regra de fato/fonte: o revisor automático continua valendo."""
    model = ReelScript if spec.kind == "reel" else CarouselScript
    lint = lint_reel if spec.kind == "reel" else lint_carousel
    history = []
    prompt = write_prompt(spec, fc)
    if spec.teaser and next_title:
        prompt += (f"\n\nPRÓXIMA HISTÓRIA (vai ao ar amanhã às 21:00, já checada): {next_title}\n"
                   "Preencha next_teaser com UMA frase curta que dê vontade de ver essa história amanhã, sem contar o "
                   "final e usando só o que está nesse título. Não use o teaser em nenhum outro campo.")
    else:
        prompt += "\n\nnext_teaser: deixe vazio."
    if feedback:
        if previous:
            prompt += "\n\nROTEIRO ANTERIOR:\n" + json.dumps(previous, ensure_ascii=False, indent=1)
        prompt += ("\n\nPEDIDO DO EDITOR-CHEFE (prioridade sobre estilo; NUNCA sobre as regras de fato, fonte e números):\n"
                   + feedback.strip() + "\n\nReescreva o roteiro completo aplicando o pedido.")
    script = run_structured(purpose=f"write:{spec.key}:{event_id}" + (":feedback" if feedback else ""), system=system_prompt(),
                            prompt=prompt, output=model)
    issues = lint(script, spec, fc)
    history.append(issues)
    attempt = 0
    while issues and attempt < MAX_REWRITES:
        attempt += 1
        log.info("%s: revisor reprovou (%d pontos), reescrita %d", spec.slot, len(issues), attempt)
        script = run_structured(purpose=f"rewrite:{spec.key}:{event_id}:{attempt}", system=system_prompt(),
                                prompt=fix_prompt(spec, fc, script.model_dump_json(indent=1), issues), output=model)
        issues = lint(script, spec, fc)
        history.append(issues)
    data = script.model_dump()
    if not spec.teaser or not next_title:
        data["next_teaser"] = (previous or {}).get("next_teaser", "") if spec.teaser else ""
    data["caption"]["final_text"] = assemble_caption(data["caption"], fc, spec.promise, data.get("next_teaser", ""))
    return {"script": data, "lint": {"passed": not issues, "issues": issues, "rounds": history}, "attempts": attempt + 1}


def clean_teaser(t: str) -> str:
    """O modelo às vezes repete o "Amanhã:" que o código já põe."""
    import re

    t = re.sub(r"^\s*amanh[ãa]\s*(às\s*21\s*h\s*)?[:,\-–]?\s*", "", t.strip(), flags=re.I)
    return t[:1].upper() + t[1:]


def assemble_caption(c: dict, fc: dict, promise: str = "", teaser: str = "") -> str:
    """Monta a legenda final com a linha de fontes e o aviso obrigatório do pilar cripto."""
    sources = " · ".join(fc["confirmed_domains"][:4])
    from ..config import settings

    handle = f"@{settings.handle}"
    head = c["first_line"].strip()
    if promise:  # 1ª linha: o pedido de seguir; 2ª: o gancho com número (as duas aparecem antes do "mais")
        head = "👉 " + promise.replace("ΛNNA.ai", handle).replace("aqui na ΛNNA", f"aqui no {handle}") + "\n" + head
    parts = [head, c["body"].strip(),
             f"Λ Fontes: {sources} (checado em {fc['checked_at']})", c["cta"].strip()]
    if fc.get("pillar") == "cripto":
        parts.append(CRYPTO_DISCLAIMER)
    if teaser:
        parts.append(f"Amanhã às 21h: {clean_teaser(teaser)}")
    parts.append(" ".join(c["hashtags"]))
    return "\n\n".join(p for p in parts if p)
