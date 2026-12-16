"""iCloud Calendar (CalDAV) and iCloud Contacts (CardDAV) with an app-specific password.

These are Apple's open, documented protocols (the same ones Thunderbird, Outlook add-ins and
Android sync apps use), so nothing here touches Photos, Messages or anything else of the
Apple ID. See icloud_auth.py for the sign-in.

ICloudCalendar has the same interface as the Google and Outlook calendars in calendars.py,
so "calendar" requests can read and write the iCloud calendar that the iPhone shows.
Recurring events are listed (each occurrence), but JARVIS does not move or delete them,
because a change could hit the whole series; it says to do that on the iPhone.
"""
import datetime as dt
import re
import uuid
import xml.etree.ElementTree as ET

from . import icloud_auth
from .calendars import _fold, title_matches
from .common import AppError, tr

CALDAV_URL = "https://caldav.icloud.com/"
CARDDAV_URL = "https://contacts.icloud.com/"


def _auth_error(error):
    text = str(error)
    if "401" in text or "Unauthorized" in text or "AuthorizationError" in type(error).__name__:
        return AppError(tr("iCloud odmítl přihlášení. Zkontroluj Apple ID a vytvoř nové heslo pro aplikace na account.apple.com, "
                           "pak spusť: python apps_setup.py login icloud",
                           "iCloud refused the sign-in. Check the Apple ID, make a new app-specific password at account.apple.com, "
                           "then run: python apps_setup.py login icloud"))
    return None


# --- Calendar -------------------------------------------------------------------------

class ICloudCalendar:
    name = "icloud"

    @property
    def label(self):
        return tr("iCloud kalendář", "iCloud calendar")

    def __init__(self, settings, tz, client_factory=None):
        self.settings = settings
        self.tz = tz
        icloud = settings.get("icloud") or {}
        self.url = icloud.get("caldav_url") or CALDAV_URL
        self.calendar_name = str(icloud.get("calendar") or "").strip()
        self.read_names = [str(n) for n in (icloud.get("read_calendars") or [])]
        self._client_factory = client_factory
        self._calendars = None

    # The caldav package is imported lazily so the other apps work without it.
    def _client(self):
        if self._client_factory:
            return self._client_factory()
        import caldav
        user, password = icloud_auth.credentials(self.settings)
        return caldav.DAVClient(url=self.url, username=user, password=password, timeout=30)

    def calendars(self):
        if self._calendars is None:
            try:
                found = self._client().principal().calendars()
            except AppError:
                raise
            except Exception as e:
                raise _auth_error(e) or AppError(tr(f"iCloud kalendář není dostupný: {e}", f"The iCloud calendar is unavailable: {e}"))
            events = []
            for cal in found:
                try:
                    kinds = cal.get_supported_components()
                except Exception:
                    kinds = ["VEVENT"]
                if "VEVENT" in kinds:
                    events.append(cal)
            if not events:
                raise AppError(tr("V iCloudu jsem nenašel žádný kalendář.", "I found no calendar in iCloud."))
            self._calendars = events
        return self._calendars

    @staticmethod
    def _name(cal):
        try:
            return cal.get_display_name() or cal.name or ""
        except Exception:
            return getattr(cal, "name", "") or ""

    def _names(self, cal):
        """The display name and the last part of the address, folded (either can be used in the config)."""
        names = {_fold(self._name(cal)), _fold(str(cal.url).rstrip("/").rsplit("/", 1)[-1])}
        names.add(_fold(self._name(cal)).rstrip("/").rsplit("/", 1)[-1])
        return names

    def _write_calendar(self):
        cals = self.calendars()
        if self.calendar_name:
            for cal in cals:
                if _fold(self.calendar_name) in self._names(cal):
                    return cal
            names = ", ".join(self._name(c) for c in cals)
            raise AppError(tr(f"Kalendář „{self.calendar_name}“ v iCloudu není (apps.icloud.calendar). Máš: {names}",
                              f"There is no iCloud calendar \"{self.calendar_name}\" (apps.icloud.calendar). You have: {names}"))
        return cals[0]

    def _read_calendars(self):
        cals = self.calendars()
        if not self.read_names:
            return cals
        wanted = {_fold(n) for n in self.read_names}
        return [c for c in cals if wanted & self._names(c)] or cals

    # --- conversion ---
    def _moment(self, value):
        if isinstance(value, dt.datetime):
            if value.tzinfo is None:  # floating time = local time
                value = value.replace(tzinfo=self.tz)
            return value.astimezone(self.tz), False
        return dt.datetime.combine(value, dt.time(0), self.tz), True

    def _to_event(self, obj, comp, calendar_label=""):
        start, all_day = self._moment(comp.get("dtstart").dt)
        if comp.get("dtend") is not None:
            end, _ = self._moment(comp.get("dtend").dt)
        elif comp.get("duration") is not None:
            end = start + comp.get("duration").dt
        else:
            end = start + (dt.timedelta(days=1) if all_day else dt.timedelta(0))
        recurring = comp.get("rrule") is not None or comp.get("recurrence-id") is not None
        return {"id": str(obj.url), "uid": str(comp.get("uid") or ""), "provider": self.name,
                "title": str(comp.get("summary") or tr("(bez názvu)", "(no title)")),
                "start": start, "end": end, "all_day": all_day, "location": str(comp.get("location") or ""),
                "description": str(comp.get("description") or ""), "recurring": recurring, "calendar": calendar_label}

    def list(self, start, end, query=None):
        events = []
        for cal in self._read_calendars():
            try:
                found = cal.search(start=start, end=end, event=True, expand=True)
            except Exception as e:
                raise _auth_error(e) or AppError(tr(f"Čtení iCloud kalendáře selhalo: {e}", f"Reading the iCloud calendar failed: {e}"))
            label = self._name(cal)
            for obj in found:
                for comp in obj.icalendar_instance.walk("VEVENT"):
                    event = self._to_event(obj, comp, label)
                    if event["start"] < end and (event["end"] > start or event["start"] >= start):
                        events.append(event)
        if query:
            events = [e for e in events if title_matches(query, e["title"])]
        return sorted(events, key=lambda e: e["start"])

    def _ical(self, event, uid):
        from icalendar import Alarm, Calendar, Event
        cal = Calendar()
        cal.add("prodid", "-//JARVIS//iCloud//CS")
        cal.add("version", "2.0")
        ev = Event()
        ev.add("uid", uid)
        ev.add("dtstamp", dt.datetime.now(dt.timezone.utc))
        ev.add("summary", event["title"])
        if event.get("all_day"):
            ev.add("dtstart", event["start"].date())
            ev.add("dtend", event["end"].date())
        else:
            ev.add("dtstart", event["start"].astimezone(dt.timezone.utc))
            ev.add("dtend", event["end"].astimezone(dt.timezone.utc))
        if event.get("location"):
            ev.add("location", event["location"])
        if event.get("description"):
            ev.add("description", event["description"])
        if event.get("reminder_minutes") is not None:
            alarm = Alarm()
            alarm.add("action", "DISPLAY")
            alarm.add("description", event["title"])
            alarm.add("trigger", dt.timedelta(minutes=-int(event["reminder_minutes"])))
            ev.add_component(alarm)
        if event.get("key"):
            ev.add("x-jarvis-key", event["key"])
        cal.add_component(ev)
        return cal.to_ical().decode("utf-8")

    def create(self, event):
        cal = self._write_calendar()
        uid = f"{uuid.uuid4()}@jarvis"
        try:
            obj = cal.save_event(ical=self._ical(event, uid))
        except Exception as e:
            raise _auth_error(e) or AppError(tr(f"Zápis do iCloud kalendáře selhal: {e}", f"Writing to the iCloud calendar failed: {e}"))
        return dict(event, id=str(obj.url), uid=uid, provider=self.name, recurring=False, calendar=self._name(cal))

    def _object(self, event):
        if event.get("recurring"):
            raise AppError(tr("Tohle je opakovaná událost. Abych omylem nezměnil celou řadu, uprav ji prosím v iPhonu.",
                              "This is a recurring event. So that I don't change the whole series by mistake, please edit it on the iPhone."))
        from urllib.parse import unquote
        for cal in self.calendars():
            if unquote(str(event["id"])).startswith(unquote(str(cal.url))):
                obj = cal.event_by_url(event["id"])
                obj.load()
                return obj
        raise AppError(tr("Událost už v iCloudu není.", "The event is no longer in iCloud."))

    def update(self, event, changes):
        obj = self._object(event)
        merged = {**event, **changes}
        comp = obj.icalendar_component
        from icalendar import vText
        comp["summary"] = vText(merged["title"])
        for key in ("dtstart", "dtend", "duration"):
            if key in comp:
                del comp[key]
        if merged.get("all_day"):
            comp.add("dtstart", merged["start"].date())
            comp.add("dtend", merged["end"].date())
        else:
            comp.add("dtstart", merged["start"].astimezone(dt.timezone.utc))
            comp.add("dtend", merged["end"].astimezone(dt.timezone.utc))
        for key in ("location", "description"):
            if key in changes:
                if key in comp:
                    del comp[key]
                if changes[key]:
                    comp.add(key, changes[key])
        obj.save()
        return dict(merged, provider=self.name)

    def delete(self, event):
        self._object(event).delete()


# --- Contacts -------------------------------------------------------------------------

NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:carddav"}

PROPFIND_PRINCIPAL = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:current-user-principal/></d:prop></d:propfind>"""
PROPFIND_HOME = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:carddav"><d:prop><c:addressbook-home-set/></d:prop></d:propfind>"""
PROPFIND_BOOKS = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:displayname/></d:prop></d:propfind>"""
REPORT_ALL = """<?xml version="1.0" encoding="utf-8"?>
<c:addressbook-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:carddav">
<d:prop><d:getetag/><c:address-data/></d:prop></c:addressbook-query>"""


def parse_vcards(text):
    """Contacts from vCard text: [{"name", "phones": [(label, number)], "emails": [...], "birthday", "org", "note"}]."""
    lines = []
    for raw in str(text).replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]  # folded line
        else:
            lines.append(raw)
    cards, card = [], None
    for line in lines:
        if line.upper() == "BEGIN:VCARD":
            card = {"name": "", "phones": [], "emails": [], "birthday": "", "org": "", "note": "", "n": ""}
            continue
        if line.upper() == "END:VCARD":
            if card is not None:
                if not card["name"]:
                    parts = [p for p in card.pop("n").split(";")[:2] if p]
                    card["name"] = " ".join(reversed(parts)) or card["org"]
                card.pop("n", None)
                if card["name"] or card["phones"] or card["emails"]:
                    cards.append(card)
            card = None
            continue
        if card is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        value = value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
        prop, *params = head.split(";")
        prop = prop.split(".")[-1].upper()  # item1.TEL -> TEL
        label = ",".join(p.split("=", 1)[-1] for p in params if p.upper().startswith("TYPE=")).lower()
        if prop == "FN":
            card["name"] = value
        elif prop == "N":
            card["n"] = value
        elif prop == "TEL":
            card["phones"].append((label, value))
        elif prop == "EMAIL":
            card["emails"].append(value)
        elif prop == "BDAY":
            card["birthday"] = value
        elif prop == "ORG":
            card["org"] = value.strip(";")
        elif prop == "NOTE":
            card["note"] = value
    return cards


def normalize_number(number, default_prefix="+420"):
    digits = re.sub(r"[^\d+]", "", str(number or ""))
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits and not digits.startswith("+") and len(digits) == 9 and default_prefix:
        digits = default_prefix + digits
    return digits


def _stem_match(word, query_word):
    """Same word up to a Czech ending: "petrovi" ~ "petr", "mame" ~ "mama" (both without diacritics)."""
    common = 0
    for a, b in zip(word, query_word):
        if a != b:
            break
        common += 1
    return common >= max(3, min(len(word), len(query_word)) - 1)


class ICloudContacts:
    """Read-only iCloud Contacts. Kept in memory for `cache_minutes` so each request is fast."""

    def __init__(self, settings, session_factory=None):
        self.settings = settings
        icloud = settings.get("icloud") or {}
        self.url = icloud.get("carddav_url") or CARDDAV_URL
        self.cache_minutes = float(icloud.get("contacts_cache_minutes", 30))
        self._session_factory = session_factory
        self._cache = None
        self._loaded = None

    def _session(self):
        if self._session_factory:
            return self._session_factory()
        import requests
        session = requests.Session()
        session.auth = icloud_auth.credentials(self.settings)
        session.headers["User-Agent"] = "JARVIS-CardDAV/1.0"
        return session

    @staticmethod
    def _href(xml_text, path):
        root = ET.fromstring(xml_text)
        node = root.find(path, NS)
        return node.text.strip() if node is not None and node.text else None

    def _request(self, session, method, url, body, depth):
        from urllib.parse import urljoin
        r = session.request(method, url, data=body.encode("utf-8"), timeout=30,
                            headers={"Depth": str(depth), "Content-Type": "application/xml; charset=utf-8"})
        if r.status_code == 401:
            raise _auth_error(Exception("401"))
        if r.status_code >= 400:
            raise AppError(tr(f"iCloud kontakty vrátily chybu {r.status_code}.", f"iCloud Contacts returned error {r.status_code}."))
        return r.text, lambda href: urljoin(url, href)

    def fetch(self):
        session = self._session()
        text, join = self._request(session, "PROPFIND", self.url, PROPFIND_PRINCIPAL, 0)
        principal = self._href(text, ".//d:current-user-principal/d:href")
        if not principal:
            raise AppError(tr("iCloud kontakty: nenašel jsem účet (current-user-principal).", "iCloud Contacts: account not found (current-user-principal)."))
        principal_url = join(principal)
        text, join = self._request(session, "PROPFIND", principal_url, PROPFIND_HOME, 0)
        home = self._href(text, ".//c:addressbook-home-set/d:href")
        if not home:
            raise AppError(tr("iCloud kontakty: nenašel jsem adresář.", "iCloud Contacts: no address book home."))
        home_url = join(home)
        text, join = self._request(session, "PROPFIND", home_url, PROPFIND_BOOKS, 1)
        books = []
        for response in ET.fromstring(text).findall("d:response", NS):
            if response.find(".//d:resourcetype/c:addressbook", NS) is not None:
                books.append(join(response.find("d:href", NS).text.strip()))
        contacts = []
        for book in books:
            text, _ = self._request(session, "REPORT", book, REPORT_ALL, 1)
            for data in ET.fromstring(text).iter("{urn:ietf:params:xml:ns:carddav}address-data"):
                contacts += parse_vcards(data.text or "")
        return contacts

    def all(self):
        import time
        if self._cache is None or time.time() - self._loaded > self.cache_minutes * 60:
            self._cache = self.fetch()
            self._loaded = time.time()
        return self._cache

    def find(self, query, limit=5):
        """Best matches for a name (diacritics and word order ignored; Czech declension roughly)."""
        q = _fold(query)
        if not q:
            return []
        q_words = q.split()
        scored = []
        for c in self.all():
            name = _fold(c["name"])
            words = name.split()
            if q == name:
                score = 100
            elif all(any(_stem_match(w, qw) for w in words) for qw in q_words):
                score = 80  # "Petrovi" -> "Petr", "mámě" -> "Máma"
            elif q in name:
                score = 60
            else:
                continue
            scored.append((score, c))
        scored.sort(key=lambda s: -s[0])
        return [c for _, c in scored[:limit]]


SYSTEM_CONTACTS = """The user asks about a contact in their iPhone contacts. Reply with ONLY a JSON object:
{"name": the person's name as written in the contacts, in nominative case (e.g. "Petrovi" -> "Petr", "mámě" -> "Máma"), "want": "phone" | "email" | "birthday" | "all"}"""


class ContactsTask:
    def __init__(self, contacts):
        self.contacts = contacts

    def run(self, text, llm):
        from .common import ask_json
        command = ask_json(llm, SYSTEM_CONTACTS, text)
        name = str(command.get("name") or "").strip()
        if not name:
            raise AppError(tr("Nevím, koho mám v kontaktech hledat.", "I don't know whom to look for in the contacts."))
        found = self.contacts.find(name)
        if not found:
            return {"generated text": tr(f"V kontaktech iCloudu jsem „{name}“ nenašel.", f"I didn't find \"{name}\" in the iCloud contacts.")}
        lines = []
        want = command.get("want") or "all"
        for c in found:
            parts = []
            if want in ("phone", "all") and c["phones"]:
                parts.append(", ".join(f"{n}" + (f" ({lbl})" if lbl else "") for lbl, n in c["phones"]))
            if want in ("email", "all") and c["emails"]:
                parts.append(", ".join(c["emails"]))
            if want in ("birthday", "all") and c["birthday"]:
                parts.append(tr("narozeniny ", "birthday ") + c["birthday"])
            lines.append(f"- {c['name']}: " + ("; ".join(parts) or tr("nic dalšího neuvedeno", "nothing else stored")))
        return {"generated text": tr("Kontakty:\n", "Contacts:\n") + "\n".join(lines),
                "contacts": [{"name": c["name"], "phones": [n for _, n in c["phones"]], "emails": c["emails"]} for c in found]}
