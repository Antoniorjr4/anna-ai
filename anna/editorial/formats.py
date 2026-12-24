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
    kinds: tuple[str, ...] = ()  # trilha curiosidade: tipos de tema preferidos (dica | construiu | curiosidade)
    teaser: bool = False     # termina anunciando a história da noite seguinte (já escolhida e checada)
    style: str = ""          # "anna": a personagem ΛNNA atua no vídeo (media/character.py)


# Grade desde 22/12/2026 (plano pedido pelo dono): 3 reels fora do "lançamento puro", que rendia 3 a 9 visualizações.
# Manhã = utilidade, meio-dia = curiosidade com número (o motor de alcance), noite = história com gancho de continuação.
GRADE: tuple[SlotSpec, ...] = (
    SlotSpec("08:30", "reel_dica", "reel", "Reel · Utilidade do dia", ("ia", "hardware", "games", "fronteira", "cripto"),
             seconds=(35, 50), goal="SALVAMENTOS e comentários", track="curiosidade", kinds=("dica",), style="anna",
             promise="Segue a ΛNNA.ai: todo dia um vídeo assim, IA explicada em 1 minuto.",
             brief="Utilidade: o que a pessoa ganha HOJE. NÃO é notícia.\n"
                   "- Abra, nas primeiras palavras, com o benefício concreto: tempo poupado, dinheiro, problema resolvido.\n"
                   "- Depois o passo a passo, um passo por trecho, com os nomes exatos de menu, atalho ou comando que "
                   "estão nas afirmações confirmadas.\n"
                   "- Se houver prazo ou condição (até quando vale, em qual versão ou plano), diga.\n"
                   "- Diga quando NÃO vale a pena.\n"
                   "- A personagem ΛNNA atua no vídeo (sem falar: a narração conta). Escolha a pose de cada trecho: "
                   "apontando (mostra um dado ou passo), surpresa (número ou efeito inesperado), pensando (limite, "
                   "cuidado, quando não vale) e comemorando (o resultado, no último trecho).\n"
                   "- Se a dica tem atalho de teclado, UM trecho usa visual.kind='keys' com as teclas em visual.data, "
                   "uma por item e na ordem (Win, Ctrl, Shift, B), e a narração desse trecho diz as teclas: a ΛNNA "
                   "anda por um teclado gigante acendendo cada uma."),
    SlotSpec("12:00", "reel_curiosidade", "reel", "Reel · Curiosidade com número", ("games", "hardware", "ia", "fronteira", "cripto"),
             seconds=(35, 50), goal="ALCANCE e compartilhamentos", track="curiosidade", kinds=("construiu", "curiosidade"),
             promise="Segue a ΛNNA.ai: todo dia um vídeo assim, IA explicada em 1 minuto.",
             brief="NÃO é notícia: não abra com 'anunciou' ou 'lançou'. É o formato que mais rende na conta: game "
                   "conhecido, hardware ou feito absurdo + número.\n"
                   "- Gancho: o feito e o número mais absurdo juntos (\"Doom rodando num alicate com 32 KB de RAM\").\n"
                   "- Depois: quem fez, com o quê, quanto tempo, como funciona por dentro em linguagem simples.\n"
                   "- Se o fato não é recente, diga quando aconteceu."),
    SlotSpec("15:30", "carousel_deepdive", "carousel", "Post 1 · Carrossel Deep Dive", ("ia", "hardware", "games", "fronteira", "cripto"),
             slides=(6, 8), goal="SALVAMENTOS",
             brief="Explicação técnica visual: comparativo, guia prático, arquitetura ou X vs Y. Cada slide entrega uma "
                   "ideia. Pelo menos 1 slide de tabela ou barras com dados das afirmações confirmadas."),
    SlotSpec("18:30", "post_viral", "carousel", "Post 2 · Dado / Curiosidade Viral", ("ia", "hardware", "games", "cripto", "fronteira"),
             slides=(1, 5), goal="COMPARTILHAMENTOS",
             brief="Um dado surpreendente, enorme na tela, com uma frase de contexto e a fonte. Infográfico limpo."),
    SlotSpec("21:00", "reel_historia", "reel", "Reel · História da noite", ("ia", "games", "hardware", "fronteira", "cripto"),
             seconds=(45, 60), goal="RETENÇÃO e SEGUIDORES", track="curiosidade", kinds=("construiu", "curiosidade"),
             teaser=True, promise="Segue a ΛNNA.ai: toda noite um vídeo assim, IA explicada em 1 minuto.",
             brief="O reel principal do dia, contado como história. NÃO é notícia.\n"
                   "- Gancho nos 2 primeiros segundos: o resultado mais improvável, com o número.\n"
                   "- Arco: o resultado → quem fez → como fez → o tropeço ou o limite → a virada ou a lição.\n"
                   "- Se o fato não é recente, diga quando aconteceu."),
)

# Fora da grade: reel de notícia, usado quando falta tema checado num slot de curiosidade, e formatos antigos (peças
# já registradas com eles ainda podem ser refeitas).
NEWS_REEL = SlotSpec("12:00", "reel_tendencia", "reel", "Reel · Notícia do dia", ("ia", "fronteira", "cripto", "hardware", "games"),
                     seconds=(45, 60), goal="COMENTÁRIOS e debate", promise="Segue a ΛNNA.ai: todo dia um vídeo assim, IA explicada em 1 minuto.",
                     brief="Análise afiada: o que essa notícia revela sobre a direção da tecnologia. Abra pelo número, "
                           "pelo dinheiro ou pelo efeito concreto, nunca por 'a empresa anunciou'.")
LEGACY = (
    NEWS_REEL,
    SlotSpec("08:30", "reel_radar", "reel", "Reel 1 · Radar Quente", ("ia", "cripto", "hardware"), seconds=(30, 45),
             goal="alcance e retenção", promise="Segue a ΛNNA.ai: todo dia um vídeo assim, IA explicada em 1 minuto.",
             brief="A notícia mais quente das últimas 24 h: o que aconteceu, o número que importa, o impacto real."),
)
ALL_SPECS: tuple[SlotSpec, ...] = GRADE + LEGACY


def spec_for(key: str) -> SlotSpec | None:
    return next((s for s in ALL_SPECS if s.key == key), None)


WPM_MIN, WPM_MAX = 155, 170
