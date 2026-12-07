# Starts Jarvis in the background: Ollama, the model server (8005), the main server (8004),
# the web window (9999) and, if set up, the iPhone connector (8010). Already running parts are left alone.
#   start-jarvis.ps1          (autostart: starts quietly)
#   start-jarvis.ps1 -Open    (desktop icon: also opens the chat window)
# Settings come from hugginggpt\server\data\installer\launch.json, written by the installer.
param([switch]$Open)
$ErrorActionPreference = "Continue"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$launchFile = Join-Path $root "hugginggpt\server\data\installer\launch.json"
if (-not (Test-Path $launchFile)) {
    Write-Host "Jarvis is not installed yet: run installer\install.ps1"
    exit 1
}
$launch = Get-Content $launchFile -Raw -Encoding UTF8 | ConvertFrom-Json
$logs = Join-Path $launch.server "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$env:PYTHONUTF8 = "1"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"

function Up([string]$url) {
    try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true }
    catch { return [bool]$_.Exception.Response }  # any HTTP answer means the server runs
}
function Wait-Up([string]$url, [int]$seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) { if (Up $url) { return $true }; Start-Sleep -Seconds 2 }
    return $false
}
function Start-Hidden([string]$name, [string]$file, [string[]]$arguments, [string]$dir) {
    Start-Process -FilePath $file -ArgumentList $arguments -WorkingDirectory $dir -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs "$name.out.log") -RedirectStandardError (Join-Path $logs "$name.err.log") | Out-Null
}

# 1) Ollama (local LLM)
if (-not (Up "http://127.0.0.1:11434/api/version")) {
    $app = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
    if (Test-Path $app) { Start-Process $app -WindowStyle Hidden }
    elseif (Get-Command ollama -ErrorAction SilentlyContinue) { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden }
    Wait-Up "http://127.0.0.1:11434/api/version" 60 | Out-Null
}

# 2) expert models (loaded on demand, so this starts in seconds)
if (-not (Up "http://127.0.0.1:8005/running")) {
    Start-Hidden "models_server" $launch.python @("models_server.py", "--config", "`"$($launch.config)`"") $launch.server
    Wait-Up "http://127.0.0.1:8005/running" 180 | Out-Null
}

# 3) Jarvis itself
if (-not (Up "http://127.0.0.1:8004/mode") -and -not (Up "http://127.0.0.1:8004/tasks")) {
    Start-Hidden "jarvis" $launch.python @("awesome_chat.py", "--config", "`"$($launch.config)`"", "--mode", "server") $launch.server
}

# 4) web window
if ((Test-Path (Join-Path $launch.web_dist "index.html")) -and -not (Up "http://127.0.0.1:9999/")) {
    Start-Hidden "web" $launch.python @("-m", "http.server", "9999", "--bind", "127.0.0.1", "--directory", "`"$($launch.web_dist)`"") $launch.server
}

# 5) iPhone connector (Tailscale Funnel publishes only this port)
if ($launch.iphone -and (Test-Path (Join-Path $launch.remote "config.yaml")) -and -not (Up "http://127.0.0.1:8010/")) {
    Start-Hidden "remote" $launch.python @("jarvis_mcp.py") $launch.remote
    if (Get-Command tailscale -ErrorAction SilentlyContinue) { tailscale funnel --bg localhost:8010 | Out-Null }
}

if ($Open) {
    Wait-Up "http://127.0.0.1:8004/tasks" 120 | Out-Null
    if (Test-Path (Join-Path $launch.web_dist "index.html")) {
        Wait-Up "http://127.0.0.1:9999/" 20 | Out-Null
        Start-Process "http://127.0.0.1:9999/"
    } elseif (Test-Path $launch.hub) {
        Start-Process $launch.pythonw -ArgumentList @("`"$($launch.hub)`"", "--config", "`"$($launch.config)`"")
    }
}
