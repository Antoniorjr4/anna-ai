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


def write_piece(spec: SlotSpec, fc: dict, event_id: int, feedback: str | None = None, previous: dict | None = None) -> dict:
    """Escreve o roteiro. Com `feedback` (botão Ajustar no Telegram), reescreve o roteiro anterior seguindo o pedido
    do editor-chefe, sem afrouxar nenhuma regra de fato/fonte: o revisor automático continua valendo."""
    model = ReelScript if spec.kind == "reel" else CarouselScript
    lint = lint_reel if spec.kind == "reel" else lint_carousel
    history = []
    prompt = write_prompt(spec, fc)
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
    data["caption"]["final_text"] = assemble_caption(data["caption"], fc, spec.promise)
    return {"script": data, "lint": {"passed": not issues, "issues": issues, "rounds": history}, "attempts": attempt + 1}


def assemble_caption(c: dict, fc: dict, promise: str = "") -> str:
    """Monta a legenda final com a linha de fontes e o aviso obrigatório do pilar cripto."""
    sources = " · ".join(fc["confirmed_domains"][:4])
    parts = [c["first_line"].strip(), c["body"].strip(),
             f"Λ Fontes: {sources} (checado em {fc['checked_at']})", c["cta"].strip()]
    if fc.get("pillar") == "cripto":
        parts.append(CRYPTO_DISCLAIMER)
    if promise:
        from ..config import settings
        parts.append(promise.replace("ΛNNA.ai", f"@{settings.handle}").replace("aqui na ΛNNA", f"aqui no @{settings.handle}"))
    parts.append(" ".join(c["hashtags"]))
    return "\n\n".join(p for p in parts if p)
