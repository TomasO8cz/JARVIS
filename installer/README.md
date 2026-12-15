# Instalátor ORIONa pro Windows / ORION installer for Windows

*English below.*

Jedna instalace nastaví celého ORIONa: Python 3.10, Ollamu s lokálním modelem, expertní modely, Claude Code a Codex (podle předplatného), Tailscale pro iPhone, zástupce, automatické spuštění, přihlášení a na konci vše zkontroluje a otevře ORION Hub. **Předplatné není potřeba**: bez něj ORION běží s lokálním modelem vybraným podle grafiky a RAM.

## Instalace

**Varianta 1: jeden příkaz.** Otevři PowerShell (Start → napiš „PowerShell“) a vlož:

```powershell
irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/install.ps1 | iex
```

Dokud instalátor není sloučený do `main`, stáhne se sám z větve `claude/project-thread-qgfa60` (zjistí to automaticky). Přímý odkaz na tuto větev:

```powershell
irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/claude/project-thread-qgfa60/installer/install.ps1 | iex
```

**Varianta 2: `ORIONSetup.exe`.** Dvojklik, zvol jazyk a Instalovat. Otevře se stejný průvodce. Windows SmartScreen může upozornit, že program není podepsaný: „Další informace“ → „Přesto spustit“. Hotový exe je v repozitáři: [installer/ORIONSetup.exe](https://github.com/TomasO8cz/JARVIS/raw/main/installer/ORIONSetup.exe); sestaví se příkazem `installer/build_exe.sh` (NSIS).

Průvodce se zeptá na:

1. jméno asistenta (výchozí ORION, kdykoli změníš v Hubu),
2. předplatné **Claude**: žádné, Free (Claude Code v něm není, takže se nepoužije), Pro, Max 5x, Max 20x, API klíč,
3. předplatné **ChatGPT**: žádné, Free, Go (zkusí se přes Codex; když plán Codex neumí, ORION ChatGPT vynechá), Plus, Pro, API klíč,
4. ovládání z iPhonu (Tailscale, zdarma),
5. automatické spuštění po přihlášení,
6. spouštění jako správce (doporučeno a zapnuté: plné ovládání PC a hlídání výkonu; Windows se zeptá jen jednou),
7. učení lokálního modelu (zapnuté, pokud to grafika zvládne),
8. kolik expertních modelů stáhnout (doporučení podle RAM a místa),
9. disky: často používané modely na SSD, zbytek na HDD (navrhne sám).

Z odpovědí vznikne `subscriptions` a `primary_provider: auto` v konfiguraci, takže kdo vede (Claude, ChatGPT, oba, nebo jen lokální model), limity a lokální model nastaví ORION sám (`hugginggpt/server/tiers.py`).

| Co má uživatel | Kdo vede | Lokální model (příklad RTX 4060 8 GB) |
|---|---|---|
| nic | lokální model | qwen3:8b |
| Claude Pro / Max / API | Claude | qwen3:8b pomáhá s rutinou |
| ChatGPT Plus / Pro / API | ChatGPT | qwen3:8b |
| Claude i ChatGPT | Claude, ChatGPT jako záloha | qwen3:8b |

Lokální model podle grafiky: 20 GB+ qwen3:32b, 12 GB qwen3:14b, 7–8 GB qwen3:8b, 5–6 GB qwen3:4b, méně nebo bez NVIDIA qwen3:1.7b až qwen3:8b podle RAM.

### Co instalátor udělá

| Krok | Podrobnosti |
|---|---|
| Programy | Git, uv (Python), Ollama, Node.js, FFmpeg; Claude Code a Codex CLI jen při předplatném; Tailscale jen pro iPhone. Přes winget, jinak přímým stažením. |
| Python | `.venv` s Pythonem 3.10, PyTorch s CUDA 11.8 (RTX 50xx: CUDA 12.8, bez NVIDIA: CPU), `requirements.txt`. Když balíček potřebuje kompilaci, doinstaluje Microsoft C++ Build Tools. |
| Nastavení | `hugginggpt/server/configs/config.user.yaml` z `config.pc.yaml`, s komentáři. Osobní hodnoty (hry, kontakty, Apple ID) se nekopírují. ORION Hub upravuje tento soubor. |
| Ollama | proměnné `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_MAX_LOADED_MODELS=1`, při potřebě `OLLAMA_MODELS` na SSD; `ollama pull` lokálního a obrazového modelu. |
| Expertní modely | jen soubory, které ORION načítá (`models/download.py`), `standard` na SSD, zbytek `full` na HDD; `models_dirs` v konfiguraci. Přerušené stahování pokračuje. |
| Web | webové okno na `http://127.0.0.1:9999`, pro iPhone i `build:phone`. |
| Zástupci | plocha: *ORION*, *ORION Hub*; nabídka Start: zastavit, aktualizovat, zkontrolovat, přihlásit účty; Jména podle `assistant_name`. |
| Spuštění jako správce (zapnuté, jde vypnout) | úloha *ORION (spravce)* v Plánovači úloh s nejvyššími oprávněními spustí ORIONa po přihlášení jako správce, bez dalších dotazů UAC (Windows se zeptá jen jednou při instalaci). Díky tomu má ovládání PC plný přístup (služby, ovladače, registr; před změnou bod obnovení) a hlídání výkonu může zasáhnout. Zapne i Ochranu systému pro body obnovení. Vypnout: odpověz Ne, `--no-admin`, nebo `installer\scripts\admin-autostart-orion.ps1 -Remove`; ORION se pak spouští ze složky Po spuštění bez práv správce. |
| Přihlášení | Claude (`claude auth login`), ChatGPT (`codex login`), iCloud (heslo pro aplikace), upozornění do telefonu (ntfy), Google/Microsoft/Spotify jen s vlastními klíči (viz `hugginggpt/APPS_NAVOD.md`). |
| Učení (zapnuté, jde vypnout) | na NVIDIA od 6 GB a s Claude/ChatGPT ve výchozím stavu zapnuté (paměť a profil ORIONa jsou zapnuté vždy): vlastní `.venv-finetune` s Unsloth a úloha „Jarvis LoRA“ v Plánovači úloh (stejná, kterou spravuje Hub): každou neděli ve 3:00 spustí `hub/lora_scheduled.py`, který trénuje jen při dostatku nových příkladů a mimo herní režim. Lokální model se učí z oprav vedoucího modelu, data zůstávají v PC. |
| Kontrola | Python, GPU, Ollama a odpověď modelu, stažené modely, Claude, Codex, testy ORIONa, `pc_selftest.py`, `apps_setup.py check`, `modes_setup.py status`. Zpráva v `hugginggpt/server/logs/install-check.txt`. |

Instalace jde kdykoli přerušit a spustit znovu: hotové kroky se přeskočí, stahování pokračuje. Log je v `hugginggpt/server/logs/install.log`.

## Aktualizace, kontrola, přihlášení

Z nabídky Start (*Aktualizovat ORION*, *Zkontrolovat ORION*, *Přihlásit účty*), nebo:

```powershell
C:\ORION\installer\scripts\update-orion.ps1            # nový kód, balíčky, chybějící modely, kontrola, restart
C:\ORION\installer\scripts\update-orion.ps1 -Command check
C:\ORION\installer\scripts\update-orion.ps1 -Command signin
C:\ORION\installer\scripts\start-orion.ps1 -Open      # spustit a otevřít
C:\ORION\installer\scripts\stop-orion.ps1 -Ollama     # zastavit (i Ollamu, uvolní grafiku)
C:\ORION\installer\scripts\update-orion.ps1 -Command uninstall   # odinstalovat (zástupci, autostart, úloha správce, úloha učení; modely volitelně)
```

**Odinstalovat ORIONa a nechat jen herní režim s hlídáním výkonu PC** (i pro Unreal Engine): `installer/odinstalace/Odinstalovat ORION.bat`, návod v [installer/odinstalace/NAVOD.md](odinstalace/NAVOD.md).

Aktualizace si nastavení nechá: nové klíče z `config.pc.yaml` doplní, tvoje hodnoty přepíše zpět a starou verzi uloží do `configs/backups/`.

## Na flashku pro kamarády

Na PC, kde už ORION běží, vytvoř offline balíček (expertní modely, lokální modely Ollamy, kód; asi 30–60 GB):

```powershell
C:\ORION\installer\scripts\update-orion.ps1 -Command bundle --out E:\ORIONBundle
# volitelně i Python balíčky pro pomalý internet: ... --out E:\ORIONBundle --wheels
```

Na druhém PC spusť z flashky `Instalovat ORIONa.cmd` (nebo `ORIONSetup.exe` položený vedle složky `ORIONBundle`). Velké věci se zkopírují z flashky, zbytek (programy, Python balíčky) se stáhne. Do balíčku se **nikdy** nedostane `config.user.yaml`, složka `data/` (přihlášení, tokeny, profil `data/profile.json`, učicí data `data/distill` a `data/finetune`), logy, `remote/config.yaml` ani doučený model `jarvis-local`; z Ollamy jdou jen veřejné základní modely. Každý se přihlašuje vlastními účty; Claude Pro i ChatGPT jsou osobní předplatné, každý kamarád potřebuje své (nebo nic, pak běží lokálně).

## Pro vývojáře

```bash
cd installer && python -m pytest -q tests        # testy (i celá instalace nanečisto, --dry-run)
python -m orion_setup plan --claude pro --chatgpt none   # na Windows: plán pro tento PC, nic nemění
./build_exe.sh                                    # dist/ORIONSetup.exe (hotový je i v installer/ORIONSetup.exe)
```

`install.ps1` je jen zavaděč (ASCII, PowerShell 5.1); průvodce je `orion_setup/` ve standardní knihovně Pythonu, části s balíčky (`configgen.py`, `models.py`) běží v `.venv`.

---

## English

One install sets up all of ORION: Python 3.10, Ollama with a local model, the expert models, Claude Code and Codex (as your plans allow), Tailscale for the iPhone, shortcuts, autostart, sign-ins, a final check, and then it opens ORION Hub. **No subscription is needed**: without one ORION runs on a local model chosen for the GPU and RAM.

Install with one PowerShell line:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/install.ps1))) -Lang en
```

or run `ORIONSetup.exe` (pick English). The wizard asks for the assistant's name, your Claude plan (none, Free, Pro, Max 5x, Max 20x, API) and ChatGPT plan (none, Free, Go, Plus, Pro, API), iPhone control, autostart, starting as administrator (on by default: a Task Scheduler task "ORION (spravce)" with the highest privileges gives PC control full system access; one UAC prompt during the install; `--no-admin` or `admin-autostart-orion.ps1 -Remove` turns it off), how many expert models, and which drives (SSD for frequent models, HDD for the rest). It writes `subscriptions` and `primary_provider: auto`, so ORION's `tiers.py` decides who leads and which local model runs. Re-running continues where it stopped.

Update, check and sign in again from the Start menu, or with `installer\scripts\update-orion.ps1 [-Command check|signin]`. Your settings are kept on update (backups in `configs/backups/`).

For a USB drive: `update-orion.ps1 -Command bundle --out E:\ORIONBundle [--wheels]` on an installed PC, then run `Install ORION.cmd` (or `ORIONSetup.exe` next to the `ORIONBundle` folder) on the other PC. Personal data (config, sign-ins, tokens, logs) is never copied; every user signs in with their own accounts and plans.
