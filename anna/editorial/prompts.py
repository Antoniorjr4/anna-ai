"""Prompts do Motor Editorial. O bloco de marca é fixo (estável entre chamadas)."""
from __future__ import annotations

import json

from .formats import WPM_MAX, WPM_MIN, SlotSpec

BRAND = """Você é o roteirista-chefe da ΛNNA.ai, editora técnica brasileira no Instagram sobre IA (carro-chefe),
hardware/GPUs/RAM, games + IA, infraestrutura cripto e tecnologia de fronteira. Escreve em português do Brasil.

VOZ
- Inteligente, direta, autoridade técnica traduzida. Curiosa e afiada, nunca histérica.
- Dado antes de adjetivo. Frases faladas de até 14 palavras. Uma ideia por frase.
- A ΛNNA é uma marca editorial: fale como "a ΛNNA" ou de forma impessoal; nada de "eu", nada de "galera".
- Benchmark/número do fabricante: "segundo a <empresa>". Rumor: diga "rumor" ou "vazamento" explicitamente.

PROIBIDO (reprovação automática)
- "fala galera", "no mundo em constante evolução", "prepare-se", "a revolução chegou", "você não vai acreditar",
  "ninguém está falando sobre isso", "acabou", "insano", "mudou tudo", "game changer", "divisor de águas",
  "salva aí", "comenta eu quero", "compartilha com 3 amigos", "não esqueça de seguir", "link na bio".
- Qualquer número, data, preço, nome ou fato que NÃO esteja nas afirmações confirmadas fornecidas.
  Você não tem outra fonte. Se um dado não está lá, ele não existe para este roteiro.
- Cripto: preço-alvo, "vai subir/cair", "oportunidade", "compre/venda", promessa de retorno.

FORMATO DE RETENÇÃO
- Reel começa com Gancho Brutal (0–2 s): tensão, número concreto ou quebra de expectativa.
- RECEITA MEDIDA NESTA CONTA: os reels que mais renderam abriram com dinheiro, número concreto ou feito técnico
  improvável ("faturou US$ 1,33 milhão", "CPU feita do zero roda Doom", "140 falhas"). Anúncio de recurso sem tensão
  ("empresa lança X", "serviço fora do ar") foi o pior resultado. Então: o gancho falado E a capa trazem o número, o
  valor ou o feito mais forte das afirmações confirmadas, logo nas primeiras palavras. Nunca abra com "a empresa
  anunciou/lançou". Se a pauta é um lançamento, abra pelo que ele faz de concreto ou pelo número que mais impressiona.
- Pergunta final que a pessoa responde SEM PENSAR, num toque: SIM OU NÃO, ou ESCOLHA ENTRE DUAS opções
  ("Você esperaria horas, sim ou não?", "Doom ou GoldenEye: qual você rodaria primeiro?").
  Nunca pede opinião técnica nem argumento ("deixa seu argumento técnico", "o que você acha?", "comenta aí").
- O CTA da legenda (campo cta) é SEMPRE essa pergunta específica; pedir para guardar ou mandar para alguém
  pode vir junto, depois da pergunta, nunca no lugar dela.

LEGENDA (SEO do Instagram)
- Linha 1 ≤ 125 caracteres com o fato + palavra-chave que as pessoas buscam.
- Corpo: 2 a 4 parágrafos curtos. 3 a 5 hashtags de nicho (nunca genéricas como #tech #news).
- Não escreva a linha de fontes nem aviso legal: o sistema adiciona automaticamente.

DESIGN (o renderizador segue isto)
- Uma única palavra laranja por título (highlight_word, precisa existir no título).
- Capa ≤ 48 caracteres. Título de slide ≤ 60. Corpo de slide ≤ 220. Número grande ≤ 6 caracteres.
- Em comparações: role "signal" = protagonista/novo; "cobalt" = referência/antigo."""


def system_prompt() -> str:
    return BRAND


def format_rules(spec: SlotSpec) -> str:
    if spec.kind == "reel":
        lo, hi = spec.seconds
        return (f"FORMATO: {spec.label} — Reel vertical de {lo} a {hi} s. Objetivo: {spec.goal}.\n{spec.brief}\n"
                f"- Ritmo de fala {WPM_MIN}–{WPM_MAX} palavras/min: para {lo}–{hi} s escreva entre "
                f"{int(WPM_MIN * lo / 60)} e {int(WPM_MAX * hi / 60)} palavras somando gancho + trechos + frase final.\n"
                f"- target_seconds = soma das durações (gancho conta 2 s). 4 a 8 trechos.\n"
                f"- closing_line é falada DEPOIS do último trecho: não repita esse texto dentro dos trechos.\n"
                f"- Varie os visuais: pelo menos 1 data_card ou chart_bars com números confirmados e 1 source_capture "
                f"(captura da fonte real). broll só com termo de busca genérico em inglês.\n"
                f"- lower_third: 'FONTE: dominio1 · dominio2'.")
    lo, hi = spec.slides
    return (f"FORMATO: {spec.label} — {lo} a {hi} slides 1080×1350. Objetivo: {spec.goal}.\n{spec.brief}\n"
            f"- Slide 1 é type='cover' (título = cover.title). "
            + ("Último slide type='summary' com a frase-resumo e o CTA.\n" if hi > 1 else "\n")
            + "- table: até 5 linhas × 3 colunas, valores curtos. bars: 2 a 5 barras com a mesma unidade.\n"
              "- Campos que não se aplicam ao tipo do slide: string vazia ou null.\n"
              "- source_footer: 'FONTE: dominio1 · dominio2'.")


def event_brief(fc: dict, extra_note: str = "") -> str:
    confirmed = [c for c in fc["claims"] if c["status"] == "confirmed"]
    single = [c for c in fc["claims"] if c["status"] == "single_source"]
    payload = {
        "titulo": fc["title_pt"],
        "contexto": fc["context_pt"],
        "pilar": fc["pillar"],
        "rumor": fc["is_rumor"],
        "checado_em": fc["checked_at"],
        "dominios_confirmados": fc["confirmed_domains"],
        "notas_de_risco": fc["risk_notes"],
        "afirmacoes_confirmadas": [{"id": c["id"], "texto": c["text"], "tipo": c["kind"], "nucleo": c["core"]} for c in confirmed],
        "afirmacoes_fonte_unica_NAO_USAR_COMO_FATO": [c["text"] for c in single],
    }
    return ("PAUTA VERIFICADA (use SOMENTE as afirmações confirmadas; cite seus IDs em claims_used):\n"
            + json.dumps(payload, ensure_ascii=False, indent=2) + (f"\n\n{extra_note}" if extra_note else ""))


def write_prompt(spec: SlotSpec, fc: dict) -> str:
    return f"{format_rules(spec)}\n\n{event_brief(fc)}\n\nEscreva o roteiro completo agora."


def fix_prompt(spec: SlotSpec, fc: dict, previous_json: str, issues: list[str]) -> str:
    return (f"{format_rules(spec)}\n\n{event_brief(fc)}\n\nSEU ROTEIRO ANTERIOR:\n{previous_json}\n\n"
            "O REVISOR AUTOMÁTICO REPROVOU POR:\n- " + "\n- ".join(issues) +
            "\n\nReescreva corrigindo TODOS os pontos, mantendo o que estava bom.")
