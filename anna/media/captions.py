"""Legendas ASS palavra a palavra: palavra ativa em laranja (signal), demais em paper, dentro da caixa segura."""
from __future__ import annotations

import re
from pathlib import Path

from .tts import Word

# Cores ASS são &HAABBGGRR
PAPER = "&H00E7EBEC"
SIGNAL = "&H00005AFF"
MAX_PER_LINE = 3
MAX_LINES = 2
POS = (540, 1220)  # centro da caixa 90–930 × 1080–1360

HEADER = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Sora ExtraBold,68,{PAPER},{PAPER},&H00000000,&H78000000,0,0,0,0,100,100,0,0,1,0,3,5,90,150,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(text: str) -> str:
    text = re.sub(r"[.,;:…]+$", "", text)  # pontuação só serve para agrupar; na tela fica limpo
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def group_words(words: list[Word]) -> list[list[Word]]:
    """Blocos de até 6 palavras (2 linhas × 3), quebrando em pontuação forte e em pausas > 0,35 s."""
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        pause = nxt is not None and nxt.start - w.end > 0.35
        if len(cur) >= MAX_PER_LINE * MAX_LINES or re.search(r"[.!?:;]$", w.text) or pause or nxt is None:
            groups.append(cur)
            cur = []
    return groups


def build_ass(words: list[Word], dest: Path, pos_at=None) -> Path:
    """Gera um evento por palavra: o bloco inteiro na tela, com a palavra falada em destaque."""
    lines = [HEADER]
    groups = group_words(words)
    for n, group in enumerate(groups):
        # a sobra de 0,12 s no fim do bloco nunca invade o bloco seguinte (apareciam um em cima do outro)
        limit = groups[n + 1][0].start if n + 1 < len(groups) else float("inf")
        rows = [group[i:i + MAX_PER_LINE] for i in range(0, len(group), MAX_PER_LINE)]
        for gi, w in enumerate(group):
            start = w.start
            end = group[gi + 1].start if gi + 1 < len(group) else min(w.end + 0.12, limit)
            parts = []
            for row in rows:
                parts.append(" ".join(
                    (f"{{\\c{SIGNAL}}}{_esc(x.text)}{{\\c{PAPER}}}" if x is w else _esc(x.text)) for x in row))
            x, y = pos_at(group[0].start) if pos_at else POS  # o bloco inteiro fica no lugar de onde começou
            text = f"{{\\pos({x},{y})}}" + "\\N".join(parts)
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{text}")
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest
