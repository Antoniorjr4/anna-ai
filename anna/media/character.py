"""ΛNNA, a personagem dos reels de estilo "anna": seis poses recortadas (assets/anna/*.png) animadas no próprio card.

Ela não fala (quem conta é a narração): entra andando, troca de pose conforme o trecho, respira e, na cena "keys",
anda por cima de um teclado gigante acendendo cada tecla do atalho enquanto a combinação se monta no alto da tela.
As posições do teclado só existem no navegador, então a caminhada da cena "keys" é montada em JS (reel_card.html.j2);
aqui ficam as poses, a linha do tempo dos outros trechos e o tempo de cada tecla."""
from __future__ import annotations

import base64
import re
from functools import lru_cache
from pathlib import Path

from ..textutil import fold

ASSETS = Path(__file__).parent / "assets" / "anna"
POSES = ("apontando", "pensando", "surpresa", "comemorando", "acenando", "andando")
HOME_X = 300       # centro dos pés (px) nos trechos comuns
FOOT_Y = 1900      # linha dos pés nos trechos comuns (as pernas podem ficar sob a interface do Instagram)
HEIGHT = 700       # altura da personagem em pé, em px, nos trechos comuns
CAPTION_POS = (540, 1150)       # legenda entre o conteúdo e a personagem
CAPTION_POS_KEYS = (540, 770)   # na cena do teclado a legenda sobe

KB_ROWS = (
    ("`", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "=", ("Backspace", 2.0)),
    (("Tab", 1.5), "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "[", "]", ("\\", 1.5)),
    (("Caps", 1.8), "A", "S", "D", "F", "G", "H", "J", "K", "L", "Ç", "~", ("Enter", 2.2)),
    (("Shift", 2.4), "Z", "X", "C", "V", "B", "N", "M", ",", ".", ";", ("Shift", 2.6)),
    (("Ctrl", 1.5), ("Win", 1.3), ("Alt", 1.3), ("Espaço", 6.4), ("Alt Gr", 1.5), ("Fn", 1.2), ("Ctrl", 1.5)),
)
F_ROW = (("Esc", 1.3), "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12", ("Del", 1.3))
ALIASES = {"windows": "Win", "win": "Win", "tecla windows": "Win", "control": "Ctrl", "ctrl": "Ctrl", "controle": "Ctrl",
           "shift": "Shift", "alt": "Alt", "space": "Espaço", "espaco": "Espaço", "barra de espaco": "Espaço",
           "enter": "Enter", "return": "Enter", "esc": "Esc", "escape": "Esc", "tab": "Tab", "delete": "Del", "del": "Del",
           "backspace": "Backspace", "fn": "Fn", "capslock": "Caps", "caps lock": "Caps", "altgr": "Alt Gr"}
SPOKEN_KEY = {"Win": ("windows", "win"), "Ctrl": ("control", "ctrl", "controle"), "Espaço": ("espaço", "espaco", "space"),
              "Del": ("delete", "del")}


@lru_cache(maxsize=None)
def pose_uri(name: str) -> str:
    return "data:image/png;base64," + base64.b64encode((ASSETS / f"{name}.png").read_bytes()).decode()


def available() -> bool:
    return all((ASSETS / f"{p}.png").exists() for p in POSES)


def key_label(raw: str) -> str:
    k = fold(raw.strip()).strip("+ ")
    if k in ALIASES:
        return ALIASES[k]
    return raw.strip().upper() if len(raw.strip()) <= 3 else raw.strip().title()


def parse_keys(data: list[str]) -> list[str]:
    """['Win', 'Ctrl', 'Shift', 'B'] ou ['Win+Ctrl+Shift+B'] → rótulos de tecla."""
    out: list[str] = []
    for item in data:
        for part in re.split(r"\s*\+\s*", item):
            if part.strip():
                out.append(key_label(part))
    return out[:6]


def keyboard(keys: list[str]) -> list[list[dict]]:
    """Linhas do teclado; a 1ª ocorrência de cada tecla pedida recebe o índice dela na combinação."""
    rows = ([F_ROW] if any(re.fullmatch(r"F\d{1,2}|Esc|Del", k) for k in keys) else []) + list(KB_ROWS)
    want = {k: i for i, k in reversed(list(enumerate(keys)))}
    out = []
    for row in rows:
        line = []
        for k in row:
            label, w = (k, 1.0) if isinstance(k, str) else k
            idx = want.pop(label, None)
            line.append({"label": label, "w": w, "i": idx})
        out.append(line)
    return out


def key_times(keys: list[str], words, dur: float) -> list[float]:
    """Quando cada tecla é dita na narração; sem achar, espalha pelo trecho, sempre em ordem."""
    lo, hi = 0.35, max(0.6, dur - 1.0)
    spread = [lo + (hi - lo) * i / max(1, len(keys) - 1) for i in range(len(keys))] if len(keys) > 1 else [lo + 0.4]
    times, wi = [], 0
    for i, k in enumerate(keys):
        names = SPOKEN_KEY.get(k, (fold(k),))
        t = None
        for j in range(wi, len(words)):
            if fold(words[j].text).strip(".,;:!?") in names:
                t, wi = max(0.25, words[j].start - 0.05), j + 1
                break
        times.append(t if t is not None else spread[i])
    for i in range(1, len(times)):
        times[i] = max(times[i], times[i - 1] + 0.45)
    return [round(min(t, dur - 0.3), 2) for t in times]


def default_pose(mode: str, kind: str, k: int, last: bool) -> str:
    if mode == "hook":
        return "surpresa"
    if mode == "closing":
        return "pensando"
    if mode == "outro":
        return "acenando"
    if last:
        return "comemorando"
    if kind in ("data_card", "chart_bars", "source_capture"):
        return "apontando"
    if kind == "quote_card":
        return "pensando"
    return ("apontando", "surpresa", "pensando")[k % 3]


def timeline(pose: str, dur: float, enter: bool) -> dict:
    """Trechos comuns: entra andando (só no gancho) e fica na pose do trecho, no canto de baixo."""
    segs = []
    t0 = 0.0
    if enter:
        segs.append({"t0": 0.0, "t1": 0.75, "pose": "andando", "x0": -420, "x1": HOME_X, "f0": FOOT_Y, "f1": FOOT_Y, "walk": True})
        t0 = 0.75
    segs.append({"t0": t0, "t1": dur, "pose": pose, "x0": HOME_X, "x1": HOME_X, "f0": FOOT_Y, "f1": FOOT_Y, "walk": False})
    return {"segs": segs, "dur": dur, "h": HEIGHT, "foot": FOOT_Y}


def poses_for(names) -> dict[str, str]:
    return {n: pose_uri(n) for n in dict.fromkeys(names)}
