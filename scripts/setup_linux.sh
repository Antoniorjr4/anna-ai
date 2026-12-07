#!/usr/bin/env bash
# ΛNNA.ai — setup no WSL Ubuntu / Oracle Cloud Always Free (Ubuntu 22.04/24.04). Custo zero.
#   bash scripts/setup_linux.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1/6 Pacotes do sistema (FFmpeg, Python, fontes)"
sudo apt-get update -y
sudo apt-get install -y ffmpeg python3 python3-venv python3-pip curl git fonts-noto-color-emoji

echo "== 2/6 Node.js 22 LTS via nvm"
if ! command -v node >/dev/null || [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 20 ]; then
  export NVM_DIR="$HOME/.nvm"
  [ -s "$NVM_DIR/nvm.sh" ] || curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
  # shellcheck disable=SC1091
  . "$NVM_DIR/nvm.sh"
  nvm install 22 && nvm alias default 22
fi

echo "== 3/6 Claude Code CLI (assinatura Max, sem API paga)"
command -v claude >/dev/null || curl -fsSL https://claude.ai/install.sh | bash

echo "== 4/6 Ambiente Python"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo "== 5/6 Playwright + Chromium"
.venv/bin/pip install playwright
.venv/bin/python -m playwright install --with-deps chromium

echo "== 6/6 .env"
[ -f .env ] || cp .env.example .env

cat <<'MSG'

Pronto. Falta: rodar `claude` e fazer /login com a conta Max
(em servidor sem navegador: `claude setup-token` numa máquina com navegador e exportar CLAUDE_CODE_OAUTH_TOKEN).
Depois: .venv/bin/python -m anna doctor
MSG
