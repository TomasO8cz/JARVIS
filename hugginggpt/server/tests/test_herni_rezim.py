"""Tests of orion_herni_rezim.py (ORION, game mode only) with a fake Windows. Run from hugginggpt/server:
    python -m pytest tests/test_herni_rezim.py -q"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import orion_herni_rezim as hr
from fakes import LOG
from test_modes import HIGH, BALANCED, FakeSystem as FakeModesSystem


class FakePCSystem:
    """What the performance monitor reads: an RTX 4060 that runs hot."""
    def __init__(self):
        self.temp = 60

    def gpu_stats(self):
        return {"load": 97, "temperature": self.temp, "memory_used_mb": 7000, "memory_total_mb": 8188}

    def cpu_temperature(self):
        return None

    def hung_windows(self):
        return []

    def foreground_pid(self):
        return None

    def __getattr__(self, name):
        return lambda *a, **k: None


class SettingsTests(unittest.TestCase):
    def test_only_game_and_normal_modes(self):
        config = {"language": "cs", "local": {"endpoint": "http://127.0.0.1:11434/v1"},
                  "modes": {"enabled": True, "modes": {"school": {"schedule": []}, "party": {}},
                            "game": {"games": ["cs2.exe"]}},
                  "pc_control": {"monitor": {"enabled": False, "voice": True, "gpu_temp": 80}}}
        modes, pc = hr.settings(config)
        self.assertEqual(modes["modes"], {"school": False, "party": False, "work": False, "night": False})
        self.assertEqual(modes["ollama_url"], "http://127.0.0.1:11434")
        self.assertEqual(modes["game"]["games"], ["cs2.exe"])  # the user's games stay
        self.assertTrue(pc["monitor"]["enabled"])
        self.assertFalse(pc["monitor"]["voice"])
        self.assertEqual(pc["monitor"]["gpu_temp"], 80)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)

    def test_unreal_turns_game_mode_on_and_monitor_reports(self):
        modes_system, pc_system = FakeModesSystem(), FakePCSystem()
        config = {"modes": {"data_dir": os.path.join(self.tmp, "modes"),
                            "signal_file": os.path.join(self.tmp, "modes", "game_mode.json"),
                            "game": {"apply_delay_seconds": 0, "unload_local_llm": False}},
                  "pc_control": {"data_dir": os.path.join(self.tmp, "pc")}}
        manager, pc = hr.build(config, LOG, modes_system=modes_system, pc_system=pc_system)
        self.assertEqual(sorted(manager.modes), ["game", "normal"])
        manager.tick()
        self.assertEqual(manager.current, "normal")
        modes_system.add(5, "UnrealEditor.exe", r"C:\Epic\UE_5.4\Engine\Binaries\Win64\UnrealEditor.exe")
        manager.tick()
        self.assertEqual(manager.current, "game")
        self.assertEqual(modes_system.plan, HIGH)
        sent = []
        manager._send_pc = lambda title, text: sent.append((title, text)) or True
        pc.monitor.notify = lambda title, text, priority="default": sent.append((title, text)) or True
        sample = pc.monitor.sample()
        self.assertEqual(sample["gpu"]["temperature"], 60)
        pc.monitor.last = sample
        self.assertIn("GPU 97 %", pc.monitor.status_text())
        modes_system.kill("UnrealEditor.exe")
        modes_system.clock = None
        manager.watcher.grace = 0
        manager.tick()
        self.assertEqual(manager.current, "normal")
        self.assertEqual(modes_system.plan, BALANCED)

    def test_propose_only_tells(self):
        config = {"modes": {"data_dir": os.path.join(self.tmp, "modes"),
                            "signal_file": os.path.join(self.tmp, "modes", "game_mode.json")},
                  "pc_control": {"data_dir": os.path.join(self.tmp, "pc")}}
        manager, pc = hr.build(config, LOG, modes_system=FakeModesSystem(), pc_system=FakePCSystem())
        got = []
        pc.monitor.notify = lambda title, text, priority="default": got.append((title, text, priority))
        pc.monitor.propose("disk", [{"action": "clean_temp", "args": {}}], "Málo místa", "Disk C: je skoro plný.")
        self.assertEqual(len(got), 1)
        self.assertNotRegex(got[0][1], r"ano \d{4}")  # no code to answer: there is no chat any more
        self.assertIn("ručně", got[0][1])


if __name__ == "__main__":
    unittest.main()
