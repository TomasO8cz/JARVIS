"""iPhone messages, calls and notifications on the PC.

Apple has no public API for iMessage, SMS, calls or notifications, so JARVIS uses only what
Apple and Microsoft officially offer, and never logs in to the Apple ID itself:

* Microsoft Phone Link (Propojení s telefonem) mirrors the iPhone's notifications, texts and
  calls to Windows over Bluetooth. Every incoming message, call and app notification appears
  as a Windows notification. JARVIS reads those from the Windows notification database of
  this Windows user (read-only copy) and keeps them in data/apps/iphone_inbox.jsonl, so it can
  answer "co mi psala máma?" even after the notification was dismissed.
* Apple Shortcuts on the iPhone (Zkratky) can send messages, events and files to JARVIS
  (iphone_bridge.py) and fetch messages JARVIS should send (the outbox).

Sending a text always needs the user's confirmation: JARVIS shows the recipient and the text
and sends only after "ano"/"pošli". Calls go through Phone Link (tel: link).
"""
import datetime as dt
import glob
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET

from .calendars import _fold
from .common import AppError, ask_json, assistant_name, describe_when, now, tr

PHONE_LINK_IDS = ("Microsoft.YourPhone", "Microsoft.PhoneLink", "YourPhone", "PhoneExperienceHost")
CALL_WORDS = ("hovor", "volá", "vola", "call", "calling", "zmeškan", "zmeskan", "missed", "facetime")
MESSAGE_APPS = ("zprávy", "zpravy", "messages", "imessage", "sms", "whatsapp", "messenger", "telegram", "signal", "instagram")
FILETIME_EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)


def notification_db_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
    return os.path.join(base, "Microsoft", "Windows", "Notifications", "wpndatabase.db")


def filetime_to_datetime(value, tz):
    try:
        return (FILETIME_EPOCH + dt.timedelta(microseconds=int(value) // 10)).astimezone(tz)
    except (TypeError, ValueError, OverflowError):
        return None


def parse_toast(payload):
    """Texts of a Windows toast XML: (texts, attribution)."""
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8", errors="replace")
    payload = str(payload or "").strip().lstrip("﻿")
    if not payload.startswith("<"):
        return [], ""
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return [t.strip() for t in re.findall(r"<text[^>]*>([^<]*)</text>", payload) if t.strip()], ""
    texts, attribution = [], ""
    for node in root.iter("text"):
        value = "".join(node.itertext()).strip()
        if not value:
            continue
        if node.get("placement") == "attribution":
            attribution = value
        else:
            texts.append(value)
    return texts, attribution


def classify(app, title, body):
    folded = _fold(" ".join((app, title, body)))
    if any(w in folded for w in (_fold(x) for x in CALL_WORDS)):
        return "call"
    if any(_fold(a) in _fold(app) for a in MESSAGE_APPS):
        return "message"
    return "notification"


class NotificationReader:
    """Reads the Windows notification database. Windows keeps it locked and in WAL mode, so a
    copy (with its -wal file) is read; the original is never opened or changed."""

    def __init__(self, settings, tz, db_path=None):
        phone = settings.get("iphone") or {}
        self.tz = tz
        self.db_path = db_path or phone.get("notification_db") or notification_db_path()
        self.handler_filter = [str(x) for x in (phone.get("notification_apps") or PHONE_LINK_IDS)]
        self.all_apps = bool(phone.get("all_windows_notifications", False))

    def available(self):
        return os.path.exists(self.db_path)

    def read(self, since=None):
        if not self.available():
            raise AppError(tr(f"Nenašel jsem databázi oznámení Windows. {assistant_name()} musí běžet ve Windows pod tvým účtem.",
                              f"I couldn't find the Windows notification database. {assistant_name()} must run on Windows under your account."))
        tmp = tempfile.mkdtemp(prefix="jarvis_wpn_")
        try:
            copy = os.path.join(tmp, "wpn.db")
            shutil.copy2(self.db_path, copy)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(self.db_path + suffix):
                    shutil.copy2(self.db_path + suffix, copy + suffix)
            con = sqlite3.connect(copy)
            try:
                rows = con.execute(
                    "SELECT n.Id, n.ArrivalTime, n.Payload, h.PrimaryId FROM Notification n "
                    "JOIN NotificationHandler h ON h.RecordId = n.HandlerId "
                    "WHERE n.Type = 'toast' ORDER BY n.ArrivalTime").fetchall()
            finally:
                con.close()
        except sqlite3.Error as e:
            raise AppError(tr(f"Databázi oznámení se nepodařilo přečíst: {e}", f"Could not read the notification database: {e}"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        items = []
        for nid, arrival, payload, handler in rows:
            handler = str(handler or "")
            if not self.all_apps and not any(h.lower() in handler.lower() for h in self.handler_filter):
                continue
            when = filetime_to_datetime(arrival, self.tz)
            if when is None or (since and when <= since):
                continue
            texts, attribution = parse_toast(payload)
            if not texts:
                continue
            title, body = texts[0], " ".join(texts[1:])
            app = attribution or ("iPhone" if any(h.lower() in handler.lower() for h in PHONE_LINK_IDS) else handler.split("!")[0])
            items.append({"id": f"wpn:{nid}:{arrival}", "time": when.isoformat(), "source": "phone-link", "app": app,
                          "title": title, "text": body, "kind": classify(app, title, body)})
        return items


class Inbox:
    """Everything that came from the iPhone, one JSON object per line."""

    def __init__(self, settings, tz):
        self.tz = tz
        data_dir = settings.get("data_dir", "data/apps")
        os.makedirs(data_dir, exist_ok=True)
        self.path = os.path.join(data_dir, "iphone_inbox.jsonl")
        self.keep_days = int((settings.get("iphone") or {}).get("keep_days", 14))
        self.lock = threading.Lock()

    def load(self):
        items = []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        items.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
        return items

    def add(self, items):
        with self.lock:
            existing = self.load()
            seen = {i.get("id") for i in existing}
            new = [i for i in items if i.get("id") not in seen]
            if not new:
                return []
            cutoff = (now(self.tz) - dt.timedelta(days=self.keep_days)).isoformat()
            kept = [i for i in existing if i.get("time", "") >= cutoff] + new
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for item in kept:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            os.replace(tmp, self.path)
            return new

    def add_one(self, source, kind, title, text, app="", when=None):
        item = {"id": f"{source}:{uuid.uuid4().hex}", "time": (when or now(self.tz)).isoformat(), "source": source,
                "app": app, "title": str(title or "")[:200], "text": str(text or "")[:4000], "kind": kind}
        self.add([item])
        return item

    def last_time(self, source):
        times = [i["time"] for i in self.load() if i.get("source") == source]
        return dt.datetime.fromisoformat(max(times)) if times else None


class Outbox:
    """Messages waiting for the iPhone shortcut "Jarvis: odeslat zprávy"."""

    def __init__(self, settings):
        self.path = os.path.join(settings.get("data_dir", "data/apps"), "iphone_outbox.json")
        self.lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _save(self, items):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def put(self, to, text):
        with self.lock:
            items = self._load()
            items.append({"to": to, "text": text, "queued": time.time()})
            self._save(items)

    def take(self, max_age_hours=24):
        with self.lock:
            items = [i for i in self._load() if time.time() - i.get("queued", 0) < max_age_hours * 3600]
            self._save([])
            return items

    def pending(self):
        return self._load()


class PhoneWatcher:
    """Copies new iPhone notifications from Windows into the inbox every few seconds."""

    def __init__(self, reader, inbox, interval, logger, on_new=None):
        self.reader, self.inbox, self.interval, self.logger = reader, inbox, interval, logger
        self.on_new = on_new or []
        self._stop = threading.Event()

    def poll(self):
        since = self.inbox.last_time(getattr(self.reader, "source", "phone-link"))
        new = self.inbox.add(self.reader.read(since=since - dt.timedelta(minutes=5) if since else None))
        for item in new:
            for callback in self.on_new:
                try:
                    callback(item)
                except Exception as e:
                    self.logger.warning(f"iphone notification hook failed: {e}")
        return new

    def loop(self):
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception as e:
                self.logger.warning(f"iphone watcher: {e}")
            self._stop.wait(self.interval)

    def start(self):
        thread = threading.Thread(target=self.loop, name="iphone-watcher", daemon=True)
        thread.start()
        return thread

    def stop(self):
        self._stop.set()


def _format(item, tz):
    when = dt.datetime.fromisoformat(item["time"]).astimezone(tz)
    who = item.get("title") or ""
    app = f"[{item['app']}] " if item.get("app") and item.get("kind") != "message" else ""
    text = item.get("text") or ""
    return f"- {describe_when(when)} {app}{who}" + (f": {text}" if text else "")


SYSTEM_READ = """The user asks about what came to their iPhone (texts/iMessages, calls, app notifications), mirrored to the PC.
Now is {now}. Reply with ONLY a JSON object:
{{"kind": "message" | "call" | "notification" | "any", "from": person or app name to filter by, in nominative case, or null,
  "hours": how far back to look (default 24; "dnes" = since midnight), "limit": max items (default 15)}}"""


class Notifications:
    """Task "iphone-notifications": what came to the iPhone (messages, calls, notifications)."""

    def __init__(self, settings, tz, reader, inbox):
        self.tz, self.reader, self.inbox = tz, reader, inbox

    def refresh(self):
        if (sys.platform == "win32" or _mac()) and self.reader.available():
            since = self.inbox.last_time(getattr(self.reader, "source", "phone-link"))
            self.inbox.add(self.reader.read(since=since - dt.timedelta(minutes=5) if since else None))

    def query(self, kind="any", who=None, hours=24, limit=15):
        self.refresh()
        cutoff = now(self.tz) - dt.timedelta(hours=float(hours or 24))
        items = [i for i in self.inbox.load() if dt.datetime.fromisoformat(i["time"]) >= cutoff]
        if kind in ("message", "call", "notification"):
            items = [i for i in items if i.get("kind") == kind]
        if who:
            from .icloud import _stem_match
            words = _fold(who).split()
            items = [i for i in items if all(any(_stem_match(w, q) for w in _fold(i.get("title", "") + " " + i.get("app", "")).split()) for q in words)]
        items.sort(key=lambda i: i["time"], reverse=True)
        return items[:int(limit or 15)]

    def run(self, text, llm):
        moment = now(self.tz)
        command = ask_json(llm, SYSTEM_READ.format(now=moment.strftime("%Y-%m-%dT%H:%M (%A)")), text)
        kind = command.get("kind") or "any"
        items = self.query(kind, command.get("from"), command.get("hours") or 24, command.get("limit") or 15)
        label = {"message": tr("zprávy", "messages"), "call": tr("hovory", "calls"), "notification": tr("oznámení", "notifications")}.get(kind, tr("vše z iPhonu", "everything from the iPhone"))
        if not items:
            hint = "" if sys.platform != "win32" or self.reader.available() else tr(" (Phone Link zatím nic nepředal.)", " (Phone Link hasn't passed anything yet.)")
            if _mac() and not self.reader.available():
                hint = tr(" (Zprávy na Macu nejsou přihlášené k Apple ID.)", " (Messages on the Mac are not signed in.)")
            return {"generated text": tr(f"Nic nového ({label}).", f"Nothing new ({label}).") + hint}
        lines = [_format(i, self.tz) for i in reversed(items)]
        return {"generated text": tr(f"Z iPhonu – {label} ({len(items)}):\n", f"From the iPhone – {label} ({len(items)}):\n") + "\n".join(lines),
                "items": items}


SYSTEM_MESSAGE = """The user wants to send a text message (iMessage/SMS) from their iPhone, or answers a confirmation the assistant asked.
Reply with ONLY a JSON object, one of:
{"action": "send", "to": recipient name in nominative case (e.g. "Petrovi" -> "Petr", "mámě" -> "Máma") or a phone number, "text": the exact message to send, in the user's wording and language}
{"action": "confirm"}   (the user says yes / pošli / ano / odešli to a message JARVIS prepared)
{"action": "cancel"}    (the user says no / nepošli / zruš)
Write the message text as the user wants it sent (first person, as from the user), without quotes."""


class Messages:
    """Task "iphone-send": prepare a text, then send it after the user confirms."""

    CONFIRM_MINUTES = 10

    def __init__(self, settings, tz, state, contacts=None, outbox=None):
        self.settings = settings.get("iphone") or {}
        self.tz, self.state, self.contacts = tz, state, contacts
        self.outbox = outbox
        # shortcut | phone-link (Windows) | messages (macOS: the Mac's Messages app sends it itself)
        self.send_via = self.settings.get("send_via") or ("messages" if _mac() else "shortcut")
        if self.send_via == "phone-link" and _mac():
            self.send_via = "messages"

    def resolve(self, to):
        """(display name, phone number) or a list of candidates."""
        from .icloud import normalize_number
        prefix = self.settings.get("default_country_prefix", "+420")
        if re.fullmatch(r"[\d\s+()/-]{6,}", str(to or "")):
            number = normalize_number(to, prefix)
            return number, number
        aliases = {_fold(k): v for k, v in (self.settings.get("contacts") or {}).items()}
        if _fold(to) in aliases:
            return to, normalize_number(aliases[_fold(to)], prefix)
        if self.contacts is None:
            raise AppError(tr(f"Neznám číslo pro „{to}“. Připoj iCloud kontakty (python apps_setup.py login icloud) nebo ho přidej do apps.iphone.contacts.",
                              f"I don't know the number of \"{to}\". Connect iCloud Contacts (python apps_setup.py login icloud) or add it to apps.iphone.contacts."))
        found = [c for c in self.contacts.find(to) if c["phones"]]
        if not found:
            raise AppError(tr(f"„{to}“ jsem v kontaktech s telefonním číslem nenašel.", f"I found no \"{to}\" with a phone number in the contacts."))
        if len(found) > 1 and _fold(found[0]["name"]) != _fold(to):
            return [c["name"] for c in found]
        contact = found[0]
        phones = sorted(contact["phones"], key=lambda p: ("cell" not in p[0] and "mobil" not in p[0] and "iphone" not in p[0], "pref" not in p[0]))
        return contact["name"], normalize_number(phones[0][1], prefix)

    def run(self, text, llm):
        command = ask_json(llm, SYSTEM_MESSAGE, text)
        action = command.get("action")
        if action == "confirm":
            return self.confirm()
        if action == "cancel":
            self.state.put("iphone", "pending", None)
            return {"generated text": tr("Dobře, zprávu neposílám.", "OK, I won't send the message.")}
        to, body = str(command.get("to") or "").strip(), str(command.get("text") or "").strip()
        if not to or not body:
            raise AppError(tr("Komu a co mám napsat?", "Whom should I write, and what?"))
        resolved = self.resolve(to)
        if isinstance(resolved, list):
            return {"generated text": tr(f"V kontaktech je víc lidí: {', '.join(resolved)}. Komu to mám poslat?",
                                         f"There are several people in the contacts: {', '.join(resolved)}. Whom should I send it to?"),
                    "needs clarification": True}
        name, number = resolved
        self.state.put("iphone", "pending", {"name": name, "number": number, "text": body, "at": time.time()})
        return {"generated text": tr(f"Mám poslat zprávu pro {name} ({number}):\n„{body}“\nNapiš „pošli“ pro odeslání, nebo „zruš“.",
                                     f"Shall I send this message to {name} ({number}):\n\"{body}\"\nSay \"send\" to send it, or \"cancel\"."),
                "needs confirmation": True}

    def confirm(self):
        pending = self.state.get("iphone", "pending")
        if not pending or time.time() - pending.get("at", 0) > self.CONFIRM_MINUTES * 60:
            self.state.put("iphone", "pending", None)
            return {"generated text": tr("Nemám žádnou zprávu k odeslání (nebo už vypršela). Řekni mi ji znovu.",
                                         "I have no message to send (or it expired). Please tell me again.")}
        self.state.put("iphone", "pending", None)
        if self.send_via == "messages":
            if not _mac():
                raise AppError(tr("Posílání přes Zprávy funguje jen na Macu.", "Sending through Messages works on a Mac only."))
            from .mac_messages import send_message
            service = send_message(pending["number"], pending["text"], self.settings.get("mac_service") or "auto")
            return {"generated text": tr(f"Odesláno pro {pending['name']} ({service}).", f"Sent to {pending['name']} ({service})."),
                    "sent": True}
        if self.send_via == "phone-link":
            from urllib.parse import quote
            if sys.platform != "win32":
                raise AppError(tr("Phone Link funguje jen ve Windows.", "Phone Link works on Windows only."))
            os.startfile(f"sms:{pending['number']}?body={quote(pending['text'])}")
            return {"generated text": tr(f"Otevřel jsem zprávu pro {pending['name']} v Propojení s telefonem, odešli ji Enterem.",
                                         f"I opened the message to {pending['name']} in Phone Link; press Enter to send it.")}
        self.outbox.put(pending["number"], pending["text"])
        return {"generated text": tr(f"Zpráva pro {pending['name']} čeká v iPhonu: odešle ji zkratka „{assistant_name()} odeslat“ (při příští automatizaci nebo když ji spustíš).",
                                     f"The message to {pending['name']} is waiting for the iPhone: the shortcut \"{assistant_name()} send\" sends it (on its next automation or when you run it).")}


SYSTEM_CALL = """The user wants to call someone from their iPhone. Reply with ONLY a JSON object:
{"to": person name in nominative case (e.g. "mámě" -> "Máma", "Petrovi" -> "Petr") or a phone number}"""


class Calls:
    """Task "phone-call": dial through Phone Link (the call itself runs on the iPhone)."""

    def __init__(self, messages):
        self.messages = messages

    def run(self, text, llm):
        to = str(ask_json(llm, SYSTEM_CALL, text).get("to") or "").strip()
        if not to:
            raise AppError(tr("Komu mám zavolat?", "Whom should I call?"))
        resolved = self.messages.resolve(to)
        if isinstance(resolved, list):
            return {"generated text": tr(f"V kontaktech je víc lidí: {', '.join(resolved)}. Komu mám zavolat?",
                                         f"There are several people in the contacts: {', '.join(resolved)}. Whom should I call?"),
                    "needs clarification": True}
        name, number = resolved
        if _mac():
            from .mac_messages import call
            how = (self.messages.settings.get("call_via") or "phone")
            call(number, how)
            label = {"facetime": "FaceTime video", "facetime_audio": "FaceTime audio"}.get(how, tr("iPhone (přes FaceTime na Macu)", "iPhone (through FaceTime on the Mac)"))
            return {"generated text": tr(f"Volám {name} ({number}) – {label}. Potvrď hovor v okně FaceTime.",
                                         f"Calling {name} ({number}) – {label}. Confirm the call in the FaceTime window.")}
        if sys.platform != "win32":
            raise AppError(tr("Volání přes Phone Link funguje jen ve Windows.", "Calling through Phone Link works on Windows only."))
        os.startfile(f"tel:{number}")
        return {"generated text": tr(f"Volám {name} ({number}) přes Propojení s telefonem.", f"Calling {name} ({number}) through Phone Link.")}


def _mac():
    import jarvis_platform
    return jarvis_platform.is_mac()


def phone_link_installed():
    if sys.platform != "win32":
        return False
    base = os.environ.get("LOCALAPPDATA", "")
    return bool(glob.glob(os.path.join(base, "Packages", "Microsoft.YourPhone_*")))
