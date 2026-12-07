# ΛNNA.ai — setup local no Windows (custo zero). Rode no PowerShell, na raiz do projeto:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Have($cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

Write-Host "== 1/6 Node.js 22 LTS (Playwright/ferramentas JS da Fase 3)"
$nodeOk = $false
if (Have node) { $v = (node -v).TrimStart("v").Split(".")[0]; $nodeOk = [int]$v -ge 20 }
if (-not $nodeOk) {
    if (Have nvm) { nvm install 22; nvm use 22 }
    else { winget install --id OpenJS.NodeJS.LTS -e --accept-source-agreements --accept-package-agreements }
}

Write-Host "== 2/6 FFmpeg"
if (-not (Have ffmpeg)) { winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements }

Write-Host "== 3/6 Claude Code CLI (usa a assinatura Max, sem API paga)"
if (-not (Have claude)) { Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression }

Write-Host "== 4/6 Ambiente Python"
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt

Write-Host "== 5/6 Playwright + Chromium (renderização dos carrosséis)"
.\.venv\Scripts\python -m pip install playwright
.\.venv\Scripts\python -m playwright install chromium

Write-Host "== 6/6 .env"
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Criado .env a partir de .env.example" }

Write-Host ""
Write-Host "Pronto. Falta só: abrir um terminal novo, rodar 'claude' e fazer /login com a conta Max."
Write-Host "Depois: .\.venv\Scripts\python -m anna doctor"
