"""Google Calendar and Outlook calendar behind one small interface.

An event is a dict: {"id", "provider", "title", "start", "end", "all_day", "location",
"description"}; start and end are aware datetimes in the configured time zone, and for an
all-day event `end` is the day after the last day (as both APIs store it).
"""
import datetime as dt
import difflib
import unicodedata

from . import google_auth, ms_auth
from .common import AppError, tr


def _fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def title_matches(query, title):
    q, t = _fold(query), _fold(title)
    if not q:
        return True
    if q in t or t in q:
        return True
    return difflib.SequenceMatcher(None, q, t).ratio() >= 0.6


class GoogleCalendar:
    name = "google"
    @property
    def label(self):
        return tr("Google Kalendář", "Google Calendar")

    def __init__(self, settings, tz):
        self.settings = settings
        self.tz = tz
        self.calendar_id = (settings.get("google") or {}).get("calendar_id") or "primary"

    def _api(self):
        return google_auth.service(self.settings, "calendar", "v3").events()

    def _to_event(self, item):
        start, end = item.get("start", {}), item.get("end", {})
        all_day = "date" in start
        if all_day:
            s = dt.datetime.combine(dt.date.fromisoformat(start["date"]), dt.time(0), self.tz)
            e = dt.datetime.combine(dt.date.fromisoformat(end["date"]), dt.time(0), self.tz)
        else:
            s = dt.datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00")).astimezone(self.tz)
            e = dt.datetime.fromisoformat(end["dateTime"].replace("Z", "+00:00")).astimezone(self.tz)
        return {"id": item["id"], "provider": self.name, "title": item.get("summary") or tr("(bez názvu)", "(no title)"),
                "start": s, "end": e, "all_day": all_day, "location": item.get("location", ""),
                "description": item.get("description", "")}

    def _times(self, event):
        if event.get("all_day"):
            return ({"date": event["start"].date().isoformat()}, {"date": event["end"].date().isoformat()})
        zone = str(self.tz)
        return ({"dateTime": event["start"].isoformat(), "timeZone": zone},
                {"dateTime": event["end"].isoformat(), "timeZone": zone})

    def list(self, start, end, query=None):
        events, token = [], None
        while True:
            params = dict(calendarId=self.calendar_id, timeMin=start.isoformat(), timeMax=end.isoformat(),
                          singleEvents=True, orderBy="startTime", maxResults=250, pageToken=token)
            if query:
                params["q"] = query
            page = self._api().list(**params).execute()
            events += [self._to_event(i) for i in page.get("items", []) if i.get("status") != "cancelled"]
            token = page.get("nextPageToken")
            if not token or len(events) >= 1000:
                return events

    def create(self, event):
        start, end = self._times(event)
        body = {"summary": event["title"], "start": start, "end": end}
        for key, field in (("location", "location"), ("description", "description")):
            if event.get(key):
                body[field] = event[key]
        if event.get("reminder_minutes") is not None:
            body["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": int(event["reminder_minutes"])}]}
        if event.get("key"):
            body["extendedProperties"] = {"private": {"jarvisKey": event["key"]}}
        return self._to_event(self._api().insert(calendarId=self.calendar_id, body=body).execute())

    def update(self, event, changes):
        merged = {**event, **changes}
        start, end = self._times(merged)
        body = {"summary": merged["title"], "start": start, "end": end,
                "location": merged.get("location") or "", "description": merged.get("description") or ""}
        return self._to_event(self._api().patch(calendarId=self.calendar_id, eventId=event["id"], body=body).execute())

    def delete(self, event):
        self._api().delete(calendarId=self.calendar_id, eventId=event["id"]).execute()


class OutlookCalendar:
    name = "microsoft"
    @property
    def label(self):
        return tr("Outlook kalendář", "Outlook calendar")

    def __init__(self, settings, tz):
        self.settings = settings
        self.tz = tz
        calendar_id = (settings.get("microsoft") or {}).get("calendar_id")
        self.base = f"/me/calendars/{calendar_id}" if calendar_id else "/me"

    def _graph(self, method, path, **kwargs):
        return ms_auth.graph(self.settings, method, path, **kwargs)

    def _to_event(self, item):
        def when(value):  # Graph returns UTC times without an offset unless asked otherwise
            text = value["dateTime"]
            moment = dt.datetime.fromisoformat(text[:26] if "." in text else text)
            zone = value.get("timeZone") or "UTC"
            if zone.upper() == "UTC":
                moment = moment.replace(tzinfo=dt.timezone.utc)
            else:
                moment = moment.replace(tzinfo=self.tz)
            return moment.astimezone(self.tz)
        all_day = bool(item.get("isAllDay"))
        s, e = when(item["start"]), when(item["end"])
        if all_day:  # an all-day event is a calendar date, not a moment
            s = dt.datetime.combine(dt.date.fromisoformat(item["start"]["dateTime"][:10]), dt.time(0), self.tz)
            e = dt.datetime.combine(dt.date.fromisoformat(item["end"]["dateTime"][:10]), dt.time(0), self.tz)
        return {"id": item["id"], "provider": self.name, "title": item.get("subject") or tr("(bez názvu)", "(no title)"),
                "start": s, "end": e, "all_day": all_day,
                "location": (item.get("location") or {}).get("displayName", ""),
                "description": item.get("bodyPreview", "")}

    def _times(self, event):
        if event.get("all_day"):
            return ({"dateTime": event["start"].date().isoformat() + "T00:00:00", "timeZone": "UTC"},
                    {"dateTime": event["end"].date().isoformat() + "T00:00:00", "timeZone": "UTC"})
        utc = dt.timezone.utc
        return ({"dateTime": event["start"].astimezone(utc).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"},
                {"dateTime": event["end"].astimezone(utc).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"})

    def _body(self, event):
        start, end = self._times(event)
        body = {"subject": event["title"], "start": start, "end": end, "isAllDay": bool(event.get("all_day")),
                "location": {"displayName": event.get("location") or ""},
                "body": {"contentType": "text", "content": event.get("description") or ""}}
        if event.get("reminder_minutes") is not None:
            body["isReminderOn"] = True
            body["reminderMinutesBeforeStart"] = int(event["reminder_minutes"])
        return body

    def list(self, start, end, query=None):
        utc = dt.timezone.utc
        params = {"startDateTime": start.astimezone(utc).isoformat(), "endDateTime": end.astimezone(utc).isoformat(),
                  "$top": "250", "$orderby": "start/dateTime",
                  "$select": "id,subject,start,end,isAllDay,location,bodyPreview,isCancelled"}
        page = self._graph("GET", f"{self.base}/calendarView", params=params)
        events = []
        while True:
            events += [self._to_event(i) for i in page.get("value", []) if not i.get("isCancelled")]
            link = page.get("@odata.nextLink")
            if not link or len(events) >= 1000:
                break
            page = self._graph("GET", link)
        if query:
            events = [e for e in events if title_matches(query, e["title"])]
        return events

    def create(self, event):
        return self._to_event(self._graph("POST", f"{self.base}/events", json=self._body(event)))

    def update(self, event, changes):
        merged = {**event, **changes}
        return self._to_event(self._graph("PATCH", f"/me/events/{event['id']}", json=self._body(merged)))

    def delete(self, event):
        self._graph("DELETE", f"/me/events/{event['id']}")


PROVIDERS = {"google": GoogleCalendar, "microsoft": OutlookCalendar}


def make_calendars(settings, tz):
    from .icloud import ICloudCalendar  # iCloud (CalDAV); imported here to avoid a cycle
    providers = {**PROVIDERS, "icloud": ICloudCalendar}
    names = (settings.get("calendar") or {}).get("providers") or ["google"]
    unknown = [n for n in names if n not in providers]
    if unknown:
        raise AppError(tr(f"Neznámý kalendář v apps.calendar.providers: {unknown} (povoleno: google, microsoft, icloud)",
                          f"Unknown calendar in apps.calendar.providers: {unknown} (allowed: google, microsoft, icloud)"))
    return {n: providers[n](settings, tz) for n in names}
