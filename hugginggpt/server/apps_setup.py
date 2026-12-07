"""Sign in to the apps JARVIS uses and check that they work. Run on the PC, from hugginggpt/server:

    python apps_setup.py login google      # Gmail, Google Calendar, Drive, Docs, Sheets, Slides
    python apps_setup.py login microsoft   # Outlook mail and calendar, OneDrive, To Do, Excel online
    python apps_setup.py login spotify     # Spotify (Premium needed to control playback)
    python apps_setup.py login icloud      # iCloud Calendar and Contacts (Apple ID + app-specific password)
    python apps_setup.py logout icloud     # forget the iCloud password on this PC
    python apps_setup.py check             # read-only test of every connected app
    python apps_setup.py try "co mám zítra v kalendáři"   # run one request through the apps (needs Claude Code)

The config is configs/config.pc.yaml unless you pass --config.
"""
import argparse
import datetime as dt
import logging
import sys

import yaml

from jarvis_platform.config import default_config_path, load_config

import apps
from apps.common import AppError, now, set_language, tr


def load(path):
    config = load_config(path)  # `base:` (config.mac.yaml) is followed
    settings = {"language": config.get("language", "cs"), "assistant_name": config.get("assistant_name") or "Jarvis",
                **(config.get("apps") or {})}
    settings.setdefault("data_dir", "data/apps")
    set_language(settings["language"])
    return config, settings


def login(name, settings):
    import os
    os.makedirs(settings["data_dir"], exist_ok=True)
    if name == "google":
        from apps import google_auth
        google_auth.credentials(settings, interactive=True)
        print(tr("Google je připojený.", "Google is connected."))
    elif name == "microsoft":
        from apps import ms_auth
        ms_auth.access_token(settings, interactive=True)
        me = ms_auth.graph(settings, "GET", "/me", params={"$select": "displayName,userPrincipalName"})
        print(tr(f"Microsoft 365 je připojený: {me.get('displayName')} ({me.get('userPrincipalName')}).", f"Microsoft 365 is connected: {me.get('displayName')} ({me.get('userPrincipalName')})."))
    elif name == "spotify":
        from apps.music import Music
        music = Music(settings, logging.getLogger("apps"))
        if not music.spotify_enabled():
            raise AppError(tr("Chybí apps.spotify.client_id v configu (návod v README).", "apps.spotify.client_id is missing in the config (see the README)."))
        auth = music.auth_manager(open_browser=True)
        auth.get_access_token()
        print(tr("Spotify je připojené.", "Spotify is connected."))
    elif name == "icloud":
        login_icloud(settings)
    else:
        raise AppError(tr("Neznámá služba. Použij: google, microsoft, spotify nebo icloud.", "Unknown service. Use: google, microsoft, spotify or icloud."))


def login_icloud(settings):
    import getpass
    from apps import icloud, icloud_auth
    print(tr("iCloud: použij Apple ID a HESLO PRO APLIKACE (ne své heslo k Apple ID).\n"
             "Vytvoříš ho na https://account.apple.com -> Přihlášení a zabezpečení -> Hesla pro aplikace (název třeba JARVIS).\n"
             "Toto heslo umí jen Kalendář a Kontakty; zrušíš ho tamtéž kdykoli.",
             "iCloud: use your Apple ID and an APP-SPECIFIC PASSWORD (not your Apple ID password).\n"
             "Make one at https://account.apple.com -> Sign-In and Security -> App-Specific Passwords (name it e.g. JARVIS).\n"
             "It can only reach Calendar and Contacts; you can revoke it there at any time."))
    user = icloud_auth.apple_id(settings) or input("Apple ID (e-mail): ").strip()
    password = getpass.getpass(tr("Heslo pro aplikace (xxxx-xxxx-xxxx-xxxx): ", "App-specific password (xxxx-xxxx-xxxx-xxxx): ")).strip()
    if not icloud_auth.check_password_format(password):
        print(tr("Pozor: heslo pro aplikace má tvar xxxx-xxxx-xxxx-xxxx (16 písmen). Zkouším ho i tak.",
                 "Note: an app-specific password looks like xxxx-xxxx-xxxx-xxxx (16 letters). Trying it anyway."))
    where = icloud_auth.save(settings, user, password)
    try:
        import zoneinfo
        cal = icloud.ICloudCalendar(settings, zoneinfo.ZoneInfo(settings.get("timezone") or "Europe/Prague"))
        names = [cal._name(c) for c in cal.calendars()]
        contacts = icloud.ICloudContacts(settings).fetch()
    except Exception:
        icloud_auth.forget(settings)
        raise
    print(tr(f"iCloud je připojený ({user}). Kalendáře: {', '.join(names)}. Kontaktů: {len(contacts)}. Heslo uloženo: {where}.",
             f"iCloud is connected ({user}). Calendars: {', '.join(names)}. Contacts: {len(contacts)}. Password stored in: {where}."))
    if not (settings.get("icloud") or {}).get("enabled"):
        print(tr("Teď v configu nastav apps.icloud.enabled: true a do apps.calendar.providers přidej icloud.",
                 "Now set apps.icloud.enabled: true in the config and add icloud to apps.calendar.providers."))


def check(settings):
    hub = apps.AppHub(settings, logging.getLogger("apps"))
    tz = hub.tz
    start = now(tz)
    results = []

    def step(name, fn):
        try:
            results.append((name, True, fn()))
        except Exception as e:  # report every app, even if one fails
            results.append((name, False, str(e)))

    if "calendar" in hub.tasks:
        for cal_name, calendar in hub.part("calendars").items():
            step(tr(f"kalendář {cal_name}", f"calendar {cal_name}"),
                 lambda c=calendar: (lambda n: tr(f"{n} událostí v příštích 7 dnech", f"{n} events in the next 7 days"))(len(c.list(start, start + dt.timedelta(days=7)))))
    if "email" in hub.tasks:
        for source_name, source in hub.part("email").sources.items():
            step(tr(f"pošta {source_name}", f"mail {source_name}"),
                 lambda s=source: (lambda n: tr(f"{n} e-mailů za 2 dny (čteno jen pro test)", f"{n} e-mails in 2 days (read only for the test)"))(len(s.recent(days=2, limit=5))))
    if hub.google:
        def drive():
            files = hub.part("google-drive").api("drive", "v3").files().list(pageSize=1, fields="files(name)").execute()
            return tr("Google Disk dostupný", "Google Drive available") + (tr(f" (např. {files['files'][0]['name']})", f" (e.g. {files['files'][0]['name']})") if files.get("files") else "")
        step("Google Disk/Dokumenty/Tabulky/Prezentace", drive)
    if hub.microsoft:
        from apps import ms_auth
        step("OneDrive", lambda: tr("OneDrive dostupný, ", "OneDrive available, ") + str(ms_auth.graph(settings, "GET", "/me/drive", params={"$select": "quota"}).get("quota", {}).get("state", "ok")))
        step("Microsoft To Do", lambda: (lambda n: tr(f"{n} seznamů úkolů", f"{n} task lists"))(len(ms_auth.graph(settings, "GET", "/me/todo/lists").get("value", []))))
    if hub.icloud:
        step(tr("iCloud kontakty", "iCloud contacts"), lambda: tr(f"{len(hub.part('icloud-contacts').fetch())} kontaktů", f"{len(hub.part('icloud-contacts').fetch())} contacts"))
    if "icloud-photos" in hub.tasks:
        from apps import icloud_files
        step(tr("iCloud Fotky", "iCloud Photos"), lambda: icloud_files.photos_folder(settings) + tr(f" ({len(hub.part('icloud-photos').items())} položek)", f" ({len(hub.part('icloud-photos').items())} items)"))
    if "icloud-drive" in hub.tasks:
        from apps import icloud_files  # noqa: F811
        step("iCloud Drive", lambda: icloud_files.drive_folder(settings))
    if "iphone-notifications" in hub.tasks:
        from apps import phone
        def phone_link():
            import jarvis_platform
            if jarvis_platform.is_mac():
                items = hub.part("iphone-reader").read()
                return tr(f"Zprávy a hovory na Macu: {len(items)} za poslední 2 dny", f"Messages and calls on the Mac: {len(items)} in the last 2 days")
            if sys.platform != "win32":
                return tr("mimo Windows", "not on Windows")
            if not phone.phone_link_installed():
                raise AppError(tr("Propojení s telefonem (Phone Link) není nainstalované", "Phone Link is not installed"))
            items = hub.part("iphone-reader").read()
            return tr(f"Phone Link nainstalovaný, {len(items)} oznámení z iPhonu ve Windows", f"Phone Link installed, {len(items)} iPhone notifications in Windows")
        step(tr("iPhone přes Phone Link", "iPhone via Phone Link"), phone_link)
    music = hub.part("music-control")
    if music.spotify_enabled():
        step("Spotify", lambda: tr("zařízení: ", "devices: ") + (", ".join(d["name"] for d in music.spotify().devices().get("devices", [])) or tr("žádné (otevři Spotify)", "none (open Spotify)")))
    else:
        step(tr("Hudba", "Music"), lambda: tr("Spotify není nastavené, použijí se mediální klávesy Windows", "Spotify is not set up, the Windows media keys are used") if sys.platform == "win32" else
             tr("Spotify není nastavené, ovládá se aplikace Spotify nebo Hudba (AppleScript)", "Spotify is not set up, the Spotify or Music app is controlled (AppleScript)")
             if sys.platform == "darwin" else tr("mimo Windows", "not on Windows"))
    for name, ok, detail in results:
        print(f"[{'OK' if ok else tr('CHYBA', 'ERROR')}] {name}: {detail}")
    return all(ok for _, ok, _ in results)


def try_request(config, settings, text):
    """Plan nothing: ask Claude (through Claude Code) to pick the app, then run it."""
    import claude_code_backend
    hub = apps.AppHub(settings, logging.getLogger("apps"))
    claude = (config.get("anthropic") or {}).get("claude_code") or {}

    def llm(system, user):
        answer, _ = claude_code_backend.complete(system, [{"role": "user", "content": user}], claude)
        return answer

    pick = apps.common.ask_json(llm, "Pick the one app task for this request. Reply with ONLY {\"task\": name}. Tasks: "
                                + "; ".join(f"{t}: {apps.TASKS[t]}" for t in hub.tasks), text)
    result = hub.run(pick.get("task"), text, llm)
    print(f"[{pick.get('task')}]", result.get("generated text") or result.get("error"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=default_config_path())  # config.mac.yaml on a Mac
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("login").add_argument("service", choices=["google", "microsoft", "spotify", "icloud"])
    sub.add_parser("logout").add_argument("service", choices=["icloud"])
    sub.add_parser("check")
    sub.add_parser("try").add_argument("text")
    options = parser.parse_args()
    config, settings = load(options.config)
    logging.basicConfig(level=logging.WARNING)
    try:
        if options.command == "login":
            login(options.service, settings)
        elif options.command == "logout":
            from apps import icloud_auth
            icloud_auth.forget(settings)
            print(tr("Heslo k iCloudu je z PC smazané. Na account.apple.com ho můžeš i zrušit.", "The iCloud password is removed from this PC. You can also revoke it at account.apple.com."))
        elif options.command == "check":
            sys.exit(0 if check(settings) else 1)
        else:
            try_request(config, settings, options.text)
    except AppError as e:
        print(tr("Chyba: ", "Error: ") + str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
