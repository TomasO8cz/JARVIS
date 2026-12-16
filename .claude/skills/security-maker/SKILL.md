---
name: security-maker
description: Security maker – kompletní bezpečnostní audit aplikace ve stylu pentestera přes 20 oblastí (přihlašování, oprávnění, databáze, hesla, vstupy/XSS, cizí skripty/CSP, logy, admin, SQL injection, .env a tajemství, CORS, cookies, CSRF, reset hesla, upload souborů, ceny a platby, debug režim, závislosti/CVE, uniklé klíče v gitu, HTTPS a hlavičky), oprava nalezených problémů v kódu, ověření oprav a srozumitelný report v češtině. Použij, když uživatel chce bezpečnostní audit, pentest, kontrolu bezpečnosti před spuštěním nebo napíše „Security maker“.
---

# Security maker

Proveď kompletní bezpečnostní audit této aplikace, jako bys byl zkušený bezpečnostní tester (pentester). Než aplikaci uživatel pustí ven, chce mít jistotu, že je bezpečná. Projdi systematicky všech 20 oblastí níže, u každé napiš, co jsi našel, a nalezené problémy rovnou oprav v kódu.

Pokud uživatel předal argument (cestu, složku, část aplikace), zaměř audit na ni; jinak auditu podléhá celý repozitář.

## 20 oblastí auditu

### 1. PŘIHLAŠOVÁNÍ (AUTHENTICATION)
- Je přihlášení chráněné proti brute-force (rate limiting, lockout)?
- Jsou session tokeny bezpečné (dostatečně dlouhé, náhodné, expirace)?
- Nejde obejít přihlášení (např. změnou URL, cookie, ID v adrese)?

### 2. OPRÁVNĚNÍ (AUTHORIZATION)
- Může běžný uživatel vidět nebo měnit data jiného uživatele (IDOR)?
- Kontroluje se oprávnění na serveru, ne jen v prohlížeči?
- Jsou admin funkce dostupné jen adminům?

### 3. DATABÁZE
- Jsou databázové přístupy zabezpečené (silné heslo, omezený přístup)?
- Neunikají data přes chybové hlášky?
- Jsou zálohy a přístup k nim chráněné?

### 4. HESLA
- Jsou hesla uložená jednosměrně hashovaná (bcrypt / argon2), nikdy v čitelné podobě?
- Je vynucená minimální síla hesla?

### 5. FORMULÁŘE A VSTUPY
- Validuje a čistí se každý vstup od uživatele na serveru?
- Je aplikace chráněná proti XSS (vkládání skriptů přes formuláře)?

### 6. CIZÍ SKRIPTY
- Načítají se skripty jen z důvěryhodných zdrojů?
- Mají externí skripty SRI hash (integrity)?
- Je nastavená Content Security Policy (CSP)?

### 7. LOGY
- Nelogují se hesla, tokeny ani citlivá data?
- Nejsou logy veřejně přístupné?

### 8. ADMIN STRÁNKY
- Jsou admin stránky skryté a chráněné přihlášením + oprávněním?
- Nejde se na ně dostat přes přímou URL bez práv?

### 9. SQL DOTAZY
- Používají se parametrizované dotazy / prepared statements všude?
- Není nikde SQL injection (vkládání SQL přes vstupy)?

### 10. SOUBOR .ENV A TAJEMSTVÍ
- Nejsou API klíče a hesla natvrdo v kódu?
- Je .env v .gitignore a není veřejně přístupný přes web?

### 11. CORS
- Je CORS nastavený jen na povolené domény, ne na * (všechny)?
- Neposílají se credentials na cizí domény?

### 12. COOKIES
- Mají cookies příznaky HttpOnly, Secure a SameSite?
- Obsahují jen to, co musí?

### 13. CSRF
- Jsou formuláře a akce měnící data chráněné CSRF tokenem?
- Nejde akci provést z cizí stránky v prohlížeči přihlášeného uživatele?

### 14. RESET HESLA
- Jsou resetovací tokeny jednorázové, náhodné a s krátkou expirací?
- Neprozrazuje formulář, jestli e-mail v systému existuje?

### 15. NAHRÁVÁNÍ SOUBORŮ
- Kontroluje se typ a velikost nahraných souborů na serveru?
- Nejde nahrát spustitelný soubor (skript) a spustit ho?
- Jsou nahrané soubory uložené mimo veřejně spustitelnou složku?

### 16. CENY A PLATBY
- Počítají se ceny a částky vždy na serveru, nikdy z dat od klienta?
- Nejde změnit cenu v prohlížeči a zaplatit míň?

### 17. LADICÍ REŽIM (DEBUG)
- Je v produkci vypnutý debug režim a podrobné chybové hlášky?
- Nejsou veřejné žádné testovací / vývojové stránky?

### 18. KNIHOVNY A ZÁVISLOSTI
- Jsou všechny knihovny aktuální a bez známých zranitelností (CVE)?
- Nejsou v projektu zbytečné balíčky?

### 19. UNIKLÉ KLÍČE V GITU
- Nejsou v historii Gitu žádné API klíče, hesla ani tokeny?
- Pokud ano, navrhni jejich okamžitou rotaci (zneplatnění a vydání nových).

### 20. HTTPS A BEZPEČNOSTNÍ HLAVIČKY
- Běží vše přes HTTPS a přesměrovává HTTP na HTTPS?
- Jsou nastavené hlavičky HSTS, X-Content-Type-Options, X-Frame-Options / frame-ancestors a Referrer-Policy?

## Jak máš postupovat
1. Nejdřív si projdi celý kód a strukturu projektu.
2. U každé z 20 oblastí napiš: OK / problém nalezen, a stručně proč. Pokud se oblast aplikace netýká (např. nemá platby), napiš „netýká se“ a proč.
3. Nalezené problémy rovnou oprav v kódu. U každé opravy vysvětli, co bylo špatně a co jsi změnil.
4. Po opravách ochrany otestuj (např. zkus obejít přihlášení, vložit skript do formuláře, změnit ID v URL, změnit cenu) a ověř, že útoky neprojdou. Testuj jen lokálně (lokální server, testy) – nikdy proti produkci.
5. Nakonec dej přehledný report: co bylo nalezeno, co bylo opraveno, co ještě zbývá udělat ručně (např. rotace klíčů, nastavení na serveru) a celkové hodnocení připravenosti na spuštění.

## Pravidla
- Piš česky a srozumitelně, uživatel není bezpečnostní expert.
- Nic nespouštěj ani nenasazuj do produkce bez potvrzení uživatele.
- Nalezené tajné klíče nikdy nevypisuj celé – uveď jen soubor, řádek a typ klíče.
