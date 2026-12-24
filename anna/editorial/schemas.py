"""Contratos de saída do Motor Editorial (validados por Pydantic e enviados como JSON Schema ao Claude)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Pillar = Literal["ia", "hardware", "games", "cripto", "fronteira"]
VisualKind = Literal["typographic", "headline_card", "data_card", "chart_bars", "quote_card", "source_capture", "broll", "keys"]


class Caption(BaseModel):
    first_line: str = Field(description="Primeira linha da legenda (≤ 125 caracteres): fato + palavra-chave de busca")
    body: str = Field(description="2 a 4 parágrafos curtos separados por linha em branco: contexto e por que importa")
    cta: str = Field(description="Pergunta que se responde SEM PENSAR: sim ou não, ou escolha entre duas opções "
                     "(\"Você esperaria horas, sim ou não?\", \"Doom ou GoldenEye?\"). Nunca pede opinião técnica")
    hashtags: list[str] = Field(description="3 a 5 hashtags de nicho, cada uma começando com #")


class Cover(BaseModel):
    title: str = Field(description="Título da capa, ≤ 48 caracteres")
    highlight_word: str = Field(description="Exatamente UMA palavra do título que vai em laranja")


class Visual(BaseModel):
    kind: VisualKind
    description: str = Field(description="Instrução objetiva para o renderizador")
    query: str = Field(description="Para broll: termo de busca em inglês no Pexels/Pixabay; para os outros: string vazia")
    data: list[str] = Field(description="Para data_card/chart_bars: linhas 'rótulo: valor unidade'; para keys: as "
                            "teclas do atalho em ordem, uma por item (ex.: Win, Ctrl, Shift, B); senão lista vazia")


class Beat(BaseModel):
    narration: str = Field(description="Texto falado neste trecho (frases de até 14 palavras)")
    on_screen: str = Field(description="Texto curto na tela (≤ 6 palavras) ou string vazia")
    visual: Visual
    seconds: float = Field(description="Duração do trecho em segundos")
    pose: str = Field(default="", description="Só no formato com a personagem ΛNNA: apontando | pensando | surpresa | "
                                              "comemorando; senão string vazia")


class Hook(BaseModel):
    spoken: str = Field(description="Gancho falado nos 0–2 s: tensão, número ou quebra de expectativa; ≤ 12 palavras")
    on_screen: str = Field(description="Gancho na tela, ≤ 7 palavras")


class ReelScript(BaseModel):
    format: Literal["reel"]
    title_internal: str = Field(description="Título interno para o painel de revisão")
    hook: Hook
    beats: list[Beat] = Field(description="4 a 8 trechos após o gancho")
    closing_line: str = Field(description="Última frase falada: pergunta técnica real ou consequência prática")
    target_seconds: int
    lower_third: str = Field(description="Texto de fonte na tela: 'FONTE: dominio1 · dominio2'")
    claims_used: list[str] = Field(description="IDs das afirmações confirmadas usadas (ex.: ['C1','C3'])")
    caption: Caption
    cover: Cover
    next_teaser: str = Field(default="", description="Só quando o pedido trouxer PRÓXIMA HISTÓRIA: 1 frase curta (até 14 palavras) "
                                         "que dá vontade de ver a história de amanhã sem contar o final; senão string vazia")


class TableData(BaseModel):
    headers: list[str]
    rows: list[list[str]]
    highlight_row: int = Field(description="Índice (0-based) da linha em destaque, ou -1")


class Bar(BaseModel):
    label: str
    value: float
    unit: str
    role: Literal["signal", "cobalt"] = Field(description="signal = protagonista/novo · cobalt = referência/antigo")


class Slide(BaseModel):
    type: Literal["cover", "text", "table", "bars", "big_number", "quote", "summary"]
    title: str = Field(description="Capa ≤ 48 caracteres · demais ≤ 60 caracteres")
    highlight_word: str = Field(description="Uma palavra do título em laranja, ou string vazia")
    body: str = Field(description="≤ 220 caracteres, ou string vazia")
    big_number: str = Field(description="Para big_number: ≤ 6 caracteres (ex.: '24 GB'); senão string vazia")
    table: TableData | None = None
    bars: list[Bar] | None = None
    quote_author: str = Field(description="Para quote: autor/organização; senão string vazia")


class CarouselScript(BaseModel):
    format: Literal["carousel"]
    title_internal: str
    slides: list[Slide]
    claims_used: list[str]
    source_footer: str = Field(description="Rodapé: 'FONTE: dominio1 · dominio2'")
    caption: Caption
    cover: Cover


class LintIssue(BaseModel):
    field: str
    problem: str
    severity: Literal["error", "warning"]
