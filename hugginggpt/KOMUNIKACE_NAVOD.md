# ORION ti píše a volá (iPhone)

(Jméno asistenta je v configu `assistant_name`, výchozí ORION. Změníš ho tam nebo v Jarvis Hubu a ORION se tak představuje všude: ve zprávách, v „📞 ORION volá“ i v hovoru.)

ORION se ozve sám: ráno ti řekne, co tě čeká, připomene hodinu nebo směnu, upozorní na důležitý e-mail nebo přehřátou grafiku, a když je to potřeba, „zavolá“. Ty mu můžeš kdykoli napsat, poslat hlasovku nebo s ním mluvit jako po telefonu.

| Kanál | Co umí | Cena |
| - | - | - |
| **Telegram bot** | Obousměrný chat. Píšeš nebo posíláš hlasovky, ORION odpovídá textem i hlasem. Sem chodí i jeho zprávy. | zdarma |
| **ntfy** (z režimů) | Rychlá oznámení na zamčenou obrazovku, i „📞 ORION volá“. | zdarma |
| **Hovor v Safari** | Klepneš na oznámení nebo na ikonu na ploše a mluvíte spolu nahlas, bez rukou: ORION mluví, pak poslouchá, když se odmlčíš, odpoví. | zdarma |
| **Opravdový telefonát** (Twilio) | Zazvoní ti telefon a ORION česky přečte zprávu. | **placené, vypnuté** |

```
iPhone: Telegram ⇄ api.telegram.org ⇄ PC (JARVIS se ptá sám, žádný otevřený port)
iPhone: ntfy ← ntfy.sh ← PC
iPhone: Safari (hovor) → Tailscale (jen tvoje zařízení) → PC 127.0.0.1:8020
```

Řeč rozpoznává PC samo (faster-whisper, zdarma, offline). Hlas ORIONa jsou bezplatné hlasy Microsoft Edge (výchozí mužský `cs-CZ-AntoninNeural`). Nic z toho nečerpá limit Claude Pro; jen tvoje otázky jdou přes JARVISe jako obvykle.

## Kdy smí volat (podle režimů)

| Režim | Píše | Volá |
| - | - | - |
| normální | ano | ano |
| škola, práce, noc, hra | jen podle pravidel režimu (urgentní věci vždy) | **jen urgentní** |

Když volat nesmí, napíše. Když si hovor vyžádáš sám („zavolej mi v 6:45“), zavolá v každém režimu. Pravidla změníš v `comms.calls.policy` (`allow`, `urgent_only`, `never`).

## Nastavení (jednou, asi 15 minut)

Ve složce `hugginggpt\server`:

1. `pip install -r requirements.txt` (přidá faster-whisper). Pro hlasové zprávy v Telegramu nainstaluj ffmpeg: `winget install Gyan.FFmpeg`. Bez něj chodí hlas jako zvukový soubor.
2. **Telegram:** `python comms_setup.py telegram`
   - V Telegramu napiš **@BotFather** → `/newbot` → jméno (např. ORION) → uživatelské jméno končící na `bot`.
   - Token od BotFathera vlož do skriptu.
   - Skript ukáže odkaz na bota a kód. Na iPhonu otevři odkaz a pošli `/start KÓD`. Hotovo: bot poslouchá jen tebe, ostatní ignoruje.
3. **Hovor v Safari:** nainstaluj [Tailscale](https://tailscale.com/download) na PC i iPhone (zdarma, stejný účet), pak:
   - `python comms_setup.py call`: vytvoří klíč, zjistí adresu PC a pošle ti odkaz do Telegramu.
   - Na PC jednou: `tailscale serve --bg --https=8443 http://127.0.0.1:8020` (stránka je vidět jen tvým zařízením, ne internetu).
   - Na iPhonu otevři odkaz v Safari → Sdílet → **Přidat na plochu**. Ikona = „zavolat ORIONovi“. Při prvním hovoru povol mikrofon.
4. **ntfy** máš z režimů (`python modes_setup.py phone`). Chodí tam i „📞 ORION volá“; klepnutím se otevře hovor.
5. Spusť JARVIS jako obvykle (`python awesome_chat.py --config configs/config.pc.yaml --mode server`) a vyzkoušej: `python comms_setup.py test`. Mělo by přijít: zpráva, hlasovka a „volá ti“.

Stav kdykoli: `python comms_setup.py status`. Ranní přehled hned: `python comms_setup.py briefing` (s `--send` ho i pošle).

## Co mu můžeš říct (Telegram, web, hovor, PC)

- cokoli jako jinak: „nakresli kočku“, „co mám zítra v kalendáři“, „pusť Queen“
- „zavolej mi“ → zazvoní hned
- „zavolej mi v 6:45 ať vstanu“, „zavolej mi zítra v 7“
- „připomeň mi za 20 minut vyndat prádlo“, „napiš mi v 17:00 koupit mléko“
- „připomínky“, „zruš připomínky“, „ranní přehled“
- v Telegramu i příkazy `/prehled`, `/zavolej`, `/rezim`, `/pripominky`, `/hovor`, `/pomoc`

Na hlasovku odpoví i hlasem, na text textem (`comms.telegram.reply_voice`: `auto`, `always`, `never`).

## ORION navrhuje a ty odpovíš „ano“ (`comms.proposals`)

Když ORION potřebuje tvůj souhlas, napíše ti na telefon s tlačítky **✅ Ano / ❌ Ne** a návrh ti řekne i hlasem („… Mám to udělat? Řekni ano, nebo ne.“). Typicky přichází od ovládání PC: PC je přetížené, aplikace zamrzla, dochází místo na disku. ORION pak navrhne postupně vše uložit a zavřít, co zatěžuje.

- Odpovědět můžeš tlačítkem, napsat „ano“ / „ne“, poslat to hlasovkou, nebo to říct v hovoru. Kód z PC (`ano 1234`) psát nemusíš: holé „ano“ do 10 minut patří k poslednímu návrhu a platí jen jednou.
- Pokud PC nezamrzlo, můžeš to udělat i sám na PC, nebo odpovědět v chatu na PC jako dřív (`ano 1234`).
- Kam návrh dorazí, rozhoduje režim (kategorie `system`): ve škole, v práci a v noci počká, pokud není urgentní. Na telefon s tlačítky přijde vždy, když ho režim nepozdrží. `call: true` = ORION s návrhem rovnou „zavolá“ (tam, kde režim volání dovolí).

## Co ORION hlídá sám (`comms.proactive`)

- **Ranní přehled** v 7:00 (o víkendu v 9:00): počasí (Open-Meteo, zdarma; nastav `location` na svoje město), dnešní kalendář, počet nepřečtených e-mailů, režim. Přijde jako zpráva i hlasovka. `as_call: true` = ORION místo toho ráno „zavolá“. Když bylo PC ráno vypnuté, přehled v poledne nepošle.
- **Kalendář:** 15 minut před událostí. Události s klíčovým slovem v `call_keywords` (např. `[Zkouška, Doktor]`) volají.
- **E-maily:** každých 5 minut nepřečtené. Důležitý = odesílatel z `vip`, nebo slova jako „urgentní, důležité, asap“. `urgent_senders` dorazí i ve škole a v noci (`call_urgent: true` = zavolá). Při prvním spuštění se jen naučí, co už ve schránce je. V herním režimu počká.
- **PC:** málo místa na disku, plná RAM, grafika nad 85 °C. Stejné upozornění nejvýš jednou za 2 hodiny.

Kam co dorazí, rozhodují režimy (kategorie `briefing`, `calendar`, `email`, `system`, `reminder`, `urgent`). Telefon = Telegram i ntfy (`comms.phone_channels`).

## Opravdový telefonát přes Twilio (placené, vypnuté)

Zdarma ORION „volá“ přes oznámení a hovor v Safari. Aby zazvonil skutečný telefon, potřebuje operátora, a to stojí peníze. Ceny Twilio (prosinec 2026):

- číslo, ze kterého volá: americké asi **1,15 $ měsíčně** (české jen jako bezplatná linka za 35 $ měsíčně)
- hovor na český mobil z amerického čísla asi **0,15 $ za minutu** (z čísla v EU asi 0,05 $)
- česká řeč `<Say>`: základní hlasy zdarma, lepší od 0,0008 $ za 100 znaků
- zkušební účet má 15 $ kredit, ale volá jen na ověřená čísla a před hovorem pustí anglickou hlášku Twilia

Při 10 krátkých hovorech měsíčně vychází asi 2,50–3 $ měsíčně. Zapnutí **jen po tvém souhlasu**:

```yaml
comms:
  calls:
    phone:
      enabled: true          # placené
      only_urgent: true      # skutečně zvoní jen urgentní věci, zbytek přes Safari
      max_calls_per_day: 3
      account_sid: AC...
      auth_token: ...
      from_number: "+1..."   # číslo z Twilia
      to_number: "+420..."   # tvůj iPhone
```

Nejjednodušší je zapnout to v **Jarvis Hubu** v sekci „Zprávy a volání“: přepínač, údaje z Twilia, tlačítko na ověření údajů (zdarma) a na zkušební hovor. Změna platí hned, bez restartu ORIONa. Auth Token můžeš místo configu dát do proměnné prostředí `TWILIO_AUTH_TOKEN`.

Z příkazové řádky: `python comms_setup.py twilio-check` ověří údaje bez volání, `python comms_setup.py twilio-test` jednou zavolá (placené; funguje i s vypnutým přepínačem, protože o hovor žádáš sám, denní limit platí). Během telefonátu ORION jen mluví; odpovídat mu můžeš v Telegramu nebo v hovoru v Safari.

## Bezpečnost

- Telegram bot obsluhuje jen tvůj spárovaný chat. Kód pro spárování platí 15 minut a jen jednou. Znovu spárovat: `python comms_setup.py telegram`.
- Stránka hovoru běží jen na `127.0.0.1` a ven jde jen přes `tailscale serve` k tvým zařízením. Bez klíče nebo platného odkazu hovoru nic neudělá. Klíč je v části odkazu za `#`, kterou prohlížeč nikam neposílá. Odkaz hovoru, který ORION pošle, platí 15 minut. Uniklý klíč: `python comms_setup.py call --new-key`.
- Zvuk hovoru a hlasovky se po hodině mažou. `data/comms` (token bota, klíč) nikomu neposílej, je v `.gitignore`.
- Telegram zprávy jdou přes servery Telegramu (běžný chat, ne end-to-end šifrovaný). Hovor v Safari jde jen mezi iPhonem a PC.

## Řešení problémů

- **Bot neodpovídá:** běží JARVIS server? `python comms_setup.py status`. Párování: JARVIS server při tom nesmí běžet.
- **Hovor: „Odkaz vypršel“:** odkaz z oznámení platí 15 minut, použij ikonu na ploše.
- **Hovor neslyší:** Safari → aA → Nastavení webu → Mikrofon: Povolit. iPhone musí mít zapnutý Tailscale.
- **Pomalé rozpoznávání:** `comms.stt.model: small` (rychlejší) místo `medium`.
