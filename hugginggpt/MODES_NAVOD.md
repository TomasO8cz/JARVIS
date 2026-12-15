# Režimy ORIONa: hra, škola, práce, noc

(Jméno asistenta je v configu `assistant_name`, výchozí ORION; texty oznámení ho používají.)

Režim určuje, kam ORION posílá oznámení, a herní režim navíc uvolní PC pro hru.

| Režim | Kdy se zapne | Oznámení (výchozí) |
|---|---|---|
| normální | jinak | na PC |
| herní | když běží hra, kterou jsi označil, nebo „herní režim“ | všechna na iPhone, na PC nic |
| školní | „jsem ve škole do 14:30“, nebo podle rozvrhu (i 14denního) | na iPhone jen urgentní, kalendář a připomínky; zbytek souhrnem po škole |
| pracovní | během směny z kalendáře, nebo „jsem v práci“ | na iPhone urgentní, kalendář, připomínky, e-maily; zbytek souhrnem |
| noční | 23:00–7:00 | jen urgentní; zbytek ráno souhrnem |

Vše se mění v `configs/config.pc.yaml`, sekce `modes`. U každého režimu jde nastavit pro každý druh oznámení (`urgent`, `calendar`, `reminder`, `email`, `jarvis` = hotové úlohy, `system`, `default` = ostatní) jedno z: `pc`, `phone`, `both`, `later` (souhrnem po skončení režimu), `off`.

## 1. Oznámení na iPhone (zdarma, jednou)

1. Na iPhonu nainstaluj z App Storu aplikaci **ntfy** a povol jí oznámení.
2. Na PC ve složce `hugginggpt/server` spusť:
   ```
   python modes_setup.py phone
   ```
   Vypíše tajné téma (např. `jarvis-k3j9...`) a pošle zkušební oznámení.
3. V aplikaci ntfy klepni na **+**, zadej to téma a server `https://ntfy.sh`.

Téma nikomu neukazuj, kdo ho zná, může oznámení číst. Nové téma: `python modes_setup.py phone --new-topic`. Oznámení jdou přes veřejný server ntfy.sh; kdo chce, může si ntfy provozovat sám (`modes.phone.server` a `token`).

## 2. Hry

Libovolný program (.exe) může být hra. Možnosti:

- spusť hru a řekni ORIONovi **„tohle je hra“** (vezme program, který je vepředu),
- **„přidej hru cs2.exe“**, **„označ "C:\Games\Hra\hra.exe" jako hru“**, nebo **„přidej hru Minecraft“** (najde běžící program s tím názvem),
- v příkazové řádce: `python modes_setup.py add "C:\Games\Hra\hra.exe"`,
- nebo do configu: `modes.game.games: [cs2.exe, "C:\\Games\\Hra\\hra.exe"]`.

**Unreal Engine** zapne herní režim sám, i když není v seznamu her (`UnrealEditor.exe` pro UE5, `UE4Editor.exe` pro UE4). Editor je náročný, takže dostane stejně jako hra plán Vysoký výkon, vyšší prioritu a volnou grafiku. Protože v něm pracuješ, ostatní okna se neshazují na lištu a Word, Excel ani jiné aplikace se nezavírají. Seznam takových programů je v `modes.game.heavy_apps` (přidat jde třeba Blender: `heavy_apps: [UnrealEditor.exe, UE4Editor.exe, blender.exe]`, vypnout `heavy_apps: []`).

Odebrání: „odeber hru cs2.exe“, seznam: „seznam her“ nebo `python modes_setup.py games`.

### Co herní režim udělá s PC

Každý krok jde vypnout v `modes.game`. Všechno se po hře vrátí, i když mezitím spadne ORION nebo PC (zápis v `data/modes/restore.json`; ručně: `python modes_setup.py restore`).

- **Lokální model pryč z grafické karty** (Ollama uvolní VRAM; RTX 4060 má 8 GB). Během hry ORION odpovídá přes Claude/ChatGPT a lokální model použije jen tehdy, když nic jiného nejde (`local_llm_while_gaming: last_resort`, nebo `never`).
- **Expertní modely** (obrázky, řeč) běží během hry online, ne na grafice.
- **Práce na pozadí čeká** (např. hlídání e-mailů s tabulkami).
- **Plán napájení Vysoký výkon**, po hře zpět ten původní (pokud sis ho mezitím nezměnil sám).
- **Hra dostane vyšší prioritu** (`high`, nikdy „realtime“), ORION, Ollama a models_server nižší. Hry s anti-cheatem změnu priority někdy odmítnou, to nevadí.
- **Pozastaví těžkou práci na pozadí** (`suspend_while_gaming`): výchozí je trénování lokálního modelu (`train_lora.py`), přidat jde libovolný program. Proces se jen uspí a po hře pokračuje, nic se neztratí. Trénování, které by se mělo spustit během hry, počká.
- **Expertní modely** v `models_server.py` se během hry uvolní z paměti a žádný se nenačte.
- **Zastaví vybrané služby Windows** (`stop_services_while_gaming`, např. `[WSearch]`), jen když ORION běží jako správce, a po hře je zase spustí. Výchozí seznam je prázdný.
- **Ostatní okna shodí na lištu** (prohlížeč, Discord…), ať máš volnou plochu. Nic se nezavírá (`minimize_other_windows`).
- **Uloží a zavře vybrané aplikace** (`close_apps`, výchozí Word, Excel a PowerPoint). Office uloží každý otevřený dokument (nový, nikdy neuložený, do *Dokumenty\ORION\Uloženo před hrou*) a zavře se, jen když se uložilo všechno. Jiné aplikace zavře jako křížkem; když mají neuložené změny, zeptají se a ORION je nechá otevřené. Nic se neztratí. Systémové procesy nezavře nikdy.
- **Po hře nabídne obnovení**: „Obnovit, co bylo otevřené? (WINWORD: Referát.docx…)“. Řekni **„obnov“** nebo **„neobnovuj“**. U každé aplikace jde nastavit `restore: ask` (zeptat se), `auto` (otevřít hned) nebo `never`. Prohlížeče se otevřou i s posledními kartami.
- Změny na PC přijdou až 5 s po spuštění hry (`apply_delay_seconds`), aby monitor výkonu stihl vrátit své úpravy. Monitor pak během hry jen hlídá teploty a při problému pošle urgentní oznámení.
- Pošle na iPhone jedno oznámení „Herní režim zapnut“ (`announce`).

ORION nedělá nic riskantního: žádné zásahy do registrů, žádné přetaktování, žádné vypínání služeb.

### Windows: Nerušit během hry

Windows umí samo zapnout **Nerušit**, když hraješ: *Nastavení → Systém → Oznámení → Automaticky zapnout režim Nerušit → Při hraní hry*. Zapni to, ztlumí to oznámení ostatních aplikací. ORION tohle nastavení sám nemění (Windows na to nemá oficiální rozhraní), ale jeho vlastní oznámení během hry na PC vůbec nechodí. Zkontroluj také *Nastavení → Hraní → Herní režim* (má být zapnutý).

## 3. Škola

- Ručně: **„jsem ve škole do 14:30“**, **„jsem ve škole na 3 hodiny“**, „školní režim“. Bez času režim skončí nejpozději po 12 hodinách (`manual_max_hours`). Konec: „už jsem doma“ nebo „normální režim“.
- Z iPhonu to jde stejně přes konektor ORIONa v aplikaci Claude.
- Automaticky podle **14denního rozvrhu**: do `modes.modes.school` dej `cycle_start` (libovolný den 1. týdne) a pro každý blok `week: 1` nebo `week: 2`:
  ```yaml
  school:
    cycle_start: 2026-09-01
    schedule:
      - {week: 1, days: [po, st], from: "08:00", to: "14:30"}
      - {week: 1, days: [út, čt, pá], from: "08:00", to: "13:40"}
      - {week: 2, days: [po, út, st, čt], from: "08:00", to: "15:20"}
      - {week: 2, days: [pá], from: "08:00", to: "12:45"}
    except_dates: [2026-12-21, 2026-12-22]   # prázdniny, volno
  ```
  Místo čísel jde psát i `week: lichý` / `week: sudý` (podle čísla týdne v roce).

## 4. Práce podle směn

Pracovní režim se zapne, když v kalendáři (Google nebo Outlook, sekce `apps`) běží událost, jejíž název obsahuje slovo z `modes.modes.work.calendar.keywords` (výchozí `Směna`, `Práce`, `Shift`). `start_early_minutes: 30` ho zapne o půl hodiny dřív (cesta). Kalendář se čte jednou za 10 minut.

## 5. Příkazy

| Řekni | Co se stane |
|---|---|
| herní režim / zapni herní režim / jdu hrát | herní režim (ručně) |
| vypni herní režim / normální režim / už jsem doma | normální režim (i když hra běží) |
| jsem ve škole do 14:30 / jsem v práci na 8 hodin / jdu spát | daný režim |
| automatický režim / podle rozvrhu | zase podle her, rozvrhu a kalendáře |
| v jakém jsem režimu? | stav a kam chodí oznámení |
| tohle je hra / přidej hru X / odeber hru X / seznam her | hry |
| test oznámení na mobil | zkušební oznámení na iPhone |

Krátké příkazy ORION vyřídí hned, bez volání Clauda. Anglicky to jde taky („game mode on“, „I'm at school until 14:30“).

Pořadí, když platí víc věcí: ruční příkaz nebo spuštěná hra (co bylo později) → směna v kalendáři → rozvrh → normální.

## 6. Pro další programy

Sdílený signál `data/modes/game_mode.json` říká, jaký režim běží a jestli se hraje (`game_active`). Čtou ho `models_server.py`, `train_lora.py` a ovládání PC (`from modes.signal import game_active`). Obnovuje se každých 30 s; když ORION neběží, signál po 90 s propadne a nic nečeká donekonečna.

ORION server (`awesome_chat.py --mode server`) má na `127.0.0.1:8004`:

- `POST /notify` s `{"category": "calendar", "title": "…", "text": "…", "priority": "default"}` – pošle oznámení podle režimu,
- `GET /mode` – aktuální režim.

Testy: ve složce `server` spusť `python -m pytest tests -q`.
