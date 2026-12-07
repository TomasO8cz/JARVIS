"""Turn a table (rows of cells) into calendar events.

1. Find which column is what (title, date, start, end, place, ...): first from the header
   names (Czech and English), and only if that is not enough, the LLM looks at the header
   and a few rows and names the columns. The LLM never writes the events themselves.
2. Every row is converted here, by code: dates and times are parsed strictly, and a row
   that cannot be read is skipped and reported, never guessed.
"""
import datetime as dt
import hashlib
import json
import re
import unicodedata

from .common import AppError, ask_json, language, tr

FIELDS = ("title", "date", "start", "end", "end_date", "location", "description", "duration")

SYNONYMS = {
    "title": ["nazev", "akce", "udalost", "predmet", "tema", "cinnost", "aktivita", "co", "program", "title", "event", "subject", "name", "summary", "activity"],
    "date": ["datum", "den", "date", "day", "termin", "datum od", "start date", "od data", "zacatek data"],
    "start": ["zacatek", "od", "cas od", "cas", "start", "from", "time", "start time", "begin", "zacatek akce", "hodina"],
    "end": ["konec", "do", "cas do", "end", "to", "end time", "until", "konec akce"],
    "end_date": ["datum do", "end date", "do data", "konec data", "datum konce"],
    "location": ["misto", "kde", "mistnost", "lokace", "adresa", "location", "place", "room", "venue", "where"],
    "description": ["popis", "poznamka", "poznamky", "detail", "detaily", "info", "description", "note", "notes", "details", "comment"],
    "duration": ["delka", "trvani", "doba", "duration", "length", "minut", "hodin"],
}

WEEKDAY_WORDS = r"(pondeli|utery|streda|ctvrtek|patek|sobota|nedele|po|ut|st|ct|pa|so|ne|mon|tue|wed|thu|fri|sat|sun|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\.?,?"


def fold(text):
    text = unicodedata.normalize("NFKD", str(text if text is not None else "")).casefold()
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip(" :.")


# --- cell parsing ---------------------------------------------------------------------
def parse_day(value, today, month_first=False):
    """A date from a cell, or None. Dots are always day-first (Czech 1.2.2027 = 1 February);
    slashes are day-first too unless `month_first` (US 2/1/2027 = 1 February)."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, (int, float)) and 20000 < value < 80000:  # Excel serial day number
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(value))
    text = fold(value)
    if not text:
        return None
    text = re.sub(r"^" + WEEKDAY_WORDS + r"\s*", "", text)
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.match(r"^(\d{1,2})\s*([./])\s*(\d{1,2})\s*[./]?\s*(\d{2,4})?(?!\d)", text)
        if not m:
            return None
        d, mo = int(m.group(1)), int(m.group(3))
        if m.group(2) == "/" and month_first:
            d, mo = mo, d
        y = int(m.group(4)) if m.group(4) else None
        if y is not None and y < 100:
            y += 2000
    try:
        if y is None:
            guess = dt.date(today.year, mo, d)
            # A date without a year is the nearest such date: up to two months back, else ahead.
            if guess < today - dt.timedelta(days=60):
                guess = dt.date(today.year + 1, mo, d)
            return guess
        return dt.date(y, mo, d)
    except ValueError:
        return None


def slash_dates_month_first(values):
    """Whether dates like 3/4/2027 in this column are month/day (US) or day/month: decided by
    a value that only fits one way (13/4 or 4/13); otherwise by the language (en = US order)."""
    for value in values:
        m = re.match(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})", str(value or ""))
        if m:
            first, second = int(m.group(1)), int(m.group(2))
            if first > 12:
                return False
            if second > 12:
                return True
    return language() == "en"


TIME_RE = re.compile(r"(\d{1,2})(?:\s*[:.]\s*(\d{2}))?\s*(?:h|hod|hodin)?")
RANGE_RE = re.compile(r"^\s*(\d{1,2}(?:\s*[:.]\s*\d{2})?)\s*(?:h|hod)?\s*(?:-|–|—|až|to)\s*(\d{1,2}(?:\s*[:.]\s*\d{2})?)\s*(?:h|hod)?\s*$")


def parse_time(value):
    """A time from a cell, or None."""
    if isinstance(value, dt.datetime):
        return value.time()
    if isinstance(value, dt.time):
        return value
    if isinstance(value, float) and 0 <= value < 1:  # Excel stores times as a fraction of a day
        minutes = round(value * 24 * 60)
        return dt.time(minutes // 60 % 24, minutes % 60)
    text = fold(value)
    if not text:
        return None
    m = TIME_RE.fullmatch(text)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if hour > 23 or minute > 59:
        return None
    return dt.time(hour, minute)


def parse_time_range(value):
    """'10:00-11:30' -> (10:00, 11:30); otherwise (time, None)."""
    if isinstance(value, str):
        m = RANGE_RE.match(fold(value))
        if m:
            return parse_time(m.group(1)), parse_time(m.group(2))
    return parse_time(value), None


def parse_duration(value):
    """Minutes from '90', '1,5 h', '2 hod', '45 min', '1:30', or None."""
    if isinstance(value, dt.time):
        return value.hour * 60 + value.minute
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    text = fold(value).replace(",", ".")
    m = re.fullmatch(r"(\d+):(\d{2})", text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(min|minut|minuty|m|h|hod|hodin|hodiny|hours?|hrs?)?", text)
    if not m:
        return None
    number = float(m.group(1))
    return int(round(number * 60)) if (m.group(2) or "").startswith("h") else int(round(number))


def cell_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


# --- columns --------------------------------------------------------------------------
def guess_columns(rows):
    """Find the header row and the meaning of its columns from their names."""
    for index, row in enumerate(rows[:10]):
        mapping = {}
        for col, value in enumerate(row):
            name = fold(value)
            if not name or not isinstance(value, str):
                continue
            for field in ("end_date", "date", "start", "end", "title", "location", "description", "duration"):
                if field in mapping and field != "title":
                    continue
                if name in SYNONYMS[field] or any(name.startswith(s + " ") or name == s for s in SYNONYMS[field]):
                    if field == "title":
                        mapping.setdefault("title", []).append(col)
                    else:
                        mapping[field] = col
                    break
        if "description" in mapping:
            mapping["description"] = [mapping["description"]]
        if "date" in mapping and len(mapping) >= 2:
            if "title" not in mapping:
                # No title column by name: use the first text column that is not mapped.
                used = {v for k, v in mapping.items() if k != "title"}
                free = [c for c in range(len(row)) if c not in used and fold(row[c])]
                if free:
                    mapping["title"] = [free[0]]
            if "title" in mapping:
                return {"header_row": index, **mapping}
    return None


MAPPING_SYSTEM = """You read the first rows of a table from an e-mail attachment and say which column holds what, so that each data row becomes one calendar event.
Columns are numbered from 0. Reply with ONLY a JSON object:
{"header_row": index of the header row or null, "first_data_row": index,
 "title": [column indexes joined into the event title], "date": column, "start": column or null, "end": column or null,
 "end_date": column or null, "location": column or null, "description": [columns] or [], "duration": column or null,
 "title_prefix": text put before every title or "", "default_start": "HH:MM" or null, "default_duration_minutes": number or null,
 "no_events": true if this table holds no dated events}
A column may hold both a date and a time; then use it for "date" and also for "start". A column with "10:00-11:30" goes to "start" (the end is read from it).
Follow the user's extra instructions, if any."""


def ask_columns(rows, llm, instructions=""):
    sample = [[cell_text(c) if not isinstance(c, (dt.date, dt.time)) else c.isoformat() for c in row] for row in rows[:8]]
    user = "Table (first rows, as JSON):\n" + json.dumps(sample, ensure_ascii=False)
    if instructions:
        user += "\n\nUser's instructions: " + instructions
    answer = ask_json(llm, MAPPING_SYSTEM, user)
    if not isinstance(answer, dict):
        raise AppError(tr("Nepodařilo se zjistit, co je ve kterém sloupci tabulky.", "I couldn't work out what each column of the table holds."))
    if answer.get("no_events"):
        return None
    width = max(len(r) for r in rows)

    def column(value):
        if value is None or value == "":
            return None
        if not isinstance(value, int) or not 0 <= value < width:
            raise AppError(tr(f"Model označil neexistující sloupec {value}.", f"The model named a column that does not exist: {value}."))
        return value

    mapping = {"header_row": answer.get("header_row"), "first_data_row": answer.get("first_data_row")}
    for field in ("date", "start", "end", "end_date", "location", "duration"):
        mapping[field] = column(answer.get(field))
    for field in ("title", "description"):
        value = answer.get(field) or []
        mapping[field] = [column(v) for v in (value if isinstance(value, list) else [value]) if column(v) is not None]
    if mapping["date"] is None or not mapping["title"]:
        raise AppError(tr("V tabulce jsem nenašel sloupec s datem nebo s názvem události.", "The table has no column with a date or with an event title."))
    for key in ("title_prefix", "default_start", "default_duration_minutes"):
        if answer.get(key):
            mapping[key] = answer[key]
    return mapping


# --- rows -> events -------------------------------------------------------------------
def rows_to_events(rows, mapping, tz, today, default_minutes=60):
    """Returns (events, skipped): skipped is a list of (row number as in the sheet, reason)."""
    events, skipped = [], []
    first = mapping.get("first_data_row")
    if first is None:
        first = (mapping["header_row"] + 1) if mapping.get("header_row") is not None else 0
    default_start = parse_time(mapping["default_start"]) if mapping.get("default_start") else None
    month_first = slash_dates_month_first([r[mapping["date"]] for r in rows[first:] if mapping["date"] < len(r)])
    default_minutes = int(mapping.get("default_duration_minutes") or default_minutes)

    def get(row, field):
        col = mapping.get(field)
        return row[col] if isinstance(col, int) and col < len(row) else None

    for index in range(first, len(rows)):
        row, number = rows[index], index + 1
        title = " – ".join(cell_text(row[c]) for c in mapping["title"] if c < len(row) and cell_text(row[c]))
        raw_date = get(row, "date")
        if not title and raw_date in (None, ""):
            continue
        day = parse_day(raw_date, today, month_first)
        if day is None:
            skipped.append((number, tr(f"nečitelné datum „{cell_text(raw_date)}“", f"unreadable date \"{cell_text(raw_date)}\"")))
            continue
        if not title:
            skipped.append((number, tr("chybí název", "no title")))
            continue
        if mapping.get("title_prefix"):
            title = f"{mapping['title_prefix']} {title}".strip()
        raw_start = get(row, "start")
        start_time, range_end = parse_time_range(raw_start)
        if raw_start not in (None, "") and start_time is None:
            skipped.append((number, tr(f"nečitelný čas „{cell_text(raw_start)}“", f"unreadable time \"{cell_text(raw_start)}\"")))
            continue
        if start_time is None and isinstance(raw_date, dt.datetime) and raw_date.time() != dt.time(0):
            start_time = raw_date.time()
        start_time = start_time or default_start
        raw_end = get(row, "end")
        end_time = parse_time(raw_end) if raw_end not in (None, "") else range_end
        if raw_end not in (None, "") and end_time is None:
            skipped.append((number, tr(f"nečitelný čas konce „{cell_text(raw_end)}“", f"unreadable end time \"{cell_text(raw_end)}\"")))
            continue
        end_day = parse_day(get(row, "end_date"), today, month_first) if get(row, "end_date") not in (None, "") else None
        duration = parse_duration(get(row, "duration")) if get(row, "duration") not in (None, "") else None

        if start_time is None:  # all-day event; end is exclusive
            last = end_day or day
            if last < day:
                skipped.append((number, tr("konec je před začátkem", "ends before it starts")))
                continue
            start = dt.datetime.combine(day, dt.time(0), tz)
            end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(0), tz)
            all_day = True
        else:
            start = dt.datetime.combine(day, start_time, tz)
            if end_time is not None:
                end = dt.datetime.combine(end_day or day, end_time, tz)
                if end <= start and end_day is None and end + dt.timedelta(days=1) - start <= dt.timedelta(hours=12):
                    end += dt.timedelta(days=1)  # over midnight, e.g. 22:00-01:00 (not 17:00-16:00, that is a typo)
            else:
                end = start + dt.timedelta(minutes=duration or default_minutes)
            if end <= start:
                skipped.append((number, tr("konec je před začátkem", "ends before it starts")))
                continue
            all_day = False
        description = " | ".join(cell_text(row[c]) for c in mapping.get("description") or [] if c < len(row) and cell_text(row[c]))
        events.append({"title": title[:250], "start": start, "end": end, "all_day": all_day,
                       "location": cell_text(get(row, "location")), "description": description, "row": number})
    return events, skipped


def event_key(event, calendar_name):
    raw = "|".join([calendar_name, fold(event["title"]), event["start"].isoformat(), event["end"].isoformat()])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
