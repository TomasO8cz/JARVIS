#!/bin/bash
# Zastaví Jarvise a odebere jeho automatické spuštění. Data, přihlášení, Ollama ani modely nemaže.
# Stops Jarvis and removes its autostart. Keeps data, sign-ins, Ollama and the models.
set -euo pipefail
SERVER="$(cd "$(dirname "${BASH_SOURCE[0]}")/../server" && pwd)"
PY="$SERVER/.venv/bin/python"; [ -x "$PY" ] || PY=python3
(cd "$SERVER" && "$PY" -m jarvis_platform.launchd uninstall)
echo "Hotovo. Úplné smazání: smaž složku $(cd "$SERVER/../.." && pwd) (v $SERVER/data jsou přihlášení)."
