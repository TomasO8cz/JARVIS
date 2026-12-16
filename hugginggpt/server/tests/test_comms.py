"""Tests of how Jarvis writes to and calls the iPhone, with fake Telegram, ntfy, Twilio, speech,
calendar and e-mail: nothing is sent anywhere. Run from hugginggpt/server:
    python -m pytest tests/test_comms.py -q"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from apps.common import StateStore, set_language
from fakes import LOG
from comms import Comms, PhoneFanout, commands
from comms.calls import Calls, CallSessions, LiveSettings, TwilioCaller
from comms.proactive import Proactive
from comms.speech import speakable
from comms.telegram import TelegramBot, TelegramPhone
from modes.manager import ModeManager

TZ = ZoneInfo("Europe/Prague")


def at(y, m, d, h=0, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=TZ)


class Clock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


class Response:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.text = data, status, json.dumps(data)
        self.content = b"OGGDATA"

    def json(self):
        return self.data

    def raise_for_status(self):
        pass


class FakeHttp:
    """Answers the Telegram Bot API and records every call."""

    def __init__(self, updates=None):
        self.sent = []
        self.updates = list(updates or [])

    def post(self, url, json=None, data=None, files=None, timeout=None):
        method = url.rsplit("/", 1)[1]
        params = dict(json or data or {})
        self.sent.append((method, params, sorted(files or {})))
        if method == "getMe":
            return Response({"ok": True, "result": {"username": "tomas_jarvis_bot"}})
        if method == "getUpdates":
            result, self.updates = self.updates, []
            return Response({"ok": True, "result": result})
        if method == "getFile":
            return Response({"ok": True, "result": {"file_path": "voice/file_1.oga"}})
        return Response({"ok": True, "result": {"message_id": len(self.sent)}})

    def get(self, url, timeout=None):
        return Response({})

    def methods(self):
        return [m for m, _, _ in self.sent]

    def texts(self):
        return [p.get("text") for m, p, _ in self.sent if m == "sendMessage"]


class FakeNtfy:
    configured = True
    topic = "jarvis-test"
    server = "https://ntfy.sh"

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, title, text, priority="default", tags=None, click=None, actions=None):
        if self.fail:
            raise RuntimeError("offline")
        self.sent.append({"title": title, "text": text, "priority": priority, "click": click, "actions": actions})

    def subscribe_url(self):
        return "https://ntfy.sh/jarvis-test"


class FakeSpeech:
    out_dir = tempfile.mkdtemp()

    def __init__(self, heard="jaké je počasí"):
        self.heard, self.spoken = heard, []

    def transcribe(self, path):
        return self.heard

    def cleanup(self):
        pass

    def synthesize(self, text, fmt="mp3"):
        self.spoken.append((text, fmt))
        path = os.path.join(self.out_dir, f"{'a' * 24}{len(self.spoken)}.{fmt}")
        with open(path, "wb") as f:
            f.write(b"x")
        return path


class FakeSystem:
    is_windows = True

    def processes(self):
        return []

    def foreground_process(self):
        return None

    def toast(self, title, text):
        self.toasts = getattr(self, "toasts", []) + [(title, text)]


def bot(tmp, owner=True, http=None):
    b = TelegramBot({"token": "123:ABC"}, LOG, f"{tmp}/telegram.json", session=http or FakeHttp())
    if owner:
        b.state["chat_id"] = 42
    return b


def message(text=None, chat=42, voice=False):
    m = {"chat": {"id": chat, "type": "private"}, "message_id": 1}
    if text is not None:
        m["text"] = text
    if voice:
        m["voice"] = {"file_id": "F1"}
    return m


class CommandTests(unittest.TestCase):
    now = at(2026, 12, 7, 20, 0)

    def test_call_now(self):
        self.assertEqual(commands.parse("Zavolej mi", self.now), {"action": "call_now"})
        self.assertEqual(commands.parse("zavolej mi, potřebuju poradit", self.now)["action"], "call_now")

    def test_call_at_time_in_the_evening_means_tomorrow(self):
        c = commands.parse("zavolej mi v 6:45 ať vstanu", self.now)
        self.assertEqual(c["kind"], "call")
        self.assertEqual(c["at"], at(2026, 12, 8, 6, 45))
        self.assertEqual(c["text"], "vstanu")

    def test_tomorrow_and_relative(self):
        self.assertEqual(commands.parse("připomeň mi zítra v 7 koupit mléko", self.now)["at"], at(2026, 12, 8, 7, 0))
        c = commands.parse("připomeň mi za 20 minut vyndat prádlo", self.now)
        self.assertEqual((c["at"], c["text"], c["kind"]), (at(2026, 12, 7, 20, 20), "vyndat prádlo", "message"))
        self.assertEqual(commands.parse("napiš mi za hodinu ať jdu spát", self.now)["at"], at(2026, 12, 7, 21, 0))
        self.assertEqual(commands.parse("připomeň mi za půl hodiny čaj", self.now)["at"], at(2026, 12, 7, 20, 30))
        self.assertEqual(commands.parse("remind me in 5 minutes to stretch", self.now)["text"], "stretch")

    def test_not_commands(self):
        for text in ("jaké je počasí", "připomeň mi", "připomeň mi něco", "zavolejte záchranku"):
            self.assertIsNone(commands.parse(text, self.now), text)
        self.assertEqual(commands.parse("zavolej mi v 25:00", self.now)["action"], "call_now")  # no valid time

    def test_briefing_and_lists(self):
        self.assertEqual(commands.parse("Ranní přehled", self.now), {"action": "briefing"})
        self.assertEqual(commands.parse("připomínky", self.now), {"action": "list"})
        self.assertEqual(commands.parse("zruš připomínky", self.now), {"action": "clear"})


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_only_the_owner_is_served(self):
        b = bot(self.tmp)
        self.assertTrue(b.accept(message("ahoj")))
        self.assertFalse(b.accept(message("ahoj", chat=99)))
        group = message("ahoj")
        group["chat"]["type"] = "group"
        self.assertFalse(b.accept(group))

    def test_pairing_with_the_one_time_code(self):
        b = bot(self.tmp, owner=False)
        code = b.new_pairing_code()
        self.assertFalse(b.accept(message("/start 000000" if code != "000000" else "/start 111111", chat=7)))
        self.assertFalse(b.accept(message("ahoj", chat=7)))
        self.assertEqual(b.accept(message(f"/start {code}", chat=7)), "paired")
        self.assertEqual(b.owner, 7)
        self.assertFalse(b.accept(message(f"/start {code}", chat=8)))  # the code works once
        again = TelegramBot({"token": "123:ABC"}, LOG, f"{self.tmp}/telegram.json", session=FakeHttp())
        self.assertEqual(again.owner, 7)  # saved

    def test_expired_code(self):
        b = bot(self.tmp, owner=False)
        code = b.new_pairing_code()
        b.state["pairing"]["until"] = 0
        self.assertFalse(b.accept(message(f"/start {code}", chat=7)))

    def test_send_text_with_button_and_voice(self):
        http = FakeHttp()
        b = bot(self.tmp, http=http)
        b.send_text("Ahoj", button=("📞 Přijmout", "https://x/call#s=1"), silent=True)
        method, params, _ = http.sent[-1]
        self.assertEqual((method, params["chat_id"], params["disable_notification"]), ("sendMessage", 42, True))
        self.assertEqual(params["reply_markup"]["inline_keyboard"][0][0]["url"], "https://x/call#s=1")
        path = os.path.join(self.tmp, "v.ogg")
        open(path, "wb").write(b"x")
        b.send_voice(path)
        self.assertEqual(http.sent[-1][0], "sendVoice")
        mp3 = os.path.join(self.tmp, "v.mp3")
        open(mp3, "wb").write(b"x")
        b.send_voice(mp3)
        self.assertEqual(http.sent[-1][0], "sendAudio")

    def test_updates_advance_the_offset(self):
        http = FakeHttp([{"update_id": 5, "message": message("a")}, {"update_id": 6, "message": message("b")}])
        b = bot(self.tmp, http=http)
        self.assertEqual(len(b.updates(wait=0)), 2)
        self.assertEqual(b.state["offset"], 7)

    def test_phone_channel(self):
        http = FakeHttp()
        phone = TelegramPhone(bot(self.tmp, http=http))
        phone.send("Jarvis: Připomínka", "Matika za 15 min", "urgent", click="https://x", actions=[{"label": "Přijmout"}])
        params = http.sent[-1][1]
        self.assertTrue(params["text"].startswith("🚨 Jarvis: Připomínka"))
        self.assertEqual(params["reply_markup"]["inline_keyboard"][0][0]["text"], "Přijmout")
        self.assertFalse(TelegramPhone(bot(self.tmp, owner=False)).configured)


class FanoutTests(unittest.TestCase):
    def test_sends_to_every_channel_and_survives_one_failing(self):
        a, b = FakeNtfy(fail=True), FakeNtfy()
        fan = PhoneFanout(a, b, ["telegram", "ntfy"])
        fan.send("t", "x")
        self.assertEqual(len(b.sent), 1)
        self.assertEqual(fan.topic, "jarvis-test")  # ntfy's attributes pass through
        with self.assertRaises(RuntimeError):
            PhoneFanout(FakeNtfy(fail=True), None, ["telegram", "ntfy"]).send("t", "x")


class CallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.state = StateStore(f"{self.tmp}/state.json")
        self.now = Clock(at(2026, 12, 7, 10, 0))
        self.notes = []
        self.mode = "normal"
        self.ntfy = FakeNtfy()
        self.http = FakeHttp()
        self.bot = bot(self.tmp, http=self.http)
        self.speech = FakeSpeech()

    def calls(self, settings=None, twilio=None):
        return Calls({"public_url": "https://pc.ts.net:8443", **(settings or {})}, LOG, "Jarvis", self.now, self.state,
                     lambda *a: self.notes.append(a) or "phone", lambda: self.mode, phone=self.ntfy,
                     telegram=self.bot, speech=self.speech, twilio=twilio)

    def test_rings_in_normal_mode(self):
        result = self.calls().ring("Za 15 minut máš zkoušku.", "Připomínka")
        self.assertTrue(result["called"])
        self.assertEqual(result["via"], ["ntfy", "telegram"])
        push = self.ntfy.sent[0]
        self.assertTrue(push["click"].startswith("https://pc.ts.net:8443/call#s="))
        self.assertEqual(push["priority"], "high")
        self.assertIn("📞 Jarvis volá", push["title"])
        self.assertIn("sendVoice", self.http.methods())
        self.assertEqual(self.speech.spoken[0], ("Za 15 minut máš zkoušku.", "ogg"))

    def test_school_writes_unless_urgent(self):
        self.mode = "school"
        result = self.calls().ring("Něco", "Info")
        self.assertFalse(result["called"])
        self.assertEqual(self.notes[0][0], "reminder")
        self.assertEqual(self.ntfy.sent, [])
        self.assertTrue(self.calls().ring("Hoří!", "Urgentní", urgent=True)["called"])
        self.assertEqual(self.ntfy.sent[-1]["priority"], "urgent")

    def test_asked_for_calls_ignore_the_mode(self):
        self.mode = "night"
        self.assertTrue(self.calls().ring("Vstávej", "Budík", force=True)["called"])

    def test_policy_from_config(self):
        c = self.calls({"policy": {"school": "never", "normal": "urgent_only"}})
        self.assertFalse(c.allowed(True, "school"))
        self.assertFalse(c.allowed(False, "normal"))
        self.assertTrue(c.allowed(True, "normal"))
        self.assertFalse(c.allowed(True, "unknown") and c.allowed(False, "unknown"))

    def test_nothing_reached_the_phone(self):
        self.ntfy.fail = True
        self.bot.state.pop("chat_id")
        result = self.calls().ring("x", "y")
        self.assertFalse(result["called"])
        self.assertEqual(len(self.notes), 1)

    def test_twilio_is_off_by_default_and_never_called(self):
        twilio = TwilioCaller({}, LOG, self.state, self.now, session=self)
        self.posts = []
        self.calls(twilio=twilio).ring("x", "y", urgent=True)
        self.assertEqual(self.posts, [])
        with self.assertRaises(RuntimeError):
            twilio.call("x")

    def post(self, url, data=None, auth=None, timeout=None):  # fake requests for Twilio
        self.posts.append((url, data, auth))
        return Response({"sid": "CA1"}, 201)

    def test_twilio_when_enabled_urgent_only_and_daily_limit(self):
        self.posts = []
        cfg = {"enabled": True, "account_sid": "AC1", "auth_token": "t", "from_number": "+1555", "to_number": "+420777",
               "max_calls_per_day": 2}
        twilio = TwilioCaller(cfg, LOG, self.state, self.now, session=self)
        c = self.calls(twilio=twilio)
        c.ring("běžná věc", "Info")
        self.assertEqual(self.posts, [])  # only_urgent by default
        self.assertEqual(c.ring("Hoří <dům> & les", "Urgent", urgent=True)["via"], ["ntfy", "telegram", "phone"])
        url, data, auth = self.posts[0]
        self.assertIn("/Accounts/AC1/Calls.json", url)
        self.assertEqual((data["To"], data["From"], auth), ("+420777", "+1555", ("AC1", "t")))
        self.assertIn('language="cs-CZ"', data["Twiml"])
        self.assertIn("Hoří &lt;dům&gt; &amp; les", data["Twiml"])
        c.ring("x", "y", urgent=True)
        result = c.ring("x", "y", urgent=True)
        self.assertEqual(len(self.posts), 2)  # the third is over the daily limit
        self.assertNotIn("phone", result["via"])
        self.now.value += dt.timedelta(days=1)
        self.assertEqual(twilio.calls_today(), 0)

    def get(self, url, auth=None, timeout=None):  # fake requests for the Twilio credential check
        self.gets.append((url, auth))
        return self.account

    def test_settings_follow_the_config_file(self):
        import yaml
        path = f"{self.tmp}/config.yaml"
        cfg = {"comms": {"calls": {"phone": {"enabled": False, "account_sid": "AC1"}}}}
        yaml.safe_dump(cfg, open(path, "w"))
        twilio = TwilioCaller(LiveSettings({}, path), LOG, self.state, self.now)
        self.assertFalse(twilio.enabled)
        self.assertEqual(twilio.missing(), ["auth_token", "from_number", "to_number"])
        cfg["comms"]["calls"]["phone"].update(enabled=True, auth_token="t", from_number="+1", to_number="+420")
        yaml.safe_dump(cfg, open(path, "w"))
        os.utime(path, (1, 1))  # a different mtime, as when Jarvis Hub saves
        self.assertTrue(twilio.enabled)
        self.assertEqual(twilio.missing(), [])
        open(path, "w").write("comms: [broken")  # half-written file: keep the last good settings
        os.utime(path, (2, 2))
        self.assertTrue(twilio.enabled)
        status = twilio.status()
        self.assertNotIn("auth_token", json.dumps(status))
        self.assertEqual((status["max_calls_per_day"], status["price"]["number_usd_month"]), (3, 1.15))

    def test_auth_token_from_the_environment(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "envtok"}):
            self.assertEqual(TwilioCaller({"account_sid": "AC1"}, LOG, self.state, self.now).s["auth_token"], "envtok")

    def test_test_call_works_while_switched_off_but_keeps_the_limit(self):
        self.posts = []
        cfg = {"enabled": False, "account_sid": "AC1", "auth_token": "t", "from_number": "+1555", "to_number": "+420777",
               "max_calls_per_day": 1}
        twilio = TwilioCaller(cfg, LOG, self.state, self.now, session=self)
        self.calls(twilio=twilio).ring("x", "y", urgent=True)
        self.assertEqual(self.posts, [])  # the switch is off: alerts never ring the real phone
        self.assertEqual(twilio.test_call(), {"ok": True, "sid": "CA1"})
        self.assertIn("zkušební telefonát", self.posts[0][1]["Twiml"])
        self.assertTrue(self.state.get("calls", "twilio_last")["test"])
        second = twilio.test_call()
        self.assertFalse(second["ok"])
        self.assertIn("max_calls_per_day", second["error"])
        self.assertFalse(TwilioCaller({}, LOG, self.state, self.now).test_call()["ok"])

    def test_credential_check_is_free(self):
        self.posts, self.gets = [], []
        twilio = TwilioCaller({"account_sid": "AC1", "auth_token": "t", "from_number": "+1", "to_number": "+420"},
                              LOG, self.state, self.now, session=self)
        self.account = Response({"status": "active", "type": "Trial"})
        self.assertEqual(twilio.check(), {"ok": True, "account_status": "active", "trial": True})
        self.account = Response({"message": "Authenticate"}, 401)
        self.assertIn("wrong Account SID", twilio.check()["error"])
        self.assertEqual(self.posts, [])
        self.assertFalse(TwilioCaller({}, LOG, self.state, self.now).check()["ok"])

    def test_sessions_expire(self):
        clock = Clock(1000.0)
        s = CallSessions(unopened_seconds=60, idle_seconds=120, clock=clock)
        token = s.create("ahoj")
        clock.value += 59
        self.assertIsNotNone(s.get(token))  # opened: now the idle limit counts
        clock.value += 119
        self.assertIsNotNone(s.get(token))
        clock.value += 121
        self.assertIsNone(s.get(token))
        other = s.create()
        clock.value += 61
        self.assertIsNone(s.get(other))


class ProactiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.state = StateStore(f"{self.tmp}/state.json")
        self.now = Clock(at(2026, 12, 7, 6, 59))
        self.notes, self.rings, self.spoken = [], [], []
        self.events = []
        self.mail = {"google": self}
        self.inbox = []
        self.probe = {"disks": [], "ram_percent": 40, "gpu_temp": 50}
        self.paused = False

    def recent(self, **kwargs):
        return list(self.inbox)

    def notify(self, *a):
        self.notes.append(a)
        return "phone"

    def p(self, settings=None, ring=True):
        return Proactive(settings or {}, LOG, "Jarvis", TZ, self.now, self.state, self.notify,
                         ring=(lambda *a: self.rings.append(a) or {"called": True}) if ring else None,
                         calendar_source=lambda s, e: [x for x in self.events if x["start"] < e and x["end"] > s],
                         mail_sources=lambda: self.mail, pc_probe=lambda: self.probe,
                         weather=lambda: {"code": 61, "min": 1.4, "max": 6.6, "rain": 70},
                         paused=lambda: self.paused, mode=lambda: "school", speak=self.spoken.append, owner="Tomáši")

    def event(self, title, h, mi, minutes=45, **extra):
        start = at(2026, 12, 7, h, mi)
        return {"id": title, "provider": "google", "title": title, "start": start,
                "end": start + dt.timedelta(minutes=minutes), "all_day": False, **extra}

    def test_briefing_once_at_its_time(self):
        self.events = [self.event("Matika", 8, 0, location="U12"), self.event("Fyzika", 9, 0)]
        self.inbox = [{"from": "a", "subject": "s", "date": "d"}]
        p = self.p()
        p.tick()
        self.assertEqual([n for n in self.notes if n[0] == "briefing"], [])
        self.now.value = at(2026, 12, 7, 7, 0)
        p.tick()
        briefing = [n for n in self.notes if n[0] == "briefing"]
        self.assertEqual(len(briefing), 1)
        text = briefing[0][2]
        self.assertIn("Dobré ráno, Tomáši. Dnes je pondělí 7. prosince.", text)
        self.assertIn("slabý déšť, 1 až 7 °C, déšť 70 %", text)
        self.assertIn("V kalendáři (2): 08:00 Matika; 09:00 Fyzika.", text)
        self.assertIn("Nepřečtené e-maily za poslední den: 1.", text)
        self.assertIn("Režim: školní.", text)
        self.assertEqual(self.spoken, [text])  # also as a voice message
        self.now.value = at(2026, 12, 7, 7, 30)
        p.tick()
        self.assertEqual(len([n for n in self.notes if n[0] == "briefing"]), 1)

    def test_no_briefing_at_noon_after_a_late_start(self):
        self.now.value = at(2026, 12, 7, 12, 0)
        self.p().tick()
        self.assertEqual([n for n in self.notes if n[0] == "briefing"], [])

    def test_weekend_time_and_off(self):
        self.now.value = at(2026, 12, 12, 8, 0)  # Saturday
        self.p({"briefing": {"weekend_time": "09:00"}}).tick()
        self.assertEqual([n for n in self.notes if n[0] == "briefing"], [])
        self.now.value = at(2026, 12, 12, 9, 1)
        self.p({"briefing": {"weekend_time": "off"}}).tick()
        self.assertEqual([n for n in self.notes if n[0] == "briefing"], [])
        self.p({"briefing": {"weekend_time": "09:00"}}).tick()
        self.assertEqual(len([n for n in self.notes if n[0] == "briefing"]), 1)

    def test_briefing_as_call(self):
        self.now.value = at(2026, 12, 7, 7, 0)
        self.p({"briefing": {"as_call": True}}).tick()
        self.assertEqual(self.rings[0][1], "Ranní přehled")
        self.assertEqual([n for n in self.notes if n[0] == "briefing"], [])

    def test_calendar_reminder_once(self):
        self.now.value = at(2026, 12, 7, 7, 40)
        self.state.put("proactive", "briefing_date", "2026-12-07")
        self.events = [self.event("Matika", 8, 0, location="U12"), self.event("Celý den", 0, 0, all_day=True)]
        self.events[1]["all_day"] = True
        p = self.p({"pc": False, "email": False})
        p.tick()
        self.assertEqual(self.notes, [])
        self.now.value = at(2026, 12, 7, 7, 46)
        p.events_at = None
        p.tick()
        self.assertEqual(self.notes, [("calendar", "Připomínka", "Matika za 14 min (08:00–08:45), U12", "high")])
        p.tick()
        self.assertEqual(len(self.notes), 1)

    def test_calendar_call_keywords(self):
        self.now.value = at(2026, 12, 7, 7, 50)
        self.state.put("proactive", "briefing_date", "2026-12-07")
        self.events = [self.event("Zkouška z matiky", 8, 0)]
        self.p({"calendar": {"call_keywords": ["zkouska"]}, "pc": False, "email": False}).tick()
        self.assertEqual(self.rings[0][1], "Připomínka")
        self.assertEqual(self.notes, [])

    def test_emails_first_run_learns_then_alerts_important(self):
        self.state.put("proactive", "briefing_date", "2026-12-07")
        self.now.value = at(2026, 12, 7, 10, 0)
        self.inbox = [{"from": "Old <o@x.cz>", "subject": "URGENTNÍ staré", "date": "1"}]
        p = self.p({"email": {"vip": ["Pavel"], "urgent_senders": ["sef@firma.cz"]}, "pc": False})
        p.tick()
        self.assertEqual(self.notes, [])
        self.inbox += [{"from": "Shop <s@x.cz>", "subject": "Sleva", "preview": "", "date": "2"},
                       {"from": "Pavel Novák <p@x.cz>", "subject": "Zítra", "preview": "", "date": "3"},
                       {"from": "Šéf <sef@firma.cz>", "subject": "Hned", "preview": "", "date": "4"},
                       {"from": "Školа <s@s.cz>", "subject": "Info", "preview": "Důležité: změna rozvrhu", "date": "5"}]
        self.now.value += dt.timedelta(minutes=5)
        p.tick()
        self.assertEqual([(n[0], n[3]) for n in self.notes], [("email", "high"), ("email", "urgent"), ("email", "high")])
        self.assertIn("Od Pavel Novák: Zítra", self.notes[0][2])
        self.now.value += dt.timedelta(minutes=5)
        p.tick()
        self.assertEqual(len(self.notes), 3)  # each e-mail once

    def test_emails_wait_in_game_mode(self):
        self.state.put("proactive", "mail_seen", [])
        self.inbox = [{"from": "x", "subject": "urgent", "date": "1"}]
        self.paused = True
        self.p({"pc": False, "briefing": False}).tick()
        self.assertEqual(self.notes, [])

    def test_pc_alerts_with_cooldown(self):
        self.state.put("proactive", "briefing_date", "2026-12-07")
        self.now.value = at(2026, 12, 7, 10, 0)
        self.probe = {"disks": [{"mount": "C:\\", "free_percent": 4, "free_gb": 9.5}], "ram_percent": 95, "gpu_temp": 88}
        p = self.p({"email": False})
        p.tick()
        self.assertEqual([n[2] for n in self.notes], ["Na disku C:\\ zbývá jen 9.5 GB (4 %).", "Paměť RAM je plná na 95 %.",
                                                      "Grafická karta má 88 °C."])
        self.now.value += dt.timedelta(minutes=10)
        p.tick()
        self.assertEqual(len(self.notes), 3)
        self.now.value += dt.timedelta(hours=2)
        p.tick()
        self.assertEqual(len(self.notes), 6)

    def test_reminders_call_and_message(self):
        self.state.put("proactive", "briefing_date", "2026-12-07")
        self.now.value = at(2026, 12, 7, 6, 0)
        p = self.p({"pc": False, "email": False})
        p.add_reminder(at(2026, 12, 7, 6, 45), "vstávej", "call")
        p.add_reminder(at(2026, 12, 7, 6, 30), "léky", "message")
        p.tick()
        self.assertEqual((self.notes, self.rings), ([], []))
        self.now.value = at(2026, 12, 7, 6, 45)
        p.tick()
        self.assertEqual(self.notes, [("reminder", "Připomínka", "léky", "high")])
        self.assertEqual(self.rings, [("vstávej", "Připomínka", False, True)])  # forced: he asked for it
        self.assertEqual(p.list_reminders(), [])

    def test_late_reminder_does_not_call(self):
        self.state.put("proactive", "briefing_date", "2026-12-07")
        self.now.value = at(2026, 12, 7, 20, 0)
        p = self.p({"pc": False, "email": False})
        p.add_reminder(at(2026, 12, 7, 6, 45), "vstávej", "call")
        p.tick()
        self.assertEqual(self.rings, [])
        self.assertEqual(self.notes[0][1], "Zmeškaná připomínka")


class CommsTests(unittest.TestCase):
    def setUp(self):
        set_language("cs")
        self.tmp = tempfile.mkdtemp()
        self.http = FakeHttp()
        self.bot = bot(self.tmp, http=self.http)
        self.speech = FakeSpeech()
        self.asked = []
        self.now = Clock(at(2026, 12, 7, 20, 0))
        os.makedirs(f"{self.tmp}/public/images", exist_ok=True)
        open(f"{self.tmp}/public/images/cat.png", "wb").write(b"png")

    def ask(self, text, history):
        self.asked.append((text, list(history)))
        return f"Odpověď na: {text}. Obrázek: /images/cat.png"

    def comms(self, modes=None, settings=None):
        return Comms({"data_dir": f"{self.tmp}/comms", "calls": {"public_url": "https://pc.ts.net:8443"},
                      "proactive": {"briefing": {"weather": False}}, **(settings or {})}, LOG, modes=modes, ask=self.ask,
                     public_dir=f"{self.tmp}/public", now=self.now, telegram=self.bot, speech=self.speech,
                     pc_probe=lambda: {})

    def test_text_message_goes_through_jarvis_with_history(self):
        c = self.comms()
        c.handle_telegram(message("nakresli kočku"))
        c.handle_telegram(message("a teď psa"))
        self.assertEqual(self.asked[1][1], [{"role": "user", "content": "nakresli kočku"},
                                           {"role": "assistant", "content": self.ask("nakresli kočku", [])}])
        self.assertIn("sendPhoto", self.http.methods())
        self.assertNotIn("sendVoice", self.http.methods())  # typed: answered in text

    def test_voice_message_is_transcribed_and_answered_aloud(self):
        c = self.comms()
        c.handle_telegram(message(voice=True))
        self.assertEqual(self.asked[0][0], "jaké je počasí")
        self.assertIn("🎙 jaké je počasí", self.http.texts())
        self.assertIn("sendVoice", self.http.methods())

    def test_quick_commands_skip_the_llm(self):
        c = self.comms()
        c.handle_telegram(message("zavolej mi v 6:45 ať vstanu"))
        self.assertEqual(self.asked, [])
        self.assertIn("Zavolám ti zítra v 06:45: vstanu.", self.http.texts())
        c.handle_telegram(message("/pripominky"))
        self.assertIn("📞 vstanu", self.http.texts()[-1])
        c.handle_telegram(message("/zavolej"))
        self.assertIn("Volám ti, přijmi hovor na iPhonu.", self.http.texts())

    def test_pairing_welcome_and_help(self):
        c = self.comms()
        c.handle_telegram(message("/start 123"), paired=True)
        self.assertTrue(self.http.texts()[-1].startswith("Spárováno. Jsem ORION"))
        c.handle_telegram(message("/pomoc"))
        self.assertTrue(self.http.texts()[-1].startswith("Co umím"))

    def test_assistant_name_from_config(self):
        c = self.comms(settings={"assistant_name": "Pepa"})
        c.handle_telegram(message("/start"), paired=True)
        self.assertIn("Jsem Pepa", self.http.texts()[-1])

    def test_modes_route_phone_notifications_to_telegram(self):
        modes = ModeManager({"data_dir": f"{self.tmp}/modes", "game": {"detect": False}}, LOG, system=FakeSystem(),
                            now=self.now)
        modes.phone.save_topic("jarvis-x")
        sent = []
        modes.phone.send = lambda *a, **k: sent.append(a)
        c = self.comms(modes=modes)
        self.assertIsInstance(modes.phone, PhoneFanout)
        modes._set("school", at(2026, 12, 7, 23, 0))
        self.assertEqual(modes.notify("calendar", "Připomínka", "Matika"), "phone")
        self.assertIn("ORION: Připomínka\nMatika", self.http.texts())
        self.assertEqual(len(sent), 1)  # ntfy too
        self.assertEqual(modes.notify("jarvis", "Hotovo", "x"), "later")  # school: the rest waits
        self.assertEqual(c.current_mode(), "school")
        self.assertFalse(c.calls.allowed(False))

    def pc_question(self, code="4821"):
        return ("„Word“ neodpovídá přes 60 s. Zavřením přijdeš o neuloženou práci.\n"
                "Než to udělám, potřebuju tvoje potvrzení:\n⚠️ zavřít program Word (PID 42)\n"
                f"Potvrď odpovědí „ano {code}“ (platí 10 min), nebo „ne“.")

    def test_proposal_comes_with_buttons_and_voice_and_a_bare_yes_answers_it(self):
        c = self.comms()
        result = c.propose("Aplikace neodpovídá", self.pc_question())
        self.assertIn("telegram", result)
        method, params, _ = [x for x in self.http.sent if x[0] == "sendMessage"][-1]
        buttons = params["reply_markup"]["inline_keyboard"][0]
        self.assertEqual([(b["text"], b["callback_data"]) for b in buttons], [("✅ Ano", "ano 4821"), ("❌ Ne", "ne 4821")])
        spoken = self.speech.spoken[-1][0]
        self.assertEqual(spoken, "Aplikace neodpovídá. „Word“ neodpovídá přes 60 s. Zavřením přijdeš o neuloženou práci. "
                                 "Než to udělám, potřebuju tvoje potvrzení: zavřít program Word (PID 42) Mám to udělat? Řekni ano, nebo ne.")
        c.handle_telegram(message("Ano, zavři to."))
        self.assertEqual(self.asked[-1][0], "ano 4821")
        c.handle_telegram(message("ano"))
        self.assertEqual(self.asked[-1][0], "ano")  # answered once only

    def test_no_and_voice_answers(self):
        c = self.comms()
        c.propose("Program zatěžuje PC", self.pc_question("1234"))
        self.speech.heard = "Ne, nech to."
        c.handle_telegram(message(voice=True))
        self.assertEqual(self.asked[-1][0], "ne 1234")

    def test_old_proposal_and_long_sentences_are_not_answers(self):
        c = self.comms()
        c.propose("x", self.pc_question("1111"))
        c.handle_telegram(message("ano a ještě mi řekni jaké bude zítra počasí v Brně"))
        self.assertTrue(self.asked[-1][0].startswith("ano a ještě"))
        self.now.value += dt.timedelta(minutes=11)
        c.handle_telegram(message("ano"))
        self.assertEqual(self.asked[-1][0], "ano")

    def test_button_tap_and_call_page_answer(self):
        c = self.comms()
        tap = {"id": "q1", "from": {"id": 42}, "data": "ano 5555",
               "message": {"chat": {"id": 42, "type": "private"}, "message_id": 9}}
        msg = self.bot.from_button(tap)
        self.assertEqual(msg["text"], "ano 5555")
        self.assertIn("answerCallbackQuery", self.http.methods())
        self.assertIn("editMessageReplyMarkup", self.http.methods())  # the buttons go away
        self.assertIsNone(self.bot.from_button(dict(tap, **{"from": {"id": 99}})))
        c.handle_telegram(msg)
        self.assertEqual(self.asked[-1][0], "ano 5555")
        c.propose("x", self.pc_question("2222"))
        self.assertEqual(c.call_ask("Jo.", []), self.ask("ano 2222", []))

    def test_proposal_without_code_or_in_school_is_a_plain_notification(self):
        notes = []
        modes = ModeManager({"data_dir": f"{self.tmp}/modes", "game": {"detect": False}}, LOG, system=FakeSystem(),
                            now=self.now)
        c = self.comms(modes=modes)
        modes.notify = lambda *a: notes.append(a) or "later"
        modes._set("school", at(2026, 12, 7, 23, 0))
        self.assertEqual(c.propose("x", self.pc_question()), "later")
        self.assertIsNone(c.proposal)
        modes._set("normal", at(2026, 12, 7, 23, 0))
        self.assertEqual(c.propose("x", "jen informace"), "later")  # no code: nothing to answer
        self.assertEqual(c.propose("x", self.pc_question("3333")), "pc+telegram")  # normal: PC toast and the phone
        self.assertEqual(c.proposal["code"], "3333")

    def test_call_url_from_the_setup_file(self):
        c = Comms({"data_dir": f"{self.tmp}/c2"}, LOG, telegram=self.bot, speech=self.speech, now=self.now)
        self.assertIsNone(c.owner_call_url())
        key = c.new_owner_key()
        c.save_call_settings(public_url="https://pc.ts.net:8443/")
        self.assertEqual(c.owner_call_url(), f"https://pc.ts.net:8443/call#k={key}")
        self.assertTrue(c.calls.call_url("T").startswith("https://pc.ts.net:8443/call#s=T"))


class CallPageTests(unittest.TestCase):
    def setUp(self):
        from comms.call_server import create_app
        self.sessions = CallSessions()
        self.speech = FakeSpeech(heard="kolik je hodin")
        self.asked = []
        app = create_app(owner_key=lambda: "OWNERKEY", sessions=self.sessions, speech=self.speech,
                         ask=lambda t, h: self.asked.append((t, h)) or "Je osm.", name="Jarvis")
        self.client = app.test_client()

    def test_page_has_strict_headers(self):
        r = self.client.get("/call")
        self.assertEqual(r.status_code, 200)
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/call/call.js").status_code, 200)
        self.assertEqual(self.client.get("/call/../comms/__init__.py").status_code, 404)

    def test_needs_a_key_or_a_call(self):
        self.assertEqual(self.client.post("/call/api/hello").status_code, 401)
        self.assertEqual(self.client.post("/call/api/hello", headers={"X-Jarvis-Key": "wrong"}).status_code, 401)
        self.assertEqual(self.client.post("/call/api/turn", headers={"X-Jarvis-Session": "nope"}).status_code, 401)

    def test_owner_starts_a_call_and_talks(self):
        r = self.client.post("/call/api/hello", headers={"X-Jarvis-Key": "OWNERKEY"}).get_json()
        self.assertEqual(r["text"], "Tady Jarvis. Co potřebuješ?")
        self.assertTrue(r["audio"].startswith("/call/audio/"))
        from io import BytesIO
        t = self.client.post("/call/api/turn", headers={"X-Jarvis-Session": r["session"]},
                             data={"audio": (BytesIO(b"sound"), "rec.m4a")}).get_json()
        self.assertEqual((t["heard"], t["reply"]), ("kolik je hodin", "Je osm."))
        self.assertEqual(self.asked[0][1], [{"role": "assistant", "content": "Tady Jarvis. Co potřebuješ?"}])
        audio = self.client.get(t["audio"])
        self.assertEqual(audio.status_code, 200)
        self.client.post("/call/api/hangup", headers={"X-Jarvis-Session": r["session"]})
        self.assertIsNone(self.sessions.get(r["session"]))

    def test_call_link_opens_with_the_reason(self):
        token = self.sessions.create("Za 10 minut ti jede vlak.")
        r = self.client.post("/call/api/hello", headers={"X-Jarvis-Session": token}).get_json()
        self.assertEqual(r["text"], "Za 10 minut ti jede vlak.")
        t = self.client.post("/call/api/turn", headers={"X-Jarvis-Session": token}, data={"text": "díky"}).get_json()
        self.assertEqual(t["heard"], "díky")

    def test_other_sites_are_refused(self):
        r = self.client.post("/call/api/hello", headers={"X-Jarvis-Key": "OWNERKEY", "Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_audio_names_are_checked(self):
        self.assertEqual(self.client.get("/call/audio/..%2Fstate.json").status_code, 404)
        self.assertEqual(self.client.get("/call/audio/short.mp3").status_code, 404)


class SpeechTextTests(unittest.TestCase):
    def test_speakable(self):
        text = "**Hotovo.** Obrázek: /images/a1.png a [odkaz](https://x.cz) `kód`\n- bod"
        self.assertEqual(speakable(text), "Hotovo. Obrázek: a odkaz kód bod")
        long = "Věta. " * 300
        self.assertLessEqual(len(speakable(long, 100)), 100)
        self.assertTrue(speakable(long, 100).endswith("."))


if __name__ == "__main__":
    unittest.main()
