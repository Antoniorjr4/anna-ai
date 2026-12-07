"""Renderização HTML → imagem com Playwright (Chromium headless) e templates Jinja2."""
from __future__ import annotations

import html
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup
from playwright.sync_api import Page, sync_playwright

from .fonts import font_face_css

TEMPLATES = Path(__file__).parent / "templates"


def _hl(text: str, word: str) -> Markup:
    """Escapa o texto e pinta de laranja a primeira ocorrência da palavra de destaque."""
    safe = html.escape(text or "")
    if word:
        pat = re.compile(r"(?<![\wÀ-ÿ])(" + re.escape(html.escape(word)) + r")(?![\wÀ-ÿ])", re.I)
        safe = pat.sub(r'<span class="hl">\1</span>', safe, count=1)
    return Markup(safe)


def _num(v: float) -> str:
    s = f"{v:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")  # padrão brasileiro


env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True, trim_blocks=True, lstrip_blocks=True)
env.filters["hl"] = _hl
env.filters["num"] = _num


def lambda_svg(w: int, mono: str | None = None, strokes: tuple[str, ...] | None = None) -> Markup:
    ctx = {"w": w, "mono": mono}
    if strokes is not None:
        ctx["strokes"] = strokes
    return Markup(env.get_template("lambda.svg.j2").render(**ctx))


def base_context() -> dict:
    return {"font_css": Markup(font_face_css()), "base_css": Markup((TEMPLATES / "base.css").read_text(encoding="utf-8")),
            "lam_mono40": lambda_svg(48, mono="#ECEBE7"), "lam_color64": lambda_svg(72)}


@contextmanager
def browser_page(width: int, height: int) -> Iterator[Page]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        try:
            yield page
        finally:
            browser.close()


def render_html(page: Page, html_doc: str, png: Path, jpg: Path | None = None) -> None:
    page.set_content(html_doc, wait_until="load")
    page.wait_for_function("document.body.dataset.ready === '1'", timeout=10_000)
    page.evaluate("document.fonts.ready")
    png.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(png), type="png")
    if jpg:
        page.screenshot(path=str(jpg), type="jpeg", quality=95)
