#!/bin/bash
# Dvojklik ve Finderu otevře Terminál a spustí instalaci. / Double-click in Finder to install.
cd "$(dirname "$0")" && ./install_mac.sh "$@"
echo; read -r -p "Stiskni Enter pro zavření / press Enter to close…" _
