# Úplné odstranění ORIONa (včetně herního režimu)

Dvojklik na **`Odinstalovat ORION uplne.bat`** (vedle něj musí ležet `odinstalovat-orion-uplne.ps1`). Zip se nepotřebuje.

- Funguje na celý ORION i na to, co zbylo po dřívější odinstalaci (složka `Herni rezim`, zástupce *ORION herní režim* v Po spuštění, *ORION stav PC* na ploše, běžící `orion_herni_rezim.py`).
- Nanečisto (jen vypíše): `"Odinstalovat ORION uplne.bat" -Nanecisto`.
- Před smazáním vypíše procesy, úlohy, zástupce, obsah složky s velikostmi a **dokumenty a návody**, které ve složce najde. Napiš **ANO**; pak se zeptá, jestli je zkopírovat na plochu do `ORION-dokumenty` (výchozí ano), a jestli odinstalovat Ollamu.
- Herní režim nejdřív zastaví jeho vlastním `--stop`, takže vrátí plán napájení a priority.
- **Budík zůstává:** úloha *Budik Spotify* a složka `T:\ORION local ai\Budik` (log budíku) se nemažou, i když leží ve složce ORIONa. Složka ORIONa tak zůstane jen s `Budik`.
- Nemaže repozitář na GitHubu ani soubory projektu. Programy Git, uv, Node.js, FFmpeg, Claude Code, Codex a Tailscale zůstanou.
- Záznam: soubor `odinstalace-orion-log.txt` na ploše.

---

# (Starší varianta) Odinstalace ORIONa: zůstane jen herní režim


Tímhle ORIONa vypneš a smažeš. Zůstane z něj jen **herní režim s hlídáním výkonu PC**. Je to pořád ORIONův kód a tvoje nastavení, jen bez AI, chatu, Hubu, iPhonu a modelů.

## Co budeš potřebovat

Tři soubory v jedné složce (třeba ve Stažených souborech):

- `Odinstalovat ORION.bat`
- `odinstalovat-orion.ps1`
- `orion-herni-rezim.zip`

Najdeš je ve sdílené složce projektu `odinstalace/` a v repozitáři v `installer/odinstalace/`. Když zip chybí, skript si ho stáhne z GitHubu sám.

## Postup

1. **Nanečisto (doporučeno):** otevři složku se soubory, klikni do adresního řádku, napiš `cmd` a Enter. Pak zadej:
   ```
   "Odinstalovat ORION.bat" -Nanecisto
   ```
   Vypíše, co by smazal, a nic nezmění.
2. **Naostro:** dvojklik na `Odinstalovat ORION.bat`.
3. Windows se zeptá na **práva správce** (ORION mohl běžet jako správce a jeho úlohy jinak nejdou smazat). Povol to.
4. V novém okně uvidíš seznam: procesy, naplánované úlohy, zástupce a autostart, složky s velikostí a modely mimo složku.
5. Napiš **ANO** a Enter. Cokoli jiného odinstalaci zruší a nic se nezmění.
6. Zeptá se, jestli odinstalovat i **Ollamu** (lokální AI) a smazat její modely. Výchozí je ano (Enter); `n` ji nechá.
7. Na konci napíše **Hotovo** a herní režim už běží.

ORION je ve výchozím stavu ve složce `T:\ORION local ai`. Jinou složku zadáš takhle: `"Odinstalovat ORION.bat" -Root "D:\ORION"`.

## Co skript udělá

| Krok | Co se stane |
|---|---|
| 1. Příprava herního režimu | Do `T:\ORION local ai\Herni rezim` rozbalí herní režim a hlídání výkonu z ORIONa, vytvoří mu malé vlastní prostředí Pythonu (přes `uv`, jen 4 malé balíčky) a převezme tvoje nastavení (`config.user.yaml`) a seznam her. Pak ověří, že se spustí. **Když tohle selže, nic se nesmaže.** |
| 2. Zastavení | Zastaví všechny procesy ORIONa (servery, web, Hub, iPhone, Ollamu), smaže naplánované úlohy *ORION (spravce)*, *Jarvis (spravce)*, *Jarvis LoRA* a všechny další, které spouštějí něco z této složky. Smaže zástupce na ploše a v nabídce Start, autostart a zápisy v registru *Run*. Vypne Tailscale Funnel pro iPhone, pokud běžel. |
| 3. Smazání | Smaže ze složky `T:\ORION local ai` **všechno kromě `Herni rezim`**: kód, `.venv` s PyTorchem, učení, expertní modely, Hub, web, iPhone. Smaže i expertní modely ORIONa na jiném disku a jeho modely v mezipaměti Hugging Face. |
| 4. Ollama (volitelné) | Odinstaluje Ollamu, smaže její modely (často desítky GB, i na disku C:) a proměnné `OLLAMA_*`. |
| 5. Spuštění | Přidá herní režim do autostartu (spustí se po každém přihlášení, bez okna a bez práv správce) a hned ho spustí. Na plochu dá zástupce **ORION stav PC**. |

Co **zůstane** nainstalované: Git, uv (Python pro herní režim), Node.js, FFmpeg, Claude Code, Codex a Tailscale. Odebrat je můžeš v *Nastavení → Aplikace*.

Záznam celé odinstalace je v `T:\ORION local ai\Herni rezim\odinstalace-log.txt`.

## Herní režim, který zůstal

Zapne se sám, když běží:

- hra z tvého seznamu (převzatý z ORIONa),
- **Unreal Engine**: `UnrealEditor.exe` (UE5) a `UE4Editor.exe` (UE4).

Co udělá:

- přepne plán napájení na **Vysoký výkon** a po hře vrátí ten původní,
- hře nebo Unrealu dá **vyšší prioritu**,
- uvolní grafiku (pokud ještě běží lokální model v Ollamě),
- u hry shodí ostatní okna na lištu a uloží a zavře Word, Excel a PowerPoint. **U Unrealu ne**, protože v něm pracuješ a okna potřebuješ.
- Všechno vrátí po skončení hry, i když mezitím spadne nebo restartuješ PC.

**Hlídání výkonu** běží pořád: CPU, RAM, zatížení a teplota grafiky, VRAM, místo na discích a zamrzlá okna. Když něco dlouho není v pořádku, sám udělá jen vratné kroky (sníží prioritu programu, který žere procesor, při přehřívání grafiky přepne napájení na Vyvážené) a pak je vrátí. Na ostatní tě upozorní oznámením Windows. Během hry jen hlídá a nic nemění.

### Ovládání

Všechno je ve složce `T:\ORION local ai\Herni rezim`:

| Soubor | K čemu |
|---|---|
| zástupce **ORION stav PC** na ploše (= `Stav PC.cmd`) | jestli je herní režim zapnutý, CPU, RAM, GPU, teploty, disky, poslední události |
| `Pridat hru.cmd` | přidá hru: přetáhni do okna `.exe` hry (nebo napiš název, třeba `cs2.exe`) a Enter |
| `Spustit.cmd` / `Zastavit.cmd` | ručně spustit nebo zastavit (po přihlášení se spustí sám) |
| `configs\config.user.yaml` | nastavení: sekce `modes.game` (hry, plán napájení, priorita, `heavy_apps` s Unrealem) a `pc_control.monitor` (limity teplot a zátěže) |

Další programy, které mají zapínat herní režim jako Unreal (třeba Blender), přidáš do `config.user.yaml`:

```yaml
modes:
  game:
    heavy_apps: [UnrealEditor.exe, UE4Editor.exe, blender.exe]
```

Po změně nastavení spusť `Zastavit.cmd` a `Spustit.cmd`.

Teplotu procesoru Windows samy neukazují. Když ji chceš hlídat, nainstaluj a spusť zdarma LibreHardwareMonitor; herní režim ji pak čte sám.

### Úplné odstranění i herního režimu

1. `Zastavit.cmd`,
2. smaž zástupce *ORION herní režim* ve složce Po spuštění (`Win+R`, `shell:startup`) a *ORION stav PC* na ploše,
3. smaž složku `T:\ORION local ai`.

## Když něco nejde

- **„Herní režim se nepodařilo připravit“**: chybí `uv` nebo Python. Nainstaluj `uv` (`winget install astral-sh.uv`) nebo Python 3.10+ z python.org a spusť odinstalaci znovu. Nic se zatím nesmazalo.
- **„NEŠLO smazat“**: soubor drží otevřený jiný program. Restartuj PC a smaž tu složku ručně.
- **Herní režim se nezapíná**: podívej se do `Herni rezim\data\herni-rezim\herni-rezim.log`, nebo spusť `Stav PC.cmd`.
- Skript jde spustit znovu, třeba po chybě. Pokaždé nejdřív vypíše, co najde, a čeká na ANO.
