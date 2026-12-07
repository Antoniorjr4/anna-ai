# Relatório da Fase 3: renderizadores e os 5 primeiros arquivos finais

Lote auditado: **2026-12-07**. Para regerar: `.\.venv\Scripts\python -m anna render --date 2026-12-07`. O lote inteiro leva cerca de 5 minutos e não faz nenhuma chamada ao Claude.

## Arquivos para auditoria

| Horário | Peça | Arquivo | Duração / slides | LUFS | True peak | Tamanho |
|---|---|---|---|---|---|---|
| 08:30 | Reel: OpenAI + Anthropic e a criptografia | [reel.mp4](../output/2026-12-07/midia/08h30_reel_radar/reel.mp4) · [capa](../output/2026-12-07/midia/08h30_reel_radar/cover.jpg) | 57,3 s | −15,9 | −2,6 dBTP | 5,0 MB |
| 12:00 | Carrossel: Pixel Tag vs SmartTag 3 | [slides](../output/2026-12-07/midia/12h00_carousel_deepdive/) | 8 slides | — | — | JPEG q95 |
| 15:30 | Reel: vazamento do Core 9 2800HX (rumor) | [reel.mp4](../output/2026-12-07/midia/15h30_reel_hardware_games/reel.mp4) · [capa](../output/2026-12-07/midia/15h30_reel_hardware_games/cover.jpg) | 61,2 s | −15,9 | −2,3 dBTP | 5,3 MB |
| 18:30 | Post: Apex Neural Rendering | [slides](../output/2026-12-07/midia/18h30_post_viral/) | 5 slides | — | — | JPEG q95 |
| 21:00 | Reel: Ethereum Foundation e a curva BN254 | [reel.mp4](../output/2026-12-07/midia/21h00_reel_tendencia/reel.mp4) · [capa](../output/2026-12-07/midia/21h00_reel_tendencia/cover.jpg) | 59,3 s | −15,9 | −1,5 dBTP | 5,6 MB |

Os 3 Reels passaram em todas as 9 checagens automáticas. Os resultados ficam no `qa.json` de cada pasta e em `midia/render_report.json`. As checagens são:

- 1080×1920, 30 fps;
- H.264 yuv420p, AAC 48 kHz;
- duração entre 15 e 90 s, arquivo com menos de 100 MB;
- −16 ±1 LUFS, true peak ≤ −1 dBTP;
- capa gerada.

## Como cada Reel é montado (custo R$ 0)

1. **Narração:** cada trecho (gancho, beats, fechamento) é sintetizado separadamente no edge-tts, voz `pt-BR-ThalitaMultilingualNeural`, com os tempos de cada palavra. Se ela falhar, entram FranciscaNeural e depois o Piper offline.
2. **Cards:** cada trecho vira um card HTML 1080×1920 renderizado no Playwright. Os tipos possíveis:
   - tipográfico;
   - card de dados (o valor novo em laranja, o antigo em neutro);
   - barras (novo = signal, referência = cobalt);
   - declaração atribuída;
   - captura real da página-fonte.
3. **Captura de fonte:** screenshot real da matéria, sem banners de cookie e overlays, rolado até o título. Se o site bloquear (403, Cloudflare, captcha), o sistema passa sozinho para a próxima fonte confirmada.
   - Exemplo neste lote: a techpowerup devolveu 403, então entrou a wccftech.
   - Se nenhuma fonte responder, o card vira tipográfico.
4. **Legendas:** ASS palavra a palavra em Sora ExtraBold, dentro da caixa segura (y 1080–1360). A palavra falada fica em laranja. Os blocos têm até 2×3 palavras e quebram no fim de cada frase.
5. **Trilha:** instrumental própria, sintetizada no FFmpeg (progressão Am–F–C–G). Não usa música de terceiros, então não há risco de direitos autorais.
6. **Mixagem:** ducking por sidechaincompress (ataque 80 ms, release 350 ms) e loudnorm em duas passadas, com alvo de −16 LUFS e −1,5 dBTP.
7. **Encerramento:** o Λ é montado em 3 traços (paper → cobalt → signal) e aparece com a assinatura ΛNNA.ai, em 1,35 s.
8. **Codificação:** uma única passada H.264 high, CRF 18, com `+faststart` (pronto para a Graph API).

## Decisões que tomei enquanto você dormia

- **Sem chave do Pexels:** os beats de b-roll usam o fundo de grade da marca, sem foto. O código do Pexels já existe e é ativado sozinho quando `PEXELS_API_KEY` (gratuita) estiver no `.env`.
- **Aspas tiradas do "quote_card":** a frase "NIST pós-quântico: não afetado" é uma paráfrase. Aspas sugeririam citação literal, o que vai contra a regra de não inventar. Ela virou declaração com barra laranja, e a atribuição fica na narração.
- **Cor do destaque:** a primeira versão pintava de laranja o valor antigo (800 MHz). Corrigi: agora o laranja vai sempre para o valor novo.
- **Fonte das legendas:** a primeira versão caía para Arial sem avisar. O problema foi detectado no log do libass e corrigido para Sora ExtraBold.
- **Rodapé dos carrosséis:** agora mostra até 3 domínios confirmados e a data da checagem.

## Limitações conhecidas (para você julgar na auditoria)

- **Cards estáticos com cortes secos:** o movimento vem das legendas palavra a palavra. Animação de entrada e zoom lento nas capturas ficam como melhoria opcional (+1 h de render por lote não vale; dá para fazer leve).
- **Reels de 57–61 s:** a duração segue o roteiro. Se você preferir 30–45 s, ajusto a meta de palavras do Motor Editorial.
- **Carrossel Pixel Tag vs SmartTag 3:** fica fora do posicionamento da marca (já tinha sinalizado na Fase 2). Recomendo descartar.
- **Pendências ainda não verificadas:** o @ `anna.ai.tech` não foi checado no Instagram, e a voz Thalita precisa da sua escuta.

## Próximo passo

A Fase 4 (bot de aprovação no Telegram, publicador Graph API com warm-up, agendador e métricas) só começa com a sua aprovação desta fase.

## Revisão 2: ajustes pedidos na auditoria (ritmo, informação visual, música)

| Reel | Antes | Agora | LUFS | Tamanho |
|---|---|---|---|---|
| 08:30 OpenAI + Anthropic | 57,3 s | 49,4 s | −16,0 | 6,5 MB |
| 15:30 Core 9 2800HX | 61,2 s | 53,3 s | −15,9 | 9,6 MB |
| 21:00 BN254 | 59,3 s | 51,3 s | −16,0 | 9,0 MB |

- **Voz corrida:** a fala ficou mais rápida (+15%). As pausas entre palavras com mais de 0,14 s caem para cerca de 0,1 s, sem cortar fonemas, usando os tempos de cada palavra. O silêncio do começo e do fim de cada trecho saiu, e a emenda entre trechos é de 0,06 s.
- **Animação quadro a quadro:** cada card é um HTML animado, capturado a 30 fps no Playwright e enviado direto para o FFmpeg. Os elementos:
  - entrada rápida a cada troca de card;
  - título revelado palavra a palavra;
  - linhas da tabela que aparecem quando a narração fala o valor;
  - barras que crescem;
  - captura da fonte rolando devagar pela matéria;
  - zoom lento no fundo;
  - barra de progresso.
- **Mais informação visual:** as páginas-fonte reais entram desfocadas como fundo de todos os cards; o desfoque é feito uma vez no FFmpeg. Os números ditos na narração viram destaques que aparecem no instante da fala; é texto literal do roteiro, nada inventado. Cada trecho ganhou um rótulo ("OS NÚMEROS", "A FONTE", "CONTEXTO", "E VOCÊ?").
- **Música:** nova trilha própria a 112 BPM (pad, baixo, arpejo, bumbo, chimbal). O volume é calculado a partir da loudness medida: 7 dB abaixo da voz, com ducking leve (razão 3:1) só durante a fala. O trecho só com música agora mede −16,6 LUFS; antes ficava perto de −38.
- **Custo:** cerca de 5 min de render por Reel (Chromium sem GPU, ~120 ms por quadro), ou ~16 min para os 3 Reels de um lote. Roda de madrugada, sem custo.
