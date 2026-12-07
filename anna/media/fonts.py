"""Baixa as fontes da marca (Google Fonts, licença OFL) como TTF estáticos por peso, para render offline e libass."""
from __future__ import annotations

import re

import httpx

from ..config import settings

FONTS_DIR = settings.root / "brand" / "fonts"
FAMILIES = {"Sora": (600, 700, 800), "Inter": (400, 500, 600), "JetBrains Mono": (400, 600)}
# Com um User-Agent de linha de comando a API CSS do Google devolve TTF completo (sem subconjuntos).
_UA = "Wget/1.21"


def font_path(family: str, weight: int):
    return FONTS_DIR / f"{family.replace(' ', '')}-{weight}.ttf"


def ensure_fonts() -> dict[str, str]:
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    out = {}
    with httpx.Client(timeout=30, headers={"User-Agent": _UA}, follow_redirects=True) as client:
        for family, weights in FAMILIES.items():
            for w in weights:
                dest = font_path(family, w)
                if not dest.exists():
                    css = client.get("https://fonts.googleapis.com/css2",
                                     params={"family": f"{family}:wght@{w}"}).text
                    url = re.search(r"url\((https://[^)]+\.ttf)\)", css)
                    if not url:
                        raise RuntimeError(f"TTF não encontrado para {family} {w}")
                    dest.write_bytes(client.get(url.group(1)).content)
                out[f"{family}-{w}"] = str(dest)
    return out


def caption_fonts_dir():
    """Pasta só com Sora 800 — o libass escolhe por família, então isolamos o peso das legendas."""
    d = FONTS_DIR / "captions"
    d.mkdir(parents=True, exist_ok=True)
    target = d / "Sora-800.ttf"
    if not target.exists():
        target.write_bytes(font_path("Sora", 800).read_bytes())
    return d


_CSS_CACHE: str | None = None


def font_face_css() -> str:
    """@font-face com as fontes embutidas em base64 (render determinístico, sem rede, sem bloqueio de file://)."""
    global _CSS_CACHE
    if _CSS_CACHE is None:
        import base64

        ensure_fonts()
        rules = []
        for family, weights in FAMILIES.items():
            for w in weights:
                b64 = base64.b64encode(font_path(family, w).read_bytes()).decode()
                rules.append(f"@font-face{{font-family:'{family}';font-weight:{w};font-style:normal;"
                             f"src:url(data:font/ttf;base64,{b64}) format('truetype');}}")
        _CSS_CACHE = "\n".join(rules)
    return _CSS_CACHE
