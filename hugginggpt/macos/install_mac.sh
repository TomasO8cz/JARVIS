#!/bin/bash
# Instalace asistenta ORION na Mac / Installs the ORION assistant on a Mac (macOS 13+, Apple Silicon or Intel).
# Jméno se bere z assistant_name v configs/config.pc.yaml (nebo config.mac.yaml), jde změnit.
#
#   ./install_mac.sh              # základ: Claude, ChatGPT, lokální model (Ollama), aplikace, ovládání Macu
#   ./install_mac.sh --experts    # i lokální expertní modely (PyTorch na Metal/MPS); potřebuje 24 GB+ a hodně místa
#   ./install_mac.sh --tailscale  # i Tailscale pro ovládání z iPhonu
#   ./install_mac.sh --no-models  # bez stahování modelu do Ollamy
#
# Co dělá: Homebrew (pokud chybí) -> python@3.12, ollama, node -> virtuální prostředí a balíčky ->
# Claude Code a Codex CLI -> model podle paměti Macu -> automatické spuštění po přihlášení (launchd)
# -> otevře v Nastavení stránky oprávnění, která asistent potřebuje.
# Nic nemaže a dá se znovu spustit kdykoli (aktualizace). Odinstalace: ./uninstall_mac.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER="$(cd "$HERE/../server" && pwd)"
WEB="$(cd "$HERE/../web" && pwd)"
# assistant_name from the configs (config.mac.yaml wins over config.pc.yaml), ORION if unset
NAME="$(grep -hE '^assistant_name:' "$SERVER/configs/config.mac.yaml" "$SERVER/configs/config.pc.yaml" 2>/dev/null \
  | head -1 | sed -E 's/^assistant_name:[[:space:]]*//; s/[[:space:]]*#.*$//; s/^["'"'"']//; s/["'"'"']$//')"
NAME="${NAME:-ORION}"
EXPERTS=0; TAILSCALE=0; MODELS=1
for arg in "$@"; do
  case "$arg" in
    --experts) EXPERTS=1 ;;
    --tailscale) TAILSCALE=1 ;;
    --no-models) MODELS=0 ;;
    -h|--help) sed -n 2,15p "$0"; exit 0 ;;
    *) echo "Neznámý parametr / unknown option: $arg"; exit 2 ;;
  esac
done

say() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
[ "$(uname -s)" = "Darwin" ] || { echo "Tenhle skript je pro macOS. / This script is for macOS."; exit 1; }
MACOS_MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
[ "$MACOS_MAJOR" -ge 13 ] || echo "Upozornění: $NAME je testovaný na macOS 13 a novějším. / Warning: tested on macOS 13+."
say "Instaluji asistenta $NAME / installing $NAME"
[ "$(id -u)" -ne 0 ] || { echo "Nespouštěj přes sudo. / Do not run with sudo."; exit 1; }

say "Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Instaluji Homebrew (https://brew.sh), zeptá se na heslo k Macu. / Installing Homebrew, it asks for your Mac password."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
brew --version | head -1

say "Programy / Programs: python@3.12, ollama, node"
brew install python@3.12 ollama node
brew install brightness 2>/dev/null || true   # jas vestavěné obrazovky (nepovinné) / built-in screen brightness (optional)
if [ "$TAILSCALE" = 1 ]; then brew install --cask tailscale; fi
PY="$(brew --prefix python@3.12)/bin/python3.12"

say "Python: $SERVER/.venv"
[ -d "$SERVER/.venv" ] || "$PY" -m venv "$SERVER/.venv"
VPY="$SERVER/.venv/bin/python"
"$VPY" -m pip install --upgrade pip wheel >/dev/null
# Základ bez těžkých balíčků expertních modelů (git+ verze diffusers/transformers, espnet, asteroid, speechbrain).
CORE="$(mktemp)"
grep -vE '^\s*(git\+|espnet|espnet_model_zoo|asteroid|speechbrain|pytesseract|gradio|datasets|timm|accelerate|pydub|typeguard)' \
  "$SERVER/requirements.txt" > "$CORE"
"$VPY" -m pip install -r "$CORE"
rm -f "$CORE"
"$VPY" -m pip install pyyaml
if [ "$EXPERTS" = 1 ]; then
  say "Expertní modely / expert models (PyTorch s Metal/MPS)"
  "$VPY" -m pip install torch torchvision torchaudio   # na Macu má PyTorch MPS v základní verzi
  "$VPY" -m pip install -r "$SERVER/requirements.txt" || echo "Některé expertní balíčky se na Macu nenainstalovaly; ty úlohy poběží online."
fi

say "Hardware"
(cd "$SERVER" && "$VPY" -m jarvis_platform.hardware) || true
MODEL="$(cd "$SERVER" && "$VPY" -c 'from jarvis_platform.hardware import recommend; print(recommend()["model"])')"
CONTEXT="$(cd "$SERVER" && "$VPY" -c 'from jarvis_platform.hardware import recommend; print(recommend()["context_length"])')"
VISION="$(cd "$SERVER" && "$VPY" -c 'from jarvis_platform.hardware import recommend; print(recommend()["vision_model"] or "")')"
echo "Lokální model / local model: $MODEL (kontext $CONTEXT), obrázky / vision: ${VISION:-žádný}"

say "Claude Code a Codex CLI"
command -v claude >/dev/null 2>&1 || npm install -g @anthropic-ai/claude-code
command -v codex >/dev/null 2>&1 || npm install -g @openai/codex
echo "Přihlášení (jednou): spusť 'claude' a 'codex login'. / Sign in once: run 'claude' and 'codex login'."

say "Automatické spuštění / autostart (launchd)"
(cd "$SERVER" && "$VPY" -m jarvis_platform.launchd install --python "$VPY" --context-length "$CONTEXT")

if [ "$MODELS" = 1 ]; then
  say "Stahuji model do Ollamy / pulling the model: $MODEL"
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s http://127.0.0.1:11434/api/version >/dev/null && break; sleep 2; done
  ollama pull "$MODEL" || echo "Stažení se nepovedlo, zkus později: ollama pull $MODEL"
  [ -z "$VISION" ] || ollama pull "$VISION" || echo "Zkus později: ollama pull $VISION"
fi

if [ -f "$WEB/package.json" ] && [ ! -f "$WEB/dist/index.html" ]; then
  say "Webové rozhraní / web client"
  (cd "$WEB" && npm install && (npm run build:phone || npm run build)) || echo "Web se nesestavil; $NAME funguje i bez něj."
fi

say "Oprávnění macOS / macOS permissions"
REAL_PY="$("$VPY" -c 'import os, sys; print(os.path.realpath(sys.executable))')"
cat <<TEXT
$NAME běží na pozadí jako tenhle Python: / $NAME runs in the background as this Python:
  $REAL_PY
V Nastavení → Soukromí a zabezpečení mu povol (tlačítko +, Cmd+Shift+G a vlož cestu výše):
  • Plný přístup k disku – Zprávy, hovory, knihovna Fotek
  • Zpřístupnění – klávesnice, myš, okna aplikací
  • Nahrávání obrazovky – snímky a čtení obrazovky
  • Automatizace – macOS se zeptá sám při prvním ovládání Zpráv, Hudby, System Events
Pak asistenta restartuj / then restart it: launchctl kickstart -k gui/$(id -u)/cz.jarvis-assistant.server
TEXT
open "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles" || true

say "Hotovo / Done"
echo "Kontrola / check:  cd \"$SERVER\" && .venv/bin/python pc_selftest.py && .venv/bin/python apps_setup.py check"
echo "Logy / logs:       ~/Library/Logs/$NAME/"
echo "$NAME je připravený. / $NAME is ready."
