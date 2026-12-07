# ΛNNA.ai — Checklist para destravar a Fase 2

> **Nunca cole chaves no chat.** Todas vão no arquivo `.env` na raiz do projeto (copie de [`.env.example`](../.env.example)). Eu leio o `.env` localmente; nada sai da sua máquina/servidor.

## A. Decisões (responda no chat com o número)

1. **Stack:** (a) Enxuta ~US$ 45–85 · (b) Híbrida recomendada ~US$ 90–180 (Enxuta + ElevenLabs + servidor 8 vCPU) · (c) Premium ~US$ 330–550.
2. **Teto de orçamento mensal** (US$ ou R$) — o orquestrador corta chamadas pagas ao atingir 90 % dele e avisa no Telegram.
3. **Voz:** feminina ou masculina? Recomendo **feminina**, coerente com o nome ΛNNA. Timbre: (a) grave e calma, tom de âncora · (b) média, enérgica, ritmo de criador.
4. **Persona:** a ΛNNA fala em primeira pessoa ("eu testei o cálculo…") como apresentadora-IA assumida, ou é uma marca editorial neutra ("a ΛNNA checou…")? Recomendo **apresentadora-IA assumida, só voz, sem avatar humano realista**.
5. **@ do Instagram:** qual destes está livre? `anna.ai` · `annaai.br` · `anna.ai.br` · `anna.ia` · `eu.anna.ai` · `anna.ai.tech` (o Λ só é aceito no campo Nome).
6. **Tipo de conta profissional:** Business (recomendado — integra com Meta Business Suite e anúncios no futuro) ou Creator.
7. **Hospedagem de produção:** VPS (recomendado) ou outra máquina sua que fique ligada 05:30–21:15 todo dia?
8. **Política de prazo:** peça não aprovada até T−15 min → (a) pula o slot (padrão) · (b) empurra para o próximo slot livre do mesmo dia.
9. **Pilar cripto:** confirma que fica só em infraestrutura/segurança/tecnologia, sem preço-alvo, com o aviso de "não é recomendação de investimento" em toda peça?
10. **Fuso:** `America/Sao_Paulo` para toda a grade — confirma?
11. **Linguagem do repositório:** TypeScript/Node 22 (recomendado, por causa do Remotion) — algum motivo para preferir Python?

## B. Credenciais e contas (preencher no `.env`)

| # | O quê | Onde conseguir | Variáveis |
|---|---|---|---|
| 12 | **Anthropic (Claude) API** | console da Anthropic → criar workspace "anna-ai" → API key. Defina um limite de gasto no próprio console | `ANTHROPIC_API_KEY` |
| 13 | **Bot do Telegram** | falar com `@BotFather` → `/newbot` → token. Depois mande qualquer mensagem ao bot; na Fase 4 eu capturo seu `chat_id` | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_CHAT_ID` |
| 14 | **TTS** | Azure: portal → recurso *Speech* (região `brazilsouth` ou `eastus`) → chave + região. ElevenLabs: perfil → API key | `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` ou `ELEVENLABS_API_KEY` |
| 15 | **Pexels** | pexels.com/api → chave gratuita | `PEXELS_API_KEY` |
| 16 | **Cloudflare R2** | painel Cloudflare → R2 → bucket `anna-media` → token de API S3 com escrita só nesse bucket → habilitar acesso público (domínio `r2.dev` ou subdomínio próprio) | `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BASE_URL` |
| 17 | **Instagram / Meta** — pode ficar para a Fase 4, mas a conta deve ser **criada já** para começar o warm-up manual | (1) criar a conta pelo app e mudar para Profissional; (2) developers.facebook.com → criar app → produto *Instagram* → *API com login do Instagram*; (3) adicionar a conta da ΛNNA como testadora do app; (4) gerar token com permissões `instagram_business_basic`, `instagram_business_content_publish`, `instagram_business_manage_insights` | `META_APP_ID`, `META_APP_SECRET`, `IG_USER_ID`, `IG_ACCESS_TOKEN` |
| 18 | **VPS** (se escolher) | provedor da sua preferência; Ubuntu 24.04, 4–8 vCPU. Eu passo o script de provisionamento na Fase 4 | — (acesso SSH configurado por você) |
| 19 | **Reddit** | sem credencial: usamos só os feeds `.rss` públicos. Se quiser a API oficial (mais dados de tração), crie um app em reddit.com/prefs/apps e revise os termos de uso comercial | opcional |

## C. Preparação da sua máquina (para desenvolvimento local)

20. Atualizar o **Node 18 → Node 22 LTS** (o Node 18 já saiu de suporte):

```powershell
winget install OpenJS.NodeJS.LTS
```

21. Instalar **FFmpeg**:

```powershell
winget install Gyan.FFmpeg
```

22. Instalar **pnpm**:

```powershell
npm install -g pnpm
```

23. (Opcional, recomendado) **Docker Desktop** para testar o mesmo container que vai para o VPS:

```powershell
winget install Docker.DockerDesktop
```

## D. Ação humana que começa hoje (warm-up)

24. Criar a conta, mudar para Profissional, aplicar **avatar = símbolo Λ isolado**, Nome `ΛNNA.ai · IA, GPUs e Tech` e a bio da [Bíblia de Marca §7](01-brand-bible.md#7-perfil-do-instagram). Seguir 20–30 contas do nicho e usar a conta alguns minutos por dia, pelo app, nos dias 1–3. Nada de automação nesse período.

---

**Mínimo para eu iniciar a Fase 2 (Radar + Motor Editorial + primeiro lote real de 5 pautas e roteiros):** respostas 1–5 e 9–11, mais o item 12 (chave Anthropic) no `.env`. O resto pode chegar até a Fase 3/4.
