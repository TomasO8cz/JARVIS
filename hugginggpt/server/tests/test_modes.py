"""Tests of the modes (game, school, work, night) with a fake Windows: no processes are
touched, no power plan changes, nothing is sent. Run from hugginggpt/server:
    python -m pytest tests/test_modes.py -q"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from apps.common import set_language
from fakes import LOG, FakeLLM
from modes import commands
from modes.game import GameList, GameWatcher, Optimizer
from modes.manager import ModeManager
from modes.notify import Ntfy, new_topic
from modes.schedule import CalendarTrigger, Schedule
from modes.system import POWER_PLANS

TZ = ZoneInfo("Europe/Prague")
BALANCED, HIGH = POWER_PLANS["balanced"], POWER_PLANS["high"]


def at(y, m, d, h=0, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=TZ)


class FakeSystem:
    is_windows = True

    def __init__(self, procs=None):
        self.procs = list(procs or [])
        self.priorities = {}
        self.plan = BALANCED
        self.plans = [BALANCED, HIGH]
        self.toasts, self.closed, self.started, self.log = [], [], [], []
        self.foreground = None
        self.toast_fails = False
        self.suspended = set()
        self.unsaved = set()
        self.office_files = {}
        self.reopened = []
        self.minimized_except = None
        self.services = {}

    def add(self, pid, name, exe=None, cmdline=None):
        self.procs.append({"pid": pid, "name": name, "exe": exe or f"C:\\Apps\\{name}", "cmdline": cmdline or [name]})

    def kill(self, name):
        self.procs = [p for p in self.procs if p["name"] != name]

    def processes(self):
        return [dict(p) for p in self.procs]

    def is_running(self, pid, name=None):
        return any(p["pid"] == pid and (name is None or p["name"].lower() == name.lower()) for p in self.procs)

    def get_priority(self, pid):
        return self.priorities.get(pid, "normal")

    def set_priority(self, pid, level):
        self.log.append(("priority", pid, level))
        self.priorities[pid] = level

    def suspend(self, pid):
        self.log.append(("suspend", pid))
        self.suspended.add(pid)

    def resume(self, pid):
        self.log.append(("resume", pid))
        self.suspended.discard(pid)

    def service_running(self, name):
        return self.services.get(name)

    def stop_service(self, name):
        self.log.append(("stop", name))
        self.services[name] = False

    def start_service(self, name):
        self.log.append(("start", name))
        self.services[name] = True

    def close_app(self, name):
        self.closed.append(name)
        self.kill(name)
        return True

    def save_and_close(self, proc, save_folder=None, wait_seconds=10):
        if proc["name"] in self.unsaved:
            return {"closed": False, "files": [], "problem": "unsaved"}
        self.closed.append(proc["name"])
        self.kill(proc["name"])
        return {"closed": True, "files": self.office_files.get(proc["name"], []), "problem": None}

    def reopen(self, entry):
        self.reopened.append(entry)

    def minimize_windows(self, except_pids=()):
        self.minimized_except = set(except_pids)
        return 3

    def start(self, path):
        self.started.append(path)

    def foreground_process(self):
        return self.foreground

    def active_power_plan(self):
        return self.plan

    def power_plans(self):
        return list(self.plans)

    def set_power_plan(self, guid):
        self.log.append(("power", guid))
        self.plan = guid

    def toast(self, title, text):
        if self.toast_fails:
            raise RuntimeError("no toast")
        self.toasts.append((title, text))


class FakePhone:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail
        self.topic = "jarvis-test"
        self.server = "https://ntfy.sh"

    configured = True

    def send(self, title, text, priority="default", tags=None):
        if self.fail:
            raise RuntimeError("offline")
        self.sent.append((title, text, priority))

    def subscribe_url(self):
        return "https://ntfy.sh/jarvis-test"


class Clock:
    def __init__(self, now):
        self.now = now
        self.mono = 1000.0

    def __call__(self):
        return self.now

    def monotonic(self):
        return self.mono

    def advance(self, **kw):
        delta = dt.timedelta(**kw)
        self.now += delta
        self.mono += delta.total_seconds()


def manager(tmp, system=None, clock=None, settings=None, calendar_source=None, phone=True):
    clock = clock or Clock(at(2026, 12, 7, 16, 0))  # Monday afternoon
    s = {"data_dir": tmp, "signal_file": os.path.join(tmp, "game_mode.json"), "language": "cs",
         "game": {"games": ["hra.exe"], "power_plan": "high", "close_apps": [], "unload_local_llm": False,
                  "apply_delay_seconds": 0}}
    for key, value in (settings or {}).items():
        if isinstance(value, dict) and isinstance(s.get(key), dict):
            s[key] = {**s[key], **value}
        else:
            s[key] = value
    m = ModeManager(s, LOG, system=system or FakeSystem(), now=clock, calendar_source=calendar_source,
                    monotonic=clock.monotonic)
    if phone:
        m.phone = phone if isinstance(phone, FakePhone) else FakePhone()
    else:
        m.phone = Ntfy("https://ntfy.sh", None)
    return m, clock


class ScheduleTests(unittest.TestCase):
    def test_simple_and_over_midnight(self):
        night = Schedule([{"days": "daily", "from": "23:00", "to": "07:00"}])
        self.assertTrue(night.active(at(2026, 12, 7, 23, 30)))
        self.assertTrue(night.active(at(2026, 12, 8, 6, 59)))
        self.assertFalse(night.active(at(2026, 12, 8, 7, 0)))
        self.assertFalse(night.active(at(2026, 12, 8, 12, 0)))
        self.assertEqual(night.end_of_block(at(2026, 12, 7, 23, 30)), at(2026, 12, 8, 7, 0))

    def test_czech_days(self):
        s = Schedule([{"days": ["po", "út", "St", "čt", "pá"], "from": "8:00", "to": "14:30"}])
        self.assertTrue(s.active(at(2026, 12, 7, 9)))     # Monday
        self.assertFalse(s.active(at(2026, 12, 12, 9)))   # Saturday
        self.assertFalse(s.active(at(2026, 12, 7, 14, 30)))
        self.assertTrue(Schedule([{"days": "pracovní dny", "from": 8, "to": 9}]).active(at(2026, 12, 11, 8, 30)))

    def test_two_week_timetable(self):
        s = Schedule([{"week": 1, "days": ["po"], "from": "08:00", "to": "14:30"},
                      {"week": 2, "days": ["po"], "from": "10:00", "to": "15:20"}], cycle_start="2026-11-30")
        # 2026-11-30 is Monday of week 1, 2026-12-07 week 2, 2026-12-14 week 1 again
        self.assertTrue(s.active(at(2026, 11, 30, 9)))
        self.assertFalse(s.active(at(2026, 12, 7, 9)))
        self.assertTrue(s.active(at(2026, 12, 7, 15)))
        self.assertTrue(s.active(at(2026, 12, 14, 9)))
        self.assertEqual(s.end_of_block(at(2026, 12, 7, 15)), at(2026, 12, 7, 15, 20))
        # cycle_start in the middle of the week still counts the whole week as week 1
        mid = Schedule([{"week": 1, "days": ["po"], "from": "08:00", "to": "09:00"}], cycle_start="2026-12-03")
        self.assertTrue(mid.active(at(2026, 11, 30, 8, 30)))

    def test_odd_even_weeks_and_holidays(self):
        s = Schedule([{"week": "lichý", "days": "weekdays", "from": "08:00", "to": "12:00"}], except_dates=["2026-12-09"])
        self.assertEqual(at(2026, 12, 7).isocalendar()[1], 50)
        self.assertFalse(s.active(at(2026, 12, 7, 9)))  # week 50 is even
        self.assertTrue(s.active(at(2026, 12, 14, 9)))  # week 51
        s2 = Schedule([{"week": "even", "days": "weekdays", "from": "08:00", "to": "12:00"}], except_dates=["2026-12-09"])
        self.assertTrue(s2.active(at(2026, 12, 8, 9)))
        self.assertFalse(s2.active(at(2026, 12, 9, 9)))  # holiday

    def test_week_number_needs_cycle_start(self):
        with self.assertRaises(ValueError):
            Schedule([{"week": 2, "days": "po"}])
        with self.assertRaises(ValueError):
            Schedule([{"days": "pondělíí"}])


class CalendarTriggerTests(unittest.TestCase):
    def test_shift_from_calendar(self):
        calls = []

        def source(start, end):
            calls.append((start, end))
            return [{"title": "Ranní směna", "start": at(2026, 12, 7, 14), "end": at(2026, 12, 7, 22), "all_day": False},
                    {"title": "Směna (celý den)", "start": at(2026, 12, 8), "end": at(2026, 12, 9), "all_day": True},
                    {"title": "Zubař", "start": at(2026, 12, 7, 9), "end": at(2026, 12, 7, 10), "all_day": False}]

        t = CalendarTrigger({"keywords": ["směna"], "start_early_minutes": 30}, source, LOG)
        self.assertIsNone(t.current(at(2026, 12, 7, 9, 30)))  # dentist is not a shift
        self.assertIsNone(t.current(at(2026, 12, 7, 13, 25)))
        self.assertEqual(t.current(at(2026, 12, 7, 13, 30))["title"], "Ranní směna")  # 30 min early
        self.assertEqual(len(calls), 2)  # 13:25 and 13:30 come from the cache read at 13:25
        self.assertIsNone(t.current(at(2026, 12, 7, 22, 0)))
        self.assertEqual(len(calls), 3)  # refreshed after refresh_minutes

    def test_calendar_error_keeps_last_events(self):
        answers = [[{"title": "Směna", "start": at(2026, 12, 7, 8), "end": at(2026, 12, 7, 16), "all_day": False}]]

        def source(start, end):
            if answers:
                return answers.pop()
            raise RuntimeError("offline")

        t = CalendarTrigger({"keywords": ["Směna"], "refresh_minutes": 1}, source, LOG)
        self.assertTrue(t.current(at(2026, 12, 7, 9)))
        self.assertTrue(t.current(at(2026, 12, 7, 10)))  # offline: still the shift


class CommandTests(unittest.TestCase):
    MODES = ["normal", "game", "school", "work", "night"]
    NOW = at(2026, 12, 7, 10, 0)

    def p(self, text):
        return commands.parse(text, self.MODES, self.NOW)

    def test_mode_phrases(self):
        self.assertEqual(self.p("Zapni herní režim")["mode"], "game")
        self.assertEqual(self.p("herní režim")["mode"], "game")
        self.assertEqual(self.p("game mode on")["mode"], "game")
        self.assertEqual(self.p("jdu hrát")["mode"], "game")
        c = self.p("Jsem ve škole do 14:30")
        self.assertEqual((c["mode"], c["until"]), ("school", at(2026, 12, 7, 14, 30)))
        self.assertEqual(self.p("jsem v práci na 2 hodiny")["until"], at(2026, 12, 7, 12, 0))
        self.assertEqual(self.p("I'm at work")["mode"], "work")
        self.assertEqual(self.p("školní režim do 8")["until"], at(2026, 12, 8, 8, 0))  # 8:00 already passed today
        self.assertEqual(self.p("jdu spát")["mode"], "night")
        self.assertEqual(self.p("vypni herní režim")["mode"], "normal")
        self.assertEqual(self.p("už jsem doma")["mode"], "normal")
        self.assertEqual(self.p("game mode off")["mode"], "normal")
        self.assertEqual(self.p("režim podle rozvrhu")["action"], "auto")
        self.assertEqual(self.p("v jakém jsem režimu?")["action"], "status")
        self.assertEqual(self.p("pošli test oznámení na mobil")["action"], "test_phone")

    def test_games(self):
        self.assertEqual(self.p(r'Označ "C:\Games\Moje Hra\hra.exe" jako hru'), {"action": "add_game", "game": r"C:\Games\Moje Hra\hra.exe"})
        self.assertEqual(self.p(r"přidej hru C:\Program Files\X\x64\game.exe")["game"], r"C:\Program Files\X\x64\game.exe")
        self.assertEqual(self.p("přidej hru cs2.exe")["game"], "cs2.exe")
        self.assertEqual(self.p("přidej hru Minecraft")["game"], "minecraft")
        self.assertEqual(self.p("tohle je hra"), {"action": "add_game", "foreground": True})
        self.assertEqual(self.p("this is a game"), {"action": "add_game", "foreground": True})
        self.assertEqual(self.p("odeber hru cs2.exe"), {"action": "remove_game", "game": "cs2.exe"})
        self.assertEqual(self.p("seznam her"), {"action": "list_games"})
        self.assertEqual(self.p("add game valorant.exe")["game"], "valorant.exe")

    def test_not_a_mode_command(self):
        for text in ["co mám zítra ve škole v kalendáři a pošli to Petrovi a pak mi pusť hudbu prosím hned", "pusť Queen",
                     "jaké je počasí", "napiš mi hru v pythonu, kde se hádá číslo", "kolik je hodin", ""]:
            c = self.p(text)
            self.assertTrue(c is None or c.get("action") not in ("set",), (text, c))
        self.assertIsNone(self.p("napiš mi hru v pythonu"))
        self.assertIsNone(self.p("přidej hru Hollow Knight do seznamu přání na Steamu"))


class GameListTests(unittest.TestCase):
    def test_add_remove_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            games = GameList(["cs2.exe", r"C:\Games\Witcher\witcher3.exe"], os.path.join(tmp, "games.json"))
            self.assertTrue(games.match({"name": "CS2.exe", "exe": r"D:\Steam\cs2.exe"}))
            self.assertTrue(games.match({"name": "witcher3.exe", "exe": r"C:\Games\Witcher\witcher3.exe"}))
            self.assertFalse(games.match({"name": "witcher3.exe", "exe": r"D:\Other\witcher3.exe"}))  # full path must match
            self.assertTrue(games.add("Hades.exe"))
            self.assertFalse(games.add("hades.exe"))
            self.assertTrue(games.match({"name": "hades.exe", "exe": ""}))
            # another process (modes_setup.py) adds a game; this list sees it without restart
            other = GameList([], os.path.join(tmp, "games.json"))
            other.add("osu!.exe")
            os.utime(os.path.join(tmp, "games.json"), (1, 2))  # make sure the mtime differs
            self.assertIn("osu!.exe", games.all())
            self.assertEqual(games.remove("hades.exe"), (True, False))
            self.assertEqual(games.remove("cs2.exe"), (False, True))


class HeavyAppTests(unittest.TestCase):
    """Unreal Engine turns game mode on like a game, but windows and apps stay open."""

    def test_unreal_is_detected_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            games = GameList([], os.path.join(tmp, "g.json"))
            for name in ("UnrealEditor.exe", "UE4Editor.exe"):
                self.assertTrue(games.match({"name": name, "exe": rf"C:\Epic\UE\{name}"}), name)
                self.assertTrue(games.is_heavy({"name": name, "exe": rf"C:\Epic\UE\{name}"}))
            self.assertFalse(games.is_heavy({"name": "cs2.exe", "exe": r"D:\Steam\cs2.exe"}))
            off = GameList([], os.path.join(tmp, "g2.json"), heavy=[])
            self.assertFalse(off.match({"name": "UnrealEditor.exe", "exe": ""}))

    def test_unreal_starts_game_mode_without_closing_or_minimizing(self):
        with tempfile.TemporaryDirectory() as tmp:
            system = FakeSystem()
            system.add(70, "WINWORD.EXE", r"C:\Office\WINWORD.EXE")
            clock = Clock(at(2026, 12, 15, 22))
            m = ModeManager({"data_dir": tmp, "signal_file": os.path.join(tmp, "sig.json"),
                             "game": {"apply_delay_seconds": 0, "unload_local_llm": False,
                                      "close_apps": [{"name": "WINWORD.EXE"}]}},
                            LOG, system=system, now=clock, monotonic=clock.monotonic)
            m.tick()
            self.assertEqual(m.current, "normal")
            system.add(80, "UnrealEditor.exe", r"C:\Epic\UE_5.4\Engine\Binaries\Win64\UnrealEditor.exe")
            m.tick()
            self.assertEqual(m.current, "game")
            self.assertEqual(system.plan, HIGH)
            self.assertEqual(system.priorities[80], "high")
            self.assertEqual(system.closed, [])  # Word stays open
            self.assertIsNone(system.minimized_except)  # nothing minimized
            system.kill("UnrealEditor.exe")
            clock.advance(seconds=20)
            m.tick()
            clock.advance(seconds=20)
            m.tick()
            self.assertEqual(m.current, "normal")
            self.assertEqual(system.plan, BALANCED)


class WatcherTests(unittest.TestCase):
    def test_detect_grace_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            system = FakeSystem()
            clock = Clock(at(2026, 12, 7, 16))
            w = GameWatcher(GameList(["hra.exe"], os.path.join(tmp, "g.json")), system, 15, clock=clock.monotonic)
            self.assertIsNone(w.check())
            system.add(10, "hra.exe")
            self.assertEqual(w.check()["pid"], 10)
            system.kill("hra.exe")
            clock.advance(seconds=5)
            self.assertIsNotNone(w.check())  # grace period: the game may be restarting
            system.add(11, "hra.exe")
            self.assertEqual(w.check()["pid"], 11)
            system.kill("hra.exe")
            w.check()
            clock.advance(seconds=16)
            self.assertIsNone(w.check())


class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.journal = os.path.join(self.tmp, "restore.json")
        self.system = FakeSystem()
        self.system.add(10, "hra.exe")
        self.system.add(20, "ollama.exe")
        self.system.add(30, "OneDrive.exe", r"C:\Users\T\AppData\Local\Microsoft\OneDrive\OneDrive.exe")
        self.system.add(40, "explorer.exe")
        self.system.add(50, "python.exe", cmdline=["python", "models_server.py", "--config", "x"])
        self.game = {"pid": 10, "name": "hra.exe", "exe": r"C:\Apps\hra.exe", "started": 1}
        self.settings = {"power_plan": "high", "game_priority": "high", "unload_local_llm": False,
                         "close_apps": [{"name": "OneDrive.exe", "restore": "auto"}, "explorer.exe", "svchost.exe"]}

    def test_apply_and_restore(self):
        o = Optimizer(self.settings, self.system, self.journal, LOG)
        notes = o.apply(self.game)
        self.assertEqual(self.system.plan, HIGH)
        self.assertEqual(self.system.priorities[10], "high")
        self.assertEqual(self.system.priorities[20], "below_normal")
        self.assertEqual(self.system.priorities[50], "below_normal")  # models_server.py
        self.assertEqual(self.system.closed, ["OneDrive.exe"])  # explorer/svchost are protected
        self.assertTrue(os.path.exists(self.journal))
        self.assertIn("closed:OneDrive.exe", notes)
        o.apply(self.game)  # a second apply changes nothing twice
        self.assertEqual(self.system.closed, ["OneDrive.exe"])
        self.assertEqual(sum(1 for e in self.system.log if e[0] == "power"), 1)
        self.system.kill("hra.exe")
        self.assertEqual(o.restore(), [])
        self.assertEqual(self.system.plan, BALANCED)
        self.assertEqual(self.system.priorities[20], "normal")
        self.assertEqual([e["exe"] for e in self.system.reopened], [r"C:\Users\T\AppData\Local\Microsoft\OneDrive\OneDrive.exe"])
        self.assertEqual(self.system.minimized_except, {10})  # everything but the game to the taskbar
        self.assertFalse(os.path.exists(self.journal))

    def test_save_close_keep_and_offer(self):
        self.system.add(70, "WINWORD.EXE", r"C:\Office\WINWORD.EXE")
        self.system.add(71, "notepad.exe", r"C:\Windows\notepad.exe")
        self.system.add(72, "chrome.exe", r"C:\Chrome\chrome.exe")
        self.system.office_files = {"WINWORD.EXE": [r"C:\Users\T\Documents\Referát.docx"]}
        self.system.unsaved = {"notepad.exe"}
        settings = {**self.settings, "close_apps": [{"name": "WINWORD.EXE"}, {"name": "notepad.exe"},
                                                    {"name": "chrome.exe", "restore": "never"}]}
        o = Optimizer(settings, self.system, self.journal, LOG)
        notes = o.apply(self.game)
        self.assertIn("closed:WINWORD.EXE,chrome.exe", notes)
        self.assertIn("kept:notepad.exe", notes)  # it asks "Save?" so it stays open, nothing is lost
        o.restore()
        self.assertEqual(self.system.reopened, [])  # ask: offered, not opened
        self.assertEqual([(e["name"], e["files"]) for e in o.offer], [("WINWORD.EXE", [r"C:\Users\T\Documents\Referát.docx"])])

    def test_pause_training_and_services(self):
        self.system.add(60, "python.exe", r"C:\Python\python.exe", ["python", "finetune/train_lora.py"])
        self.system.add(61, "svchost.exe")
        self.system.add(62, "backup.exe")
        self.system.services = {"WSearch": True, "Spooler": False}
        settings = {**self.settings, "close_apps": [], "suspend_while_gaming": ["train_lora.py", "backup.exe", "svchost.exe"],
                    "stop_services_while_gaming": ["WSearch", "Spooler", "Missing"]}
        o = Optimizer(settings, self.system, self.journal, LOG)
        notes = o.apply(self.game)
        self.assertEqual(self.system.suspended, {60, 62})  # never svchost, never the game
        self.assertIn("paused:backup.exe,train_lora.py", notes)
        self.assertIn("services:WSearch", notes)  # Spooler was not running, Missing does not exist
        self.assertFalse(self.system.services["WSearch"])
        o.restore()
        self.assertEqual(self.system.suspended, set())
        self.assertTrue(self.system.services["WSearch"])
        self.assertFalse(self.system.services["Spooler"])

    def test_restore_after_crash_from_file(self):
        Optimizer(self.settings, self.system, self.journal, LOG).apply(self.game)
        fresh = Optimizer(self.settings, self.system, self.journal, LOG)  # JARVIS restarted
        self.assertTrue(fresh.active)
        fresh.restore()
        self.assertEqual(self.system.plan, BALANCED)

    def test_user_changed_power_plan_is_kept(self):
        o = Optimizer(self.settings, self.system, self.journal, LOG)
        o.apply(self.game)
        self.system.plan = "11111111-2222-3333-4444-555555555555"
        o.restore()
        self.assertEqual(self.system.plan, "11111111-2222-3333-4444-555555555555")

    def test_missing_high_plan_and_keep(self):
        self.system.plans = [BALANCED]
        o = Optimizer({**self.settings, "close_apps": []}, self.system, self.journal, LOG)
        self.assertIn("power:missing", o.apply(self.game))
        self.assertEqual(self.system.plan, BALANCED)
        o.restore()
        o2 = Optimizer({"power_plan": "keep", "game_priority": "normal"}, self.system, self.journal, LOG)
        before = list(self.system.log)
        o2.apply(self.game)
        self.assertFalse([e for e in self.system.log[len(before):] if e[0] == "power" or e[1] == 10])

    def test_unload_ollama(self):
        o = Optimizer({"unload_local_llm": True, "power_plan": "keep"}, self.system, self.journal, LOG, ollama_url="http://localhost:11434")
        ps = mock.Mock()
        ps.json.return_value = {"models": [{"name": "llama3.1:8b"}]}
        with mock.patch("modes.game.requests.get", return_value=ps) as get, mock.patch("modes.game.requests.post") as post:
            notes = o.apply(self.game)
        get.assert_called_with("http://localhost:11434/api/ps", timeout=5)
        post.assert_called_with("http://localhost:11434/api/generate", json={"model": "llama3.1:8b", "keep_alive": 0}, timeout=10)
        self.assertIn("llm:llama3.1:8b", notes)

    def test_priority_refused_by_anti_cheat(self):
        system = self.system

        def refuse(pid, level):
            if pid == 10:
                raise PermissionError("access denied")
            FakeSystem.set_priority(system, pid, level)

        system.set_priority = refuse
        o = Optimizer(self.settings, system, self.journal, LOG)
        notes = o.apply(self.game)
        self.assertTrue(any("game_priority" in n for n in notes))
        self.assertEqual(system.plan, HIGH)  # the rest still happened
        o.restore()


class ManagerTests(unittest.TestCase):
    def setUp(self):
        set_language("cs")
        self.tmp = tempfile.mkdtemp()

    def test_game_starts_and_ends(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system)
        self.assertEqual(m.tick(), "normal")
        self.assertEqual(m.notify("jarvis", "Hotovo", "Obrázek je hotový"), "pc")
        self.assertEqual(system.toasts, [("ORION: Hotovo", "Obrázek je hotový")])
        system.add(10, "hra.exe")
        self.assertEqual(m.tick(), "game")
        self.assertEqual(system.plan, HIGH)
        self.assertEqual(system.priorities[10], "high")
        self.assertEqual(m.phone.sent[0][0], "ORION: herní režim zapnut")  # announce
        self.assertEqual(m.notify("calendar", "Za 15 min", "Trénink"), "phone")
        self.assertEqual(len(system.toasts), 1)  # nothing new on the PC
        self.assertEqual(m.local_llm_policy(), "last_resort")
        self.assertTrue(m.blocks_gpu() and m.background_paused())
        system.kill("hra.exe")
        m.tick()
        clock.advance(seconds=20)
        self.assertEqual(m.tick(), "normal")
        self.assertEqual(system.plan, BALANCED)
        self.assertEqual(m.local_llm_policy(), "normal")
        self.assertFalse(m.blocks_gpu())

    def test_school_holds_then_summary(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system)
        clock.now = at(2026, 12, 7, 8, 0)
        r = m.quick("Jsem ve škole do 14:30")
        self.assertIn("školní režim do 14:30", r["generated text"])
        self.assertIn("urgentní na iPhone", r["generated text"])
        self.assertEqual(m.notify("jarvis", "Úloha hotová", "Prezentace je hotová"), "later")
        self.assertEqual(m.notify("calendar", "Za 10 min", "Matika"), "phone")
        self.assertEqual(m.notify("email", "Nový e-mail", "Od: Petr", priority="urgent"), "phone")
        self.assertEqual(system.toasts, [])
        clock.now = at(2026, 12, 7, 14, 31)
        self.assertEqual(m.tick(), "normal")
        title, text, _ = m.phone.sent[-1]
        self.assertIn("ORION: co přišlo během režimu školní (1)", title)
        self.assertIn("Prezentace je hotová", text)
        self.assertEqual(m.state.get("modes", "held"), [])

    def test_manual_off_beats_running_game_and_auto(self):
        system = FakeSystem()
        system.add(10, "hra.exe")
        m, clock = manager(self.tmp, system)
        self.assertEqual(m.tick(), "game")
        r = m.quick("vypni herní režim")
        self.assertIn("normální", r["generated text"])
        self.assertEqual(m.current, "normal")
        self.assertEqual(system.plan, BALANCED)  # restored although the game still runs
        clock.advance(seconds=10)
        self.assertEqual(m.tick(), "normal")
        m.quick("automatický režim")
        self.assertEqual(m.current, "game")

    def test_game_started_after_school_command_wins(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system)
        with mock.patch("modes.manager.time.time", return_value=100.0):
            m.quick("jsem ve škole")
        self.assertEqual(m.current, "school")
        system.add(10, "hra.exe")
        with mock.patch("modes.game.time.time", return_value=200.0):
            self.assertEqual(m.tick(), "game")

    def test_manual_expires(self):
        m, clock = manager(self.tmp, settings={"manual_max_hours": 2})
        m.quick("jsem v práci")
        self.assertEqual(m.current, "work")
        clock.advance(hours=2, minutes=1)
        self.assertEqual(m.tick(), "normal")

    def test_work_from_calendar_and_school_timetable(self):
        shifts = [{"title": "Směna", "start": at(2026, 12, 8, 6), "end": at(2026, 12, 8, 14), "all_day": False}]
        settings = {"modes": {"school": {"cycle_start": "2026-12-07",
                                         "schedule": [{"week": 1, "days": ["po"], "from": "08:00", "to": "14:30"},
                                                      {"week": 2, "days": ["po"], "from": "09:40", "to": "13:00"}]},
                              "work": {"calendar": {"keywords": ["Směna"], "start_early_minutes": 30}}}}
        m, clock = manager(self.tmp, settings=settings, calendar_source=lambda s, e: shifts)
        clock.now = at(2026, 12, 7, 9)
        self.assertEqual(m.tick(), "school")
        self.assertIn("podle rozvrhu do 14:30", m.status_text())
        clock.now = at(2026, 12, 8, 5, 45)
        m.triggers["work"].loaded_at = None
        self.assertEqual(m.tick(), "work")
        self.assertIn("v kalendáři: Směna", m.status_text())
        clock.now = at(2026, 12, 14, 9)  # week 2: school starts 9:40
        m.triggers["work"].loaded_at = None
        self.assertEqual(m.tick(), "normal")
        clock.now = at(2026, 12, 14, 9, 45)
        self.assertEqual(m.tick(), "school")

    def test_night_default_schedule_from_config(self):
        import yaml
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "configs", "config.pc.yaml"), encoding="utf-8") as f:
            config = yaml.safe_load(f)["modes"]
        config["data_dir"] = self.tmp
        config["signal_file"] = os.path.join(self.tmp, "game_mode.json")
        clock = Clock(at(2026, 12, 7, 23, 30))
        m = ModeManager(config, LOG, system=FakeSystem(), now=clock, monotonic=clock.monotonic)
        m.phone = FakePhone()
        self.assertEqual(m.tick(), "night")
        self.assertEqual(m.notify("jarvis", "x", "y"), "later")
        clock.now = at(2026, 12, 8, 7, 1)
        self.assertEqual(m.tick(), "normal")
        self.assertEqual(len(m.phone.sent), 1)  # summary: digest_to both
        self.assertEqual(len(m.system.toasts), 1)

    def test_phone_down_falls_back(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system, phone=FakePhone(fail=True))
        m.modes["normal"]["notifications"]["default"] = "phone"
        m.tick()
        self.assertEqual(m.notify("jarvis", "a", "b"), "pc")  # normal mode: the PC instead
        system.add(10, "hra.exe")
        m.tick()
        self.assertEqual(m.notify("jarvis", "a", "b"), "later")  # game: never on the PC; held
        self.assertEqual(len(system.toasts), 1)

    def test_phone_not_set_up(self):
        m, clock = manager(self.tmp, phone=False)
        self.assertIn("iPhone zatím není nastavený", m.quick("v jakém jsem režimu")["generated text"])
        self.assertIn("modes_setup.py phone", m.quick("test oznámení na mobil")["error"])

    def test_add_games_by_command(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system, settings={"game": {"games": []}})
        system.foreground = {"pid": 77, "name": "Hades.exe", "exe": r"D:\Games\Hades\Hades.exe"}
        system.add(77, "Hades.exe", r"D:\Games\Hades\Hades.exe")
        r = m.quick("tohle je hra")
        self.assertIn(r"D:\Games\Hades\Hades.exe je teď hra", r["generated text"])
        self.assertIn("herní režim je zapnutý", r["generated text"])
        self.assertEqual(m.current, "game")
        system.add(88, "Minecraft.Windows.exe", r"C:\XboxGames\Minecraft\Minecraft.Windows.exe")
        r = m.quick("přidej hru Minecraft")
        self.assertIn("Minecraft.Windows.exe je teď hra", r["generated text"])
        self.assertIn("neběží", m.quick("přidej hru Doom")["error"])
        self.assertIn("nemůže být hra", m.quick("přidej hru explorer.exe")["error"])
        self.assertIn("Hades.exe", m.quick("seznam her")["generated text"])
        self.assertIn("už není hra", m.quick(r"odeber hru Hades.exe")["generated text"])
        self.assertIn("mezi hrami není", m.quick("odeber hru Hades.exe")["error"])

    def test_restart_restores_unfinished_game_mode(self):
        system = FakeSystem()
        system.add(10, "hra.exe")
        m, clock = manager(self.tmp, system)
        m.tick()
        self.assertEqual(system.plan, HIGH)
        system.kill("hra.exe")  # PC/JARVIS crashed while gaming, game is gone now
        m2, _ = manager(self.tmp, system, clock)
        self.assertEqual(m2.tick(), "normal")
        self.assertEqual(system.plan, BALANCED)

    def test_llm_fallback_for_longer_commands(self):
        m, clock = manager(self.tmp)
        llm = FakeLLM({"action": "set", "mode": "school", "until": "13:00"})
        r = m.run("prosím přepni mě na ten režim pro vyučování, končím ve 13", llm)
        self.assertEqual(m.current, "school")
        self.assertIn("do 13:00", r["generated text"])

    def test_english(self):
        set_language("en")
        try:
            m, clock = manager(self.tmp, settings={"language": "en"})
            m.name = "Friday"
            r = m.quick("game mode on")
            self.assertIn("Game mode on until", r["generated text"])
            self.assertIn("Notifications: all to the iPhone", r["generated text"])
            self.assertEqual(m.phone.sent[0][0], "Friday: game mode on")
        finally:
            set_language("cs")

    def test_bad_destination_in_config(self):
        with self.assertRaises(ValueError):
            manager(self.tmp, settings={"modes": {"school": {"notifications": {"email": "telefon"}}}})


class SessionTests(unittest.TestCase):
    def setUp(self):
        set_language("cs")
        self.tmp = tempfile.mkdtemp()

    def test_offer_after_game_and_restore_command(self):
        system = FakeSystem()
        system.add(70, "WINWORD.EXE", r"C:\Office\WINWORD.EXE")
        system.office_files = {"WINWORD.EXE": [r"C:\Docs\Referát.docx", r"C:\Docs\Úkol.docx"]}
        m, clock = manager(self.tmp, system, settings={"game": {"close_apps": [{"name": "WINWORD.EXE"}]}})
        m.tick()
        system.add(10, "hra.exe")
        m.tick()
        self.assertIn("WINWORD.EXE", system.closed)
        self.assertIn("uloženo a zavřeno: WINWORD.EXE", m.status_text())
        self.assertIn("nabídnu obnovení", m.phone.sent[0][1])
        self.assertIn("Nic čekajícího", m.quick("obnov")["error"])  # the offer comes after the game
        system.kill("hra.exe")
        m.tick()
        clock.advance(seconds=20)
        m.tick()
        title, text = system.toasts[-1]  # normal mode: on the PC
        self.assertEqual(title, "ORION: Hra skončila")
        self.assertIn("WINWORD: Referát.docx, Úkol.docx", text)
        r = m.quick("ano, obnov")
        self.assertIn("Otevírám znovu: WINWORD", r["generated text"])
        self.assertEqual(system.reopened[0]["files"], [r"C:\Docs\Referát.docx", r"C:\Docs\Úkol.docx"])
        self.assertIn("Nic čekajícího", m.quick("obnov")["error"])

    def test_dont_restore(self):
        m, clock = manager(self.tmp)
        m.state.put("modes", "offer", {"apps": [{"name": "chrome.exe", "exe": "c.exe"}], "at": "x"})
        self.assertIn("nechávám to zavřené", m.quick("neobnovuj")["generated text"])
        self.assertIsNone(m.state.get("modes", "offer"))

    def test_signal_first_changes_after_delay(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system, settings={"game": {"apply_delay_seconds": 5}})
        m.tick()
        system.add(10, "hra.exe")
        m.tick()
        from modes.signal import game_active
        self.assertTrue(game_active(m.signal_path))
        self.assertEqual(system.plan, BALANCED)  # the monitor gets time to step back first
        clock.advance(seconds=5)
        m.tick()
        self.assertEqual(system.plan, HIGH)
        self.assertEqual(m.phone.sent[0][0], "ORION: herní režim zapnut")

    def test_game_ends_before_delay(self):
        system = FakeSystem()
        m, clock = manager(self.tmp, system, settings={"game": {"apply_delay_seconds": 5, "exit_grace_seconds": 0}})
        system.add(10, "hra.exe")
        m.tick()
        system.kill("hra.exe")
        m.tick()
        clock.advance(seconds=10)
        m.tick()
        self.assertEqual(m.current, "normal")
        self.assertEqual(system.log, [])  # nothing was changed at all

    def test_commands(self):
        p = lambda t: commands.parse(t, ["normal", "game"], at(2026, 12, 7, 10))  # noqa: E731
        self.assertEqual(p("obnov"), {"action": "restore_session"})
        self.assertEqual(p("Ano, obnov to"), {"action": "restore_session"})
        self.assertEqual(p("restore"), {"action": "restore_session"})
        self.assertEqual(p("neobnovuj"), {"action": "discard_session"})
        self.assertEqual(p("nech to zavřené"), {"action": "discard_session"})
        self.assertNotEqual((p("obnov soubor z koše") or {}).get("action"), "restore_session")

    def test_save_office_with_fake_com(self):
        from modes import sessions

        class Doc:
            def __init__(self, name, path, saved=True, read_only=False):
                self.Name, self.Path, self.Saved, self.ReadOnly = name, path, saved, read_only
                self.FullName = os.path.join(path, name) if path else name
                self.calls = []

            def Save(self):
                self.calls.append("save")
                self.Saved = True

            def SaveAs2(self, path):
                self.calls.append(("saveas", path))
                self.FullName, self.Path = path, os.path.dirname(path)

        class Collection:
            def __init__(self, docs):
                self.docs = docs
                self.Count = len(docs)

            def Item(self, i):
                return self.docs[i - 1]

        class App:
            def __init__(self, docs):
                self.Documents = Collection(docs)
                self.quit = False

            def Quit(self):
                self.quit = True

        saved = Doc("Referát.docx", r"C:\Docs", saved=False)
        new = Doc("Dokument1", "", saved=False)
        app = App([saved, new])
        fake = mock.MagicMock()
        fake.client.GetActiveObject.return_value = app
        with mock.patch.dict(sys.modules, {"comtypes": fake, "comtypes.client": fake.client}):
            result = sessions.save_office("WINWORD.EXE", self.tmp)
        self.assertTrue(result["closed"] and app.quit)
        self.assertEqual(saved.calls, ["save"])
        self.assertTrue(new.calls[0][1].startswith(os.path.join(self.tmp, "Dokument1 ")) and new.calls[0][1].endswith(".docx"))
        self.assertEqual(len(result["files"]), 2)
        # a read-only document with changes keeps Word open
        app2 = App([Doc("Smlouva.docx", r"C:\Docs", saved=False, read_only=True)])
        fake.client.GetActiveObject.return_value = app2
        with mock.patch.dict(sys.modules, {"comtypes": fake, "comtypes.client": fake.client}):
            result = sessions.save_office("WINWORD.EXE", self.tmp)
        self.assertFalse(result["closed"] or app2.quit)
        self.assertIn("read only", result["problem"])

    def test_reopen(self):
        from modes import sessions
        started = []
        sessions.reopen({"name": "chrome.exe", "exe": r"C:\Chrome\chrome.exe", "cmdline": ["chrome.exe"]},
                        start=lambda args, shell_open=False: started.append(args))
        existing = os.path.join(self.tmp, "poznamky.txt")
        open(existing, "w").close()
        sessions.reopen({"name": "notepad.exe", "exe": "notepad.exe", "cmdline": ["notepad.exe", existing, "--x"]},
                        start=lambda args, shell_open=False: started.append(args))
        sessions.reopen({"name": "WINWORD.EXE", "exe": "w.exe", "files": [existing, r"C:\gone.docx"]},
                        start=lambda args, shell_open=False: started.append((args, shell_open)))
        self.assertEqual(started, [[r"C:\Chrome\chrome.exe", "--restore-last-session"], ["notepad.exe", existing],
                                   ([existing], True)])


class SignalTests(unittest.TestCase):
    def test_shared_signal(self):
        from modes import signal
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "game_mode.json")
            self.assertFalse(signal.game_active(path))
            system = FakeSystem()
            m, clock = manager(tmp, system, settings={"signal_file": path})
            m.tick()
            self.assertEqual(signal.read_signal(path)["mode"], "normal")
            system.add(10, "hra.exe", r"C:\Games\hra.exe")
            m.tick()
            body = signal.read_signal(path)
            self.assertTrue(body["game_active"])
            self.assertEqual(body["game"], {"pid": 10, "name": "hra.exe", "exe": r"C:\Games\hra.exe"})
            self.assertTrue(signal.game_active(path))
            # a stale signal (server stopped) counts as off
            body["updated"] = "2020-01-01T00:00:00+00:00"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(body, f)
            self.assertFalse(signal.game_active(path))
            system.kill("hra.exe")
            m.tick()
            clock.advance(seconds=20)
            m.tick()
            self.assertFalse(signal.game_active(path))
            self.assertEqual(signal.read_signal(path)["mode"], "normal")

    def test_train_lora_waits_for_the_game(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "finetune"))
        import train_lora
        states = iter([True, True, False])
        with mock.patch("modes.signal.game_active", side_effect=lambda *a: next(states)), \
                mock.patch.object(train_lora.time, "sleep") as sleep:
            train_lora.wait_while_gaming()
        self.assertEqual(sleep.call_count, 1)


class NtfyTests(unittest.TestCase):
    def test_json_publish_keeps_czech(self):
        response = mock.Mock(status_code=200, text="{}")
        with mock.patch("modes.notify.requests.post", return_value=response) as post:
            Ntfy("https://ntfy.sh/", "jarvis-abc", token="tk").send("Připomínka", "Zítra v 8:00 písemka", "high")
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://ntfy.sh")
        self.assertEqual(kwargs["json"], {"topic": "jarvis-abc", "title": "Připomínka", "message": "Zítra v 8:00 písemka", "priority": 4})
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer tk"})

    def test_topic_file_and_random_topic(self):
        with tempfile.TemporaryDirectory() as tmp:
            n = Ntfy(None, None, topic_file=os.path.join(tmp, "phone.json"))
            self.assertFalse(n.configured)
            topic = new_topic()
            self.assertGreaterEqual(len(topic), 20)
            n.save_topic(topic)
            self.assertEqual(n.topic, topic)
            self.assertNotEqual(new_topic(), topic)

    def test_error_status(self):
        with mock.patch("modes.notify.requests.post", return_value=mock.Mock(status_code=429, text="limit")):
            with self.assertRaises(RuntimeError):
                Ntfy(None, "t").send("a", "b")


class EmailWatcherHookTests(unittest.TestCase):
    def test_watcher_waits_in_game_and_reports_through_modes(self):
        from apps import email_calendar

        class Stop(Exception):
            pass

        watcher = email_calendar.EmailToCalendar.__new__(email_calendar.EmailToCalendar)
        watcher.settings = {"watch": {"enabled": True, "allowed_senders": ["petr@example.com"], "interval_minutes": 1}}
        watcher.calendars = {"google": object()}
        watcher.logger = LOG
        reports = [{"text": "Vytvořeno 3 události z tabulky od Petra."}]
        watcher.watch_once = mock.Mock(return_value=reports)
        paused = iter([True, False])
        sleeps, sent = [], []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 2:
                raise Stop()

        captured = {}

        class FakeThread:
            def __init__(self, target, name, daemon):
                captured["loop"] = target

            def start(self):
                pass

        with mock.patch.object(email_calendar.threading, "Thread", FakeThread), \
                mock.patch.object(email_calendar.time, "sleep", fake_sleep):
            watcher.start_watcher(lambda: None, notify=lambda *a: sent.append(a), paused=lambda: next(paused))
            with self.assertRaises(Stop):
                captured["loop"]()
        self.assertEqual(sleeps[0], 30)  # waited while the game ran
        watcher.watch_once.assert_called_once()
        self.assertEqual(sent, [("calendar", "Nové události z e-mailu", "Vytvořeno 3 události z tabulky od Petra.")])


class SetupCliTests(unittest.TestCase):
    def test_add_list_status_without_touching_the_pc(self):
        import modes_setup
        with tempfile.TemporaryDirectory() as tmp:
            import yaml
            server = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            with open(os.path.join(server, "configs", "config.pc.yaml"), encoding="utf-8") as f:
                config = yaml.safe_load(f)
            config["modes"]["data_dir"] = tmp
            path = os.path.join(tmp, "c.yaml")
            with open(path, "w", encoding="utf-8") as f:
                yaml.safe_dump(config, f, allow_unicode=True)
            system = FakeSystem()
            system.add(10, "hra.exe")
            with mock.patch("modes.manager.WindowsSystem", return_value=system):
                self.assertEqual(modes_setup.main(["add", "hra.exe", "--config", path]), 0)
                self.assertEqual(modes_setup.main(["games", "--config", path]), 0)
                self.assertEqual(modes_setup.main(["status", "--config", path]), 0)
            self.assertEqual(system.log, [])  # passive: the running server does the changes
            with open(os.path.join(tmp, "games.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["games"], ["hra.exe"])
            with mock.patch("modes.notify.requests.post", return_value=mock.Mock(status_code=200, text="")) as post:
                self.assertEqual(modes_setup.main(["phone", "--config", path]), 0)
            self.assertTrue(post.call_args.kwargs["json"]["topic"].startswith("jarvis-"))


if __name__ == "__main__":
    unittest.main()
