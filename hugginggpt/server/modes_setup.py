"""Set up and check JARVIS' modes from the command line (run in hugginggpt/server).

    python modes_setup.py phone                 # iPhone notifications: make a secret topic and send a test
    python modes_setup.py games                 # list the games
    python modes_setup.py add "C:\\Games\\X\\x.exe"   # mark a program as a game (or: add x.exe)
    python modes_setup.py remove x.exe
    python modes_setup.py status                # which mode is on now and where notifications go
    python modes_setup.py restore               # put the PC back if a game mode was left half-done

Use --config to pick another config (default configs/config.pc.yaml). JARVIS picks up a game
added here within a few seconds, without a restart.
"""
import argparse
import logging
import sys

import yaml

from jarvis_platform.config import default_config_path, load_config

import modes
from modes.notify import new_topic


def load(config_path):
    config = load_config(config_path)  # `base:` (config.mac.yaml) is followed
    settings = dict(config.get("modes") or {})
    settings.setdefault("language", config.get("language", "cs"))
    settings.setdefault("assistant_name", config.get("assistant_name") or "Jarvis")
    settings.setdefault("timezone", (config.get("apps") or {}).get("timezone") or "Europe/Prague")
    endpoint = ((config.get("local") or {}).get("endpoint") or "").rstrip("/").removesuffix("/v1")
    settings.setdefault("ollama_url", endpoint)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    return modes.ModeManager(settings, logging.getLogger("modes"), passive=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="JARVIS modes")
    parser.add_argument("command", choices=["phone", "games", "add", "remove", "status", "restore"])
    parser.add_argument("value", nargs="?")
    parser.add_argument("--config", default=default_config_path())  # config.mac.yaml on a Mac
    parser.add_argument("--new-topic", action="store_true", help="phone: replace the topic (e.g. if it leaked)")
    a = parser.parse_args(argv)
    m = load(a.config)
    cs = m.s.get("language", "cs") != "en"

    if a.command == "phone":
        if (m.s.get("phone") or {}).get("topic"):
            print("Topic je v configu (modes.phone.topic)." if cs else "The topic is set in the config (modes.phone.topic).")
        elif not m.phone.topic or a.new_topic:
            m.phone.save_topic(new_topic())
        url = m.phone.subscribe_url()
        if cs:
            print("1. Na iPhonu nainstaluj aplikaci „ntfy“ z App Storu (zdarma) a povol jí oznámení.")
            print(f"2. V aplikaci klepni na + a zadej téma (topic):  {m.phone.topic}")
            print(f"   Server: {m.phone.server}  (adresa {url})")
            print("3. Téma nikomu neukazuj: kdo ho zná, může oznámení číst. Nové: --new-topic")
        else:
            print("1. On the iPhone install the free \"ntfy\" app from the App Store and allow notifications.")
            print(f"2. In the app tap + and enter the topic:  {m.phone.topic}")
            print(f"   Server: {m.phone.server}  ({url})")
            print("3. Keep the topic secret: anyone who knows it can read the notifications. New one: --new-topic")
        try:
            m.phone.send(m.name, "Oznámení na iPhone fungují. 🎮" if cs else "Phone notifications work. 🎮")
            print("Zkušební oznámení odesláno." if cs else "Test notification sent.")
        except Exception as e:
            print(("Test se nepodařil: " if cs else "The test failed: ") + str(e))
            return 1
        return 0
    if a.command in ("add", "remove") and not a.value:
        print("Zadej .exe (název nebo celou cestu)." if cs else "Give the .exe (name or full path).")
        return 2
    if a.command == "add":
        result = m.handle({"action": "add_game", "game": a.value})
    elif a.command == "remove":
        result = m.handle({"action": "remove_game", "game": a.value})
    elif a.command == "games":
        result = m.handle({"action": "list_games"})
    elif a.command == "restore":
        problems = m.optimizer.restore()
        result = {"generated text": ("Hotovo." if cs else "Done.") + (f" {problems}" if problems else "")}
    else:
        result = m.handle({"action": "status"})
    print(result.get("generated text") or result.get("error"))
    return 1 if "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
