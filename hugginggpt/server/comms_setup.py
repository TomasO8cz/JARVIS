"""Set up how Jarvis writes to and calls your iPhone (run in hugginggpt/server). See KOMUNIKACE_NAVOD.md.

    python comms_setup.py telegram          # connect your own Telegram bot and pair it with your chat
    python comms_setup.py call              # the call page: a key and the address through Tailscale
    python comms_setup.py test              # a test message, voice message and "call" to the iPhone
    python comms_setup.py briefing          # show the morning briefing now (and send it with --send)
    python comms_setup.py status            # what is set up
    python comms_setup.py twilio-check      # check the Twilio credentials (free, no call)
    python comms_setup.py twilio-test       # one real phone call through Twilio (PAID; works even while switched off)
    python comms_setup.py status --json     # the same as Jarvis Hub reads from GET /comms/status

Use --config to pick another config (default configs/config.pc.yaml).
"""
import argparse
import json
import logging
import shutil
import subprocess
import sys
import time

import yaml


def build(config_path, with_modes=True):
    with open(config_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger = logging.getLogger("comms")
    settings = {"language": config.get("language", "cs"), "assistant_name": config.get("assistant_name") or "Jarvis",
                "timezone": (config.get("apps") or {}).get("timezone") or "Europe/Prague", **(config.get("comms") or {})}
    modes = None
    if with_modes and (config.get("modes") or {}).get("enabled"):
        import modes as jarvis_modes
        modes = jarvis_modes.ModeManager({"language": settings["language"], "assistant_name": settings["assistant_name"],
                                          "timezone": settings["timezone"], **config["modes"]}, logger, passive=True)
    calendar_source = mail_sources = None
    if (config.get("apps") or {}).get("enabled"):
        import apps
        hub = apps.AppHub({"language": settings["language"], **config["apps"]}, logger)
        if "calendar" in hub.tasks:
            def _calendar_source(start, end):
                found = []
                for calendar in hub.part("calendars").values():
                    try:
                        found += calendar.list(start, end)
                    except Exception as e:
                        logger.info(f"{calendar.name}: {e}")
                return found
            calendar_source = _calendar_source
        if "email" in hub.tasks:
            mail_sources = lambda: hub.part("email").sources  # noqa: E731
    import comms
    return comms.Comms(settings, logger, modes=modes, calendar_source=calendar_source, mail_sources=mail_sources,
                       config_path=config_path)


def tailscale_name():
    exe = shutil.which("tailscale")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "status", "--self", "--json"], capture_output=True, text=True, timeout=15).stdout
        return (json.loads(out).get("Self") or {}).get("DNSName", "").rstrip(".") or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def setup_telegram(c, token=None, wait_minutes=5):
    bot = c.telegram
    if bot is None:
        print("Telegram je vypnutý (comms.telegram.enabled).")
        return 1
    if token or not bot.token:
        print("1. V Telegramu napiš @BotFather, pošli /newbot, zvol jméno (např. Jarvis) a uživatelské jméno končící na „bot“.")
        print("2. BotFather pošle token (vypadá jako 123456:ABC...). Vlož ho sem:")
        token = token or input("Token: ").strip()
        bot.set_token(token)
    try:
        me = bot.me()
    except Exception as e:
        print(f"Token nefunguje: {e}")
        return 1
    code = bot.new_pairing_code()
    bot.forget_owner()
    print(f"\nBot @{me.get('username')} je připravený.")
    print(f"3. Na iPhonu otevři https://t.me/{me.get('username')} a pošli zprávu:   /start {code}")
    print(f"   (kód platí 15 minut; čekám až {wait_minutes} minut, JARVIS server teď nespouštěj)")
    deadline = time.time() + wait_minutes * 60
    while time.time() < deadline:
        try:
            for update in bot.updates(wait=25):
                message = update.get("message")
                if message and bot.accept(message):
                    c.handle_telegram(message, paired=True)
                    print("Spárováno. Jarvis ti poslal první zprávu do Telegramu.")
                    return 0
        except KeyboardInterrupt:
            return 1
        except Exception as e:
            print(f"Chyba spojení: {e}")
            time.sleep(5)
    print("Nic nepřišlo. Spusť to znovu: python comms_setup.py telegram")
    return 1


def setup_call(c, url=None, port=8020, new_key=False):
    key = c.owner_key()
    if not key or new_key:
        key = c.new_owner_key()
    if not url and not c.public_url():
        name = tailscale_name()
        if name:
            url = f"https://{name}:8443"
            print(f"Tailscale: {name}")
        else:
            print("Tailscale jsem nenašel. Nainstaluj ho z https://tailscale.com/download (PC i iPhone, stejný účet),")
            print("pak spusť znovu, nebo zadej adresu ručně: python comms_setup.py call --url https://<pc>.<tailnet>.ts.net:8443")
            return 1
    if url:
        c.save_call_settings(public_url=url)
    print("\n1. Na PC jednou spusť (zpřístupní stránku hovoru jen tvým zařízením v Tailscale, ne celému internetu):")
    print(f"   tailscale serve --bg --https=8443 http://127.0.0.1:{port}")
    print("2. Na iPhonu měj zapnutou aplikaci Tailscale (stejný účet).")
    link = c.owner_call_url()
    print(f"3. Odkaz na hovor (obsahuje klíč, nikomu ho nedávej):\n   {link}")
    print("   V Safari ho otevři, Sdílet → Přidat na plochu. Ikona pak funguje jako „zavolat Jarvisovi“.")
    if c.telegram is not None and c.telegram.configured:
        c.telegram.send_text("Tvůj odkaz na hovor se mnou. Otevři ho v Safari a přidej na plochu:", button=("📞 Hovor", link))
        print("   Poslal jsem ho i do Telegramu.")
    return 0


def test(c):
    ok = True
    print(f"Režim: {c.current_mode()}")
    if c.telegram is not None and c.telegram.configured:
        c.telegram.send_text(f"{c.name}: zkouška zprávy. ✅")
        print("Telegram: zpráva odeslána")
        try:
            print("Telegram: hlasovka odeslána" if c.speak(f"Tady {c.name}. Slyšíš mě dobře?") else "Telegram: hlas se nepovedl")
        except Exception as e:
            ok = False
            print(f"Telegram: hlas selhal: {e}")
    else:
        print("Telegram: není nastavený (python comms_setup.py telegram)")
    if c.ntfy is not None and c.ntfy.configured:
        c.ntfy.send(f"{c.name}: zkouška", "Oznámení ntfy fungují.")
        print("ntfy: oznámení odesláno")
    result = c.calls.ring(f"Tady {c.name}. Tohle je zkušební hovor.", "Zkouška", False, True)
    print("Hovor: " + (f"zvoní přes {', '.join(result['via'])}" if result.get("called") else "nikam nedorazil"))
    if result.get("called") and not result.get("url"):
        print("  Stránka hovoru není nastavená (python comms_setup.py call), poslal jsem jen zprávu.")
    return 0 if ok else 1


def status(c):
    print(f"Jméno: {c.name}, režim: {c.current_mode()}")
    tg = c.telegram
    print("Telegram: " + ("spárovaný" if tg is not None and tg.configured else
                          "token je, chybí spárování" if tg is not None and tg.token else "nenastavený"))
    print("ntfy: " + ("nastavené" if c.ntfy is not None and c.ntfy.configured else "nenastavené (python modes_setup.py phone)"))
    print("Hovor: " + (c.public_url() + "/call" if c.public_url() and c.owner_key() else "nenastavený (python comms_setup.py call)"))
    tw = c.calls.twilio.status()
    print("Twilio (placené): " + ("ZAPNUTÉ" if tw["enabled"] else "vypnuté")
          + (f", chybí: {', '.join(tw['missing'])}" if tw["missing"] else "")
          + f", dnes {tw['calls_today']}/{tw['max_calls_per_day']} hovorů")
    items = c.proactive.list_reminders()
    print(f"Připomínky: {len(items)}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Jarvis on the iPhone: Telegram, calls, briefing")
    parser.add_argument("command", choices=["telegram", "call", "test", "briefing", "status", "twilio-check", "twilio-test"])
    parser.add_argument("--json", action="store_true", help="status, twilio-check, twilio-test: answer as JSON (for Jarvis Hub)")
    parser.add_argument("--config", default="configs/config.pc.yaml")
    parser.add_argument("--token", help="telegram: the bot token from @BotFather")
    parser.add_argument("--url", help="call: the public address, e.g. https://pc.tailnet.ts.net:8443")
    parser.add_argument("--new-key", action="store_true", help="call: a new key (the old link stops working)")
    parser.add_argument("--send", action="store_true", help="briefing: also send it")
    a = parser.parse_args(argv)
    c = build(a.config)
    if a.command == "telegram":
        return setup_telegram(c, a.token)
    if a.command == "call":
        port = int(((c.s.get("calls") or {}).get("page") or {}).get("port", 8020))
        return setup_call(c, a.url, port, a.new_key)
    if a.command == "test":
        return test(c)
    if a.command == "briefing":
        print(c.proactive.send_briefing(force_call=False) if a.send else c.proactive.briefing_text(c.now()))
        return 0
    if a.command == "status":
        if a.json:
            print(json.dumps(c.status(), ensure_ascii=False))
            return 0
        return status(c)
    if a.command == "twilio-check":
        result = c.calls.twilio.check()
        print(json.dumps(result, ensure_ascii=False) if a.json else
              ("Twilio: údaje fungují" + (" (zkušební účet: volá jen na ověřená čísla)" if result.get("trial") else ""))
              if result.get("ok") else f"Twilio: {result.get('error') or result.get('account_status')}")
        return 0 if result.get("ok") else 1
    if a.command == "twilio-test":
        result = c.test_call("phone")
        print(json.dumps(result, ensure_ascii=False) if a.json else
              (f"Volám (placené), hovor {result['sid']}" if result.get("ok") else f"Nevolám: {result['error']}"))
        return 0 if result.get("ok") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
