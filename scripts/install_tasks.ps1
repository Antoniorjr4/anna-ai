# ΛNNA.ai — instala a operação diária no Agendador de Tarefas do Windows (custo zero, roda no seu PC).
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1            # instala/atualiza
#   powershell -ExecutionPolicy Bypass -File scripts\install_tasks.ps1 -Remove    # remove tudo
#
# Tarefas criadas (rodam com o SEU usuário, sem janela, só com você logado — é onde está o login do Claude Max):
#   ANNA.ai - Lote diario   05:30 todo dia: radar → fact-check → roteiros → render → revisão no Telegram (acorda o PC)
#   ANNA.ai - Publicacao    5 min antes de cada slot (08:25 · 11:55 · 15:25 · 18:25 · 20:55): publica o aprovado (acorda o PC)
#   ANNA.ai - Ciclo         a cada 5 min: lê seus cliques no Telegram, publica, coleta métricas (não acorda o PC)
param([switch]$Remove)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Pyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$Names = @("ANNA.ai - Lote diario", "ANNA.ai - Publicacao", "ANNA.ai - Ciclo")

foreach ($n in $Names) {
    if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $n -Confirm:$false }
}
if ($Remove) { Write-Host "Tarefas da ANNA.ai removidas."; exit 0 }

if (-not (Test-Path $Pyw)) { throw "Ambiente não encontrado em $Pyw. Rode antes: scripts\setup_windows.ps1" }

# .env: cria a partir do exemplo e grava o caminho do Claude CLI (o Agendador não herda o PATH do terminal)
$Env = Join-Path $Root ".env"
if (-not (Test-Path $Env)) { Copy-Item (Join-Path $Root ".env.example") $Env; Write-Host "Criado .env a partir do .env.example" }
$Claude = Join-Path $env:USERPROFILE ".local\bin\claude.exe"
if (-not (Test-Path $Claude)) { $c = Get-Command claude -ErrorAction SilentlyContinue; if ($c) { $Claude = $c.Source } }
if (Test-Path $Claude) {
    $lines = Get-Content $Env -Encoding UTF8
    $lines = $lines | ForEach-Object { if ($_ -match '^ANNA_CLAUDE_BIN=') { "ANNA_CLAUDE_BIN=$Claude" } else { $_ } }
    [System.IO.File]::WriteAllLines($Env, $lines, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Claude CLI: $Claude"
} else { Write-Warning "Claude CLI não encontrado; defina ANNA_CLAUDE_BIN no .env" }

$User = "$env:USERDOMAIN\$env:USERNAME"
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited

function New-AnnaAction([string]$cmd) { New-ScheduledTaskAction -Execute $Pyw -Argument "-m anna $cmd" -WorkingDirectory $Root }

# 1) Lote diário (até 3 h; acorda o PC)
$s1 = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 3)
Register-ScheduledTask -TaskName $Names[0] -Action (New-AnnaAction "daily") -Principal $Principal -Settings $s1 `
    -Trigger (New-ScheduledTaskTrigger -Daily -At "05:30") -Description "ΛNNA.ai: gera, renderiza e manda o lote do dia para revisão no Telegram" | Out-Null

# 2) Publicação nos slots (acorda o PC 5 min antes; o ciclo espera até o minuto exato)
$s2 = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45)
$slots = @("08:25", "11:55", "15:25", "18:25", "20:55") | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
Register-ScheduledTask -TaskName $Names[1] -Action (New-AnnaAction "tick") -Principal $Principal -Settings $s2 `
    -Trigger $slots -Description "ΛNNA.ai: publica no horário as peças que você aprovou" | Out-Null

# 3) Ciclo a cada 5 min (sem acordar o PC)
$s3 = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$t3 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName $Names[2] -Action (New-AnnaAction "tick") -Principal $Principal -Settings $s3 `
    -Trigger $t3 -Description "ΛNNA.ai: lê cliques do Telegram, publica, coleta métricas" | Out-Null

Write-Host ""
Write-Host "Instalado. Tarefas:" ; Get-ScheduledTask -TaskName "ANNA.ai*" | Format-Table TaskName, State -AutoSize
Write-Host "Importante: em Opções de Energia > Configurações avançadas > Suspender > 'Permitir temporizadores de ativação' = Habilitar."
Write-Host "Logs: $Root\data\logs\  ·  Remover: scripts\install_tasks.ps1 -Remove"
