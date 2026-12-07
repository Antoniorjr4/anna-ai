"""Chamada headless ao Claude Code CLI (`claude -p`), usando a assinatura logada — nunca API paga.

Garantias:
- Remove ANTHROPIC_API_KEY/ANTHROPIC_AUTH_TOKEN do ambiente do subprocesso: se existissem, o CLI
  cobraria via API. Assim a chamada só funciona pelo login da assinatura (custo extra zero).
- Roda num diretório temporário vazio, sem MCP, sem sessão persistida e sem ferramentas,
  exceto as liberadas explicitamente (ex.: WebSearch no fact-check).
- Saída estruturada validada por JSON Schema (`--json-schema`) e depois por Pydantic.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..config import settings
from ..db import session, utcnow

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_STRIP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
              "CLAUDE_CODE_USE_VERTEX", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")


class ClaudeError(RuntimeError):
    pass


class NotLoggedIn(ClaudeError):
    pass


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema do Pydantic com $refs resolvidas (mais robusto para saída estruturada)."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].split("/")[-1]])
            out = {}
            for k, v in node.items():
                if k == "title" and isinstance(v, str):
                    continue  # anotação do Pydantic, não um campo
                if k == "properties":
                    out[k] = {name: resolve(sub) for name, sub in v.items()}  # nomes de campo ficam intactos
                else:
                    out[k] = resolve(v)
            if out.get("type") == "object" and "properties" in out:
                out.setdefault("additionalProperties", False)
            return out
        if isinstance(node, list):
            return [resolve(n) for n in node]
        return node

    return resolve(schema)


def _extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start > 0:
        text = text[start:]
    return json.loads(text)


def _dump_failure(purpose: str, raw: str) -> None:
    """Guarda a resposta bruta de uma saída inválida para diagnóstico."""
    try:
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w.-]", "_", purpose)
        (settings.cache_dir / f"llm-fail-{safe}.json").write_text(raw, encoding="utf-8")
    except Exception:
        pass


def _record(purpose: str, model: str, ok: bool, ms: int, error: str | None) -> None:
    try:
        with session() as conn:
            conn.execute("INSERT INTO llm_calls(purpose, model, ok, duration_ms, error, at) VALUES (?,?,?,?,?,?)",
                         (purpose, model, int(ok), ms, error, utcnow()))
    except Exception:  # registro nunca derruba o pipeline
        pass


def run_structured(*, purpose: str, system: str, prompt: str, output: type[T], tools: list[str] | None = None,
                   model: str | None = None, timeout_s: int | None = None, retries: int = 1) -> T:
    """Executa `claude -p` e devolve o objeto validado pelo modelo Pydantic `output`."""
    exe = settings.resolve_claude_bin()
    model = model or settings.claude_model
    schema = json.dumps(inline_schema(output), ensure_ascii=False)
    env = {k: v for k, v in os.environ.items() if k not in _STRIP_ENV}
    tools = tools or []

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        with tempfile.TemporaryDirectory(prefix="anna-claude-") as tmp:
            sys_file = Path(tmp) / "system.md"
            sys_file.write_text(system, encoding="utf-8")
            cmd = [
                exe, "-p",
                "--output-format", "json",
                "--json-schema", schema,
                "--system-prompt-file", str(sys_file),
                "--model", model,
                "--tools", ",".join(tools),
                "--strict-mcp-config",
                "--no-session-persistence",
            ]
            if tools:
                cmd += ["--allowedTools", *tools]
            t0 = time.monotonic()
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                      cwd=tmp, env=env, timeout=timeout_s or settings.claude_timeout_s)
            except subprocess.TimeoutExpired as exc:
                last_err = ClaudeError(f"timeout após {exc.timeout}s")
                _record(purpose, model, False, int((time.monotonic() - t0) * 1000), str(last_err))
                continue
            ms = int((time.monotonic() - t0) * 1000)

        raw = proc.stdout.strip()
        try:
            envelope = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            envelope = {"result": raw, "is_error": proc.returncode != 0}

        if envelope.get("api_error") == "no_credential" or "Not logged in" in str(envelope.get("result", "")):
            _record(purpose, model, False, ms, "not_logged_in")
            raise NotLoggedIn("Claude Code CLI não está logado. Rode `claude` no terminal e faça /login com a conta Max.")

        if envelope.get("is_error") or proc.returncode != 0:
            msg = str(envelope.get("result") or proc.stderr or "erro desconhecido")[:500]
            last_err = ClaudeError(f"{purpose}: {msg}")
            _record(purpose, model, False, ms, msg)
            if "usage limit" in msg.lower() or "rate limit" in msg.lower():
                raise last_err  # limite da assinatura: não adianta repetir agora
            continue

        payload = envelope.get("structured_output")
        try:
            if payload is None:
                payload = _extract_json(str(envelope.get("result", "")))
            obj = output.model_validate(payload)
        except (ValidationError, json.JSONDecodeError, ValueError) as exc:
            last_err = ClaudeError(f"{purpose}: saída inválida: {str(exc)[:400]}")
            _dump_failure(purpose, raw)
            _record(purpose, model, False, ms, str(last_err))
            continue
        _record(purpose, model, True, ms, None)
        log.info("claude %s ok em %.1fs", purpose, ms / 1000)
        return obj
    raise last_err or ClaudeError(f"{purpose}: falhou")


def check_login() -> tuple[bool, str]:
    """Faz uma chamada mínima para confirmar que o CLI está logado."""

    class Ping(BaseModel):
        ok: bool

    try:
        run_structured(purpose="ping", system="Responda apenas no formato pedido.", prompt="Retorne ok=true.",
                       output=Ping, model="haiku", timeout_s=120, retries=0)
        return True, "ok"
    except NotLoggedIn as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
