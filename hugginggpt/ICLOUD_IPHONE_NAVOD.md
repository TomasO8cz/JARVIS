# iCloud a iPhone v ORIONovi

*[English version](ICLOUD_IPHONE_GUIDE.md)*

ORION (jméno se mění v `assistant_name` v configu) umí pracovat s iCloudem a iPhonem jen přes **oficiální cesty Applu a Microsoftu**. K tvému Apple ID se nikdy nepřihlašuje neoficiálními knihovnami, takže nehrozí zablokování účtu ani únik hesla.

## Co jde a co ne

| Funkce | Jde? | Jak |
| - | - | - |
| Kalendář iCloud (číst, přidat, přesunout, zrušit) | ano | CalDAV + heslo pro aplikace. Opakované události jen čte (měnit je v iPhonu). |
| Kontakty (číslo, e-mail, narozeniny) | ano, jen čtení | CardDAV + heslo pro aplikace |
| Fotky z iPhonu (ukázat nejnovější, za den, počet, otevřít) | ano | iCloud pro Windows synchronizuje fotky do složky na PC |
| iCloud Drive (najít, otevřít, poslat soubor do iPhonu) | ano | složka iCloud Drive z iCloudu pro Windows |
| Příchozí zprávy (SMS, iMessage), hovory, oznámení aplikací | ano | Propojení s telefonem (Phone Link) je ukáže ve Windows, ORION je čte a pamatuje si je 14 dní |
| Poslat zprávu | ano, vždy po potvrzení | ORION připraví text, ty napíšeš „pošli“; odešle ji iPhone zkratkou, nebo se otevře v Phone Linku |
| Zavolat | ano | přes Phone Link (hovor běží v iPhonu, mluvíš přes PC) |
| Ovládat ORIONa z iPhonu hlasem (Siri) | ano | zkratka „ORIONe“ (viz níže) nebo konektor v aplikaci Claude |
| Poslat fotku nebo soubor z iPhonu do PC | ano | zkratka v nabídce Sdílet |
| Skupinové zprávy, obrázky ve zprávách | **ne** | Phone Link je pro iPhone nepodporuje |
| Historie zpráv před zapnutím | **ne** | Phone Link posílá jen nové zprávy, když je iPhone připojený přes Bluetooth |
| Připomínky, Poznámky, Najít, Zdraví, Peněženka | **ne** | Apple pro ně nemá žádné veřejné rozhraní (část jde ručně přes Zkratky) |
| Fotky hledat podle obsahu („fotky psa“) | zatím ne | složka má jen jména a data; dá se doplnit lokálním modelem |
| Přečíst zprávy přímo z iCloudu | **ne** | Apple to nedovoluje; neoficiální knihovny by riskovaly tvůj Apple ID, proto je nepoužívám |

## Instalace (jednou, asi 20 minut)

### 1. iCloud pro Windows (fotky a iCloud Drive)
1. Z Microsoft Store nainstaluj **iCloud** a přihlas se Apple ID.
2. Zapni **Fotky** a **iCloud Drive**. Fotky budou v `Obrázky\iCloud Photos\Photos`, Drive v `C:\Users\<ty>\iCloudDrive`.
3. Tip: v nastavení Fotek zapni „Stahovat ve formátu High Efficiency“ jen když máš balíček `pillow-heif` (je v requirements.txt), jinak se HEIC fotky ukážou jen jménem.

### 2. Kalendář a kontakty
1. Na <https://account.apple.com> → **Přihlášení a zabezpečení** → **Hesla pro aplikace** vytvoř heslo s názvem `ORION` (tvar `xxxx-xxxx-xxxx-xxxx`). Toto heslo umí jen kalendář, kontakty a poštu, nic nekoupí a nezmění tvůj účet. Zrušit ho můžeš kdykoli tamtéž.
2. Ve složce `hugginggpt\server`: `python apps_setup.py login icloud`, zadej Apple ID a heslo pro aplikace. Uloží se do **Správce přihlašovacích údajů Windows**, ne do souboru.
3. V `configs/config.pc.yaml`: `apps.icloud.enabled: true`, do `apps.calendar.providers` přidej `icloud` (první v seznamu = kam jdou nové události). V `apps.icloud.calendar` můžeš určit kalendář, např. `Domů`.
4. Ověření: `python apps_setup.py check`.

Odpojení: `python apps_setup.py logout icloud` (a heslo zruš na account.apple.com).

### 3. Zprávy, hovory a oznámení: Propojení s telefonem
1. Ve Windows otevři **Propojení s telefonem** (Phone Link), vyber **iPhone** a naskenuj QR kód aplikací **Propojení s Windows** v iPhonu. Spáruj přes Bluetooth.
2. V iPhonu: **Nastavení → Bluetooth → (tvoje PC) → i** zapni **Zobrazovat oznámení**, **Synchronizovat kontakty** a **Sdílet systémová oznámení**.
3. Ve Windows nech oznámení pro Propojení s telefonem zapnutá (Nastavení → Systém → Oznámení).
4. ORION si každých 15 s zkopíruje nová oznámení z iPhonu do `data/apps/iphone_inbox.jsonl`, takže je najde i po zavření oznámení. Čte jen kopii databáze oznámení Windows, originál nemění.

Zkus: „Co mi psala máma?“, „Kdo mi dnes volal?“, „Přišlo mi něco z Instagramu?“, „Zavolej Petrovi.“

### 4. Zkratky v iPhonu (Siri, odesílání zpráv, soubory)
1. Na PC: `python iphone_bridge.py --new-token` → zkopíruj token (ukáže se jen jednou).
2. Spusť most: `python iphone_bridge.py` (poslouchá jen na 127.0.0.1:8011).
3. Zpřístupni ho iPhonu přes Tailscale (stejně jako konektor pro aplikaci Claude):
   `tailscale funnel --bg --set-path=/iphone localhost:8011`
   Adresa pro zkratky pak je `https://<jméno-pc>.<tailnet>.ts.net/iphone`.
   (Bez Funnelu: nainstaluj Tailscale i do iPhonu a použij `http://<jméno-pc>:8011` v rámci tailnetu.)
4. V iPhonu v aplikaci **Zkratky** vytvoř tyto zkratky. Každá akce **Získat obsah URL** má: Metoda `POST` (nebo `GET`), Záhlaví `Authorization` = `Bearer <token>`, Tělo požadavku `JSON`.

| Zkratka | Akce |
| - | - |
| **ORIONe** (Siri: „Hej Siri, ORIONe“) | Diktovat text → Získat obsah URL `…/iphone/ask` POST, JSON `text` = Diktovaný text → Přečíst text (Obsah URL) |
| **ORION odeslat** | Získat obsah URL `…/iphone/outbox` GET → Získat hodnotu slovníku `messages` → Opakovat s každou: Odeslat zprávu (text = `text`, příjemce = `to`) |
| **Poslat ORIONovi** (v listu Sdílet, vstup Obrázky a Soubory) | Získat obsah URL `…/iphone/file?name=Název souboru` POST, Tělo = Soubor, soubor = Vstup zkratky |

Automatizace (Zkratky → Automatizace → Nová, zvol **Spustit okamžitě**):
- **Zpráva** od vybraných lidí → Získat obsah URL `…/iphone/message`, JSON `from` = Odesílatel, `text` = Zpráva. Hodí se, když PC není spárované přes Bluetooth. Přijatá zpráva se nikdy nespustí jako příkaz, jen se uloží.
- **Čas** (např. každou hodinu) nebo **Při otevření aplikace** → spusť zkratku **ORION odeslat**, ať připravené zprávy odejdou samy.
- **Baterie**, **Příchod domů** apod. → `…/iphone/event`, JSON `type` a `text`.

Pozn.: když v configu změníš `assistant_name`, přejmenuj zkratky podle nového jména (asistent hlásí „zkratka <jméno> odeslat“) a složku pro soubory v iCloud Drive (výchozí je jméno asistenta, např. `iCloud Drive/ORION`).

## Posílání zpráv krok za krokem
1. „Napiš Petrovi, že přijdu o 10 minut později.“
2. ORION najde Petra v kontaktech iCloudu (mobilní číslo) a ukáže: *Mám poslat zprávu pro Petr Novák (+420…): „Přijdu o 10 minut později“?*
3. Napíšeš „pošli“ nebo „ano“ (nebo „zruš“). Bez potvrzení se nic neodešle; když napíšeš cokoli jiného nebo uplyne 10 minut, připravená zpráva se zahodí.
4. Podle `apps.iphone.send_via`:
   - `shortcut` (výchozí): zpráva čeká, odešle ji zkratka **ORION odeslat** z iPhonu (iMessage i SMS, jako bys ji psal sám).
   - `phone-link`: otevře se okno zprávy v Propojení s telefonem, odešleš Enterem.

## Bezpečnost
- Heslo k Apple ID ORION nikdy nezná. Heslo pro aplikace je ve Správci přihlašovacích údajů Windows a umí jen kalendář/kontakty.
- Most pro Zkratky je jen na 127.0.0.1, chráněný dlouhým tokenem (uložený jen jako hash); po 20 špatných pokusech se na 10 minut zamkne. Nový token: `--new-token` (starý přestane platit).
- Zprávy od jiných lidí (`/message`) se jen ukládají, nikdy se nespouští jako příkazy.
- Data z iPhonu (`data/apps/iphone_inbox.jsonl`, nahrané soubory) zůstávají na PC a mažou se po `keep_days` (14 dní).
- ORION v iCloudu nic nemaže kromě události, kterou mu výslovně řekneš zrušit.

## Co jsem neověřil na skutečném PC
Kód je otestovaný 34 automatickými testy (kalendář a kontakty proti skutečnému CalDAV/CardDAV serveru Radicale, databáze oznámení se stejnými tabulkami jako ve Windows). Na tvém PC a iPhonu je potřeba ověřit:
- přesný text oznámení z Phone Linku (rozpoznání zpráva/hovor je podle slov, případně doladím),
- jestli Phone Link otevře `sms:` odkaz s textem (proto je výchozí odesílání přes zkratku),
- přihlášení k iCloudu tvým heslem pro aplikace.

Po instalaci spusť `python apps_setup.py check` a pošli mi výstup.
