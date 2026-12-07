# JARVIS v aplikaci Claude na iPhonu

*[English version](README.en.md)*

Jeden malý server na tvém PC (`jarvis_mcp.py`) zpřístupní JARVISe v telefonu třemi způsoby, všechny za jedním heslem nebo klíčem:

1. **Aplikace Claude** (konektor): napíšeš Claudovi „Ať JARVIS nakreslí kočku“ nebo „Jaká je teplota GPU?“, Claude zavolá JARVISe na PC a výsledek (i obrázky) ukáže v chatu.
2. **Web JARVISe** v Safari na `https://<adresa>/app/`: přímý chat s JARVISem, jde přidat na plochu jako aplikace.
3. **PocketPal AI**: JARVIS a lokální model z PC jako „vzdálený server“ vedle modelů, které běží přímo v telefonu offline.

```
iPhone (Claude / Safari / PocketPal) → HTTPS (Tailscale Funnel) → tvoje PC: jarvis_mcp.py :8010 → JARVIS :8004, Ollama :11434
```

Do aplikace Claude nejde nic nainstalovat ani ji zvětšit: konektor je jen adresa tvého PC, kterou si do Claude přidáš. Lokální AI přímo v telefonu řeší samostatná aplikace (viz konec návodu).

## Co Claude na PC umí

| Nástroj | Co dělá |
| - | - |
| `ask_jarvis` | Pošle požadavek JARVISovi (plánování, expertní modely: obrázky, řeč, OCR, ...). Vygenerované obrázky vrátí přímo do chatu. |
| `ask_local_model` | Rychlá otázka lokálnímu modelu v Ollamě. Zdarma, bez spotřeby limitu Claude Pro. |
| `jarvis_status` | Běží JARVIS, modely, Ollama? Vytížení CPU, RAM, GPU (teplota, VRAM). |
| `run_pc_action` | Spustí jen akce, které sám povolíš v `config.yaml` (zamknout PC, uspat, ...). Žádné libovolné příkazy. |
| `get_jarvis_file` | Vrátí dřív vygenerovaný obrázek ze složky `public/`. |

## Instalace (jednou, asi 15 minut)

1. **Tailscale** (zdarma): nainstaluj z <https://tailscale.com/download>, přihlas se. Funnel dá PC veřejnou HTTPS adresu `https://<jméno-pc>.<tailnet>.ts.net` bez domény a bez otevírání portů na routeru. Při prvním spuštění `tailscale funnel` ti Tailscale ukáže odkaz, kde Funnel a HTTPS povolíš.
2. **Adresa PC**: v PowerShellu spusť `tailscale status --self` (nebo se podívej do Tailscale admin konzole) a zjisti jméno PC, např. `tomas-pc.tail1234.ts.net`.
3. **Konfigurace**: ve složce `hugginggpt\remote` zkopíruj `config.example.yaml` na `config.yaml` a nastav `public_url: https://tomas-pc.tail1234.ts.net`. Jazyk je `language: cs` (anglicky `en`). V sekci `actions` nech jen akce, které chceš z telefonu povolit.
4. **Spuštění**: v PowerShellu ve složce `hugginggpt\remote` spusť `.\start_remote.ps1`. Poprvé vytvoří virtuální prostředí, nainstaluje závislosti a zeptá se na **heslo** (aspoň 12 znaků, nejlépe dlouhá věta). Pak zapne Funnel a server.
   (Ručně: `py -3 -m venv .venv`, `.venv\Scripts\pip install -r requirements.txt`, `.venv\Scripts\python jarvis_mcp.py --set-password`, `tailscale funnel --bg localhost:8010`, `.venv\Scripts\python jarvis_mcp.py`.)
5. **JARVIS a Ollama** musí běžet taky: `python awesome_chat.py --config configs/config.pc.yaml --mode server` ve složce `hugginggpt\server` a Ollama.

## Přidání do aplikace Claude

1. Na claude.ai (v prohlížeči) nebo v aplikaci: **Nastavení → Konektory → Přidat vlastní konektor** (Settings → Connectors → Add custom connector).
2. Název `JARVIS`, URL `https://tomas-pc.tail1234.ts.net/mcp` (tvoje adresa + `/mcp`). Pole OAuth Client ID a Secret nech prázdná.
3. Klikni **Připojit**. Otevře se přihlašovací stránka JARVISe, zadej heslo a **Povolit**.
4. Konektor přidaný na claude.ai se objeví i v aplikaci Claude na iPhonu (stejný účet). V chatu ho zapni přes tlačítko nástrojů (ikona posuvníků / „+“).

Vyzkoušej: „Použij JARVIS a řekni mi stav PC.“

## Web JARVISe v Safari

1. Na PC jednou sestav web (potřebuješ [Node.js](https://nodejs.org)): ve složce `hugginggpt\web` spusť `npm install` a `npm run build:phone`. Skript `start_remote.ps1` to udělá sám, pokud Node.js najde.
2. V iPhonu otevři v Safari `https://tomas-pc.tail1234.ts.net/app/`, zadej heslo (stejné jako pro konektor).
3. Sdílet → **Přidat na plochu**. JARVIS pak má vlastní ikonu a otevírá se přes celou obrazovku.

Přihlášení v prohlížeči platí 30 dní. Web posílá JARVISovi jen zprávy, klíče a nastavení JARVISe z telefonu změnit nejde.

## PocketPal AI (lokální AI v telefonu + JARVIS)

PocketPal umí kromě modelů v telefonu připojit i vzdálený OpenAI-kompatibilní server. Tak budeš mít v jedné aplikaci offline model v telefonu i JARVISe z PC:

1. Na PC vytvoř klíč: `.venv\Scripts\python jarvis_mcp.py --new-api-key`. Klíč se ukáže jen jednou, zkopíruj si ho.
2. V PocketPalu: **Modely → Přidat server** (Add server / remote model). Adresa `https://tomas-pc.tail1234.ts.net/v1` (u některých verzí bez `/v1`), API klíč z kroku 1.
3. Vyber model **`jarvis`** (celý JARVIS: plánování, expertní modely) nebo **`llama3.1:8b`** (rychlý lokální model z PC, nečerpá Claude).

Co nejde: PocketPal nevidí obrázky, které JARVIS vytvoří (uvidíš jen cestu k souboru; obrázky ukáže web nebo aplikace Claude). Opačný směr, kdy by JARVIS na PC používal model z telefonu, PocketPal umí jen s placeným „Local API serverem“ (Plus) a iOS ho na pozadí uspává, takže to jako spolehlivou zálohu nedoporučuju. Do aplikace Claude PocketPal propojit nejde.

## Změna jména asistenta

Jméno se bere z `assistant_name` v `server/configs/config.pc.yaml`, takže stačí ho změnit tam (např. `assistant_name: Pepa`) a restartovat `jarvis_mcp.py`. V `remote/config.yaml` ho jde případně přepsat jen pro telefon. Nové jméno se ukáže v konektoru pro Claude, na přihlašovací stránce, ve webu (titulek, pozdrav, ikona na ploše; web není potřeba znovu sestavovat) a v PocketPalu jako model `pepa`. Starý název modelu `jarvis` funguje dál. Konektor v aplikaci Claude si nový název převezme po odpojení a novém připojení. Ikonu na ploše přidej znovu, aby měla nový název.

## Bezpečnost

- Ven je vidět **jen port 8010** s tímto serverem. JARVIS (8004), modely (8005) a Ollama zůstávají jen na PC. Nikdy nedávej do Funnelu port 8004: JARVIS server nemá přihlášení.
- Přihlášení je OAuth 2.1 s PKCE. Registrovat se můžou jen aplikace Claude (návratová adresa `claude.ai`) a Claude Code; jiný web kód nedostane.
- Heslo je uložené jen jako hash (PBKDF2). Po 5 špatných pokusech se přihlášení na 15 minut zamkne.
- Tokeny se ukládají jen jako hashe; přístupový token platí 1 hodinu, obnovovací 30 dní a mění se při každém použití.
- Ztracený telefon nebo podezření: `python jarvis_mcp.py --sign-out-all` (odhlásí všechna zařízení, smaže API klíče) a případně `--set-password` (nové heslo).
- Web: přihlašovací cookie jen pro `/app` (HttpOnly, Secure), požadavky z cizích webů se odmítají, přísná Content Security Policy a odpovědi se zobrazují jako text, takže v nich nic nespustí kód.
- API pro PocketPal: jen s API klíčem (uložený jako hash), přeposílá jen zprávy.
- Akce na PC jsou jen ty ze seznamu `actions`, bez parametrů, spouštěné bez shellu.
- `data/oauth_state.json` a `config.yaml` nesdílej a necommituj (jsou v `.gitignore`).
- Doporučení: v `server/configs/config.pc.yaml` nastav `http_listen.host: 127.0.0.1`, ať JARVIS není vidět ani v domácí síti.

## Alternativa: Cloudflare Tunnel

Máš-li vlastní doménu na Cloudflare: `cloudflared tunnel create jarvis`, DNS záznam `jarvis.tvoje-domena.cz` na tunel a v konfiguraci tunelu `service: http://localhost:8010`. Do `public_url` pak dej `https://jarvis.tvoje-domena.cz`. Rychlé tunely (`trycloudflare.com`) se nehodí, protože mění adresu při každém spuštění.

## Řešení problémů

- **„Couldn't reach the MCP server“**: běží `jarvis_mcp.py` a `tailscale funnel status` ukazuje port 8010? Otevři v prohlížeči `https://<adresa>/health`, má vrátit `{"ok": true}`.
- **Přihlášení vypršelo**: přihlašovací odkaz platí 10 minut, připoj konektor znovu.
- **JARVIS neodpověděl včas**: dlouhé úlohy (generování obrázků) můžou trvat minuty. Limit je `jarvis.timeout_seconds`.
- **PC spí**: když PC spí nebo je vypnuté, konektor neodpovídá. Ve Windows nastav, aby se PC neuspávalo, nebo zapni Wake-on-LAN.

## Lokální AI přímo v iPhonu (offline)

Aplikaci Claude zvětšit ani do ní přidat lokální model nejde. Lokální AI v telefonu spustíš ve vlastní aplikaci, model si stáhneš jednou a pak běží bez internetu:

- **PocketPal AI** (zdarma, open source, GGUF z Hugging Face): libovolné modely a navíc JARVIS z PC jako vzdálený server (viz výše). Doporučená volba.
- **Locally AI** (zdarma, Apple MLX, rychlé na iPhonu): modely Gemma, Qwen, Llama, bez propojení s JARVISem.

iPhone 17 má 8 GB RAM (17 Pro 12 GB), takže rozumně poběží modely kolem 3–4 miliard parametrů (např. Qwen3 4B nebo Gemma 3 4B, 2–3 GB), na Pro až 8B. Limit 20 GB je místo na disku pro víc modelů; větší modely by se do paměti telefonu nevešly.
