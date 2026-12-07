# ORION a tvoje aplikace: návod k nastavení

ORION (Operational Reasoning and Intelligent Orchestration Network) je jméno asistenta. Jde změnit v configu (`assistant_name`), složky pro nové soubory a oslovení („ORIONe, další“) se pak řídí novým jménem.

*English version: [APPS_GUIDE.md](APPS_GUIDE.md)*

ORION umí ovládat hudbu, kalendář (Google i Outlook), číst poštu, dělat z tabulek v přílohách e-mailů události v kalendáři, pracovat s Microsoft 365 (OneDrive, To Do, Excel, Word, PowerPoint), s Google Workspace (Disk, Dokumenty, Tabulky, Prezentace) a otevírat aplikace ve Windows.

Všechno se nastavuje v `server/configs/config.pc.yaml` v sekci `apps`. Přihlášení dělá každý jen jednou, na svém PC, a tokeny zůstávají ve složce `server/data/apps` (ta se nikdy nenahrává na GitHub).

Všechny příkazy níže spouštěj ve složce `hugginggpt/server`.

**Jazyk:** ORION odpovídá česky (`language: cs` na začátku configu). Pro angličtinu nastav `language: en`. Příkazy rozumí oběma jazykům vždy, takže můžeš říct „další písnička“ i „next song“.

## 0. Instalace

```
pip install -r requirements.txt
```

## 1. Google (Gmail, Kalendář, Disk, Dokumenty, Tabulky, Prezentace)

1. Otevři https://console.cloud.google.com/ a vytvoř nový projekt (např. „ORION“).
2. V **APIs & Services → Library** zapni: Gmail API, Google Calendar API, Google Drive API, Google Docs API, Google Sheets API, Google Slides API.
3. V **Google Auth Platform → Branding / Audience** nastav aplikaci jako *External* a přidej svůj Gmail mezi *Test users*.
   Důležité: dokud je aplikace ve stavu *Testing*, Google přihlášení po 7 dnech zruší. Proto potom v **Audience** klikni na **Publish app** (Google ukáže varování „neověřená aplikace“, to je u osobní aplikace v pořádku, při přihlášení klikni na *Advanced → Go to ORION*).
4. V **Clients** vytvoř OAuth klienta typu **Desktop app** a stáhni JSON. Ulož ho jako `server/data/apps/google_client.json`.
5. Spusť `python apps_setup.py login google`, v prohlížeči se přihlas a povol přístup.

ORION poštu jen čte (nikdy neposílá ani nemaže) a soubory na Disku nikdy nemaže ani nesdílí.

## 2. Microsoft 365 (Outlook pošta a kalendář, OneDrive, To Do, Excel, Word, PowerPoint)

1. Otevři https://portal.azure.com → **Microsoft Entra ID → App registrations → New registration**.
2. Název „ORION“, typ účtů **Accounts in any organizational directory and personal Microsoft accounts**.
3. Redirect URI: platforma **Public client/native (mobile & desktop)**, adresa `http://localhost`.
4. V **Authentication** zapni **Allow public client flows**. Klientské tajemství (secret) není potřeba.
5. Zkopíruj **Application (client) ID** do `apps.microsoft.client_id` v configu.
6. Spusť `python apps_setup.py login microsoft` a povol přístup (Mail.Read, Calendars.ReadWrite, Files.ReadWrite, Tasks.ReadWrite).

Word a PowerPoint fungují i bez přihlášení: soubory na PC ORION hledá v Dokumentech, na Ploše, ve Stažených souborech a ve složce OneDrive, nové ukládá do `Dokumenty\ORION`. Když je Microsoft připojený, nové soubory jdou na OneDrive do složky `ORION` (pokud neřekneš „na PC“).

Pokud Outlook nepoužíváš, nech `client_id` prázdné a z `apps.calendar.providers` a `apps.mail.providers` smaž `microsoft`. Když nepoužíváš Google, smaž tam `google` a nastav `apps.google.enabled: false`.

## 3. Spotify

Bez nastavení funguje play/pauza, další/předchozí a hlasitost pro **jakýkoli přehrávač** přes ovládání médií ve Windows.

Pro „pusť Queen“, frontu, „co hraje“ nebo přesnou hlasitost:

1. Na https://developer.spotify.com/dashboard vytvoř aplikaci, zaškrtni **Web API** a přidej Redirect URI `http://127.0.0.1:8888/callback`.
2. Zkopíruj **Client ID** do `apps.spotify.client_id`.
3. Spusť `python apps_setup.py login spotify`.

Spotify od února 2026 dovoluje ovládání přehrávání přes vývojářskou aplikaci jen s **Premium** účtem. Bez Premium ORION místo puštění otevře ve Spotify hledání.

## 4. Kontrola

```
python apps_setup.py check
python apps_setup.py try "co mám zítra v kalendáři"
```

`check` jen čte (nic nemění) a u každé aplikace napíše OK nebo chybu.

## Co můžeš ORIONu říct

- „další“, „pauza“, „hlasitěji“, „pusť playlist Na běhání“, „co teď hraje?“
- „co mám zítra?“, „přidej zubaře v pátek v 8:15“, „přesuň poradu na čtvrtek 14:00“, „zruš trénink 11. 12.“
- „z tabulky v posledním mailu od Petra udělej události v kalendáři“ (nebo „…jen mi je ukaž“ pro náhled)
- „mám nějaké nepřečtené maily od banky?“
- „najdi na OneDrivu smlouvu“, „přidej úkol koupit dárky do pátku“, „odškrtni úkol mléko“
- „přidej do Excelu Výdaje řádek dnes, benzín, 1200“, „co je v tabulce Rozpočet?“
- „napiš ve Wordu pozvánku na oslavu“, „udělej v PowerPointu prezentaci o dovolené“, „co je v dokumentu Smlouva?“
- „udělej Google dokument s pozvánkou na oslavu“, „udělej prezentaci o výletě do Krkonoš“
- „otevři Spotify a Word“

## Bezpečnost

- ORION sám udělá všechno, co jde vrátit. Než něco smaže (třeba zruší událost v kalendáři), zeptá se a čeká na tvoje „ano“. Odpověď platí 5 minut, „ne“ nebo jiný příkaz smazání zruší.

- Událost se nikdy nevytvoří dvakrát: ORION si pamatuje, co z které tabulky udělal, a kontroluje i kalendář.
- Když odpovídá víc událostí nebo úkolů, ORION se zeptá, kterou myslíš, a nic nemění.
- Tabulka s víc než 100 událostmi se neimportuje (`apps.email_to_calendar.max_events`).
- Automatické hlídání pošty (`apps.email_to_calendar.watch`) je vypnuté. Po zapnutí zpracuje jen e-maily od odesílatelů v `allowed_senders`.
- Nový soubor Word nebo PowerPoint nikdy nepřepíše existující. Před připsáním do souboru na PC se uloží záloha, a soubor na OneDrivu se přepíše jen tehdy, když ho mezitím nikdo nezměnil (předchozí verze zůstane v historii verzí OneDrivu).
- Před zápisem do Excelu na disku se uloží záloha do složky `.jarvis-backup` vedle souboru. Sešit s grafy nebo obrázky ORION na disku neupravuje (knihovna by je ztratila), na OneDrivu ano.
- Text, který vypadá jako číslo nebo datum (např. `00123`, `1/2`), se do Google Tabulek a Excelu online zapíše jako text, přesně jak je.
- Data jako 3/4/2027 v tabulce: v češtině den/měsíc, v angličtině měsíc/den, pokud hodnota jako 13/4 pořadí neurčí. Data s tečkami (3.4.2027) jsou vždy den.měsíc.
- Smazanou událost najdeš v koši Google Kalendáře, resp. ve složce Odstraněná pošta v Outlooku. Změny v Google souborech jdou vrátit přes Historii verzí.
