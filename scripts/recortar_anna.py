"""Recorta o fundo branco das poses da personagem ΛNNA (uso único; as PNGs ficam em anna/media/assets/anna/).

Uso: python scripts/recortar_anna.py <pasta_com_as_imagens> 4=surpresa 5=acenando ...
O fundo é o branco ligado à borda (flood fill), então o branco de dentro (olhos, solas, logo) fica."""
import sys
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "anna" / "media" / "assets" / "anna"


def enclosed_holes(cand: np.ndarray, white: np.ndarray, sat: np.ndarray, min_area: int = 3000) -> np.ndarray:
    """Fundo preso entre braço e cabelo (não encosta na borda): mancha branca, lisa e grande. O Λ da jaqueta e os
    reflexos do cabelo são menores (até ~1.700 px) e ficam."""
    cand = cand & (sat < 14)
    h, w = cand.shape
    seen = np.zeros_like(cand)
    holes = np.zeros_like(cand)
    for y, x in zip(*np.where(cand)):
        if seen[y, x]:
            continue
        q, pts = deque([(y, x)]), []
        seen[y, x] = True
        while q:
            cy, cx = q.popleft()
            pts.append((cy, cx))
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < h and 0 <= nx < w and cand[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        if len(pts) >= min_area:
            ys, xs = np.array(pts).T
            if white[ys, xs].mean() >= 250:
                holes[ys, xs] = True
    return holes


def cut(src: Path, dest: Path) -> None:
    im = Image.open(src).convert("RGB")
    a = np.asarray(im).astype(np.float32)
    white = a.min(axis=2)
    mask = Image.fromarray(np.where(white > 228, 255, 0).astype(np.uint8)).copy()  # cópia gravável (floodfill)
    w, h = mask.size
    for x in range(0, w, 4):
        for y in (0, h - 1):
            if mask.getpixel((x, y)) == 255:
                ImageDraw.floodfill(mask, (x, y), 128)
    for y in range(0, h, 4):
        for x in (0, w - 1):
            if mask.getpixel((x, y)) == 255:
                ImageDraw.floodfill(mask, (x, y), 128)
    bg = np.asarray(mask) == 128
    bg |= enclosed_holes(np.asarray(mask) == 255, white, a.max(axis=2) - white)
    near = np.asarray(Image.fromarray((bg * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5))) > 0
    alpha = np.where(bg, 0.0, 1.0)
    fringe = near & ~bg  # borda: transparência proporcional ao quanto o pixel é branco, e tira o branco da cor
    soft = np.clip((255 - white) / 70.0, 0, 1)
    alpha = np.where(fringe, soft, alpha)
    rgb = a.copy()
    am = np.maximum(alpha, 1e-3)[..., None]
    rgb = np.where(fringe[..., None], np.clip((a - (1 - am) * 255) / am, 0, 255), a)
    out = np.dstack([rgb, alpha * 255]).astype(np.uint8)
    img = Image.fromarray(out, "RGBA")
    img = img.crop(img.getbbox())
    if img.height > 1400:
        img = img.resize((round(img.width * 1400 / img.height), 1400), Image.LANCZOS)
    img.save(dest, optimize=True)
    print(dest.name, img.size)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    folder = Path(sys.argv[1])
    for arg in sys.argv[2:]:
        num, name = arg.split("=")
        cut(next(folder.glob(f"{num}.*")), OUT / f"{name}.png")
