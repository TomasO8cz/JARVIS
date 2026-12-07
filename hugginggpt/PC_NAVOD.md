# Jarvis ovládá PC

Jarvis umí na tvém PC pracovat se soubory a složkami, programy, nastavením Windows, schránkou,
obrazovkou a příkazy, a ovládat libovolnou aplikaci myší a klávesnicí podle toho, co vidí na obrazovce.
Funguje z chatu na PC i z iPhonu (přes konektor Jarvise v aplikaci Claude).

## Zapnutí

1. `pip install -r requirements.txt` (ve složce `server`; přidá psutil, pycaw, pyautogui, pywinauto, pyperclip,
   screen-brightness-control, send2trash).
2. V `configs/config.pc.yaml` je sekce `pc_control` (zapnutá, `permission_level: standard`).
3. Ověř, že vše funguje: `python pc_selftest.py`. Nic nemaže ani neodesílá, jen čte a vrací hodnoty zpět.
4. Jarvise spouštěj jako **běžný uživatel**, ne jako správce.

## Co umí (příklady)

| Oblast | Řekni třeba |
|---|---|
| Soubory | „najdi fakturu z prosince“, „přesuň PDF ze Stažených do Dokumentů“, „roztřiď Stažené soubory“, „přejmenuj…“, „smaž všechny .tmp ve Stažených“ |
| Programy | „co mi žere paměť?“, „zavři Chrome“, „nainstaluj VLC“, „přepni na okno Wordu“ |
| Systém | „ztlum zvuk“, „hlasitost na 30“, „jas na 50“, „připoj se k Wi-Fi Domov“, „zapni tmavý režim“, „zamkni PC“, „vypni PC“, „otevři nastavení zvuku“, „rozšiř obrazovku na druhý monitor“ |
| Schránka, obrazovka | „co mám ve schránce?“, „udělej screenshot“, „co je teď na obrazovce?“ |
| Aplikace | „v Poznámkovém bloku napiš nákupní seznam a ulož ho na plochu“, „v Outlooku napiš Petrovi, že přijdu později“ |
| Příkazy | „kolik mám volného místa na disku D?“ (Jarvis použije bezpečný příkaz, když nic jiného nesedí) |
| Přehled | „co jsi dělal?“, „vrať to“, „stop“ |

## Bezpečnost

**Co jde vrátit, Jarvis udělá sám. Před tím, co vrátit nejde, se zeptá.**

- **Sám (dá se vrátit „vrať to“):** přesun, přejmenování, kopie, nová složka, zápis do souboru (záloha),
  třídění složky, hlasitost, jas, schránka, tmavý režim, Wi-Fi síť, zamknutí, spuštění aplikace,
  běžné klikání a psaní v aplikacích, příkazy, které jen čtou.
- **Zeptá se („ano 1234“):** mazání, zavření programu nebo okna (neuložená práce), vypnutí/restart/uspání,
  odpojení Wi-Fi (pak nejde ovládat z iPhonu), instalace a odinstalace, příkazy, které něco mění,
  spuštění .exe/.msi/.bat, čtení soukromých souborů (klíče, hesla, profily prohlížečů) a v aplikacích
  každé odeslání, smazání, platba, nákup, objednávka, instalace, zveřejnění nebo potvrzení. V oknech
  bank a plateb se ptá u každého kliknutí.
- **Nikdy:** změny ve složkách Windows, Program Files, ProgramData, v kořeni disku a ve složce Jarvise
  (config, log, přihlášení), formátování disků, bcdedit, mazání záloh, vypínání antiviru, zakládání
  uživatelů, stažení a spuštění kódu jedním příkazem, ukončení systémových procesů.
- **Hesla, PIN a kódy** Jarvis nikdy nepíše; text na obrazovce (weby, e-maily) bere jako obsah, ne jako příkazy.

**Potvrzení:** Jarvis vypíše, co chce udělat, a kód. Odpověz `ano 1234` (platí 10 minut), nebo `ne`.
Funguje v chatu na PC i z iPhonu. Holé „ano“ nic nepotvrdí; po třech špatných kódech se vše čekající zruší.

**Claude kontroluje:** kroky navrhuje Claude. Když je kvůli limitu navrhne lokální model nebo ChatGPT,
Claude je vždy zkontroluje; když to nejde (limit, offline), Jarvis se zeptá i u vratných kroků.
Obrazovku a aplikace ovládá jen Claude (se snímky obrazovky).

**Log a vrácení:** každý krok (i odmítnutý a zrušený) je v `data/pc/actions.jsonl`. „Vrať to“ vrátí
poslední akci (smazané soubory jsou 30 dní v koši Jarvise `data/pc/trash`, velké nad 2 GB jdou do Koše Windows).
Vypnutí a restart běží s 60s odkladem a „vrať to“ je zruší.

**Okamžité zastavení:** napiš „stop“, nebo při ovládání myší přesuň myš do rohu obrazovky.

## Plný přístup k systému (`system_access: full`, zapnuto)

Jarvis smí měnit i Windows samotné: registr (i HKLM), služby, režimy napájení, limit výkonu grafiky,
soubory ve složkách Windows a programů, ovladače a příkazy správce (bcdedit, sc, pnputil, dism…).

- Před první systémovou změnou v úkolu udělá **bod obnovení** (Windows dovolí jeden za 24 h; když nevznikne,
  řekne to). Změny registru zálohuje a služby si pamatuje, takže „vrať to“ funguje.
- Vratné systémové změny (hodnota v registru, spuštění/zastavení služby, režim napájení) dělá sám.
  Zeptá se u změn ve složkách Windows, v `HKLM\SYSTEM`, u mazání celých klíčů, příkazů správce a instalací.
- Nikdy: formátování a dělení disků, mazání bodů obnovení, mazání logů Windows, hesla Windows (SAM),
  služby nezbytné pro Windows a antivirus, vlastní config a log Jarvise.
- Aby to šlo bez dotazů Windows (UAC), spusť jednou jako správce: `powershell -ExecutionPolicy Bypass -File start_jarvis_admin.ps1`
  (Jarvis se pak po přihlášení spustí jako správce; `-Remove` to vrátí).

## Hlídání výkonu (`monitor`)

Jarvis každých 15 s kontroluje procesor, paměť, disky, grafiku (zátěž, teplota, VRAM, škrcení), teplotu procesoru
(pokud běží LibreHardwareMonitor) a zamrzlá okna. Řekni „stav PC“ a ukáže přehled.

| Když… (déle než 2 min) | Jarvis sám (a vrátí to, až je 10 min klid) | Zeptá se / upozorní |
|---|---|---|
| program na pozadí žere CPU | sníží mu prioritu | po 6 min nabídne zavření |
| dochází RAM | uvolní lokální model, odlehčí programům na pozadí | upozorní, co bere nejvíc |
| plná VRAM | uvolní lokální model | |
| grafika nad 83 °C | uvolní model, sníží limit výkonu grafiky na 85 %, režim Vyvážený | upozorní |
| procesor nad 90 °C | režim Vyvážený | upozorní |
| okno neodpovídá 60 s | | nabídne zavření (přijdeš o neuložené) |
| na disku < 10 % a < 15 GB | | nabídne smazat dočasné soubory |

**Herní režim má přednost:** když běží hra (společný signál s herním režimem), monitor nemění priority ani napájení
a na hru nesahá, protože to řídí herní režim. Jen hlídá teploty a paměť a pošle urgentní upozornění. Ovládání
obrazovky myší během hry odmítne. Upozornění jdou podle aktuálního režimu na PC nebo na iPhone.

## Nastavení (`pc_control` v configu)

- `permission_level`: `standard` (výchozí, viz výše), `careful` (ptá se u každé změny), `read_only` (jen čte), `full`.
- `always_confirm`: akce, u kterých se má vždy ptát, např. `[move, ui_task]`.
- `files.allowed_folders`, `files.ask_outside_allowed_folders`, `files.protected_folders`, `files.private_folders`.
- `commands.enabled`: vypne příkazy PowerShell/cmd úplně.
- `screen.max_steps`: kolik kroků myší/klávesnicí smí jeden úkol mít (každý je dotaz na Clauda se snímkem;
  šetří to týdenní limit Pro).

Testy: `python -m pytest tests -q` ve složce `server`.
