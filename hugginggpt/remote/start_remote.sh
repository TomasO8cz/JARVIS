#!/bin/bash
# Starts the JARVIS connector for the Claude apps and publishes it through Tailscale Funnel (macOS/Linux).
# Run from hugginggpt/remote:  ./start_remote.sh
# JARVIS itself (awesome_chat.py --mode server) and Ollama must run as well (on a Mac: launchd does that).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
if [ ! -f config.yaml ]; then
  cp config.example.yaml config.yaml
  echo "Vytvořen config.yaml. Vyplň v něm public_url a spusť skript znovu. / Created config.yaml: fill in public_url."
  exit 1
fi
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
[ -f data/oauth_state.json ] || .venv/bin/python jarvis_mcp.py --set-password
if [ ! -f ../web/dist/index.html ] && command -v npm >/dev/null 2>&1; then
  (cd ../web && npm install && npm run build:phone)
fi
PORT="$(grep -E '^\s*port:\s*[0-9]+' config.yaml | head -1 | grep -oE '[0-9]+' || true)"; PORT="${PORT:-8010}"
TS="$(command -v tailscale || echo /Applications/Tailscale.app/Contents/MacOS/Tailscale)"
if [ -x "$TS" ]; then
  # Only this port is published; JARVIS (8004), the models (8005) and Ollama stay private.
  "$TS" funnel --bg "localhost:$PORT"
  "$TS" funnel status
else
  echo "Tailscale nenalezen: brew install --cask tailscale, nebo použij Cloudflare Tunnel (README.cs.md)."
fi
exec .venv/bin/python jarvis_mcp.py
