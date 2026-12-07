"""Configuração central. Lê o .env da raiz e expõe caminhos e parâmetros."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _use_os_trust_store() -> None:
    """Usa os certificados do sistema operacional (Windows/macOS/Linux).

    Necessário quando antivírus/proxy corporativo inspeciona HTTPS com CA própria
    (ex.: Avast Web Shield). A verificação TLS continua ativa.
    """
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # pragma: no cover - truststore é opcional no Linux
        pass


_use_os_trust_store()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Settings:
    root: Path = ROOT
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo(_env("TZ", "America/Sao_Paulo") or "America/Sao_Paulo"))
    db_path: Path = field(default_factory=lambda: ROOT / (_env("ANNA_DB", "data/anna.db") or "data/anna.db"))
    output_dir: Path = ROOT / "output"
    cache_dir: Path = ROOT / "data" / "cache"
    sources_file: Path = ROOT / "anna" / "radar" / "sources.yaml"
    handle: str = field(default_factory=lambda: _env("IG_HANDLE", "anna.ai.tech"))

    # Claude Code CLI (assinatura) — nunca API paga
    claude_bin: str = field(default_factory=lambda: _env("ANNA_CLAUDE_BIN"))
    claude_model: str = field(default_factory=lambda: _env("ANNA_CLAUDE_MODEL", "opus"))
    claude_timeout_s: int = field(default_factory=lambda: int(_env("ANNA_CLAUDE_TIMEOUT", "420") or 420))

    # Radar
    lookback_hours: int = field(default_factory=lambda: int(_env("ANNA_LOOKBACK_HOURS", "48") or 48))
    http_timeout_s: float = 20.0
    user_agent: str = "Mozilla/5.0 (compatible; ANNA-Radar/0.2; RSS reader)"

    # Fact-check
    min_independent_sources: int = 2
    max_factchecks_per_batch: int = field(default_factory=lambda: int(_env("ANNA_MAX_FACTCHECKS", "12") or 12))
    reserves: int = 2

    def resolve_claude_bin(self) -> str:
        """Encontra o executável do Claude Code. Ordem: ANNA_CLAUDE_BIN → PATH."""
        if self.claude_bin:
            if Path(self.claude_bin).exists() or shutil.which(self.claude_bin):
                return self.claude_bin
            raise FileNotFoundError(f"ANNA_CLAUDE_BIN aponta para algo inexistente: {self.claude_bin}")
        found = shutil.which("claude")
        if found:
            return found
        raise FileNotFoundError(
            "Claude Code CLI não encontrado. Instale (scripts/setup_windows.ps1 ou scripts/setup_linux.sh), "
            "rode `claude` uma vez e faça /login com a conta Max."
        )


settings = Settings()


def find_tool(name: str) -> str:
    """Localiza ffmpeg/ffprobe: ANNA_<NOME> → PATH → instalação do winget (o PATH pode não ter sido recarregado)."""
    env = _env(f"ANNA_{name.upper()}")
    if env:
        return env
    found = shutil.which(name)
    if found:
        return found
    pkgs = Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for exe in sorted(pkgs.glob(f"Gyan.FFmpeg*/*/bin/{name}.exe"), reverse=True):
        return str(exe)
    raise FileNotFoundError(f"{name} não encontrado. Rode scripts/setup_windows.ps1 (ou apt install ffmpeg).")
