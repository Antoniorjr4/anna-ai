# Fase 4: configuração (tudo na nuvem, PC pode ficar desligado)

A operação roda no **GitHub Actions**, em repositório público, com minutos gratuitos e ilimitados. Seu PC só é usado **agora**, para configurar.

**Regra de ouro:** chaves e tokens nunca vão no chat. Você cola cada uma no comando `anna set`, que esconde o valor e grava no `.env` do seu PC. Depois, `anna github-secrets` copia tudo para o cofre do GitHub.

Todos os comandos abaixo rodam no **PowerShell**, dentro da pasta do projeto:

```powershell
cd C:\projetos\anna_ai
```

---

## Passo 1: Telegram ✅ (token já gravado)

Se ainda não terminou, rode o comando abaixo e toque em **INICIAR** no link do seu bot:

```powershell
.\.venv\Scripts\python -m anna telegram-setup
```

---

## Passo 2: Claude na nuvem (2 min)

Isso permite que o GitHub use a **sua assinatura Max**, sem API paga.

1. Rode:

   ```powershell
   claude setup-token
   ```

2. O navegador abre. Autorize com a mesma conta do Claude Max.
3. O terminal mostra um token que começa com `sk-ant-oat...`. Copie e grave:

   ```powershell
   .\.venv\Scripts\python -m anna set CLAUDE_CODE_OAUTH_TOKEN
   ```

---

## Passo 3: GitHub (3 min)

1. Faça login no GitHub CLI. Responda **GitHub.com → HTTPS → Yes → Login with a web browser**, copie o código de 8 letras e cole na página que abrir:

   ```powershell
   gh auth login
   ```

2. Me avise. Eu crio o repositório público `anna-ai`, envio o código e configuro os agendamentos.

---

## Passo 4: Instagram, pela API oficial da Meta (15 min)

**Pré-requisito:** a conta @anna.ai.tech precisa ser **Profissional**.

1. Acesse **developers.facebook.com → Meus apps → Criar app**:
   - caso de uso: **"Gerenciar mensagens e conteúdo no Instagram"**;
   - tipo **Empresa**.
2. No painel do app, abra **Instagram → Configuração da API com login do Instagram**.
3. Em **Funções do app → Funções**, adicione @anna.ai.tech como **Testador do Instagram**. Depois aceite o convite no app do Instagram, em Configurações → Apps e sites → Convites de testador.
4. Em **Gerar tokens de acesso → Adicionar conta**:
   - entre com @anna.ai.tech;
   - autorize as permissões de publicação, conteúdo e insights;
   - clique em **Gerar token**.
   - O token pode começar com `IGAA` ou `EAA`. Os dois funcionam: o sistema escolhe o endereço da Meta pelo formato.
   - O **IG_USER_ID** aparece abaixo do nome da conta nessa mesma tela (só números).
   - **Se o token começar com `EAA`:** grave também o ID e a chave secreta do app, em **Configurações do app → Básico** ("ID do app" e "Chave secreta do app", clique em Mostrar). Sem eles, o token não renova sozinho.

     ```powershell
     .\.venv\Scripts\python -m anna set META_APP_ID
     ```

     ```powershell
     .\.venv\Scripts\python -m anna set META_APP_SECRET
     ```
5. Grave os dois valores:

   ```powershell
   .\.venv\Scripts\python -m anna set IG_ACCESS_TOKEN
   ```

   ```powershell
   .\.venv\Scripts\python -m anna set IG_USER_ID
   ```

6. Confira. O comando deve mostrar `"username": "anna.ai.tech"` e **não publica nada**:

   ```powershell
   .\.venv\Scripts\python -m anna ig-check
   ```

---

## Passo 5: Cloudflare R2 (10 min)

O R2 guarda a mídia durante a publicação e o "caderno" da operação entre uma execução e outra.

- **Custo:** o Free Tier é de 10 GB, e a operação usa menos de 50 MB.
- **Cartão:** a Cloudflare pode pedir um cartão para ativar o R2, mas não cobra dentro do Free Tier. A decisão é sua.

1. Em **dash.cloudflare.com → R2 Object Storage**, crie **dois** buckets:
   - `anna-media`: em **Configurações → Acesso público → Subdomínio R2.dev → Permitir**, depois copie a URL `https://pub-....r2.dev`;
   - `anna-state`: **deixe privado**, sem acesso público.
2. Em **Gerenciar tokens da API do R2 → Criar token**:
   - permissão **Leitura e gravação de objetos**;
   - aplique aos dois buckets.
3. Grave os 4 valores (o Account ID aparece na página inicial do R2). Rode um comando por vez:

   ```powershell
   .\.venv\Scripts\python -m anna set R2_ACCOUNT_ID
   ```

   ```powershell
   .\.venv\Scripts\python -m anna set R2_ACCESS_KEY_ID
   ```

   ```powershell
   .\.venv\Scripts\python -m anna set R2_SECRET_ACCESS_KEY
   ```

   ```powershell
   .\.venv\Scripts\python -m anna set R2_PUBLIC_BASE_URL
   ```

---

## Passo 6: enviar os segredos para o GitHub

```powershell
.\.venv\Scripts\python -m anna github-secrets
```

O comando lista o que foi enviado e o que ainda está vazio. Pode rodar de novo sempre que gravar uma chave nova.

---

## Como fica a operação (PC desligado)

| Quando | O que acontece no GitHub |
|---|---|
| 05:30 | notícias → checagem em 2 fontes → roteiros → render → peças no seu Telegram (~06:15) |
| a cada 10 min (06h–24h) | lê seus cliques, refaz o que você pediu, publica, coleta métricas |
| 20 min antes de cada horário | entra na fila e **espera até o minuto exato** para publicar o que você aprovou |

**Botões em cada peça:**
- **✅ Aprovar:** publica no horário do slot.
- **✏️ Ajustar:** você responde com o pedido em texto; a nova versão chega em ~15–25 min.
- **🔄 Trocar pauta:** troca a notícia pela próxima verificada do dia.
- **❌ Descartar:** nada vai ao ar nesse horário.

**Regras de segurança:**
- Nada vai ao ar sem o seu ✅.
- O que não for aprovado até 3 h depois do horário expira.
- A **primeira** peça aprovada chega como arquivos para você postar à mão; depois toque em "Já publiquei".
- Warm-up: 1 peça por dia na semana 1, subindo 1 por semana até 5.

**Comandos no bot:** `/status`, `/pausar`, `/retomar`, `/metricas`.

**Modo teste:** em GitHub → Settings → Secrets and variables → Actions → **Variables**, crie `ANNA_DRY_RUN` = `1`. O fluxo roda inteiro, mas nada vai ao Instagram.
