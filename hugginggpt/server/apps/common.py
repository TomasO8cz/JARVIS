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
            raise AppError("Chybí datum a čas.")
        try:
            result = dt.datetime.fromisoformat(text)
        except ValueError:
            try:
                result = dt.datetime.combine(dt.date.fromisoformat(text), dt.time(0, 0))
            except ValueError:
                raise AppError(f"Nerozumím datu „{value}“.")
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
        raise AppError(f"Nerozumím datu „{value}“.")


CZ_WEEKDAYS = ["pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle"]


def describe_when(start, end=None, all_day=False):
    """Short Czech description of an event time, e.g. 'pá 11. 12. 2026 15:00–16:00'."""
    day = f"{CZ_WEEKDAYS[start.weekday()]} {start.day}. {start.month}. {start.year}"
    if all_day:
        return f"{day} (celý den)"
    text = f"{day} {start:%H:%M}"
    if end is not None:
        text += f"–{end:%H:%M}" if end.date() == start.date() else f" – {end.day}. {end.month}. {end:%H:%M}"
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
    raise AppError("Jazykový model nevrátil platný příkaz (JSON).")


def ask_json(llm, system, user):
    """Ask the LLM for JSON; ask once more if the first answer is not valid JSON."""
    answer = llm(system, user)
    try:
        return extract_json(answer)
    except AppError:
        answer = llm(system, user + "\n\nOdpověz pouze platným JSON objektem, bez dalšího textu.")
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
