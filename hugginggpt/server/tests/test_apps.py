"""Tests of the app connectors with fake APIs (no network, no sign-in).
Run from hugginggpt/server:  python -m pytest tests -q   (or python -m unittest discover tests)"""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import openpyxl

import apps
from apps import calendar_actions, calendars, email_calendar, excel, google_workspace, mail, music, sheets, table_events
from apps.common import AppError, StateStore, extract_json
from fakes import LOG, Chain, FakeCalendar, FakeLLM, FakeMail

TZ = ZoneInfo("Europe/Prague")
TODAY = dt.date(2026, 12, 7)


def at(y, m, d, h=0, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=TZ)


def xlsx_bytes(rows, title="List1"):
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = title
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class CellParsing(unittest.TestCase):
    def test_dates(self):
        cases = {"7.12.2026": dt.date(2026, 12, 7), "7. 12. 2026": dt.date(2026, 12, 7), "2027-01-05": dt.date(2027, 1, 5),
                 "po 14.12.": dt.date(2026, 12, 14), "Pátek 11. 12.": dt.date(2026, 12, 11), "15.1.": dt.date(2027, 1, 15),
                 "1.11.": dt.date(2026, 11, 1), "3/2/27": dt.date(2027, 2, 3), 46365: dt.date(2026, 12, 9),
                 dt.datetime(2026, 12, 9, 10, 0): dt.date(2026, 12, 9)}
        for value, expected in cases.items():
            self.assertEqual(table_events.parse_day(value, TODAY), expected, value)
        for bad in ["", "zítra", "32.1.2027", "abc", None]:
            self.assertIsNone(table_events.parse_day(bad, TODAY), bad)

    def test_times(self):
        self.assertEqual(table_events.parse_time("9:30"), dt.time(9, 30))
        self.assertEqual(table_events.parse_time("14.00"), dt.time(14, 0))
        self.assertEqual(table_events.parse_time("8 h"), dt.time(8, 0))
        self.assertEqual(table_events.parse_time(0.5), dt.time(12, 0))
        self.assertIsNone(table_events.parse_time("25:00"))
        self.assertIsNone(table_events.parse_time("odpoledne"))
        self.assertEqual(table_events.parse_time_range("10:00-11:30"), (dt.time(10), dt.time(11, 30)))
        self.assertEqual(table_events.parse_time_range("9 – 12 h"), (dt.time(9), dt.time(12)))
        self.assertEqual(table_events.parse_duration("1,5 h"), 90)
        self.assertEqual(table_events.parse_duration("45 min"), 45)
        self.assertEqual(table_events.parse_duration("1:15"), 75)


class Tables(unittest.TestCase):
    def test_xlsx_czech_headers(self):
        data = xlsx_bytes([
            ["Rozpis tréninků prosinec"],
            [],
            ["Datum", "Čas od", "Čas do", "Akce", "Místo", "Poznámka"],
            [dt.datetime(2026, 12, 9), dt.time(17, 0), dt.time(18, 30), "Trénink", "Hala A", "vzít míč"],
            ["12.12.2026", "10:00-12:00", None, "Zápas", "Brno", None],
            ["24.12.", None, None, "Štědrý den", None, None],
            ["nevím", "10:00", None, "Chybné datum", None, None],
            [dt.datetime(2026, 12, 30), "17:00", "16:00", "Špatný konec", None, None],
            ["31.12.2026", "22:00", "01:00", "Silvestr", None, None],
        ])
        (name, rows), = sheets.read_tables("rozpis.xlsx", data)
        mapping = table_events.guess_columns(rows)
        self.assertEqual(mapping["header_row"], 2)
        self.assertEqual((mapping["date"], mapping["start"], mapping["end"], mapping["title"], mapping["location"]), (0, 1, 2, [3], 4))
        events, skipped = table_events.rows_to_events(rows, mapping, TZ, TODAY)
        self.assertEqual([e["title"] for e in events], ["Trénink", "Zápas", "Štědrý den", "Silvestr"])
        self.assertEqual(events[3]["end"], at(2027, 1, 1, 1))
        self.assertEqual((events[0]["start"], events[0]["end"]), (at(2026, 12, 9, 17), at(2026, 12, 9, 18, 30)))
        self.assertEqual(events[0]["description"], "vzít míč")
        self.assertEqual((events[1]["start"], events[1]["end"]), (at(2026, 12, 12, 10), at(2026, 12, 12, 12)))
        self.assertTrue(events[2]["all_day"])
        self.assertEqual((events[2]["start"], events[2]["end"]), (at(2026, 12, 24), at(2026, 12, 25)))
        self.assertEqual([n for n, _ in skipped], [7, 8])

    def test_csv_cp1250_semicolon(self):
        text = "Název;Datum;Začátek;Délka\nPorada;8.12.2026;9:00;90 min\nŠkolení;10.12.2026;13:00;2 h\n"
        (name, rows), = sheets.read_tables("plan.csv", text.encode("cp1250"))
        self.assertEqual(rows[1][0], "Porada")
        mapping = table_events.guess_columns(rows)
        events, skipped = table_events.rows_to_events(rows, mapping, TZ, TODAY)
        self.assertEqual(skipped, [])
        self.assertEqual(events[0]["end"], at(2026, 12, 8, 10, 30))
        self.assertEqual(events[1]["title"], "Školení")
        self.assertEqual(events[1]["end"], at(2026, 12, 10, 15))

    def test_llm_mapping_when_headers_unknown(self):
        rows = [["Kdy", "Co", "V kolik"], ["9.12.2026", "Zubař", "8:15"]]
        self.assertIsNone(table_events.guess_columns(rows))
        llm = FakeLLM({"header_row": 0, "first_data_row": 1, "title": [1], "date": 0, "start": 2, "end": None,
                       "end_date": None, "location": None, "description": [], "duration": None, "title_prefix": "",
                       "default_start": None, "default_duration_minutes": 30})
        mapping = table_events.ask_columns(rows, llm)
        events, _ = table_events.rows_to_events(rows, mapping, TZ, TODAY)
        self.assertEqual((events[0]["title"], events[0]["start"], events[0]["end"]), ("Zubař", at(2026, 12, 9, 8, 15), at(2026, 12, 9, 8, 45)))

    def test_llm_mapping_rejects_bad_column(self):
        rows = [["a", "b"], ["1.1.2027", "x"]]
        with self.assertRaises(AppError):
            table_events.ask_columns(rows, FakeLLM({"date": 0, "title": [7]}))


class EmailToCalendarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.state = StateStore(os.path.join(self.tmp, "state.json"))
        self.calendar = FakeCalendar("google", TZ)
        data = xlsx_bytes([["Datum", "Od", "Do", "Název"], ["9.12.2026", "10:00", "11:00", "Schůzka"], ["10.12.2026", "9:00", "9:30", "Call"]])
        self.message = {"id": "m1", "provider": "google", "subject": "Plán", "from": "Petr <petr@example.com>",
                        "date": "2026-12-06T10:00:00", "attachments": [{"filename": "plan.xlsx", "data": data}]}
        self.flow = email_calendar.EmailToCalendar({"calendar": {}, "mail": {"providers": ["google"]}}, {"google": self.calendar},
                                                   self.state, TZ, LOG)
        self.flow.sources = {"google": FakeMail([self.message])}

    def test_creates_once(self):
        llm = FakeLLM({"mail": None, "from": "Petr", "which": "latest", "days": 14, "dry_run": False, "instructions": ""})
        result = self.flow.run("z tabulky v mailu od Petra udělej události", llm)
        self.assertEqual(len(self.calendar.created), 2)
        self.assertIn("Vytvořeno", result["generated text"])
        self.assertEqual(self.calendar.created[0]["start"], dt.datetime(2026, 12, 9, 10, 0, tzinfo=TZ))
        # Same e-mail again: nothing new (keys saved), also after a restart of JARVIS.
        flow2 = email_calendar.EmailToCalendar({}, {"google": self.calendar}, StateStore(self.state.path), TZ, LOG)
        flow2.sources = self.flow.sources
        report = flow2.process_message(self.message, self.calendar, None)
        self.assertEqual(len(self.calendar.created), 2)
        self.assertEqual(report["summary"]["already_there"], 2)

    def test_existing_event_in_calendar_is_not_duplicated(self):
        self.calendar.events.append({"id": "x", "provider": "google", "title": "schůzka", "start": at(2026, 12, 9, 10),
                                     "end": at(2026, 12, 9, 11), "all_day": False, "location": "", "description": ""})
        report = self.flow.process_message(self.message, self.calendar, None)
        self.assertEqual(report["summary"]["created"], 1)
        self.assertEqual(report["summary"]["already_there"], 1)

    def test_dry_run_creates_nothing(self):
        report = self.flow.process_message(self.message, self.calendar, None, dry_run=True)
        self.assertEqual(self.calendar.created, [])
        self.assertIn("Náhled", report["text"])

    def test_limit(self):
        self.flow.max_events = 1
        report = self.flow.process_message(self.message, self.calendar, None)
        self.assertEqual(self.calendar.created, [])
        self.assertIn("limit", report["text"])

    def test_no_mail(self):
        self.flow.sources = {"google": FakeMail([])}
        with self.assertRaises(AppError):
            self.flow.process({"from": "Jana"}, None)

    def test_watcher_only_allowed_senders_and_once(self):
        stranger = dict(self.message, id="m2", **{"from": "spam@evil.example"})
        self.flow.sources = {"google": FakeMail([self.message, stranger])}
        self.flow.watch_once(["petr@example.com"], self.calendar, None)
        self.flow.watch_once(["petr@example.com"], self.calendar, None)
        self.assertEqual(len(self.calendar.created), 2)
        self.assertTrue(self.state.get("processed_mail", "google:m1"))
        self.assertIsNone(self.state.get("processed_mail", "google:m2"))

    def test_watcher_needs_allowed_senders(self):
        self.flow.settings = {"watch": {"enabled": True, "allowed_senders": []}}
        self.assertIsNone(self.flow.start_watcher(lambda: None))


class CalendarActionsTests(unittest.TestCase):
    def setUp(self):
        self.google = FakeCalendar("google", TZ, [
            {"id": "a", "provider": "google", "title": "Zubař", "start": at(2026, 12, 9, 8), "end": at(2026, 12, 9, 9), "all_day": False, "location": "", "description": ""},
            {"id": "b", "provider": "google", "title": "Trénink", "start": at(2026, 12, 9, 17), "end": at(2026, 12, 9, 18), "all_day": False, "location": "Hala", "description": ""},
            {"id": "c", "provider": "google", "title": "Trénink", "start": at(2026, 12, 11, 17), "end": at(2026, 12, 11, 18), "all_day": False, "location": "Hala", "description": ""},
        ])
        self.ms = FakeCalendar("microsoft", TZ)
        self.actions = calendar_actions.CalendarActions({"calendar": {}}, {"google": self.google, "microsoft": self.ms}, TZ)

    def test_list_both_calendars(self):
        result = self.actions.execute({"action": "list", "start": "2026-12-09T00:00", "end": "2026-12-09T23:59"})
        self.assertIn("Zubař", result["generated text"])
        self.assertIn("Trénink", result["generated text"])
        self.assertEqual(len(result["events"]), 2)

    def test_create_default_length_and_provider(self):
        result = self.actions.execute({"action": "create", "title": "Kadeřník", "start": "2026-12-12T15:00", "end": None, "provider": "microsoft"})
        self.assertEqual(self.ms.created[0]["end"], at(2026, 12, 12, 16))
        self.assertIn("so 12. 12. 2026".replace("so", "sobota"), result["generated text"])

    def test_create_all_day(self):
        self.actions.execute({"action": "create", "title": "Dovolená", "start": "2026-12-28", "end": "2026-12-30", "all_day": True})
        event = self.google.created[0]
        self.assertEqual((event["start"], event["end"]), (at(2026, 12, 28), at(2026, 12, 31)))  # 28.-30. inclusive

    def test_move_all_day_keeps_days(self):
        self.google.events.append({"id": "d", "provider": "google", "title": "Hory", "start": at(2027, 1, 2), "end": at(2027, 1, 5),
                                   "all_day": True, "location": "", "description": ""})
        self.actions.execute({"action": "update", "match": {"query": "hory", "start": "2027-01-01T00:00", "end": "2027-01-10T00:00"},
                              "changes": {"start": "2027-01-09"}})
        _, changes = self.google.updated[0]
        self.assertEqual((changes["start"], changes["end"]), (at(2027, 1, 9), at(2027, 1, 12)))

    def test_create_rejects_end_before_start(self):
        with self.assertRaises(AppError):
            self.actions.execute({"action": "create", "title": "X", "start": "2026-12-12T15:00", "end": "2026-12-12T14:00"})

    def test_ambiguous_delete_asks(self):
        result = self.actions.execute({"action": "delete", "match": {"query": "trénink", "start": "2026-12-08T00:00", "end": "2026-12-14T00:00"}})
        self.assertTrue(result.get("needs clarification"))
        self.assertEqual(self.google.deleted, [])

    def test_delete_one_after_confirmation(self):
        result = self.actions.execute({"action": "delete", "match": {"query": "zubar", "start": "2026-12-09T00:00", "end": "2026-12-09T23:59"}})
        self.assertEqual(self.google.deleted, [])  # deleting waits for the user's yes
        self.assertIn("Opravdu zrušit Zubař", result["generated text"])
        result["confirm"]()
        self.assertEqual([e["id"] for e in self.google.deleted], ["a"])

    def test_move_keeps_duration(self):
        result = self.actions.execute({"action": "update", "match": {"query": "Zubař"}, "changes": {"start": "2026-12-10T14:00"}})
        _, changes = self.google.updated[0]
        self.assertEqual((changes["start"], changes["end"]), (at(2026, 12, 10, 14), at(2026, 12, 10, 15)))
        self.assertIn("Upraveno", result["generated text"])

    def test_run_through_llm(self):
        llm = FakeLLM("```json\n{\"action\": \"create\", \"title\": \"Porada\", \"start\": \"2026-12-11T09:00\", \"end\": \"2026-12-11T10:00\"}\n```")
        self.actions.run("přidej poradu v pátek v 9", llm)
        self.assertEqual(self.google.created[0]["title"], "Porada")
        self.assertIn("Now is", llm.calls[0][0])


class GoogleCalendarTests(unittest.TestCase):
    def test_create_and_parse(self):
        api = Chain({"insert": {"id": "g1", "summary": "Porada", "start": {"dateTime": "2026-12-11T09:00:00+01:00"},
                                "end": {"dateTime": "2026-12-11T10:00:00+01:00"}, "location": "Kancl"}})
        cal = calendars.GoogleCalendar({}, TZ)
        with mock.patch.object(cal, "_api", return_value=api):
            event = cal.create({"title": "Porada", "start": at(2026, 12, 11, 9), "end": at(2026, 12, 11, 10), "location": "Kancl", "key": "k1"})
        body = api.named("insert")[0]["body"]
        self.assertEqual(body["start"], {"dateTime": "2026-12-11T09:00:00+01:00", "timeZone": "Europe/Prague"})
        self.assertEqual(body["extendedProperties"]["private"]["jarvisKey"], "k1")
        self.assertEqual((event["start"], event["location"]), (at(2026, 12, 11, 9), "Kancl"))

    def test_all_day_and_pages(self):
        api = Chain({"list": [{"items": [{"id": "1", "summary": "Svátek", "start": {"date": "2026-12-24"}, "end": {"date": "2026-12-25"}}], "nextPageToken": "p2"},
                              {"items": [{"id": "2", "status": "cancelled", "start": {"date": "2026-12-26"}, "end": {"date": "2026-12-27"}}]}]})
        cal = calendars.GoogleCalendar({}, TZ)
        with mock.patch.object(cal, "_api", return_value=api):
            events = cal.list(at(2026, 12, 20), at(2026, 12, 31))
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["all_day"])
        self.assertEqual(api.named("list")[1]["pageToken"], "p2")


class OutlookCalendarTests(unittest.TestCase):
    def test_list_converts_utc(self):
        page = {"value": [{"id": "o1", "subject": "Porada", "isAllDay": False,
                           "start": {"dateTime": "2026-12-11T08:00:00.0000000", "timeZone": "UTC"},
                           "end": {"dateTime": "2026-12-11T09:00:00.0000000", "timeZone": "UTC"},
                           "location": {"displayName": "Teams"}, "bodyPreview": ""},
                          {"id": "o2", "subject": "Dovolená", "isAllDay": True,
                           "start": {"dateTime": "2026-12-28T00:00:00.0000000", "timeZone": "UTC"},
                           "end": {"dateTime": "2026-12-30T00:00:00.0000000", "timeZone": "UTC"}}]}
        with mock.patch("apps.ms_auth.graph", return_value=page) as graph:
            cal = calendars.OutlookCalendar({}, TZ)
            events = cal.list(at(2026, 12, 1), at(2026, 12, 31), query="porada")
        self.assertEqual(graph.call_args.args[2], "/me/calendarView")
        self.assertEqual([e["id"] for e in events], ["o1"])
        self.assertEqual(events[0]["start"], at(2026, 12, 11, 9))
        with mock.patch("apps.ms_auth.graph", return_value=page):
            all_events = cal.list(at(2026, 12, 1), at(2026, 12, 31))
        self.assertEqual((all_events[1]["start"], all_events[1]["end"]), (at(2026, 12, 28), at(2026, 12, 30)))

    def test_create_body(self):
        created = {"id": "o3", "subject": "Call", "isAllDay": False,
                   "start": {"dateTime": "2026-07-01T08:00:00.0000000", "timeZone": "UTC"},
                   "end": {"dateTime": "2026-07-01T08:30:00.0000000", "timeZone": "UTC"}}
        with mock.patch("apps.ms_auth.graph", return_value=created) as graph:
            event = calendars.OutlookCalendar({}, TZ).create({"title": "Call", "start": at(2026, 7, 1, 10), "end": at(2026, 7, 1, 10, 30), "reminder_minutes": 5})
        body = graph.call_args.kwargs["json"]
        self.assertEqual(body["start"], {"dateTime": "2026-07-01T08:00:00", "timeZone": "UTC"})  # summer time: UTC+2
        self.assertEqual(body["reminderMinutesBeforeStart"], 5)
        self.assertEqual(event["start"], at(2026, 7, 1, 10))


class MailTests(unittest.TestCase):
    def test_gmail_attachments(self):
        import base64
        csv_data = base64.urlsafe_b64encode("Datum;Název\n9.12.2026;A\n".encode()).decode()
        api = Chain({"list": {"messages": [{"id": "m1"}, {"id": "m2"}]},
                     "get": [{"payload": {"headers": [{"name": "Subject", "value": "Plán"}, {"name": "From", "value": "Petr <p@x.cz>"},
                                                       {"name": "Date", "value": "Mon, 7 Dec 2026 10:00:00 +0100"}],
                                          "parts": [{"filename": "", "parts": [{"filename": "plan.csv", "body": {"attachmentId": "att"}}]},
                                                    {"filename": "foto.jpg", "body": {"attachmentId": "img"}}]}},
                             {"data": csv_data},
                             {"payload": {"headers": [], "parts": [{"filename": "x.pdf", "body": {"attachmentId": "p"}}]}}]})
        source = mail.GmailSource({})
        with mock.patch.object(source, "_api", return_value=api):
            found = source.find(sender="Petr", days=7, limit=5)
        query = api.named("list")[0]["q"]
        self.assertIn("filename:xlsx", query)
        self.assertIn('from:("Petr")', query)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["attachments"][0]["filename"], "plan.csv")
        self.assertTrue(found[0]["attachments"][0]["data"].startswith(b"Datum"))

    def test_outlook_filters_sender(self):
        import base64
        def graph(settings, method, path, **kwargs):
            if path == "/me/messages":
                return {"value": [{"id": "1", "subject": "Rozpis", "from": {"emailAddress": {"name": "Petr", "address": "p@x.cz"}}},
                                  {"id": "2", "subject": "Reklama", "from": {"emailAddress": {"name": "Shop", "address": "s@x.cz"}}}]}
            if path.endswith("/attachments"):
                return {"value": [{"id": "a", "name": "rozpis.xlsx", "@odata.type": "#microsoft.graph.fileAttachment"},
                                  {"id": "b", "name": "logo.png", "@odata.type": "#microsoft.graph.fileAttachment"}]}
            return {"contentBytes": base64.b64encode(b"xlsx").decode()}
        with mock.patch("apps.ms_auth.graph", side_effect=graph):
            found = mail.OutlookSource({}).find(sender="petr")
        self.assertEqual([m["id"] for m in found], ["1"])
        self.assertEqual(found[0]["attachments"], [{"filename": "rozpis.xlsx", "data": b"xlsx"}])


class MusicTests(unittest.TestCase):
    def test_quick(self):
        for text, action in {"další": "next", "Jarvisi, další písnička!": "next", "pauza": "pause", "pokračuj": "play",
                             "hlasitěji prosím": "volume_up", "ztlum": "volume_down", "předchozí skladba": "previous"}.items():
            self.assertEqual(music.quick_action(text), action, text)
        for text in ["pusť Queen", "další schůzka v kalendáři", "co hraje"]:
            self.assertIsNone(music.quick_action(text), text)

    def test_media_keys_without_spotify(self):
        m = music.Music({}, LOG)
        with mock.patch("apps.music.media_session", return_value=None), mock.patch("apps.music.press_media_key") as key:
            self.assertEqual(m.execute({"action": "next"}), "Další skladba.")
            key.assert_called_with("next", 1)
            m.execute({"action": "volume_up", "steps": 3})
            key.assert_called_with("volume_up", 6)
        with self.assertRaises(AppError):
            m.execute({"action": "queue", "query": "x"})

    def test_spotify_play_query(self):
        sp = mock.MagicMock()
        sp.devices.return_value = {"devices": [{"id": "pc", "name": "TOMAS-PC", "type": "Computer", "is_active": False, "volume_percent": 50}]}
        sp.search.return_value = {"artists": {"items": [{"name": "Queen", "uri": "spotify:artist:1"}]}}
        m = music.Music({"spotify": {"client_id": "abc"}}, LOG)
        m._client = sp
        answer = m.execute({"action": "play_query", "query": "Queen", "kind": "artist"})
        sp.start_playback.assert_called_with(device_id="pc", context_uri="spotify:artist:1")
        self.assertIn("Queen", answer)
        sp.search.assert_called_with(q="Queen", type="artist", limit=5)  # Spotify's limit is 10 since 2026

    def test_spotify_not_premium_falls_back(self):
        import spotipy
        sp = mock.MagicMock()
        sp.devices.return_value = {"devices": [{"id": "pc", "name": "PC", "type": "Computer", "is_active": True}]}
        sp.next_track.side_effect = spotipy.SpotifyException(403, -1, "Player command failed: Premium required")
        m = music.Music({"spotify": {"client_id": "abc"}}, LOG)
        m._client = sp
        with mock.patch("apps.music.media_session", return_value=None), mock.patch("apps.music.press_media_key") as key:
            m.execute({"action": "next"})
        key.assert_called_with("next", 1)


class ExcelTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.path = os.path.join(self.folder, "Výdaje.xlsx")
        with open(self.path, "wb") as f:
            f.write(xlsx_bytes([["Datum", "Položka", "Částka"], ["1.12.2026", "Nákup", 450]], "Prosinec"))
        self.excel = excel.Excel({"excel": {"folders": [self.folder]}}, microsoft_enabled=False)

    def test_find_read_write_append(self):
        result = self.excel.run("", FakeLLM({"action": "read", "file": "vydaje", "sheet": None}))
        self.assertIn("Nákup\t450", result["generated text"])
        result = self.excel.run("", FakeLLM({"action": "write", "file": "Výdaje", "cell": "c2", "value": 500}))
        self.assertIn("předtím: 450", result["generated text"])
        self.excel.run("", FakeLLM({"action": "append", "file": "Výdaje", "values": ["2026-12-05", "Benzín", 1200]}))
        ws = openpyxl.load_workbook(self.path).active
        self.assertEqual(ws["C2"].value, 500)
        self.assertEqual((ws["B3"].value, ws["C3"].value), ("Benzín", 1200))
        self.assertEqual(ws["A3"].value.date(), dt.date(2026, 12, 5))
        backups = os.listdir(os.path.join(self.folder, ".jarvis-backup"))
        self.assertEqual(len(backups), 2)
        result = self.excel.run("", FakeLLM({"action": "read", "file": "Výdaje", "range": "B1:C2"}))
        self.assertIn("Položka\tČástka", result["generated text"])

    def test_bad_cell_and_missing_file(self):
        with self.assertRaises(AppError):
            self.excel.run("", FakeLLM({"action": "write", "file": "Výdaje", "cell": "C0", "value": 1}))
        with self.assertRaises(AppError):
            self.excel.run("", FakeLLM({"action": "read", "file": "neexistuje", "location": "pc"}))

    def test_refuses_workbook_with_chart(self):
        from openpyxl.chart import BarChart, Reference
        book = openpyxl.load_workbook(self.path)
        chart = BarChart()
        chart.add_data(Reference(book.active, min_col=3, min_row=1, max_row=2))
        book.active.add_chart(chart, "E2")
        book.save(self.path)
        with self.assertRaises(AppError) as error:
            self.excel.run("", FakeLLM({"action": "write", "file": "Výdaje", "cell": "C2", "value": 1}))
        self.assertIn("OneDrive", str(error.exception))

    def test_onedrive_append_address(self):
        calls = []
        def graph(settings, method, path, **kwargs):
            calls.append((method, path, kwargs))
            if path.endswith("/worksheets"):
                return {"value": [{"name": "Prosinec"}]}
            if "usedRange" in path:
                return {"address": "Prosinec!A1:C2", "rowCount": 2, "rowIndex": 0, "values": [["a"], ["b"]]}
            return {}
        with mock.patch("apps.ms_auth.graph", side_effect=graph):
            od = excel.OneDriveExcel({})
            sheet, row, _ = od.append({"id": "F1"}, None, ["x", 1, 2])
        self.assertEqual(row, 3)
        self.assertEqual(calls[-1][0], "PATCH")
        self.assertIn("range(address='A3:C3')", calls[-1][1])


class GoogleWorkspaceTests(unittest.TestCase):
    def test_sheets_append(self):
        sheets_api = Chain({"get": {"sheets": [{"properties": {"title": "List 1"}}]}, "append": {"updates": {"updatedRange": "'List 1'!A5:C5"}}})
        drive_api = Chain({"list": {"files": [{"id": "S1", "name": "Rozpočet", "mimeType": google_workspace.SHEET}]}})
        gs = google_workspace.GoogleSheets({})
        with mock.patch.object(gs, "api", side_effect=lambda n, v: drive_api if n == "drive" else sheets_api):
            result = gs.run("", FakeLLM({"action": "append", "file": "rozpočet", "values": ["Nákup", 450]}))
        call = sheets_api.named("append")[0]
        self.assertEqual((call["spreadsheetId"], call["range"], call["body"]), ("S1", "'List 1'", {"values": [["Nákup", 450]]}))
        self.assertEqual(call["valueInputOption"], "USER_ENTERED")
        self.assertIn("A5:C5", result["generated text"])
        self.assertIn("mimeType = 'application/vnd.google-apps.spreadsheet'", drive_api.named("list")[0]["q"])

    def test_sheet_values_stay_as_given(self):
        sv = google_workspace.sheet_value
        self.assertEqual([sv("00123"), sv("1/2"), sv("7.12."), sv("Jan 2027"), sv("+420 777 123 456")],
                         ["'00123", "'1/2", "'7.12.", "'Jan 2027", "'+420 777 123 456"])
        self.assertEqual([sv("=SUM(A1:A3)"), sv("2026-12-05"), sv("450"), sv("12.5"), sv(7), sv("Nákup"), sv("Jan")],
                         ["=SUM(A1:A3)", "2026-12-05", 450, 12.5, 7, "Nákup", "Jan"])

    def test_sheets_write_reports_what_cell_shows(self):
        sheets_api = Chain({"get": [{"sheets": [{"properties": {"title": "A"}}]}, {"values": [["5"]]}],
                            "update": {"updatedData": {"values": [["00123"]]}}})
        drive_api = Chain({"list": {"files": [{"id": "S1", "name": "Kódy", "mimeType": google_workspace.SHEET}]}})
        gs = google_workspace.GoogleSheets({})
        with mock.patch.object(gs, "api", side_effect=lambda n, v: drive_api if n == "drive" else sheets_api):
            result = gs.run("", FakeLLM({"action": "write", "file": "Kódy", "cell": "b2", "value": "00123"}))
        self.assertEqual(sheets_api.named("update")[0]["body"], {"values": [["'00123"]]})
        self.assertIn("B2: 00123 (předtím: 5)", result["generated text"])

    def test_doc_requests_styles_and_utf16(self):
        reqs = google_workspace.doc_requests("# Pozvánka 🎉\nPřijď v sobotu.\n\n- jídlo\n- pití\nTěším se.", 1, new_doc=True)
        self.assertEqual(reqs[0]["insertText"], {"location": {"index": 1}, "text": "Pozvánka 🎉\nPřijď v sobotu.\njídlo\npití\nTěším se."})
        styles = [(r["updateParagraphStyle"]["range"]["startIndex"], r["updateParagraphStyle"]["range"]["endIndex"],
                   r["updateParagraphStyle"]["paragraphStyle"].get("namedStyleType")) for r in reqs if "updateParagraphStyle" in r
                  and "namedStyleType" in r["updateParagraphStyle"]["paragraphStyle"]]
        # "Pozvánka 🎉" is 11 UTF-16 units (the emoji counts 2) + newline = [1, 13)
        self.assertEqual(styles, [(1, 13, "HEADING_1"), (13, 29, "NORMAL_TEXT"), (29, 35, "NORMAL_TEXT"),
                                  (35, 40, "NORMAL_TEXT"), (40, 50, "NORMAL_TEXT")])
        bullets = [r["createParagraphBullets"]["range"] for r in reqs if "createParagraphBullets" in r]
        self.assertEqual(bullets, [{"startIndex": 29, "endIndex": 40}])
        spaced = [r["updateParagraphStyle"]["range"]["startIndex"] for r in reqs
                  if "spaceBelow" in r.get("updateParagraphStyle", {}).get("paragraphStyle", {})]
        self.assertEqual(spaced, [13, 35, 40])  # body paragraphs and the last list item, not the heading
        self.assertEqual(list(reqs[-1]), ["updateParagraphStyle"])  # spacing is set last

    def test_docs_create_and_append_guarded(self):
        docs_api = Chain({"create": {"documentId": "D1", "revisionId": "r1"},
                          "get": {"revisionId": "r7", "body": {"content": [{"endIndex": 1}, {"endIndex": 42}]}}})
        drive_api = Chain({"list": {"files": [{"id": "D1", "name": "Dopis", "mimeType": google_workspace.DOC, "webViewLink": "u"}]}})
        gd = google_workspace.GoogleDocs({})
        with mock.patch.object(gd, "api", side_effect=lambda n, v: drive_api if n == "drive" else docs_api):
            result = gd.run("", FakeLLM({"action": "create", "file": "Dopis", "content": "Dobrý den,\n\nděkuji."}))
            gd.run("", FakeLLM({"action": "append", "file": "Dopis", "content": "S pozdravem"}))
        create_batch, append_batch = docs_api.named("batchUpdate")
        self.assertEqual(create_batch["body"]["writeControl"], {"requiredRevisionId": "r1"})
        self.assertEqual(create_batch["body"]["requests"][0]["insertText"]["text"], "Dobrý den,\nděkuji.")
        self.assertEqual(append_batch["body"]["writeControl"], {"requiredRevisionId": "r7"})
        self.assertEqual(append_batch["body"]["requests"][0]["insertText"], {"location": {"index": 41}, "text": "\nS pozdravem"})
        self.assertIn("docs.google.com/document/d/D1", result["generated text"])

    def test_slides_create(self):
        slides_api = Chain({"create": {"presentationId": "P1", "revisionId": "r1", "slides": [{"pageElements": [
            {"objectId": "t", "shape": {"placeholder": {"type": "CENTERED_TITLE"}}},
            {"objectId": "s", "shape": {"placeholder": {"type": "SUBTITLE"}}}]}]}})
        gsl = google_workspace.GoogleSlides({})
        with mock.patch.object(gsl, "api", return_value=slides_api):
            gsl.run("", FakeLLM({"action": "create", "file": "Výlet", "subtitle": "", "slides": [
                {"title": "Program", "bullets": ["Sobota", "Neděle"]}, {"title": "Cena", "bullets": []},
                {"title": "Seznam", "bullets": [str(i) for i in range(8)]}]}))
        body = slides_api.named("batchUpdate")[0]["body"]
        self.assertEqual(body["writeControl"], {"requiredRevisionId": "r1"})
        requests = body["requests"]
        self.assertEqual(requests[1], {"deleteObject": {"objectId": "s"}})  # no empty subtitle box
        layouts = [r["createSlide"]["slideLayoutReference"]["predefinedLayout"] for r in requests if "createSlide" in r]
        self.assertEqual(layouts, ["TITLE_AND_BODY", "TITLE_ONLY", "TITLE_AND_BODY", "TITLE_AND_BODY"])
        texts = [r["insertText"]["text"] for r in requests if "insertText" in r]
        self.assertIn("Sobota\nNeděle", texts)
        self.assertIn("Seznam (pokračování)", texts)  # 8 bullets: 6 + 2 on the next slide
        self.assertIn("6\n7", texts)
        first = next(r["createSlide"] for r in requests if "createSlide" in r)
        title_id = first["placeholderIdMappings"][0]["objectId"]
        self.assertEqual(requests[requests.index({"createSlide": first}) + 1]["insertText"]["objectId"], title_id)


class MicrosoftTests(unittest.TestCase):
    def graph(self, responses):
        calls = []
        def fake(settings, method, path, **kwargs):
            calls.append((method, path, kwargs))
            for (m, prefix), value in responses.items():
                if m == method and path.startswith(prefix):
                    return value
            return {}
        return calls, fake

    def test_todo_add_and_complete(self):
        from apps import m365
        lists = {"value": [{"id": "L1", "displayName": "Úkoly", "wellknownListName": "defaultList"}, {"id": "L2", "displayName": "Nákup"}]}
        tasks = {"value": [{"id": "t1", "title": "Koupit mléko"}, {"id": "t2", "title": "Koupit chleba"}]}
        calls, fake = self.graph({("GET", "/me/todo/lists/L2/tasks"): tasks, ("GET", "/me/todo/lists"): lists})
        with mock.patch("apps.m365.graph", side_effect=fake):
            todo = m365.ToDo({}, TZ)
            todo.run("", FakeLLM({"action": "add", "title": "Zavolat mámě", "due": "2026-12-10", "list": None}))
            self.assertEqual(calls[-1][1], "/me/todo/lists/L1/tasks")
            self.assertEqual(calls[-1][2]["json"]["dueDateTime"]["dateTime"], "2026-12-10T00:00:00")
            result = todo.run("", FakeLLM({"action": "complete", "title": "koupit", "list": "nákup"}))
            self.assertTrue(result.get("needs clarification"))
            todo.run("", FakeLLM({"action": "complete", "title": "mléko", "list": "nákup"}))
            self.assertEqual(calls[-1][:2], ("PATCH", "/me/todo/lists/L2/tasks/t1"))

    def test_onedrive_search_prefers_name_match(self):
        from apps import m365
        items = {"value": [{"name": "Jiný.docx", "file": {}, "lastModifiedDateTime": "2026-12-06"},
                           {"name": "Faktura 2026.pdf", "file": {}, "lastModifiedDateTime": "2026-11-01", "webUrl": "u"}]}
        calls, fake = self.graph({("GET", "/me/drive/root/search"): items})
        with mock.patch("apps.m365.graph", side_effect=fake):
            found = m365.OneDrive({}, LOG).search("faktura")
        self.assertEqual(found[0]["name"], "Faktura 2026.pdf")

    def test_outlook_mail_reader(self):
        page = {"value": [{"subject": "Faktura", "from": {"emailAddress": {"name": "Shop", "address": "s@x.cz"}},
                           "receivedDateTime": "2026-12-07T08:00:00Z", "bodyPreview": "Dobrý den", "isRead": False}]}
        with mock.patch("apps.ms_auth.graph", return_value=page) as graph:
            reader = mail.MailReader({"microsoft": mail.OutlookSource({})})
            result = reader.run("", FakeLLM({"mail": None, "unread_only": True, "days": 2}))
        self.assertIn("isRead eq false", graph.call_args.kwargs["params"]["$filter"])
        self.assertTrue(graph.call_args.kwargs["params"]["$filter"].startswith("receivedDateTime"))
        self.assertIn("[nepřečtený] Shop", result["generated text"])


class LauncherTests(unittest.TestCase):
    def test_resolve(self):
        from apps import windows_apps
        launcher = windows_apps.Launcher({"launcher": {"aliases": {"Hra": r"C:\\Games\\hra.exe"}}})
        self.assertEqual(launcher.resolve("hra"), r"C:\\Games\\hra.exe")
        self.assertEqual(launcher.resolve("Kalkulačka"), "calc")
        self.assertEqual(launcher.resolve("spotify"), "spotify:")
        with self.assertRaises(AppError):
            launcher.resolve("neexistující appka xyz")


class OfficeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.settings = {"office": {"save_folder": self.folder, "folders": [self.folder]}}

    def test_word_create_read_append_on_pc(self):
        from apps import office_docs
        import docx
        word = office_docs.Word(self.settings)
        result = word.run("", FakeLLM({"action": "create", "file": "Pozvánka", "location": None,
                                       "content": "# Oslava\nPřijď v sobotu.\n- jídlo\n- pití"}))
        path = os.path.join(self.folder, "Pozvánka.docx")
        self.assertIn(path, result["generated text"])
        styles = [(p.style.name, p.text) for p in docx.Document(path).paragraphs]
        self.assertEqual(styles, [("Heading 1", "Oslava"), ("Normal", "Přijď v sobotu."), ("List Bullet", "jídlo"), ("List Bullet", "pití")])
        word.run("", FakeLLM({"action": "create", "file": "Pozvánka", "content": "x"}))
        self.assertTrue(os.path.exists(os.path.join(self.folder, "Pozvánka (1).docx")))  # never overwrites
        word.run("", FakeLLM({"action": "append", "file": "pozvánka", "content": "S pozdravem"}))
        read = word.run("", FakeLLM({"action": "read", "file": "Pozvánka"}))
        self.assertIn("S pozdravem", read["generated text"])
        self.assertEqual(len(os.listdir(os.path.join(self.folder, ".jarvis-backup"))), 1)

    def test_powerpoint_create_and_read(self):
        from apps import office_docs
        import pptx
        ppt = office_docs.PowerPoint(self.settings)
        result = ppt.run("", FakeLLM({"action": "create", "file": "Výlet", "subtitle": "", "slides": [
            {"title": "Program", "bullets": ["Sobota", "Neděle"]}, {"title": "Cena", "bullets": []},
            {"title": "Seznam", "bullets": [str(i) for i in range(8)]}]}))
        self.assertIn("5", result["generated text"])  # title + 4 slides (8 bullets -> 6 + 2)
        deck = pptx.Presentation(os.path.join(self.folder, "Výlet.pptx"))
        self.assertEqual(len(deck.slides[0].placeholders), 1)  # no empty subtitle box
        self.assertEqual(deck.slides[2].slide_layout.name, "Title Only")
        self.assertEqual(deck.slides[4].shapes.title.text, "Seznam (pokračování)")
        read = ppt.run("", FakeLLM({"action": "read", "file": "výlet"}))
        self.assertIn("2. Program | Sobota / Neděle", read["generated text"])

    def test_onedrive_new_file_and_guarded_replace(self):
        from apps import office_docs
        files = office_docs.OfficeFiles({"microsoft": {"client_id": "x"}})
        with mock.patch("apps.ms_auth.graph", return_value={"name": "A.docx", "webUrl": "https://x/A"}) as graph:
            where, link = files.save_new(files.where(None), "A.docx", b"data")
        self.assertEqual(graph.call_args.args[2], "/me/drive/root:/Jarvis/A.docx:/content")
        self.assertEqual(graph.call_args.kwargs["params"], {"@microsoft.graph.conflictBehavior": "rename"})
        self.assertEqual(link, "https://x/A")
        conflict = mock.Mock(status_code=412)
        with mock.patch("apps.ms_auth.access_token", return_value="t"), mock.patch("apps.office_docs.requests.put", return_value=conflict) as put:
            with self.assertRaises(AppError):
                files.replace("onedrive", {"id": "I1"}, b"new", '"etag-1"')
        self.assertEqual(put.call_args.kwargs["headers"]["If-Match"], '"etag-1"')


class EnglishTests(unittest.TestCase):
    """language: en -> everything the apps say is English; commands work in both languages."""
    def setUp(self):
        apps.common.set_language("en")

    def tearDown(self):
        apps.common.set_language("cs")

    def test_calendar_in_english(self):
        google = FakeCalendar("google", TZ)
        actions = calendar_actions.CalendarActions({"calendar": {}}, {"google": google}, TZ)
        result = actions.execute({"action": "create", "title": "Dentist", "start": "2026-12-11T08:15", "end": None})
        self.assertEqual(result["generated text"], "Added to the calendar (Fake google): Dentist, Friday 2026-12-11 08:15–09:15.")
        result = actions.execute({"action": "list", "start": "2026-12-12T00:00", "end": "2026-12-12T23:59"})
        self.assertTrue(result["generated text"].startswith("Nothing in the calendar"))
        self.assertEqual(calendars.GoogleCalendar({}, TZ).label, "Google Calendar")

    def test_email_report_in_english(self):
        data = xlsx_bytes([["Date", "Start", "Title"], ["12/9/2026", "10:00", "Meeting"], ["nope", "10:00", "Bad"]])
        flow = email_calendar.EmailToCalendar({}, {"google": FakeCalendar("google", TZ)}, StateStore(os.path.join(tempfile.mkdtemp(), "s.json")), TZ, LOG)
        report = flow.process_message({"id": "m", "subject": "Plan", "from": "Ann", "attachments": [{"filename": "p.xlsx", "data": data}]},
                                      flow.calendars["google"], None)
        self.assertIn('E-mail "Plan" from Ann:', report["text"])
        self.assertIn("Created in the calendar", report["text"])
        self.assertIn('row 3: unreadable date "nope"', report["text"])
        self.assertIn("Wednesday 2026-12-09 10:00", report["text"])  # 12/9 is US month/day in English

    def test_slash_dates_decided_by_values(self):
        self.assertFalse(table_events.slash_dates_month_first(["3/4/2027", "13/4/2027"]))  # 13 can only be a day
        self.assertTrue(table_events.slash_dates_month_first(["3/4/2027", "4/13/2027"]))
        apps.common.set_language("cs")
        self.assertFalse(table_events.slash_dates_month_first(["3/4/2027"]))
        self.assertEqual(table_events.parse_day("3/4/2027", TODAY, True), dt.date(2027, 3, 4))
        self.assertEqual(table_events.parse_day("3.4.2027", TODAY, True), dt.date(2027, 4, 3))  # dots stay day-first

    def test_music_in_english(self):
        for text, action in {"next song": "next", "skip this song": "next", "pause it": "pause", "turn it up": "volume_up",
                             "Jarvis, play please": "play", "go back": "previous"}.items():
            self.assertEqual(music.quick_action(text), action, text)
        m = music.Music({}, LOG)
        with mock.patch("apps.music.media_session", return_value=None), mock.patch("apps.music.press_media_key"):
            self.assertEqual(m.execute({"action": "next"}), "Next track.")

    def test_errors_in_english(self):
        hub = apps.AppHub({"data_dir": tempfile.mkdtemp(), "language": "en"}, LOG)
        self.assertEqual(hub.run("onedrive", "x", None)["error"], "The app onedrive is not enabled (apps.tasks in the config).")
        with self.assertRaises(AppError) as error:
            excel.Excel({"excel": {"folders": [tempfile.mkdtemp()]}}, False).run("", FakeLLM({"action": "read", "file": "x", "location": "pc"}))
        self.assertIn("I couldn't find", str(error.exception))


class HubTests(unittest.TestCase):
    def test_tasks_and_errors(self):
        hub = apps.AppHub({"data_dir": tempfile.mkdtemp()}, LOG)
        self.assertNotIn("onedrive", hub.tasks)  # no Microsoft client id
        self.assertIn("google-docs", hub.tasks)
        self.assertIn('"calendar"', hub.planner_note())
        self.assertEqual(hub.run("onedrive", "x", None)["error"][:9], "Aplikace ")
        with mock.patch("apps.google_auth.service", side_effect=AppError("Google účet není připojený.")):
            result = hub.run("calendar", "co mám zítra", FakeLLM({"action": "list", "start": "2026-12-08T00:00", "end": "2026-12-08T23:59"}))
        self.assertEqual(result, {"error": "Google účet není připojený."})
        result = hub.run("calendar", "x", FakeLLM("nevím", "pořád nevím"))
        self.assertIn("JSON", result["error"])

    def test_confirmation_flow(self):
        hub = apps.AppHub({"data_dir": tempfile.mkdtemp()}, LOG)
        google = FakeCalendar("google", TZ, [{"id": "a", "provider": "google", "title": "Zubař", "start": at(2026, 12, 9, 8),
                                              "end": at(2026, 12, 9, 9), "all_day": False, "location": "", "description": ""}])
        hub._parts["calendars"] = {"google": google}
        command = {"action": "delete", "match": {"query": "zubař", "start": "2026-12-09T00:00", "end": "2026-12-09T23:59"}}
        result = hub.run("calendar", "zruš zubaře", FakeLLM(command))
        self.assertNotIn("confirm", result)
        self.assertIsNone(hub.answer_pending("co mám zítra?"))  # something else: the deletion is dropped
        self.assertIsNone(hub.answer_pending("ano"))
        self.assertEqual(google.deleted, [])
        hub.run("calendar", "zruš zubaře", FakeLLM(command))
        self.assertEqual(hub.answer_pending("ne")["generated text"], "Dobře, nic jsem nezměnil.")
        hub.run("calendar", "zruš zubaře", FakeLLM(command))
        self.assertIn("Zrušeno: Zubař", hub.answer_pending("Ano")["generated text"])
        self.assertEqual([e["id"] for e in google.deleted], ["a"])

    def test_assistant_name(self):
        apps.AppHub({"data_dir": tempfile.mkdtemp(), "assistant_name": "Friday"}, LOG)
        try:
            self.assertEqual(music.quick_action("Friday, další"), "next")
            self.assertIsNone(music.quick_action("Jarvisi, další"))
        finally:
            apps.common.set_assistant_name("Jarvis")

    def test_quick_music(self):
        hub = apps.AppHub({"data_dir": tempfile.mkdtemp()}, LOG)
        with mock.patch("apps.music.media_session", return_value=None), mock.patch("apps.music.press_media_key"):
            self.assertEqual(hub.quick("další")["generated text"], "Další skladba.")
        self.assertIsNone(hub.quick("pusť mi prosím něco od Queen"))

    def test_extract_json(self):
        self.assertEqual(extract_json('Tady: {"a": 1} hotovo'), {"a": 1})
        self.assertEqual(extract_json("```json\n[1, 2]\n```"), [1, 2])


if __name__ == "__main__":
    unittest.main()
