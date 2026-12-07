"""Calendar by voice or chat: what is on, add, move or cancel an event.

The LLM (Claude by default, see routing stage `app_command`) only turns the user's
sentence into a JSON command; dates are checked here and every change goes through
the calendar API, so a wrong guess shows up as an error, not as a wrong event.
"""
import datetime as dt
import json

from .calendars import title_matches
from .common import AppError, ask_json, describe_when, now, parse_date, parse_datetime, tr

SYSTEM = """You turn a user's request about their calendar into one JSON command. The user speaks Czech or English.
Now is {now} ({weekday}), time zone {tz}. Calendars available: {providers}; the default is {default}.
Reply with ONLY a JSON object, one of:
{{"action": "list", "start": ISO, "end": ISO, "query": optional title words}}
{{"action": "create", "title": str, "start": ISO, "end": ISO or null, "all_day": bool, "location": str, "description": str, "reminder_minutes": int or null}}
{{"action": "update", "match": {{"query": title words, "start": ISO, "end": ISO}}, "changes": {{"title"?, "start"?, "end"?, "all_day"?, "location"?, "description"?}}}}
{{"action": "delete", "match": {{"query": title words, "start": ISO, "end": ISO}}}}
Optional for every action: "provider": one of {providers} when the user names a calendar (Google / Outlook / iCloud or "iPhone kalendář" = icloud).
Rules: ISO means "YYYY-MM-DDTHH:MM" local time. Resolve relative dates ("zítra", "v pátek", "příští týden") from now; a weekday without "příští" is the next such day (today counts if the time is still ahead).
For "list" without a range use today 00:00 to the end of today; "tento týden" is now until Sunday 23:59.
For "create" without an end, use null (the default length is applied). All-day events: "all_day": true, "start" is the first day and "end" the last day (inclusive, "YYYY-MM-DD") or null for one day.
"match.start"/"match.end" is the window where the existing event is (the whole day if only a day is known; today until 60 days ahead if nothing is said).
Keep titles in the user's language and wording. Relative dates may be in Czech ("zítra", "v pátek") or English ("tomorrow", "on Friday")."""


class CalendarActions:
    def __init__(self, settings, calendars, tz):
        self.settings = settings.get("calendar") or {}
        self.calendars = calendars
        self.tz = tz
        self.default_minutes = int(self.settings.get("default_duration_minutes", 60))

    def _calendar(self, name=None):
        if name:
            if name not in self.calendars:
                raise AppError(tr(f"Kalendář {name} není zapnutý (apps.calendar.providers).", f"The {name} calendar is not enabled (apps.calendar.providers)."))
            return self.calendars[name]
        return next(iter(self.calendars.values()))

    def run(self, text, llm):
        moment = now(self.tz)
        system = SYSTEM.format(now=moment.strftime("%Y-%m-%dT%H:%M"), weekday=moment.strftime("%A"), tz=self.tz,
                               providers=", ".join(self.calendars), default=next(iter(self.calendars)))
        command = ask_json(llm, system, text)
        if not isinstance(command, dict):
            raise AppError(tr("Nerozuměl jsem, co mám s kalendářem udělat.", "I didn't understand what to do with the calendar."))
        return self.execute(command)

    def execute(self, command):
        action = command.get("action")
        provider = command.get("provider") or None
        if action == "list":
            return self.list(command, provider)
        if action == "create":
            return self.create(command, provider)
        if action in ("update", "delete"):
            return self.change(command, provider, action)
        raise AppError(tr(f"Neznámá akce kalendáře: {action}", f"Unknown calendar action: {action}"))

    # --- actions -------------------------------------------------------------------
    def list(self, command, provider):
        start = parse_datetime(command.get("start") or now(self.tz).replace(hour=0, minute=0), self.tz)
        end = parse_datetime(command["end"], self.tz) if command.get("end") else start.replace(hour=23, minute=59)
        if end <= start:
            raise AppError(tr("Konec období je před začátkem.", "The end of the period is before its start."))
        names = [provider] if provider else list(self.calendars)
        events = []
        for name in names:
            events += self._calendar(name).list(start, end, command.get("query") or None)
        events.sort(key=lambda e: e["start"])
        if not events:
            text = tr(f"V kalendáři nic není ({describe_when(start)} – {describe_when(end)}).",
                      f"Nothing in the calendar ({describe_when(start)} – {describe_when(end)}).")
        else:
            lines = [f"- {describe_when(e['start'], e['end'], e['all_day'])}: {e['title']}" + (f" ({e['location']})" if e['location'] else "")
                     + (f" [{self.calendars[e['provider']].label}]" if len(names) > 1 else "") for e in events]
            text = tr(f"Události ({len(events)}):\n", f"Events ({len(events)}):\n") + "\n".join(lines)
        return {"generated text": text, "events": [_public(e) for e in events]}

    def build_event(self, command):
        title = str(command.get("title") or "").strip()
        if not title:
            raise AppError(tr("Chybí název události.", "The event has no title."))
        all_day = bool(command.get("all_day"))
        if all_day:
            first = parse_date(command.get("start"))
            last = parse_date(command["end"]) if command.get("end") else first
            if last < first:
                raise AppError(tr("Konec události je před začátkem.", "The event ends before it starts."))
            start = dt.datetime.combine(first, dt.time(0), self.tz)
            # "end" is the last day (inclusive); the calendars store the day after it.
            end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(0), self.tz)
        else:
            start = parse_datetime(command.get("start"), self.tz)
            end = parse_datetime(command["end"], self.tz) if command.get("end") else start + dt.timedelta(minutes=self.default_minutes)
            if end <= start:
                raise AppError(tr(f"Konec události ({end:%H:%M}) je před začátkem ({start:%H:%M}).",
                                  f"The event ends ({end:%H:%M}) before it starts ({start:%H:%M})."))
        event = {"title": title, "start": start, "end": end, "all_day": all_day,
                 "location": str(command.get("location") or ""), "description": str(command.get("description") or "")}
        if command.get("reminder_minutes") is not None:
            event["reminder_minutes"] = int(command["reminder_minutes"])
        return event

    def create(self, command, provider):
        event = self.build_event(command)
        calendar = self._calendar(provider)
        created = calendar.create(event)
        when = describe_when(created["start"], created["end"], created["all_day"])
        return {"generated text": tr(f"Přidáno do kalendáře ({calendar.label}): {created['title']}, {when}.",
                                     f"Added to the calendar ({calendar.label}): {created['title']}, {when}."), "event": _public(created)}

    def _find(self, match, provider):
        match = match or {}
        start = parse_datetime(match["start"], self.tz) if match.get("start") else now(self.tz).replace(hour=0, minute=0, second=0, microsecond=0)
        end = parse_datetime(match["end"], self.tz) if match.get("end") else start + dt.timedelta(days=60)
        if end <= start:
            end = start + dt.timedelta(days=1)
        names = [provider] if provider else list(self.calendars)
        found = []
        for name in names:
            found += [e for e in self._calendar(name).list(start, end) if title_matches(match.get("query"), e["title"])]
        return sorted(found, key=lambda e: e["start"])

    def change(self, command, provider, action):
        found = self._find(command.get("match"), provider)
        if not found:
            raise AppError(tr("Takovou událost jsem v kalendáři nenašel.", "I couldn't find that event in the calendar."))
        if len(found) > 1:
            # Never guess which one: ask the user to be more specific.
            lines = "\n".join(f"- {describe_when(e['start'], e['end'], e['all_day'])}: {e['title']}" for e in found[:10])
            verb = tr("smazat" if action == "delete" else "změnit", "delete" if action == "delete" else "change")
            return {"generated text": tr(f"Našel jsem víc událostí, nevím kterou {verb}. Upřesni prosím datum nebo název:\n{lines}",
                                         f"I found several events and don't know which one to {verb}. Please give the date or the title:\n{lines}"),
                    "needs clarification": True}
        event = found[0]
        calendar = self.calendars[event["provider"]]
        if action == "delete":
            # Deleting is the one step the user confirms first; everything else here can be undone.
            when = describe_when(event['start'], event['end'], event['all_day'])

            def delete():
                calendar.delete(event)
                return {"generated text": tr(f"Zrušeno: {event['title']}, {when} ({calendar.label}).",
                                             f"Cancelled: {event['title']}, {when} ({calendar.label})."), "event": _public(event)}
            return {"generated text": tr(f"Opravdu zrušit {event['title']}, {when} ({calendar.label})? Řekni „ano“, nebo „ne“.",
                                         f"Really cancel {event['title']}, {when} ({calendar.label})? Say \"yes\" or \"no\"."),
                    "event": _public(event), "confirm": delete}
        changes = self._changes(event, command.get("changes") or {})
        updated = calendar.update(event, changes)
        when = describe_when(updated['start'], updated['end'], updated['all_day'])
        return {"generated text": tr(f"Upraveno: {updated['title']}, nově {when} ({calendar.label}).", f"Changed: {updated['title']}, now {when} ({calendar.label})."),
                "event": _public(updated)}

    def _changes(self, event, changes):
        result = {k: changes[k] for k in ("title", "location", "description") if k in changes and changes[k] is not None}
        if "all_day" in changes or "start" in changes or "end" in changes:
            command = {"title": result.get("title", event["title"]),
                       "all_day": changes.get("all_day", event["all_day"])}
            duration = event["end"] - event["start"]
            if command["all_day"]:
                first = parse_date(changes.get("start") or event["start"])
                days = max((event["end"].date() - event["start"].date()).days, 1) if event["all_day"] else 1
                command["start"] = first.isoformat()
                command["end"] = changes.get("end") or (first + dt.timedelta(days=days - 1)).isoformat()
            else:
                start = parse_datetime(changes["start"], self.tz) if changes.get("start") else event["start"]
                if event["all_day"] and not changes.get("end"):
                    duration = dt.timedelta(minutes=self.default_minutes)
                command["start"] = start.isoformat()
                command["end"] = changes.get("end") or (start + duration).isoformat()
            built = self.build_event(command)
            result.update(start=built["start"], end=built["end"], all_day=built["all_day"])
        if not result:
            raise AppError(tr("Nevím, co mám na události změnit.", "I don't know what to change on the event."))
        return result


def _public(event):
    """JSON-safe copy for the results JARVIS shows and logs."""
    return json.loads(json.dumps({k: v for k, v in event.items() if k != "description"}, default=str))
