"""Grade diária e especificação de cada formato (fonte: docs/01-brand-bible.md e docs/02-arquitetura.md)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SlotSpec:
    slot: str
    key: str                 # identificador do formato editorial
    kind: str                # reel | carousel
    label: str
    pillars: tuple[str, ...]  # pilares aceitos (ordem = preferência)
    seconds: tuple[int, int] = (0, 0)
    slides: tuple[int, int] = (0, 0)
    goal: str = ""
    brief: str = ""


GRADE: tuple[SlotSpec, ...] = (
    SlotSpec("08:30", "reel_radar", "reel", "Reel 1 · Radar Quente", ("ia", "cripto", "hardware"), seconds=(30, 45),
             goal="alcance e retenção",
             brief="A notícia mais quente das últimas 24 h, explicada com clareza: o que aconteceu, o número que importa, "
                   "o impacto real para quem assiste."),
    SlotSpec("12:00", "carousel_deepdive", "carousel", "Post 1 · Carrossel Deep Dive", ("ia", "hardware", "games", "fronteira", "cripto"),
             slides=(6, 8), goal="SALVAMENTOS",
             brief="Explicação técnica visual: comparativo, guia prático, arquitetura ou X vs Y. Cada slide entrega uma "
                   "ideia. Pelo menos 1 slide de tabela ou barras com dados das afirmações confirmadas."),
    SlotSpec("15:30", "reel_hardware_games", "reel", "Reel 2 · Hardware / Games + IA", ("hardware", "games"), seconds=(35, 50),
             goal="retenção e compartilhamento",
             brief="Curiosidade técnica de hardware ou de IA em games: specs, VRAM, desempenho, o que muda na prática."),
    SlotSpec("18:30", "post_viral", "carousel", "Post 2 · Dado / Curiosidade Viral", ("ia", "hardware", "games", "cripto", "fronteira"),
             slides=(1, 5), goal="COMPARTILHAMENTOS",
             brief="Um dado surpreendente, enorme na tela, com uma frase de contexto e a fonte. Infográfico limpo."),
    SlotSpec("21:00", "reel_tendencia", "reel", "Reel 3 · Tendência / Bastidor / Provocação", ("ia", "fronteira", "cripto", "hardware", "games"),
             seconds=(45, 60), goal="COMENTÁRIOS e debate",
             brief="Análise afiada: o que essa notícia revela sobre a direção da tecnologia. Termina com uma pergunta "
                   "técnica que divide opiniões de forma honesta."),
)

WPM_MIN, WPM_MAX = 155, 170
