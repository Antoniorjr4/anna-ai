# ΛNNA.ai — Fábrica autônoma de conteúdo

Linha de produção para o Instagram da ΛNNA.ai: radar de notícias com fact-check → roteiros → carrosséis e Reels renderizados por código → aprovação em 1 clique no Telegram → publicação pela API oficial da Meta → métricas que realimentam o sistema.

## Status

| Fase | Entrega | Estado |
|---|---|---|
| 1 | Marca, design system, arquitetura, checklist | ✅ aprovada (stack revista para custo zero) |
| 2 | Repositório, banco, Radar + Fact-check, Motor Editorial, 1º lote de 5 roteiros | ✅ aprovada |
| 3 | Renderizador de carrossel (Playwright) e Reels (FFmpeg), 5 arquivos finais | ✅ aprovada ([relatório](docs/04-relatorio-fase3.md)) |
| 4 | Bot de aprovação, publicador Graph API + warm-up, métricas, deploy com um comando | ✅ código entregue (GitHub Actions) — configuração em andamento ([guia](docs/05-setup-fase4.md)) |

## Rodar (custo extra zero — usa o Claude Code CLI logado na assinatura)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
.\.venv\Scripts\python -m anna doctor
.\.venv\Scripts\python -m anna batch
.\.venv\Scripts\python -m anna render --date AAAA-MM-DD   # Fase 3: MP4 + JPEG
.\.venv\Scripts\python -m anna daily                     # Fase 4: lote + render + revisão no Telegram
.\.venv\Scripts\python -m anna tick                      # Fase 4: cliques, publicação no horário, métricas
# Produção: GitHub Actions (.github/workflows/daily.yml e tick.yml) — PC pode ficar desligado
.\.venv\Scripts\python -m pytest -q
```

Saída de cada lote: `output/AAAA-MM-DD/LOTE.md` (para revisão), `lote.json` e `pecas/*.json`. Mídia final: `output/AAAA-MM-DD/midia/<slot>/` (`reel.mp4` + `cover.jpg` + `qa.json`, ou `slide_NN.jpg`).

## Documentos da Fase 1

- [docs/01-brand-bible.md](docs/01-brand-bible.md) — paleta, tipografia, Λ, grids e zonas seguras, voz, perfil
- [brand/brand-board.html](brand/brand-board.html) — prévia visual (abrir no navegador)
- [brand/tokens.json](brand/tokens.json) — tokens consumidos pelos renderizadores
- [docs/02-arquitetura.md](docs/02-arquitetura.md) — fluxo, módulos, relógio diário, warm-up, stacks e custos
- [docs/03-checklist-fase2.md](docs/03-checklist-fase2.md) — decisões e credenciais necessárias
