"""macOS: real iMessage/SMS and FaceTime/iPhone calls through the Mac's own Messages and FaceTime.

On a Mac signed in to the same Apple ID as the iPhone (and with "Text Message Forwarding" and
"Calls from iPhone" switched on in the iPhone's settings), every iMessage and SMS lands in the
Messages database and every call in the call history. JARVIS:

* reads new messages from ~/Library/Messages/chat.db and calls from
  ~/Library/Application Support/CallHistoryDB/CallHistory.storedata - always from a temporary
  copy, never the original, and only on this Mac (needs Full Disk Access for the app that runs
  JARVIS: Terminal, iTerm or Python);
* sends a text through Messages (AppleScript, needs Automation → Messages), only after the user
  confirmed it (apps/phone.py asks first);
* calls with `open tel:` (FaceTime then calls through the iPhone) or FaceTime audio/video.

Names come from the Mac's Contacts database when it can be read, else the number is shown.
"""
import datetime as dt
import glob
import os
import re
import shutil
import sqlite3
import tempfile

import jarvis_platform as plat

from .common import AppError, assistant_name, tr

APPLE_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)
HOME = os.path.expanduser("~")
CHAT_DB = os.path.join(HOME, "Library", "Messages", "chat.db")
CALL_DB = os.path.join(HOME, "Library", "Application Support", "CallHistoryDB", "CallHistory.storedata")
ADDRESS_BOOKS = os.path.join(HOME, "Library", "Application Support", "AddressBook", "**", "AddressBook-v22.abcddb")

SEND_SCRIPT = """on run argv
  set theBuddy to item 1 of argv
  set theText to item 2 of argv
  set wanted to item 3 of argv
  tell application "Messages"
    if wanted is not "sms" then
      try
        set s to 1st account whose service type = iMessage
        send theText to participant theBuddy of s
        return "iMessage"
      end try
    end if
    set s to 1st account whose service type = SMS
    send theText to participant theBuddy of s
    return "SMS"
  end tell
end run"""


def apple_time(value, tz):
    """Apple's date (seconds or, since macOS 10.13, nanoseconds since 2001-01-01) -> datetime."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if value > 1e11:
        value /= 1e9
    return (APPLE_EPOCH + dt.timedelta(seconds=value)).astimezone(tz)


def to_apple_ns(when):
    return int((when - APPLE_EPOCH).total_seconds() * 1e9)


def decode_attributed_body(blob):
    """Text of `message.attributedBody` (a typedstream NSAttributedString). Newer macOS keep
    the text only there, with `message.text` empty."""
    if not blob:
        return ""
    blob = bytes(blob)
    i = blob.find(b"NSString")
    if i < 0:
        return ""
    j = i + len(b"NSString") + 5
    if j >= len(blob):
        return ""
    length = blob[j]
    j += 1
    if length == 0x81:
        length = int.from_bytes(blob[j:j + 2], "little")
        j += 2
    elif length == 0x82:
        length = int.from_bytes(blob[j:j + 3], "little")
        j += 3
    return blob[j:j + length].decode("utf-8", errors="replace")


def digits(number):
    return re.sub(r"\D", "", str(number or ""))[-9:]  # the last 9 digits: +420 777 123 456 == 777123456


def _copy_and_query(path, sql, params=()):
    """Read a SQLite database through a temporary copy (with its WAL), so the original, which
    Messages keeps open, is never locked or changed."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    tmp = tempfile.mkdtemp(prefix="jarvis_mac_")
    try:
        copy = os.path.join(tmp, "db.sqlite")
        try:
            shutil.copy2(path, copy)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(path + suffix):
                    shutil.copy2(path + suffix, copy + suffix)
        except PermissionError:
            raise AppError(tr("Chybí Plný přístup k disku: Nastavení → Soukromí a zabezpečení → Plný přístup k disku "
                              "→ povol Terminál (nebo aplikaci, ve které běží " + assistant_name() + ").",
                              "Full Disk Access is missing: System Settings → Privacy & Security → Full Disk Access "
                              "→ allow Terminal (or the app that runs " + assistant_name() + ")."))
        con = sqlite3.connect(copy)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def contact_names(pattern=ADDRESS_BOOKS):
    """{last 9 digits or e-mail: "First Last"} from the Mac's Contacts (iCloud contacts sync here)."""
    names = {}
    for db in glob.glob(pattern, recursive=True):
        try:
            people = _copy_and_query(db, "SELECT Z_PK, ZFIRSTNAME, ZLASTNAME, ZORGANIZATION FROM ZABCDRECORD")
            phones = _copy_and_query(db, "SELECT ZOWNER, ZFULLNUMBER FROM ZABCDPHONENUMBER")
            mails = _copy_and_query(db, "SELECT ZOWNER, ZADDRESS FROM ZABCDEMAILADDRESS")
        except (sqlite3.Error, OSError, AppError):
            continue
        who = {pk: " ".join(p for p in (first, last) if p) or (org or "") for pk, first, last, org in people}
        for owner, number in phones:
            if who.get(owner) and digits(number):
                names.setdefault(digits(number), who[owner])
        for owner, address in mails:
            if who.get(owner) and address:
                names.setdefault(str(address).lower(), who[owner])
    return names


class MacMessagesReader:
    """Same interface as phone.NotificationReader (available, read), for the Mac's Messages and calls."""

    source = "messages"

    def __init__(self, settings, tz, chat_db=None, call_db=None, address_books=None):
        phone = settings.get("iphone") or {}
        self.tz = tz
        self.chat_db = chat_db or phone.get("messages_db") or CHAT_DB
        self.call_db = call_db or phone.get("call_history_db") or CALL_DB
        self.address_books = address_books or ADDRESS_BOOKS
        self.include_calls = phone.get("mac_calls", True)
        self._names = None

    def available(self):
        return os.path.exists(self.chat_db)

    def name_of(self, handle):
        if self._names is None:
            try:
                self._names = contact_names(self.address_books)
            except Exception:
                self._names = {}
        handle = str(handle or "")
        return self._names.get(handle.lower()) or self._names.get(digits(handle)) or handle

    def read(self, since=None):
        if not self.available():
            raise AppError(tr("Nenašel jsem databázi Zpráv (~/Library/Messages/chat.db). Přihlas se ve Zprávách na Macu ke svému Apple ID.",
                              "I couldn't find the Messages database (~/Library/Messages/chat.db). Sign in to Messages on the Mac."))
        since = since or (dt.datetime.now(self.tz) - dt.timedelta(days=2))
        try:
            rows = _copy_and_query(self.chat_db,
                                   "SELECT m.guid, m.date, m.text, m.attributedBody, m.service, h.id, c.display_name "
                                   "FROM message m LEFT JOIN handle h ON h.ROWID = m.handle_id "
                                   "LEFT JOIN chat_message_join cm ON cm.message_id = m.ROWID "
                                   "LEFT JOIN chat c ON c.ROWID = cm.chat_id "
                                   "WHERE m.is_from_me = 0 AND m.date > ? ORDER BY m.date", (to_apple_ns(since),))
        except sqlite3.Error as e:
            raise AppError(tr(f"Databázi Zpráv se nepodařilo přečíst: {e}", f"Could not read the Messages database: {e}"))
        items = []
        for guid, date, text, body, service, handle, group in rows:
            when = apple_time(date, self.tz)
            text = (text or decode_attributed_body(body) or "").replace("￼", "").strip()
            if when is None or not text:
                continue
            sender = self.name_of(handle)
            title = f"{sender} ({group})" if group else sender
            items.append({"id": f"imsg:{guid}", "time": when.isoformat(), "source": self.source,
                          "app": "iMessage" if service == "iMessage" else (service or "SMS"),
                          "title": title, "text": text[:4000], "kind": "message"})
        if self.include_calls:
            items += self.read_calls(since)
        items.sort(key=lambda i: i["time"])
        return items

    def read_calls(self, since):
        if not os.path.exists(self.call_db):
            return []
        seconds = (since - APPLE_EPOCH).total_seconds()
        try:
            rows = _copy_and_query(self.call_db,
                                   "SELECT Z_PK, ZDATE, ZADDRESS, ZANSWERED, ZDURATION FROM ZCALLRECORD "
                                   "WHERE ZORIGINATED = 0 AND ZDATE > ? ORDER BY ZDATE", (seconds,))
        except (sqlite3.Error, AppError):
            return []
        items = []
        for pk, date, address, answered, duration in rows:
            when = apple_time(date, self.tz)
            if when is None:
                continue
            address = address.decode("utf-8", "replace") if isinstance(address, bytes) else address
            text = (tr(f"hovor ({int(duration or 0)} s)", f"call ({int(duration or 0)} s)") if answered
                    else tr("zmeškaný hovor", "missed call"))
            items.append({"id": f"call:{pk}:{int(date)}", "time": when.isoformat(), "source": self.source,
                          "app": "FaceTime", "title": self.name_of(address), "text": text, "kind": "call"})
        return items


def send_message(number, text, service="auto"):
    """Send through Messages. Returns the service used (iMessage or SMS)."""
    try:
        return plat.osascript(SEND_SCRIPT, str(number), str(text), "sms" if service == "sms" else "auto", timeout=30)
    except plat.CommandError as e:
        raise AppError(tr(f"Zprávy zprávu neodeslaly: {e}", f"Messages did not send it: {e}"))


def call(number, how="phone"):
    """phone = a normal call through the iPhone (Continuity), facetime_audio, facetime = video."""
    scheme = {"phone": "tel:", "facetime_audio": "facetime-audio:", "facetime": "facetime:"}.get(how, "tel:")
    try:
        plat.open_target(scheme + re.sub(r"[^\d+]", "", str(number)))
    except plat.CommandError as e:
        raise AppError(str(e))
