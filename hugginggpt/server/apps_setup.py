"""Sign in to the apps JARVIS uses and check that they work. Run on the PC, from hugginggpt/server:

    python apps_setup.py login google      # Gmail, Google Calendar, Drive, Docs, Sheets, Slides
    python apps_setup.py login microsoft   # Outlook mail and calendar, OneDrive, To Do, Excel online
    python apps_setup.py login spotify     # Spotify (Premium needed to control playback)
    python apps_setup.py check             # read-only test of every connected app
    python apps_setup.py try "co mám zítra v kalendáři"   # run one request through the apps (needs Claude Code)

The config is configs/config.pc.yaml unless you pass --config.
"""
import argparse
import datetime as dt
import logging
import sys

import yaml

import apps
from apps.common import AppError, now


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    settings = dict(config.get("apps") or {})
    settings.setdefault("data_dir", "data/apps")
    return config, settings


def login(name, settings):
    import os
    os.makedirs(settings["data_dir"], exist_ok=True)
    if name == "google":
        from apps import google_auth
        google_auth.credentials(settings, interactive=True)
        print("Google je připojený.")
    elif name == "microsoft":
        from apps import ms_auth
        ms_auth.access_token(settings, interactive=True)
        me = ms_auth.graph(settings, "GET", "/me", params={"$select": "displayName,userPrincipalName"})
        print(f"Microsoft 365 je připojený: {me.get('displayName')} ({me.get('userPrincipalName')}).")
    elif name == "spotify":
        from apps.music import Music
        music = Music(settings, logging.getLogger("apps"))
        if not music.spotify_enabled():
            raise AppError("Chybí apps.spotify.client_id v configu (návod v README).")
        auth = music.auth_manager(open_browser=True)
        auth.get_access_token()
        print("Spotify je připojené.")
    else:
        raise AppError("Neznámá služba. Použij: google, microsoft nebo spotify.")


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
            step(f"kalendář {cal_name}", lambda c=calendar: f"{len(c.list(start, start + dt.timedelta(days=7)))} událostí v příštích 7 dnech")
    if "email" in hub.tasks:
        for source_name, source in hub.part("email").sources.items():
            step(f"pošta {source_name}", lambda s=source: f"{len(s.recent(days=2, limit=5))} e-mailů za 2 dny (čteno jen pro test)")
    if hub.google:
        def drive():
            files = hub.part("google-drive").api("drive", "v3").files().list(pageSize=1, fields="files(name)").execute()
            return "Google Disk dostupný" + (f" (např. {files['files'][0]['name']})" if files.get("files") else "")
        step("Google Disk/Dokumenty/Tabulky/Prezentace", drive)
    if hub.microsoft:
        from apps import ms_auth
        step("OneDrive", lambda: "OneDrive dostupný, " + str(ms_auth.graph(settings, "GET", "/me/drive", params={"$select": "quota"}).get("quota", {}).get("state", "ok")))
        step("Microsoft To Do", lambda: f"{len(ms_auth.graph(settings, 'GET', '/me/todo/lists').get('value', []))} seznamů úkolů")
    music = hub.part("music-control")
    if music.spotify_enabled():
        step("Spotify", lambda: "zařízení: " + (", ".join(d["name"] for d in music.spotify().devices().get("devices", [])) or "žádné (otevři Spotify)"))
    else:
        step("Hudba", lambda: "Spotify není nastavené, použijí se mediální klávesy Windows" if sys.platform == "win32" else "mimo Windows")
    for name, ok, detail in results:
        print(f"[{'OK' if ok else 'CHYBA'}] {name}: {detail}")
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
    parser.add_argument("--config", default="configs/config.pc.yaml")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("login").add_argument("service", choices=["google", "microsoft", "spotify"])
    sub.add_parser("check")
    sub.add_parser("try").add_argument("text")
    options = parser.parse_args()
    config, settings = load(options.config)
    logging.basicConfig(level=logging.WARNING)
    try:
        if options.command == "login":
            login(options.service, settings)
        elif options.command == "check":
            sys.exit(0 if check(settings) else 1)
        else:
            try_request(config, settings, options.text)
    except AppError as e:
        print(f"Chyba: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
