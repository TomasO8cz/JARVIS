"""Shared helpers for the app connectors: time zone, JSON from the LLM, saved state."""
import datetime as dt
import json
import os
import re
import threading

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    from backports.zoneinfo import ZoneInfo  # type: ignore


# Language of everything the apps say: "cs" (default) or "en". Set from `language` in the
# config (or `apps.language`); commands are understood in both languages either way.
_language = {"value": "cs"}


_name = {"value": "Jarvis"}


def set_assistant_name(name):
    """The assistant's name (top-level `assistant_name` in the config), used in what the apps say."""
    _name["value"] = str(name or "").strip() or "Jarvis"


def assistant_name():
    return _name["value"]


def set_language(language):
    _language["value"] = "en" if str(language or "").lower().startswith("en") else "cs"


def language():
    return _language["value"]


def tr(cs, en):
    """The Czech or the English text, by the configured language."""
    return en if _language["value"] == "en" else cs


def reply_language():
    """For LLM prompts: the language the user-facing text must be written in."""
    return tr("Czech", "English")


class AppError(Exception):
    """An error the user should read, e.g. a missing sign-in or an unknown event."""


def timezone(settings):
    # On Windows, zoneinfo needs the `tzdata` package (in requirements.txt).
    return ZoneInfo((settings or {}).get("timezone") or "Europe/Prague")


def now(tz):
    return dt.datetime.now(tz)


def parse_datetime(value, tz):
    """ISO 8601 date-time from the LLM -> aware datetime in tz. Raises AppError."""
    if isinstance(value, dt.datetime):
        result = value
    else:
        text = str(value or "").strip().replace("Z", "+00:00")
        if not text:
            raise AppError(tr("Chybí datum a čas.", "The date and time are missing."))
        try:
            result = dt.datetime.fromisoformat(text)
        except ValueError:
            try:
                result = dt.datetime.combine(dt.date.fromisoformat(text), dt.time(0, 0))
            except ValueError:
                raise AppError(tr(f"Nerozumím datu „{value}“.", f"I don't understand the date \"{value}\"."))
    if result.tzinfo is None:
        result = result.replace(tzinfo=tz)
    return result.astimezone(tz)


def parse_date(value):
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise AppError(tr(f"Nerozumím datu „{value}“.", f"I don't understand the date \"{value}\"."))


CZ_WEEKDAYS = ["pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle"]
EN_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def describe_when(start, end=None, all_day=False):
    """Short description of an event time: 'pátek 11. 12. 2026 15:00–16:00' in Czech,
    'Friday 2026-12-11 15:00–16:00' in English."""
    if language() == "en":
        day = f"{EN_WEEKDAYS[start.weekday()]} {start:%Y-%m-%d}"
    else:
        day = f"{CZ_WEEKDAYS[start.weekday()]} {start.day}. {start.month}. {start.year}"
    if all_day:
        return day + tr(" (celý den)", " (all day)")
    text = f"{day} {start:%H:%M}"
    if end is not None:
        if end.date() == start.date():
            text += f"–{end:%H:%M}"
        else:
            text += tr(f" – {end.day}. {end.month}. {end:%H:%M}", f" – {end:%Y-%m-%d %H:%M}")
    return text


FENCE = re.compile(r"^```[a-zA-Z]*\s*(.*?)\s*```$", re.DOTALL)


def extract_json(text):
    """The first JSON object or array in an LLM answer (code fences allowed)."""
    text = str(text).strip()
    fence = FENCE.match(text)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                continue
    raise AppError(tr("Jazykový model nevrátil platný příkaz (JSON).", "The language model did not return a valid command (JSON)."))


def ask_json(llm, system, user):
    """Ask the LLM for JSON; ask once more if the first answer is not valid JSON."""
    answer = llm(system, user)
    try:
        return extract_json(answer)
    except AppError:
        answer = llm(system, user + "\n\nReply with only a valid JSON object, no other text.")
        return extract_json(answer)


class StateStore:
    """A small JSON file for things JARVIS must remember between runs (processed e-mails,
    events it created), so that the same table never creates the same events twice."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        try:
            with open(path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def get(self, section, key, default=None):
        with self.lock:
            return self.data.get(section, {}).get(key, default)

    def put(self, section, key, value):
        with self.lock:
            self.data.setdefault(section, {})[key] = value
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
