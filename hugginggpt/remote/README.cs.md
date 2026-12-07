# JARVIS v aplikaci Claude na iPhonu

*[English version](README.en.md)*

Tento konektor zpřístupní JARVISe z tvého PC v aplikaci Claude na iPhonu (a taky na claude.ai a v Claude Desktop). Napíšeš Claudovi v telefonu třeba „Ať JARVIS nakreslí kočku“ nebo „Jaká je teplota GPU?“, Claude zavolá JARVISe na PC a výsledek (i obrázky) ti ukáže v chatu.

```
iPhone (aplikace Claude) → servery Anthropicu → HTTPS (Tailscale Funnel) → tvoje PC: jarvis_mcp.py :8010 → JARVIS :8004, Ollama :11434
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

## Bezpečnost

- Ven je vidět **jen port 8010** s tímto konektorem. JARVIS (8004), modely (8005) a Ollama zůstávají jen na PC. Nikdy nedávej do Funnelu port 8004: JARVIS server nemá přihlášení.
- Přihlášení je OAuth 2.1 s PKCE. Registrovat se můžou jen aplikace Claude (návratová adresa `claude.ai`) a Claude Code; jiný web kód nedostane.
- Heslo je uložené jen jako hash (PBKDF2). Po 5 špatných pokusech se přihlášení na 15 minut zamkne.
- Tokeny se ukládají jen jako hashe; přístupový token platí 1 hodinu, obnovovací 30 dní a mění se při každém použití.
- Ztracený telefon nebo podezření: `python jarvis_mcp.py --sign-out-all` (odhlásí všechna zařízení) a případně `--set-password` (nové heslo).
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

- **Locally AI** (zdarma, Apple MLX, rychlé na iPhonu): modely Gemma, Qwen, Llama. Doporučená volba.
- **PocketPal AI** (zdarma, open source, GGUF z Hugging Face): libovolné modely, víc nastavení.

iPhone 17 má 8 GB RAM (17 Pro 12 GB), takže rozumně poběží modely kolem 3–4 miliard parametrů (např. Qwen3 4B nebo Gemma 3 4B, 2–3 GB), na Pro až 8B. Limit 20 GB je místo na disku pro víc modelů; větší modely by se do paměti telefonu nevešly.
