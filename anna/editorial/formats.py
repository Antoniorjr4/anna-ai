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
    # Motivo para seguir: falado no fim do reel, escrito na tela final e na legenda. Quase todo mundo que vê os reels
    # não segue a conta (98,8% em dez/2026). Desde 20/12/2026 é pedido direto + o que a pessoa ganha (teste de 4 vídeos,
    # medido em flow.cta_test_report); o slogan anterior era "Toda noite tem uma história assim aqui na ΛNNA."
    promise: str = ""
    track: str = "noticia"   # noticia = radar das últimas 48 h | curiosidade = busca própria (radar/curiosities.py)


GRADE: tuple[SlotSpec, ...] = (
    SlotSpec("08:30", "reel_radar", "reel", "Reel 1 · Radar Quente", ("ia", "cripto", "hardware"), seconds=(30, 45),
             goal="alcance e retenção", promise="Segue a ΛNNA.ai: todo dia um vídeo assim, IA explicada em 1 minuto.",
             brief="A notícia mais quente das últimas 24 h, explicada com clareza: o que aconteceu, o número que importa, "
                   "o impacto real para quem assiste."),
    SlotSpec("12:00", "reel_tendencia", "reel", "Reel · Notícia do dia", ("ia", "fronteira", "cripto", "hardware", "games"),
             seconds=(45, 60), goal="COMENTÁRIOS e debate", promise="Segue a ΛNNA.ai: todo dia um vídeo assim, IA explicada em 1 minuto.",
             brief="Análise afiada: o que essa notícia revela sobre a direção da tecnologia. Termina com uma pergunta "
                   "técnica que divide opiniões de forma honesta."),
    SlotSpec("15:30", "carousel_deepdive", "carousel", "Post 1 · Carrossel Deep Dive", ("ia", "hardware", "games", "fronteira", "cripto"),
             slides=(6, 8), goal="SALVAMENTOS",
             brief="Explicação técnica visual: comparativo, guia prático, arquitetura ou X vs Y. Cada slide entrega uma "
                   "ideia. Pelo menos 1 slide de tabela ou barras com dados das afirmações confirmadas."),
    SlotSpec("18:30", "post_viral", "carousel", "Post 2 · Dado / Curiosidade Viral", ("ia", "hardware", "games", "cripto", "fronteira"),
             slides=(1, 5), goal="COMPARTILHAMENTOS",
             brief="Um dado surpreendente, enorme na tela, com uma frase de contexto e a fonte. Infográfico limpo."),
    SlotSpec("21:00", "reel_curiosidade", "reel", "Reel · Curiosidade / Dica", ("ia", "hardware", "games", "fronteira", "cripto"),
             seconds=(35, 50), goal="SALVAMENTOS e compartilhamentos", track="curiosidade",
             promise="Segue a ΛNNA.ai: toda noite um vídeo assim, IA explicada em 1 minuto.",
             brief="NÃO é notícia: não abra com 'anunciou' ou 'lançou' nem trate o tema como novidade do dia. Conte como "
                   "história ou ensine como dica.\n"
                   "- História de quem construiu algo: abra com o resultado impressionante; depois quem fez, com que "
                   "ferramenta, em quanto tempo, como foi o processo e qual foi o limite ou o tropeço.\n"
                   "- Dica: abra com o problema que ela resolve; depois o passo a passo, um passo por trecho, e quando "
                   "NÃO vale a pena.\n"
                   "- Curiosidade: abra com o fato improvável; depois a explicação técnica em linguagem simples.\n"
                   "- Se o fato não é recente, diga quando aconteceu. Feche com algo que a pessoa possa testar ou "
                   "guardar, ou com uma pergunta real."),
)

WPM_MIN, WPM_MAX = 155, 170
