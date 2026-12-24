# ΛNNA.ai — Arquitetura do Sistema (v2.0 · Stack Custo Zero)

> **Teto de gasto extra: R$ 0,00/mês.** O único custo é a assinatura Claude Max que você já paga.
> Tudo o que não tem plano 100 % gratuito é feito com código aberto rodando na sua máquina.
> Regra de ouro mantida: **nada vai ao ar sem a sua aprovação explícita.**

---

## 1. Princípios da Stack Custo Zero

| Necessidade | Solução gratuita | O que foi descartado |
|---|---|---|
| Inteligência editorial (roteiro, copy, fact-check, JSON) | **Claude Code CLI em modo headless (`claude -p`)**, logado na assinatura Max | API paga da Anthropic |
| Triagem, deduplicação, score, agrupamento | **Python puro** (RSS + regras) — zero chamada de LLM | LLM barato de triagem |
| Busca de 2ª fonte | Ferramentas **WebSearch/WebFetch do próprio Claude Code** (incluídas na assinatura) + verificação literal em Python | APIs de busca pagas |
| Narração | **edge-tts** (vozes neurais PT-BR) → fallback offline **Kokoro / Piper** | ElevenLabs, Azure pago |
| Carrosséis | HTML/CSS → **Playwright** → PNG → JPEG | Canva, Figma |
| Reels | **FFmpeg + Python** (cards Playwright, legendas ASS palavra a palavra, capturas reais das fontes, B-roll Pexels/Pixabay) | Remotion (licença), vídeo generativo |
| Trilha | Biblioteca local de faixas instrumentais com licença livre | Epidemic Sound |
| Hospedagem de mídia | **Cloudflare R2 Free Tier** (10 GB, sem egress) com limpeza após publicar | S3 pago |
| Execução | **GitHub Actions** em repositório público (minutos ilimitados e gratuitos); PC desligado | VPS pago |
| Revisão | **Bot do Telegram** (gratuito) | painel hospedado |
| Publicação e métricas | **Instagram Graph API oficial** (gratuita) | ferramentas de agendamento pagas |

### Como o `claude -p` é chamado (garantia de custo zero)

O wrapper [`anna/llm/claude_cli.py`](../anna/llm/claude_cli.py):

- **remove `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` do ambiente** do subprocesso. Se essas variáveis existirem, o CLI cobraria via API; sem elas, só funciona pelo login da assinatura;
- roda num diretório temporário vazio, sem MCP (`--strict-mcp-config`), sem sessão salva (`--no-session-persistence`) e sem ferramentas (`--tools ""`). A exceção é o fact-check, que libera só `WebSearch` e `WebFetch`;
- exige saída estruturada (`--json-schema` gerado do Pydantic), valida de novo em Python e registra cada chamada na tabela `llm_calls`.

**Consumo da assinatura:** ~12 fact-checks + ~5 a 15 roteiros por dia (com reescritas) ≈ 20 a 30 chamadas/dia. Isso divide a cota com o seu uso interativo do Claude. Para economizar, use `ANNA_CLAUDE_MODEL=sonnet` no `.env`.

---

## 2. Fluxo de ponta a ponta

```mermaid
flowchart TD
    subgraph M1["① RADAR — Python puro"]
        S1[49 feeds RSS/Atom + HN Algolia<br/>IA · hardware · games · cripto · fronteira · PT-BR] --> N[Normalizador<br/>URL canônica · domínio registrável · UTC]
        N --> D[Dedup por URL canônica]
        D --> CL[Agrupamento por evento<br/>tokens + entidades · ligação média]
        CL --> SC[Score viral 0–100<br/>novidade · impacto · pilar · tração · formato − penalidades]
    end

    subgraph FC["② FACT-CHECK — 2 fontes"]
        SC --> TX[Python baixa o texto dos artigos<br/>trafilatura · descarta cópias sindicadas]
        TX --> CQ[claude -p + WebSearch/WebFetch<br/>afirmações atômicas + citações LITERAIS<br/>busca 2ª fonte se o radar só tem 1]
        CQ --> PV{Python confere cada citação<br/>como substring do texto baixado}
        PV -- "≥2 afirmações confirmadas em ≥2 domínios,<br/>incluindo o fato central" --> OK[(verified)]
        PV -- senão --> QZ[(quarantined)]
    end

    subgraph M2["③ MOTOR EDITORIAL"]
        OK --> PL[Planejador<br/>5 slots · pilares · máx. 3 por pilar]
        PL --> WR[claude -p roteirista<br/>schema por formato]
        WR --> LT{Revisor automático Python<br/>clichês · limites · ritmo · números com evidência}
        LT -- reprova --> WR
        LT -- aprova --> OUT[output/AAAA-MM-DD/<br/>lote.json · pecas/*.json · LOTE.md]
    end

    subgraph M3["④ FÁBRICA DE MÍDIA — Fase 3"]
        OUT --> CAR[HTML/CSS → Playwright → JPEG]
        OUT --> TTS[edge-tts / Kokoro / Piper<br/>+ tempos por palavra]
        TTS --> FF[FFmpeg: cards · capturas · B-roll · legendas ASS<br/>sidechaincompress · loudnorm −16 LUFS]
    end

    subgraph M4["⑤ REVISÃO + PUBLICAÇÃO — Fase 4"]
        CAR & FF --> TG[Telegram: prévia + 4 botões]
        TG -->|✅| R2[Upload R2 Free Tier]
        R2 --> GA[GitHub Actions<br/>Graph API: container → publish]
        GA --> DEL[apaga do R2 após confirmar]
        GA --> MT[Métricas +24 h/+72 h → pesos do score]
    end
```

---

## 3. Onde cada parte roda

| Etapa | Onde | Por quê |
|---|---|---|
| Radar, fact-check, roteiros, render (05:30 e 14:30) | **Sua máquina Windows**, pelo Agendador de Tarefas com "ativar o computador para executar" | O login da assinatura Max está nela; render precisa de CPU |
| Revisão | Telegram no seu celular | — |
| Publicação nos horários (08:30 · 12:00 · 15:30 · 18:30 · 21:00) | **GitHub Actions**: o job entra na fila 20 min antes e espera até o minuto exato | O PC pode ficar desligado |
| Alternativa "tudo na nuvem" | **Oracle Cloud Always Free** (ARM, Ubuntu) com `scripts/setup_linux.sh` e `CLAUDE_CODE_OAUTH_TOKEN` gerado por `claude setup-token` | Exige cadastro com cartão para verificação e há pouca disponibilidade de ARM; fica como opção |

**Decisão da Fase 4 (pedido do fundador: PC desligado):** tudo roda no GitHub Actions, num repositório **público**, porque o privado tem só 2.000 min/mês e a operação cheia gasta ~2.200–2.500. No público, os minutos são ilimitados; tokens ficam no GitHub Secrets e nada gerado é versionado. O banco da operação vive num bucket R2 **privado** (`anna-state`), baixado no início e salvo no fim de cada job, com `concurrency` para um job por vez. A mídia vai para o bucket público (`anna-media`) já na revisão, com prefixo aleatório, e é apagada ao publicar, descartar ou expirar. O Claude roda com `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token`), que é a assinatura Max, sem API paga. Guia: [05-setup-fase4.md](05-setup-fase4.md). Modo local alternativo: `scripts/install_tasks.ps1`.

**WSL:** não está instalado na sua máquina. O pipeline roda nativo no Windows (testado). Para usar WSL ou Oracle, rode `wsl --install` e depois `scripts/setup_linux.sh`.

---

## 4. Módulos implementados na Fase 2

### ① Radar ([`anna/radar/`](../anna/radar))

- **Fontes:** [`sources.yaml`](../anna/radar/sources.yaml) tem 49 fontes com tier de confiabilidade (1 = primária oficial · 2 = veículo com apuração própria · 3 = agregador/rumor) e pilar sugerido.
  - Reddit (bloqueia leitores de RSS com 429/404) e VideoCardz (403) foram removidos depois do teste real.
- **Coleta:** `httpx` assíncrono + `feedparser`, só conteúdo público.
  - No Hacker News, o domínio contado é o do link, não o do agregador.
- **Agrupamento:** um item só entra num evento se for similar à **maioria** dos membros (tokens do título + entidades como "RTX 5090", "GPT-5", "Nvidia"). Isso evita o efeito cadeia que juntava notícias diferentes no primeiro teste.
- **Score viral (0–100):** 30 novidade + 25 impacto + 20 pilar (com bônus para o pilar em déficit na semana) + 15 tração/cobertura + 10 formato.
  - Penalidades: tier 3, clickbait, **promoções/ofertas (−25)** e repetição de tema dos últimos 14 dias.
- **Janela:** 48 h. Se houver menos de 8 eventos com 2+ domínios (fim de semana), amplia para 72 h automaticamente.

### ② Fact-check ([`anna/factcheck/`](../anna/factcheck))

1. Python baixa o texto de até 6 fontes do evento (1 por domínio) e descarta cópias sindicadas (texto > 60 % igual).
2. O `claude -p` recebe as fontes e devolve 3 a 8 afirmações atômicas, cada uma com **citações literais** (no idioma original) e o ID da fonte.
   - Se o radar só tem 1 domínio, ele usa WebSearch/WebFetch para achar uma fonte independente e cita pela URL.
3. **Python decide:**
   - cada citação precisa ser substring do texto que *nós* baixamos (com normalização de espaços e aspas);
   - afirmação `confirmed` = evidência verificada em **≥ 2 domínios independentes**;
   - evento `verified` = **≥ 2 afirmações confirmadas, incluindo o fato central**;
   - o resto vai para `quarantined` com o motivo.
4. Rumor/vazamento é marcado (`is_rumor`) e o roteiro é obrigado a dizer "rumor" ou "vazamento".

### ③ Motor Editorial ([`anna/editorial/`](../anna/editorial))

- **Planejador (desde 22/12/2026):** 3 reels por dia, nenhum de lançamento puro. 08:30 utilidade (dica com passo a passo), 12:00 curiosidade com número (game, hardware, feito absurdo) e 21:00 história da noite. A história de amanhã já sai escolhida e checada (`events.status='reserved'`, kv `next_story`) e é anunciada no fim do reel das 21:00. Os temas vêm da busca própria em `anna/radar/curiosities.py`, com a mesma checagem em 2 fontes; sem tema aprovado, o slot vira notícia. A legenda põe o pedido de seguir logo abaixo da 1ª linha e fecha com uma pergunta específica. No máximo 3 peças por pilar.
- **Personagem ΛNNA (23/12/2026):** o reel das 08:30 (`style="anna"`) tem a personagem da marca, 6 poses recortadas em `anna/media/assets/anna/` (recorte: `scripts/recortar_anna.py`). Ela não fala: entra andando, muda de pose por trecho (o roteiro escolhe em `beats[].pose`) e, na cena `visual.kind='keys'`, anda por um teclado gigante acendendo cada tecla enquanto o atalho se monta no alto (`anna/media/character.py` + JS em `reel_card.html.j2`). O envio ao Facebook está pronto mas desligado (`FB_CROSSPOST=on` liga; precisa das permissões de Página no token). A legenda abre com o pedido de seguir, depois o gancho; a pergunta final é de sim ou não, ou A ou B (`lint.question_problem`).
  - Afinidade evento × formato: carrosséis preferem pautas com números; o Reel 1 penaliza rumor.
- **Schemas Pydantic** ([`schemas.py`](../anna/editorial/schemas.py)):
  - `ReelScript`: gancho falado e de tela, trechos com direção visual e duração, fecho, lower third, legenda e capa;
  - `CarouselScript`: slides tipados — capa, texto, tabela, barras, número grande, citação, resumo.
- **Revisor automático** ([`lint.py`](../anna/editorial/lint.py)) reprova:
  - clichês proibidos e linguagem de recomendação financeira no pilar cripto;
  - limites de design (48/60/220/6 caracteres, 1 palavra laranja);
  - ritmo de fala de 155–170 palavras/min, conforme a duração do slot;
  - hashtags fora de 3–5;
  - **qualquer número que não apareça numa afirmação confirmada ou na citação verificada dela** (tolera arredondamento editorial e escala: "1,5 milhão" ↔ "1500000");
  - `claims_used` apontando afirmação não confirmada.
- Até 2 reescritas automáticas com a lista exata de problemas. Se ainda falhar, a peça é marcada `lint_failed` para sua revisão, não descartada em silêncio.
- **Legenda final** montada pelo código: linha de fontes `Λ Fontes: … (checado em DD/MM/AAAA HH:MM BRT)` e o aviso "não é recomendação de investimento" obrigatório no pilar cripto.

### Banco (SQLite, [`anna/db.py`](../anna/db.py))

Tabelas: `items` · `events` (com o JSON do fact-check) · `pieces` · `transitions` (log de auditoria de cada mudança de estado) · `llm_calls`.

---

## 5. Fases 3 e 4 na stack custo zero

### Fábrica de mídia (Fase 3)

- **Carrossel:** templates HTML/CSS com `brand/tokens.json` → Playwright em 1080×1350 → PNG → JPEG q95 (a Graph API só aceita JPEG). Gráficos em SVG inline.
- **Narração:** `edge-tts`, voz **pt-BR-ThalitaMultilingualNeural** (feminina; pronuncia nomes em inglês corretamente. Uma abertura em português, cortada do áudio, impede que ela leia a frase em inglês), velocidade +8 % para ritmo de podcast. O edge-tts devolve os limites de cada palavra, que viram as legendas.
  - É um serviço não oficial da Microsoft, sem garantia de funcionamento. Se falhar, o pipeline troca sozinho para **Kokoro** (vozes PT) ou **Piper** (pt_BR), que rodam offline na CPU.
  - Nesse caso, o tempo de cada palavra vem do faster-whisper local.
- **Reel em FFmpeg:**
  - cards tipográficos e de dados renderizados pelo Playwright em PNG, animados com `zoompan`/`xfade`;
  - **capturas reais das páginas-fonte** (screenshot Playwright com scrim obsidian);
  - B-roll de Pexels/Pixabay (APIs gratuitas);
  - legendas **ASS com destaque palavra a palavra** (`\k` + cor `signal`) dentro da caixa segura 90–930 × 1080–1360;
  - mixagem com `sidechaincompress` (ducking) e `loudnorm` em duas passadas a −16 LUFS / −1,5 dBTP.
- **Trilha:** pasta `assets/music/` com faixas instrumentais de licença livre (CC0/Pixabay), cada uma registrada com origem e licença.

### Revisão, publicação e métricas (Fase 4) — implementado em [`anna/publish/`](../anna/publish)

- **Bot do Telegram** com 4 botões. Os cliques ficam guardados no Telegram por até 24 h e são lidos tanto pela máquina local quanto pelo job de publicação. Por isso não precisa de servidor sempre ligado.
- **Cloudflare R2 Free Tier:**
  - upload só da peça aprovada; **apaga logo após a Graph API confirmar a publicação**;
  - trava `R2_MAX_GB=8` para nunca passar de 10 GB;
  - o Cloudflare pode pedir um cartão para ativar o R2, mas não cobra dentro do Free Tier.
- **Graph API:**
  - fluxo container → status `FINISHED` → `media_publish`;
  - limite de publicações lido em tempo de execução em `content_publishing_limit`;
  - token de 60 dias renovado automaticamente.
- **Warm-up** sem mudanças (aprovado na Fase 1): 1 → 2 → 3 → 4 → 5 peças/dia em 5 semanas, primeira peça publicada manualmente pelo app, sem automação de curtir/seguir/DM.

---

## 6. Custo mensal

| Item | Custo |
|---|---|
| Claude (roteiros, fact-check, busca) | R$ 0 extra — assinatura Max existente |
| Narração (edge-tts / Kokoro / Piper) | R$ 0 |
| Pexels / Pixabay | R$ 0 |
| Cloudflare R2 (≤ 8 GB, apagado após publicar) | R$ 0 |
| Telegram · Graph API | R$ 0 |
| Energia do PC ligado ~1 h/dia | o que você já paga |
| **Total extra** | **R$ 0,00** |

---

## 7. Como rodar

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
```

```powershell
.\.venv\Scripts\python -m anna doctor
```

```powershell
.\.venv\Scripts\python -m anna batch
```

Outros comandos: `radar` · `factcheck` · `write` · `status` (todos aceitam `--date AAAA-MM-DD`).

**Nota de ambiente:** o seu Avast Web Shield intercepta HTTPS com um certificado próprio. O projeto usa `truststore` para confiar no repositório de certificados do Windows; a verificação TLS continua ativa.
