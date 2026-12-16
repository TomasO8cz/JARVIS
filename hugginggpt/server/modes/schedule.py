"""When a mode turns on by itself: a weekly schedule, or events in the calendar (work shifts)."""
import datetime as dt
import unicodedata

DAY_NAMES = {
    0: ["po", "pondeli", "mon", "monday"], 1: ["ut", "utery", "tue", "tuesday"], 2: ["st", "streda", "wed", "wednesday"],
    3: ["ct", "ctvrtek", "thu", "thursday"], 4: ["pa", "patek", "fri", "friday"], 5: ["so", "sobota", "sat", "saturday"],
    6: ["ne", "nedele", "sun", "sunday"],
}
GROUPS = {
    "daily": range(7), "denne": range(7), "kazdy den": range(7), "vse": range(7), "all": range(7),
    "weekdays": range(5), "pracovni dny": range(5), "weekend": [5, 6], "vikend": [5, 6],
}


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def parse_days(value):
    if value is None:
        return set(range(7))
    items = [value] if isinstance(value, str) else list(value)
    days = set()
    for item in items:
        key = fold(item)
        if key in GROUPS:
            days.update(GROUPS[key])
            continue
        found = [d for d, names in DAY_NAMES.items() if key in names]
        if not found:
            raise ValueError(f"unknown day: {item}")
        days.update(found)
    return days


def parse_time(value):
    if isinstance(value, dt.time):
        return value
    if isinstance(value, int):  # YAML reads 08:00 as a string, but 8 as a number
        return dt.time(value % 24, 0)
    text = str(value).strip().replace(".", ":")
    hours, _, minutes = text.partition(":")
    return dt.time(int(hours) % 24, int(minutes or 0))


WEEK_WORDS = {"odd": "odd", "licha": "odd", "lichy": "odd", "even": "even", "suda": "even", "sudy": "even"}


def parse_weeks(value):
    """None (every week), or a set like {1}, {2}, {"odd"}, {"even"}."""
    if value is None or value == "":
        return None
    items = [value] if isinstance(value, (str, int)) else list(value)
    weeks = set()
    for item in items:
        key = fold(item)
        if key in WEEK_WORDS:
            weeks.add(WEEK_WORDS[key])
        else:
            weeks.add(int(key))
    return weeks


class Schedule:
    """[{days: [po, út] | weekdays | daily, from: "08:00", to: "14:30", week: 1}, ...]; a range
    may cross midnight (from 23:00 to 07:00 belongs to the day it starts).

    Two-week (or longer) timetables: `week: 1` / `week: 2` counts weeks from `cycle_start`
    (any date in week 1) in a cycle of `cycle_weeks` weeks; `week: odd|even` (liché/sudé)
    uses the ISO week number instead and needs no cycle_start."""

    def __init__(self, rules, except_dates=None, cycle_start=None, cycle_weeks=2):
        self.rules = []
        for rule in rules or []:
            self.rules.append((parse_days(rule.get("days")), parse_time(rule.get("from", "00:00")),
                               parse_time(rule.get("to", "23:59")), parse_weeks(rule.get("week"))))
        self.except_dates = {str(d) for d in (except_dates or [])}
        self.cycle_weeks = max(int(cycle_weeks or 2), 1)
        self.cycle_monday = None
        if cycle_start:
            start = cycle_start if isinstance(cycle_start, dt.date) else dt.date.fromisoformat(str(cycle_start)[:10])
            self.cycle_monday = start - dt.timedelta(days=start.weekday())
        if any(w and any(isinstance(x, int) for x in w) for *_, w in self.rules) and not self.cycle_monday:
            raise ValueError("week: 1/2 needs cycle_start (a date in week 1), or use week: odd/even")

    def week_matches(self, weeks, day):
        if not weeks:
            return True
        iso = day.isocalendar()[1]
        if ("odd" in weeks and iso % 2 == 1) or ("even" in weeks and iso % 2 == 0):
            return True
        if self.cycle_monday:
            number = ((day - self.cycle_monday).days // 7) % self.cycle_weeks + 1
            return number in weeks
        return False

    def __bool__(self):
        return bool(self.rules)

    def active(self, now):
        today = now.date()
        yesterday = today - dt.timedelta(days=1)

        def on(day, days, weeks):
            return day.weekday() in days and str(day) not in self.except_dates and self.week_matches(weeks, day)

        for days, start, end, weeks in self.rules:
            if start <= end:
                if on(today, days, weeks) and start <= now.time() < end:
                    return True
            else:  # over midnight
                if on(today, days, weeks) and now.time() >= start:
                    return True
                if on(yesterday, days, weeks) and now.time() < end:
                    return True
        return False

    def end_of_block(self, now):
        """When the running block ends (for "do kdy"), or None."""
        today = now.date()
        for days, start, end, weeks in self.rules:
            for day in (today, today - dt.timedelta(days=1)):
                if day.weekday() not in days or str(day) in self.except_dates or not self.week_matches(weeks, day):
                    continue
                begin = dt.datetime.combine(day, start, now.tzinfo)
                finish = dt.datetime.combine(day if start <= end else day + dt.timedelta(days=1), end, now.tzinfo)
                if begin <= now < finish:
                    return finish
        return None


class CalendarTrigger:
    """A mode is on while an event whose title contains one of the keywords is running,
    e.g. work shifts ("Směna", "Práce"). The calendar is read at most every `refresh_minutes`."""

    def __init__(self, settings, source, logger):
        settings = settings or {}
        self.keywords = [fold(k) for k in settings.get("keywords") or [] if str(k).strip()]
        self.before = dt.timedelta(minutes=int(settings.get("start_early_minutes", 0)))
        self.after = dt.timedelta(minutes=int(settings.get("end_late_minutes", 0)))
        self.refresh = dt.timedelta(minutes=max(int(settings.get("refresh_minutes", 10)), 1))
        self.source = source  # (start, end) -> [event dicts with title, start, end, all_day]
        self.logger = logger
        self.events = []
        self.loaded_at = None

    def __bool__(self):
        return bool(self.keywords) and self.source is not None

    def _load(self, now):
        if self.loaded_at is not None and now - self.loaded_at < self.refresh:
            return
        self.loaded_at = now
        try:
            events = self.source(now - dt.timedelta(hours=16), now + dt.timedelta(hours=24))
        except Exception as e:  # offline, not signed in: keep what we had
            self.logger.warning(f"modes: could not read the calendar for shifts: {e}")
            return
        self.events = [e for e in events if not e.get("all_day") and any(k in fold(e.get("title")) for k in self.keywords)]

    def current(self, now):
        """The matching event running now, or None."""
        if not self:
            return None
        self._load(now)
        for event in self.events:
            if event["start"] - self.before <= now < event["end"] + self.after:
                return event
        return None
