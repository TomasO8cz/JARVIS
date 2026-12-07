# ORION na Macu

Asistent se teď jmenuje ORION. Jméno jde kdykoli změnit v `assistant_name` (configs/config.pc.yaml) a Mac ho převezme, včetně textů instalace.

ORION běží i na macOS 13 Ventura a novějším. Nejlépe na Macu s Apple Silicon (M1 až M5), na Intel Macu taky, jen lokální model jede na procesoru, takže je pomalejší. Všechno, co umí ve Windows, má na Macu svůj protějšek. Windows verze zůstala beze změny.

## Instalace

1. Stáhni repozitář (zelené tlačítko Code → Download ZIP, nebo `git clone`).
2. Ve Finderu otevři složku `hugginggpt/macos` a dvakrát klikni na **Instalovat ORION.command**. (Když macOS napíše, že soubor je od neznámého vývojáře: pravý klik → Otevřít → Otevřít.) Nebo v Terminálu `./install_mac.sh`.
3. Skript sám nainstaluje Homebrew (zeptá se na heslo k Macu), Python 3.12, Ollamu, Node, Claude Code a Codex, vybere lokální model podle paměti Macu, stáhne ho a nastaví, aby se ORION spouštěl po přihlášení.
4. Jednou se přihlas: v Terminálu `claude` (tvoje předplatné Pro) a `codex login` (ChatGPT).
5. Povol oprávnění (viz níže) a zkontroluj to: `cd hugginggpt/server && .venv/bin/python pc_selftest.py`.

Volby skriptu: `--experts` přidá lokální expertní modely (PyTorch na Metal, chce 24 GB+ a hodně místa), `--tailscale` přidá Tailscale pro ovládání z iPhonu, `--no-models` přeskočí stažení modelu. Skript jde spustit znovu kdykoli, slouží i jako aktualizace. Odinstalace: `./uninstall_mac.sh` (data a přihlášení nechá).

## Jaký lokální model dostane který Mac

Na Macu sdílí grafika paměť s macOS a aplikacemi (unified memory) a standardně smí použít asi dvě třetiny paměti. Proto `configs/config.mac.yaml` má `local.model: auto` a ORION vybírá takhle:

| Paměť Macu | Lokální model | Kontext | Expertní modely |
|---|---|---|---|
| 8 GB | qwen3:4b | 4k | online |
| 16 GB | qwen3:8b (jako PC s RTX 4060) | 8k | online nebo jeden po druhém |
| 24–36 GB | qwen3:14b | 16k | lokálně (standard) |
| 48 GB a víc | qwen3:32b | 32k | lokálně (standard, od 96 GB full) |

Model vybírá stejná tabulka jako na PC (`tiers.py`, větev pro unified memory), jen podle paměti Macu místo paměti grafické karty. Co ORION na tvém Macu našel: `.venv/bin/python -m jarvis_platform.hardware`. Chceš jiný model? Napiš ho do `local.model` v `config.mac.yaml`.

## Oprávnění, která macOS chce

ORION běží na pozadí jako Python, jehož cestu vypíše instalace. V **Nastavení → Soukromí a zabezpečení** mu povol:

- **Plný přístup k disku**: čtení Zpráv, hovorů a knihovny Fotek.
- **Zpřístupnění**: klávesnice, myš, okna aplikací.
- **Nahrávání obrazovky**: snímky obrazovky a ovládání aplikací přes obrazovku.
- **Automatizace**: macOS se zeptá sám, když ORION poprvé ovládá Zprávy, Hudbu nebo System Events. Klikni na Povolit.

Po změně oprávnění Jarvise restartuj: `launchctl kickstart -k gui/$(id -u)/cz.jarvis-assistant.server`. Aplikace Hub vidí chybějící oprávnění na adrese `GET /platform`.

## iPhone: skutečné iMessage a hovory

Na Macu přihlášeném ke stejnému Apple ID jako iPhone ORION používá přímo Zprávy a FaceTime (žádný Phone Link):

- **Co ti kdo psal**: čte nové iMessage a SMS ze Zpráv na Macu a příchozí i zmeškané hovory. Jména bere z Kontaktů na Macu.
- **Poslat zprávu**: připraví ji, ukáže ti komu a co, a pošle až po „pošli“. Nejdřív iMessage, když to nejde, SMS.
- **Zavolat**: otevře hovor přes iPhone (FaceTime na Macu se zeptá, jestli volat). `apps.iphone.call_via` přepne na FaceTime audio nebo video.

Na iPhonu zapni: Nastavení → Aplikace → Zprávy → **Přeposílání textových zpráv** → tvůj Mac, a Nastavení → Aplikace → Telefon → **Hovory na jiných zařízeních** → tvůj Mac.

## iCloud

- **Kalendář a kontakty**: stejně jako na PC, `python apps_setup.py login icloud` (heslo pro aplikace).
- **Fotky**: přímo z knihovny Fotek, se skutečným datem pořízení. Když máš zapnuté „Optimalizovat úložiště Macu“, ORION vidí jen fotky stažené v Macu.
- **iCloud Drive**: složka `~/Library/Mobile Documents/com~apple~CloudDocs`.

## Režimy a Soustředění (Focus)

Režimy (normální, herní, škola, práce, noc) fungují jako na PC, oznámení chodí do Oznamovacího centra nebo na iPhone přes ntfy. Soustředění může jiná aplikace zapnout jen přes Zkratky, proto:

1. V aplikaci **Zkratky** vytvoř zkratku, např. „ORION Focus Hraní“, s akcí **Nastavit Soustředění** (Nerušit, zapnout). A druhou „ORION Focus Vypnout“ (Soustředění vypnout).
2. Do `config.mac.yaml` k režimu dopiš `focus_shortcut: "ORION Focus Hraní"` (u `normal` tu vypínací).

Herní režim na Macu: lokální model uvolní paměť, Mac během hry neusne (`caffeinate`), Ollama a ORION dostanou nižší prioritu a vybrané aplikace se slušně ukončí (jako Cmd+Q). Plány napájení macOS nemá. Zvýšit prioritu hry jde jen s právy roota, a to ORION nedělá. Hry do `modes.game.games` piš jako názvy procesů z Monitoru aktivity, nebo cestou k aplikaci (`/Applications/Hra.app`), nebo při hraní řekni „tohle je hra“.

## Ovládání Macu

Hlasitost, Wi-Fi, uspání, zamknutí, vypnutí (za 60 s, jde zrušit „vrať to“), tmavý režim, schránka, okna aplikací, stránky Nastavení, snímky obrazovky, psaní, klávesové zkratky (Cmd), příkazy v zsh a instalace aplikací přes Homebrew (`brew install`, potvrzuje se). Jas obrazovky jde nastavit přesně s nástrojem `brightness`, který instalace přidá. Jinak ORION mačká klávesy jasu. Rozšíření nebo zrcadlení monitorů macOS příkazem nedovolí, ORION otevře Nastavení → Displeje.

Bezpečnost platí stejně jako ve Windows: systémové složky (`/System`, `/Library`, `/Applications`, `/usr`…) a ORION sám jsou nedotknutelné, klíčenka, Zprávy, Mail a profily prohlížečů jsou soukromé, `sudo`, `diskutil erase`, `csrutil`, `curl … | sh` a podobné příkazy nikdy neběží. Co nejde vrátit, čeká na „ano <kód>“.

## Co je otestované a co potřebuje skutečný Mac

Otestováno bez Macu (`python -m pytest tests`, 45 testů macOS): výběr modelu podle paměti, načtení `config.mac.yaml`, všechny příkazy, které ORION pouští (osascript, networksetup, open, brew, shortcuts, launchctl), čtení databází Zpráv, hovorů, Kontaktů a Fotek (testovací kopie se stejnými tabulkami), posílání zpráv až po potvrzení, režimy se Soustředěním a caffeinate, autostart (plisty) a celá cesta požadavku „ztlum na 20“ až k AppleScriptu.

Ověřit na skutečném Macu je potřeba: že macOS přijme skripty AppleScriptu a ukáže dotazy na oprávnění, převod snímků z Retiny, výstup `networksetup` a `system_profiler` na tvé verzi macOS, odeslání iMessage a hovor přes iPhone. Na to je `pc_selftest.py` a `apps_setup.py check`.

**Balíček .pkg nebo .dmg**: aby ho macOS otevřel bez varování, musí být podepsaný a notarizovaný přes Apple Developer Program, který je placený (99 USD ročně). Proto je zatím instalace skriptem a dvojklikem na `Instalovat ORION.command`. Podepsaný balíček udělám, až to schválíš.
