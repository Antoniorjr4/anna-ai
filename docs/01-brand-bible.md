# ΛNNA.ai — Bíblia de Marca & Design System (v1.0)

> Fonte única de verdade para toda peça gerada pela fábrica. Os valores numéricos deste documento estão espelhados em [`brand/tokens.json`](../brand/tokens.json), que é o arquivo lido pelos renderizadores (Playwright e Remotion) na Fase 3. Mudou aqui → muda lá.
>
> Prévia visual: [`brand/brand-board.html`](../brand/brand-board.html)

---

## 0. Posicionamento em uma linha

**ΛNNA.ai é a editora técnica que traduz IA, hardware e games em informação verificada, rápida e bonita — sem hype, sem histeria, sem "dica de investimento".**

Promessa ao seguidor: *"Se a ΛNNA postou, está checado em duas fontes e você entende em 30 segundos."*

---

## 1. Paleta

Extraída do logo e calibrada para contraste WCAG sobre fundo escuro. Contraste medido contra `obsidian`.

| Token | Hex | Papel | Contraste |
|---|---|---|---|
| `obsidian` | `#0E0E10` | Fundo principal de todas as peças | — |
| `graphite` | `#17171A` | Fundo de cards, painéis, zona de legenda (é o preto do logo) | — |
| `surface` | `#202024` | Elementos elevados: tabelas, blocos de código, caixas de dado | — |
| `line` | `#2C2C31` | Divisores, bordas de 1–2 px, grade de gráficos | — |
| `muted` | `#8A8A93` | Texto secundário, fonte/rodapé, legendas de eixo | 5,6 : 1 |
| `paper` | `#ECEBE7` | Texto principal e traço principal do Λ (off-white quente do logo) | 16 : 1 |
| `signal` | `#FF5A00` | **Acento primário.** Palavra-chave do título, destaque de dado, palavra ativa na legenda do Reel | 6,2 : 1 |
| `cobalt` | `#3B5BCC` | **Acento secundário (gráfico).** Barras/linhas de comparação, traço interno do Λ. *Não usar para texto pequeno* | 3,3 : 1 |
| `cobalt-light` | `#6F8BFF` | Versão de cobalt para **texto** sobre fundo escuro | 6,3 : 1 |
| `alert` | `#FF3B3B` | Uso raro: "falso", "golpe", "queda" — no máximo 1 ocorrência por peça | 5,0 : 1 |

### Regras de cor

1. **Proporção 80 / 15 / 5:** 80 % neutros escuros, 15 % `paper`, no máximo 5 % de acento por peça. O laranja só funciona porque é raro.
2. **Semântica fixa em comparações (X vs Y):** `signal` = o protagonista / o "novo" / o vencedor; `cobalt` = a referência / o "antigo" / o comparado. O seguidor aprende isso em uma semana e lê gráficos sem legenda.
3. **Uma palavra laranja por título.** Nunca duas. Se nada merece laranja, o título fica todo em `paper`.
4. **Proibido:** gradientes arco-íris, neon com glow, roxo-ciano "cyberpunk", fundo branco, texto laranja em parágrafo corrido.
5. **Fotos e B-roll** sempre com *scrim* `obsidian` a 55–70 % ou dessaturadas 60 % — a cor da marca vem dos acentos, não da foto.

---

## 2. Tipografia (100 % Google Fonts, licença OFL)

| Papel | Família | Pesos | Por quê |
|---|---|---|---|
| **Display** (títulos, ganchos, números grandes) | **Sora** | 600, 700, 800 | Geométrica, aberturas largas, ecoa as hastes retas do logo. Lê bem em 3 linhas no celular |
| **Texto** (corpo de slide, legenda de Reel longa) | **Inter** | 400, 500, 600 | Melhor legibilidade em tela pequena; acentuação PT-BR impecável; numerais tabulares (`tnum`) para tabelas |
| **Dado / Técnico** (specs, fontes, tags, contadores, código) | **JetBrains Mono** | 400, 600 | Sinaliza "isso é dado verificável". Usado em VRAM, TFLOPS, preços, datas, URLs de fonte |

### Escala tipográfica — Carrossel / Post (1080 × 1350)

| Estilo | Fonte | Tamanho / entrelinha | Tracking | Limite de texto |
|---|---|---|---|---|
| `cover-title` | Sora 800 | 104 / 108 px | −2 % | **≤ 48 caracteres, máx. 3 linhas** |
| `slide-title` | Sora 700 | 64 / 72 px | −1,5 % | ≤ 60 caracteres, máx. 2 linhas |
| `body` | Inter 500 | 38 / 54 px | 0 | **≤ 220 caracteres por slide** |
| `big-number` | Sora 800 | 220 / 200 px | −4 % | ≤ 6 caracteres (`24 GB`, `3,2×`) |
| `data` | JetBrains Mono 600 | 30 / 40 px | 0 | — |
| `tag` | JetBrains Mono 600 | 24 px, CAIXA ALTA | +8 % | ≤ 18 caracteres |
| `source` | JetBrains Mono 400 | 22 / 30 px | 0 | ≤ 90 caracteres |

### Escala tipográfica — Reel (1080 × 1920)

| Estilo | Fonte | Tamanho | Uso |
|---|---|---|---|
| `hook` | Sora 800 | 112 / 116 px | Gancho dos 0–2 s, ≤ 7 palavras |
| `headline` | Sora 700 | 76 / 84 px | Manchete de apoio / card de dado |
| `caption` | Sora 800 | 68 / 76 px | Legenda palavra a palavra — **máx. 3 palavras por linha, 2 linhas** |
| `lower-third` | JetBrains Mono 600 | 30 px | Fonte + data na tela ("FONTE: NVIDIA · 04/12/2026") |

Ritmo de fala alvo: **155–170 palavras/min** (PT-BR natural acelerado). Reel de 30 s ≈ 80 palavras; 45 s ≈ 120; 60 s ≈ 160.

---

## 3. O símbolo Λ

O Λ é a assinatura. Ele é construído por **três traços paralelos**: traço principal `paper`, faixa externa `signal`, traço interno `cobalt` — leitura: *a informação (branco) com o sinal (laranja) e a profundidade técnica (azul)*.

### Versões oficiais

| Versão | Onde |
|---|---|
| **Tricolor completa** (Λ + "ΛNNA.AI") | Slide final de carrossel, vinheta de 0,6 s no fim do Reel, materiais externos |
| **Símbolo tricolor isolado** | **Avatar do Instagram**, capa de destaque, marca d'água do Reel |
| **Símbolo mono `paper`** | Cabeçalho de todo slide (40 px), bullets, separadores |

### Regras

1. **Área de respiro:** espaço livre mínimo ao redor = altura da barra horizontal do Λ (≈ 1/6 da altura do símbolo).
2. **Tamanho mínimo:** 32 px (digital). Abaixo disso, usar a versão mono.
3. **O Λ nunca é digitado como fonte em peças visuais** — sempre o asset SVG (`brand/assets/lambda.svg`, gerado na Fase 3). Sora não tem o glifo grego e o Λ de fallback de sistema destoa. Em texto puro (nome do perfil, legenda), usa-se o Unicode `Λ` (U+039B).
4. **Λ como substituto de "A" só no nome da marca.** Nunca "IΛ", "GΛMES", "HΛRDWARE" — vira gimmick e quebra a busca.
5. **Λ como marcador editorial:** é permitido usar `Λ` como bullet/separador em legendas ("Λ Ponto 1"), no máximo 3 vezes por legenda.
6. **Proibido:** rotacionar, aplicar sombra/glow, outline, gradiente, recolorir fora das duas versões oficiais, colocar sobre foto sem scrim, distorcer proporção, animar com bounce/elastic.
7. **Animação permitida:** os três traços entram em sequência (paper → cobalt → signal), 12 frames cada, easing `cubic-bezier(0.2, 0, 0, 1)`. É a vinheta de fechamento dos Reels.

### Avatar do Instagram

O logo atual com o texto "ANNA.AI" fica **ilegível no círculo de 110 px** do perfil e do feed. Avatar = **somente o símbolo tricolor**, centralizado com ~22 % de respiro, fundo `graphite`. O nome já aparece ao lado do avatar em toda a interface.

---

## 4. Grid e zonas de segurança

### 4.1 Carrossel / Post — 1080 × 1350 (4:5)

```
 0 ┌──────────────────────────────────────────┐
   │  margem 72                                │
72 │ Λ  TAG DO PILAR          ·     03 / 07     │ ← cabeçalho (72–132)
   ├──────────────────────────────────────────┤
180│                                          │
   │        ÁREA DE CONTEÚDO                  │
   │        936 × 1002 px                     │
   │        6 colunas · gutter 24 · col 136   │
   │                                          │
1182├──────────────────────────────────────────┤
   │ FONTE: domínio.com · 04/12/2026   @handle│ ← rodapé (1218–1278)
1350└──────────────────────────────────────────┘
     72 ◄──────────── 936 ────────────► 72
```

- **Margem externa:** 72 px nos quatro lados. Nada de texto fora de `x 72–1008`.
- **Corte do grid do perfil (3:4):** desde 2025 o grid do perfil exibe 3:4 — num post 4:5 isso corta **≈ 34 px de cada lateral**. A margem de 72 px já protege; a **capa** deve manter o título dentro de `x 108–972` por segurança extra.
- **Baseline grid:** 6 px. Todos os espaçamentos verticais são múltiplos de 6.
- **Cabeçalho fixo** em todos os slides: Λ mono (40 px) + `tag` do pilar à esquerda; contador `03 / 07` em JetBrains Mono à direita.
- **Rodapé fixo** a partir do slide 2: fonte + data da checagem (esquerda), handle (direita), ambos em `source`/`muted`.
- **Slide de capa:** sem rodapé de fonte; título ocupa a metade inferior (`y 640–1150`) para leitura no grid; seta discreta `→` em `muted` no canto inferior direito.
- **Último slide:** resumo em 1 frase + CTA nativo (ver §6) + Λ tricolor completo.

### 4.2 Reel — 1080 × 1920 (9:16)

```
   0 ┌─────────────────────────────┐
     │ ZONA MORTA (UI) 0–220       │  status bar, cabeçalho "Reels"
 220 ├─────────────────────────────┤
     │ HOOK / MANCHETE             │  y 300–700
     │                             │
     │ VISUAL PRINCIPAL            │  B-roll, gráfico, card de dado
     │                             │
1080 │ LEGENDA DINÂMICA            │  y 1080–1360, x 90–930
1360 │                         ┌───┤
     │                         │ UI│  coluna de ações (x 940–1080,
1500 ├─────────────────────────┤   │   y 1000–1800)
     │ ZONA MORTA (UI) 1500–1920   │  username, legenda, áudio
1920 └─────────────────────────────┘
```

- **Zona segura de conteúdo:** `x 60–940`, `y 220–1500`. Nada importante fora disso.
- **Legenda dinâmica:** caixa `x 90–930 · y 1080–1360`, alinhada ao centro, 2 linhas máx., palavra ativa em `signal`, demais em `paper`, *stroke* zero e sombra suave `0 4px 24px rgba(0,0,0,.55)` para legibilidade sobre B-roll.
- **Capa do Reel (frame de capa / `cover_url`):** o perfil mostra o Reel recortado em **3:4 (y 240–1680)** e o feed principal em **4:5 (y 285–1635)**. Título da capa sempre dentro de **`y 400–1500`** → legível nos três contextos.
- **Watermark:** Λ tricolor 56 px em `x 60, y 236`, opacidade 85 %.

---

## 5. Linguagem visual por formato

| Formato | Composição padrão | Ingrediente-assinatura |
|---|---|---|
| **Reel Radar Quente** | Hook tipográfico em tela cheia (0–2 s) → B-roll com scrim + legenda → card de dado em JetBrains Mono → fechamento | Lower-third `FONTE · DATA` sempre visível por ≥ 2 s |
| **Reel Hardware/Games** | Comparativo animado de barras (`signal` vs `cobalt`) ou spec-sheet surgindo linha a linha | Números em contagem animada (count-up) |
| **Reel Tendência** | Mais texto falado, menos B-roll; cards de citação com aspas grandes em `signal` | Pergunta final na tela = gancho de comentário |
| **Carrossel Deep Dive** | Capa → contexto → 3–5 slides técnicos → resumo → CTA | Tabela comparativa com linha vencedora marcada em `signal` |
| **Post Dado Viral** | 1 número gigante + 1 frase + fonte | `big-number` ocupando ≥ 40 % da altura |

### Estilo de capa do feed

O grid deve parecer **uma revista técnica em série**, não um mural de memes:

- Fundo sempre `obsidian`/`graphite` (nunca foto em tela cheia na capa).
- Título `cover-title` em `paper` com **uma** palavra em `signal`.
- `tag` do pilar acima do título (`IA`, `HARDWARE`, `GAMES + IA`, `CRIPTO`, `FRONTEIRA`).
- Elemento visual único: um número, um recorte de produto com scrim, ou um mini-gráfico — nunca mais de um.
- Resultado esperado no grid de 3 colunas: blocos escuros com títulos alinhados no mesmo terço inferior, laranja pontual = ritmo visual reconhecível.

---

## 6. Voz e escrita

### Princípios

1. **Dado antes de adjetivo.** "24 GB de VRAM por US$ 999" > "uma placa incrível".
2. **Frases de até 14 palavras** no roteiro falado. Uma ideia por frase.
3. **Gancho = tensão, número ou quebra de expectativa** nos primeiros 2 s. Modelos:
   - *Número que choca:* "Esse modelo de 8 bilhões de parâmetros bateu um de 70."
   - *Quebra:* "A placa mais vendida para IA local não é da linha nova."
   - *Consequência direta:* "Se você tem 8 GB de VRAM, isso muda o que você consegue rodar."
4. **Sem histeria:** proibido "INSANO", "ACABOU", "ninguém está falando sobre isso", "a revolução chegou", "no mundo em constante evolução", "prepare-se para se surpreender", "fala galera", "você não vai acreditar".
5. **Incerteza declarada:** se é rumor/vazamento, diz "rumor" no texto *e* na tela. Benchmark de fabricante é chamado de "número da própria NVIDIA/AMD/OpenAI…".
6. **Cripto:** só infraestrutura, segurança, tecnologia e impacto de notícias. Proibido preço-alvo, "oportunidade", "vai subir", "compre". Toda peça do pilar leva no fim da legenda: `Conteúdo informativo. Não é recomendação de investimento.`

### CTA nativo (sem mendigar)

| Objetivo | Forma certa | Forma proibida |
|---|---|---|
| Salvamento | "Guarda esse comparativo pra quando for montar o setup." | "Salva aí!!" |
| Compartilhamento | "Manda pra quem ainda acha que 8 GB de VRAM bastam." | "Compartilha com 3 amigos" |
| Comentário | Pergunta técnica real: "Você rodaria isso local ou na nuvem?" | "Comenta EU QUERO" |

### Estrutura de legenda (SEO do Instagram)

```
Linha 1 (≤ 125 caracteres, aparece antes do "mais"): fato + palavra-chave de busca
[linha em branco]
2–4 parágrafos curtos com o contexto e o "por que importa"
[linha em branco]
Λ Fontes: domínio1 · domínio2 (checado em DD/MM/AAAA HH:MM BRT)
[linha em branco]
CTA nativo
[linha em branco]
3–5 hashtags de nicho (nunca 30): #inteligenciaartificial #gpu #ialocal
```

Palavras-chave entram no texto da legenda e no texto falado (o Instagram indexa ambos); hashtags ficam em 3–5, específicas.

---

## 7. Perfil do Instagram

### Username — atenção

O Instagram **só aceita letras latinas, números, ponto e underline no @**. `@ΛNNA.ai` é impossível como username. O Λ vai no **campo Nome** (que aceita Unicode e é indexado na busca).

Candidatos de @ em ordem de preferência (verificar disponibilidade): `anna.ai` · `annaai.br` · `anna.ai.br` · `anna.ia` · `eu.anna.ai` · `anna.ai.tech`.

### Campo Nome (indexado na busca, ≤ 64 caracteres)

```
ΛNNA.ai · IA, GPUs e Tech
```

### Bio (≤ 150 caracteres — esta tem 120)

```
IA, GPUs e games sem hype.
Toda notícia checada em 2+ fontes.
Feita com IA · revisada por humano.
Radar diário às 8h30 ↓
```

- Linha 3 é transparência deliberada: a conta é produzida por IA, e assumir isso vira diferencial de confiança — além de alinhar com a política de rotulagem de conteúdo gerado por IA da Meta.
- Categoria do perfil: **Mídia/Notícias** (ou *Digital creator*).
- Link: página única com "fontes da semana" (Fase 4 — opcional).

### Destaques fixos (capas com o símbolo mono sobre `graphite`, ícone em `signal`)

`RADAR` · `GPUs` · `IA LOCAL` · `GAMES` · `GLOSSÁRIO`

### Posts fixados (após as 2 primeiras semanas)

1. Carrossel "Quanto de VRAM você precisa para rodar IA local em 2026" (evergreen, alto salvamento).
2. Post manifesto: "Como a ΛNNA checa uma notícia" (o processo de 2+ fontes em 4 slides — constrói confiança).
3. O Reel de melhor desempenho do período.
