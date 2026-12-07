"""Carrossel/Post 1080×1350: um PNG master + um JPEG q95 (formato exigido pela Graph API) por slide."""
from __future__ import annotations

from pathlib import Path

from .render import base_context, browser_page, env, render_html

PILLAR_TAGS = {"ia": "IA", "hardware": "HARDWARE", "games": "GAMES + IA", "cripto": "CRIPTO", "fronteira": "FRONTEIRA"}


def render_carousel(piece: dict, out_dir: Path, handle: str) -> list[Path]:
    script = piece["script"]
    slides = script["slides"]
    tpl = env.get_template("slide.html.j2")
    ctx = base_context()
    fc = piece["factcheck"]
    day = fc["checked_at"].split(" ")[0][:5]  # DD/MM
    footer = "FONTE: " + " · ".join(fc["confirmed_domains"][:3]) + f" · {day}"
    out_dir.mkdir(parents=True, exist_ok=True)
    jpgs: list[Path] = []
    with browser_page(1080, 1350) as page:
        for i, s in enumerate(slides, 1):
            html_doc = tpl.render(**ctx, s=s, index=i, total=len(slides), tag=PILLAR_TAGS.get(piece["pillar"], ""),
                                  footer=footer, handle=handle, content_top=360)
            png, jpg = out_dir / f"slide_{i:02d}.png", out_dir / f"slide_{i:02d}.jpg"
            render_html(page, html_doc, png, jpg)
            jpgs.append(jpg)
    return jpgs
