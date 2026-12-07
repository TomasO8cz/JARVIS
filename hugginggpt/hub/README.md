# Jarvis Hub

Aplikace pro veškeré nastavení Jarvise (česky, anglicky volitelně). / The app for every Jarvis setting (Czech, English optional).

## Česky

Instalátor (`JarvisSetup.exe`) Hub nainstaluje, vytvoří zástupce **„Jarvis Hub“** na ploše a v nabídce Start a na konci instalace ho otevře. Všechno je po instalaci nastavené automaticky podle tohoto PC a předplatného; v Hubu jde cokoli změnit.

Co v Hubu najdeš:

| Část | Co nastavuje |
| --- | --- |
| **Přehled** | co běží (Jarvis, expertní modely, Ollama, připojení z iPhonu), procesor, RAM, grafika, disky, týdenní limit Clauda, aktuální režim, stav přihlášení; služby jde spustit i zastavit |
| **Obecné** | jméno asistenta (místo „Jarvis“ cokoli), jazyk, síť |
| **AI a předplatné** | předplatné Claude (none/free/pro/max5/max20/api) a ChatGPT (none/free/go/plus/pro/api), hlavní AI, styl práce (nejdřív lokální model / nejdřív hlavní AI), kde hlavní AI radí, kdo dělá který krok, týdenní limit, kontrola a učení lokálního modelu, přihlášení Claude Code a Codex |
| **Lokální modely** | lokální LLM (seznam z Ollamy, doporučený model, stažení jedním klikem), délka kontextu, expertní modely, načítání na požádání, max. RAM, složky s modely na SSD a HDD (disky jsou označené SSD/HDD) |
| **Online a placené služby** | co nejde na PC, jde online; placené služby jen po zapnutí s potvrzením |
| **Aplikace a účty** | Google, Microsoft 365, Spotify, iCloud: stav přihlášení, Přihlásit / Odhlásit, Vyzkoušet připojení; zapnuté funkce, kalendáře, pošta |
| **Režimy a upozornění** | kam jdou upozornění v každém režimu (PC / iPhone / souhrn / vypnuto), ntfy, herní režim a seznam her, dvoutýdenní školní rozvrh, směny z kalendáře, noc |
| **Ovládání PC** | úroveň oprávnění, povolené/chráněné/soukromé složky, příkazy, obrazovka; **záznam všeho, co Jarvis na PC udělal, a tlačítko Vrátit** |
| **Zprávy a volání** | Telegram (spárování), hovor v Safari, kdy smí volat v každém režimu, **skutečné volání přes Twilio** (vypnuté, placené asi 3 USD měsíčně, vlastní údaje Twilio, ověření zdarma a zkušební hovor), ranní přehled, připomínky, důležité e-maily, varování o PC |
| **iPhone a vzdálený přístup** | stav Tailscale, adresa konektoru, heslo pro iPhone, klíč pro PocketPal AI, odhlášení všech zařízení, nastavení konektoru |
| **Paměť a učení** | vypínače (vše je od začátku zapnuté): osobní profil, paměť rozhovorů, ponaučení z chyb, učení lokálního modelu z oprav, automatický trénink LoRA (týdně v noci, když je grafika NVIDIA aspoň 6 GB; úloha v Plánovači úloh); co si o tobě Jarvis pamatuje a ponaučení z chyb (hledat, upravit, přidat, zapomenout), paměť rozhovorů (hledat, mazat), zvyky podle denní doby, jak spolehlivý je lokální model v každém kroku, počet příkladů od hlavní AI, **spuštění doladění LoRA** (po ~300 nových příkladech) |
| **Aktualizace a zálohy** | verze, kontrola a instalace aktualizací, **nastavení podle tohoto PC** (náhled změn), zálohy nastavení a jejich obnovení |

Bezpečnost nastavení: každá hodnota se před uložením zkontroluje (rozsahy, formáty, rozvrh bez překryvů…), stará verze se uloží do `server/configs/backups/` (posledních 30), zápis je atomický a komentáře v YAML zůstanou. Hub běží jen na `127.0.0.1` s náhodným tokenem, takže ho jiné weby v prohlížeči neovládnou. Hesla se neukládají (jen hash, stejně jako v `remote/`), nový klíč pro PocketPal se ukáže jen jednou.

Ruční spuštění (ve složce Jarvise):

```powershell
.venv\Scripts\pythonw.exe hugginggpt\hub\hub.py          # okno Hubu
.venv\Scripts\python.exe  hugginggpt\hub\hub.py --browser # v prohlížeči
.venv\Scripts\python.exe  hugginggpt\hub\hub.py --auto-config  # jen nastavit podle HW a skončit
```

Testy: `python -m pytest hugginggpt/hub/tests`.

## English

The installer sets the Hub up, adds **“Jarvis Hub”** shortcuts and opens it with `--first-run` at the end. Everything is configured automatically; the Hub changes any of it.

- Reads and writes `hugginggpt/server/configs/config.user.yaml` (created from `config.pc.yaml` if missing) and `hugginggpt/remote/config.yaml`. `--config PATH` picks another file.
- Every value is validated against `schema.py`; the old file is backed up to `configs/backups/`, written atomically, and YAML comments stay. Strings PyYAML would misread (`14:30`, `yes`) are quoted.
- `auto` values (primary_provider, anthropic.backend, routing.budget.weekly_budget_usd, routing.stages, local.model, local.vision_model) are shown with what the core's `tiers.py` resolves them to.
- Served on `127.0.0.1` only, with a random token and a Host check; shown in a pywebview window, else Edge/Chrome app mode, else the default browser.
- Sign-ins run `apps_setup.py login …` in their own console; updates run `installer/scripts/update-jarvis.ps1 -Command update` when the installer is present, else `git pull --ff-only`; undo goes through running Jarvis (“vrať to”), else `pc_undo.py`.

Files: `hub.py` (server and window), `schema.py` (every setting, validation, warnings), `config_store.py` (safe YAML writes, backups), `status.py` (services, hardware, sign-ins), `actions.py` (sign-ins, services, models, updates), `remote_ops.py` (iPhone password and keys), `autoconfig.py` (hardware presets), `learning.py` (profile.json, learning progress), `web/` (UI, no build step).
