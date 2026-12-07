"""E-mail with a spreadsheet attachment -> events in the calendar.

"Udělej z tabulky v posledním mailu od Petra události v kalendáři" finds the newest matching
e-mail with an .xlsx/.csv attachment, reads every sheet, turns each row into an event and
creates it. Events are never created twice: each one has a key (calendar, title, start,
end) that is saved, and the calendar is also checked for an event with the same title and
time. An optional watcher does the same automatically for new e-mails from senders you
allow (`apps.email_to_calendar.watch`).
"""
import datetime as dt
import threading
import time

from .calendars import title_matches
from .common import AppError, ask_json, describe_when, now, tr
from .mail import SOURCES
from .sheets import read_tables
from .table_events import ask_columns, event_key, guess_columns, rows_to_events

SYSTEM = """The user wants calendar events made from a spreadsheet attached to an e-mail. Turn the request into ONLY this JSON object:
{{"mail": one of {mails} or null (null = all), "from": sender name or address or null, "subject": words from the subject or null,
 "days": how many days back to look (default 14), "which": "latest" or "all" (all matching e-mails in that time),
 "calendar": one of {calendars} or null (null = default), "dry_run": true if the user only wants to see the events first,
 "instructions": anything the user said about how to read the table or name the events, or ""}}
Now is {now}."""


class EmailToCalendar:
    def __init__(self, settings, calendars, state, tz, logger):
        self.settings = settings.get("email_to_calendar") or {}
        names = (settings.get("mail") or {}).get("providers") or list(calendars)
        self.sources = {n: SOURCES[n](settings) for n in names if n in SOURCES}
        self.calendars = calendars
        self.state = state
        self.tz = tz
        self.logger = logger
        self.default_minutes = int((settings.get("calendar") or {}).get("default_duration_minutes", 60))
        self.max_events = int(self.settings.get("max_events", 100))

    # --- by request ----------------------------------------------------------------
    def run(self, text, llm):
        command = ask_json(llm, SYSTEM.format(mails=list(self.sources), calendars=list(self.calendars),
                                               now=now(self.tz).strftime("%Y-%m-%d %H:%M")), text)
        if not isinstance(command, dict):
            raise AppError(tr("Nerozuměl jsem, ze kterého e-mailu mám události udělat.", "I didn't understand which e-mail to make the events from."))
        return self.process(command, llm)

    def process(self, command, llm):
        if not self.sources:
            raise AppError(tr("Žádná pošta není zapnutá (apps.mail.providers).", "No mailbox is enabled (apps.mail.providers)."))
        names = [command["mail"]] if command.get("mail") in self.sources else list(self.sources)
        which = command.get("which") or "latest"
        messages = []
        for name in names:
            messages += self.sources[name].find(sender=command.get("from"), subject=command.get("subject"),
                                                days=command.get("days") or 14, limit=1 if which == "latest" else 10)
        if not messages:
            days = command.get('days') or 14
            if command.get("from"):
                raise AppError(tr(f"Nenašel jsem e-mail od „{command['from']}“ s tabulkou v příloze (za posledních {days} dní).",
                                  f"I found no e-mail from \"{command['from']}\" with a spreadsheet attached (in the last {days} days)."))
            raise AppError(tr(f"Nenašel jsem e-mail s tabulkou v příloze (za posledních {days} dní).",
                              f"I found no e-mail with a spreadsheet attached (in the last {days} days)."))
        messages.sort(key=lambda m: str(m.get("date") or ""), reverse=True)
        if which == "latest":
            messages = messages[:1]
        calendar = self.calendars.get(command.get("calendar")) or next(iter(self.calendars.values()))
        reports = [self.process_message(m, calendar, llm, command.get("instructions") or "", bool(command.get("dry_run")))
                   for m in messages]
        return {"generated text": "\n\n".join(r["text"] for r in reports), "messages": [r["summary"] for r in reports]}

    # --- one e-mail ----------------------------------------------------------------
    def process_message(self, message, calendar, llm, instructions="", dry_run=False):
        today = now(self.tz).date()
        events, skipped, notes = [], [], []
        for attachment in message["attachments"]:
            try:
                tables = read_tables(attachment["filename"], attachment["data"])
            except AppError as e:
                notes.append(str(e))
                continue
            except Exception as e:  # damaged or password-protected file
                notes.append(tr(f"{attachment['filename']}: soubor nejde přečíst ({e})", f"{attachment['filename']}: the file cannot be read ({e})"))
                continue
            for sheet, rows in tables:
                where = attachment["filename"] + (f" / {sheet}" if len(tables) > 1 else "")
                mapping = None if instructions else guess_columns(rows)
                if mapping is None and llm is not None:
                    try:
                        mapping = ask_columns(rows, llm, instructions)
                    except AppError as e:
                        notes.append(f"{where}: {e}")
                        continue
                if mapping is None:
                    notes.append(tr(f"{where}: žádné události s datem", f"{where}: no dated events"))
                    continue
                found, bad = rows_to_events(rows, mapping, self.tz, today, self.default_minutes)
                events += [dict(e, source=where) for e in found]
                skipped += [(where, n, reason) for n, reason in bad]

        header = tr(f"E-mail „{message['subject']}“ od {message['from']}:", f"E-mail \"{message['subject']}\" from {message['from']}:")
        if len(events) > self.max_events:
            return self._report(message, header + tr(
                f" tabulka má {len(events)} událostí, víc než limit {self.max_events} (apps.email_to_calendar.max_events). Nic jsem nevytvořil.",
                f" the table has {len(events)} events, more than the limit of {self.max_events} (apps.email_to_calendar.max_events). I created nothing."),
                [], [], skipped, notes)
        created, existing = [], []
        for event in events:
            if dry_run:
                created.append(event)
                continue
            key = event_key(event, calendar.name)
            if self.state.get("created_events", key) or self._already_there(calendar, event):
                existing.append(event)
                continue
            result = calendar.create(dict(event, key=key))
            self.state.put("created_events", key, {"id": result["id"], "provider": calendar.name, "mail": message["id"],
                                                   "title": event["title"], "start": event["start"].isoformat()})
            created.append(event)
        if dry_run:
            verb = tr("Náhled, nic jsem zatím nevytvořil", "Preview, nothing created yet")
        else:
            verb = tr(f"Vytvořeno v kalendáři ({calendar.label})", f"Created in the calendar ({calendar.label})")
        lines = [header]
        if created:
            lines.append(f"{verb}: {len(created)}")
            lines += [f"- {describe_when(e['start'], e['end'], e['all_day'])}: {e['title']}" + (f" ({e['location']})" if e["location"] else "") for e in created]
        if existing:
            lines.append(tr(f"Už v kalendáři bylo (nepřidal jsem znovu): {len(existing)}", f"Already in the calendar (not added again): {len(existing)}"))
        if skipped:
            lines.append(tr(f"Přeskočené řádky: {len(skipped)}", f"Skipped rows: {len(skipped)}"))
            lines += [tr(f"- {where}, řádek {n}: {reason}", f"- {where}, row {n}: {reason}") for where, n, reason in skipped[:20]]
        if notes:
            lines += [tr(f"Pozor: {n}", f"Note: {n}") for n in notes]
        if not (created or existing or skipped):
            lines.append(tr("V příloze jsem nenašel žádné události.", "I found no events in the attachment."))
        return self._report(message, "\n".join(lines), created, existing, skipped, notes)

    def _already_there(self, calendar, event):
        try:
            nearby = calendar.list(event["start"] - dt.timedelta(minutes=1), event["end"] + dt.timedelta(minutes=1))
        except AppError:
            raise
        except Exception as e:
            self.logger.warning(f"could not check the calendar for duplicates: {e}")
            return False
        return any(e["start"] == event["start"] and e["end"] == event["end"] and title_matches(event["title"], e["title"])
                   for e in nearby)

    @staticmethod
    def _report(message, text, created, existing, skipped, notes):
        return {"text": text, "summary": {"mail": message["id"], "subject": message["subject"], "created": len(created),
                                          "already_there": len(existing), "skipped_rows": len(skipped), "notes": notes}}

    # --- automatic watcher -------------------------------------------------------------
    def start_watcher(self, llm_factory, notify=None, paused=None):
        watch = self.settings.get("watch") or {}
        if not watch.get("enabled"):
            return None
        senders = watch.get("allowed_senders") or []
        if not senders:
            # Anyone can e-mail you, so events are only made automatically from senders you trust.
            self.logger.warning("apps.email_to_calendar.watch needs allowed_senders; the watcher is off.")
            return None
        interval = max(int(watch.get("interval_minutes", 10)), 1) * 60
        calendar = self.calendars.get(watch.get("calendar")) or next(iter(self.calendars.values()))

        def loop():
            while True:
                if paused is not None and paused():  # game mode: wait, the game needs the PC
                    time.sleep(30)
                    continue
                try:
                    reports = self.watch_once(senders, calendar, llm_factory(), int(watch.get("days", 3)))
                    if notify is not None:
                        for report in reports:
                            notify("calendar", tr("Nové události z e-mailu", "New events from an e-mail"), report["text"])
                except Exception as e:
                    self.logger.warning(f"e-mail watcher: {e}")
                time.sleep(interval)

        thread = threading.Thread(target=loop, name="jarvis-mail-watcher", daemon=True)
        thread.start()
        return thread

    def watch_once(self, senders, calendar, llm, days=3):
        reports = []
        for source in self.sources.values():
            for sender in senders:
                for message in source.find(sender=sender, days=days, limit=10):
                    if self.state.get("processed_mail", f"{source.name}:{message['id']}"):
                        continue
                    report = self.process_message(message, calendar, llm)
                    self.state.put("processed_mail", f"{source.name}:{message['id']}",
                                   {"at": now(self.tz).isoformat(), **report["summary"]})
                    self.logger.info(report["text"])
                    reports.append(report)
        return reports
