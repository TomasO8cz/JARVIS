# Starts the JARVIS connector for the Claude apps and publishes it through Tailscale Funnel.
# Run in PowerShell from hugginggpt\remote:  .\start_remote.ps1
# JARVIS itself (awesome_chat.py --mode server) and Ollama must run as well.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "config.yaml")) {
    Copy-Item "config.example.yaml" "config.yaml"
    Write-Host "Vytvořen config.yaml. Vyplň v něm public_url a spusť skript znovu. / Created config.yaml: fill in public_url."
    exit 1
}
if (-not (Test-Path ".venv")) {
    py -3 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
}
if (-not (Test-Path "data\oauth_state.json")) {
    .\.venv\Scripts\python.exe jarvis_mcp.py --set-password
}

if (-not (Test-Path "..\web\dist\index.html") -and (Get-Command npm -ErrorAction SilentlyContinue)) {
    Push-Location ..\web
    npm install
    npm run build:phone
    Pop-Location
}

$port = (Select-String -Path config.yaml -Pattern '^\s*port:\s*(\d+)' | Select-Object -First 1).Matches.Groups[1].Value
if (-not $port) { $port = 8010 }
if (Get-Command tailscale -ErrorAction SilentlyContinue) {
    # Only this port is published; JARVIS (8004), the models (8005) and Ollama stay private.
    tailscale funnel --bg "localhost:$port"
    tailscale funnel status
} else {
    Write-Host "Tailscale nenalezen: nainstaluj ho z https://tailscale.com/download nebo použij Cloudflare Tunnel (README.cs.md)."
}
.\.venv\Scripts\python.exe jarvis_mcp.py
