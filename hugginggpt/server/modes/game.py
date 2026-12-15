"""Game mode: notice a game starting, make room for it on the PC, and put everything back after.

Each change is written to a restore file before it is made, so even after a crash or a
restart of JARVIS the next start puts the PC back (power plan, priorities, closed apps).
"""
import json
import ntpath
import os
import time

import requests

from .sessions import default_save_folder
from .system import POWER_PLANS, PRIORITIES, PROTECTED


def exe_key(value):
    """Lower-case file name of an exe path or name ("C:\\Games\\X.exe" -> "x.exe")."""
    return ntpath.basename(str(value or "").strip().strip('"')).lower()


# Heavy programs that are not games but need the PC just as much: game mode turns on for them too,
# but other windows stay as they are and no app is closed (you work in them). `modes.game.heavy_apps`.
HEAVY_APPS = ["UnrealEditor.exe", "UE4Editor.exe"]  # Unreal Engine 5 / 4 editor


class GameList:
    """Games from the config plus games added by command, kept in a JSON file.
    `heavy` (Unreal Engine by default) also turn game mode on."""

    def __init__(self, configured, path, heavy=None):
        self.heavy = [str(g) for g in (HEAVY_APPS if heavy is None else heavy or [])]
        self.configured = [str(g) for g in configured or []] + self.heavy
        self.path = path
        self._mtime = None
        self._added = []

    def _reload(self):
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            self._added, self._mtime = [], None
            return
        if mtime != self._mtime:
            try:
                with open(self.path, encoding="utf-8") as f:
                    self._added = [str(g) for g in json.load(f).get("games", [])]
            except (OSError, ValueError):
                self._added = []
            self._mtime = mtime

    def all(self):
        self._reload()
        seen, result = set(), []
        for game in self.configured + self._added:
            if game.lower() not in seen:
                seen.add(game.lower())
                result.append(game)
        return result

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"games": self._added}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        self._mtime = os.path.getmtime(self.path)

    def add(self, game):
        self._reload()
        if any(g.lower() == game.lower() for g in self.all()):
            return False
        self._added.append(game)
        self._save()
        return True

    def remove(self, game):
        """Remove by full path or exe name. Returns (removed, still_in_config)."""
        self._reload()
        key = exe_key(game)
        before = len(self._added)
        self._added = [g for g in self._added if g.lower() != game.lower() and exe_key(g) != key]
        if len(self._added) != before:
            self._save()
        in_config = any(g.lower() == game.lower() or exe_key(g) == key for g in self.configured)
        return len(self._added) != before, in_config

    def is_heavy(self, game):
        """True for a heavy app (e.g. the Unreal editor): keep windows and apps open."""
        key = exe_key((game or {}).get("exe") or (game or {}).get("name"))
        return bool(key) and any(exe_key(h) == key or exe_key(h) + ".exe" == key for h in self.heavy)

    def match(self, proc):
        """True if the process {name, exe} is one of the games. A full path in the list
        must match the full path; a bare name matches that exe anywhere."""
        name, exe = (proc.get("name") or "").lower(), (proc.get("exe") or "").lower()
        for game in self.all():
            g = game.strip().strip('"').lower()
            if "\\" in g or "/" in g:
                if exe and os.path.normcase(exe) == os.path.normcase(g):
                    return True
            elif g and (g == name or (not g.endswith(".exe") and g + ".exe" == name)):
                return True
        return False


class GameWatcher:
    """Looks for a running game. `exit_grace_seconds` keeps game mode on while a game
    restarts itself (launcher -> game, anti-cheat restart)."""

    def __init__(self, games, system, exit_grace_seconds=15, clock=time.monotonic):
        self.games = games
        self.system = system
        self.grace = exit_grace_seconds
        self.clock = clock
        self.game = None  # {pid, name, exe, started}
        self.missing_since = None

    def check(self):
        if not self.games.all():
            self.game = None
            return None
        if self.game and self.system.is_running(self.game["pid"], self.game["name"]):
            self.missing_since = None
            return self.game
        found = next((p for p in self.system.processes() if self.games.match(p)), None)
        if found:
            if not self.game or found["pid"] != self.game["pid"]:
                started = self.game["started"] if self.game else time.time()
                self.game = {"pid": found["pid"], "name": found["name"], "exe": found["exe"], "started": started}
            self.missing_since = None
            return self.game
        if self.game:
            now = self.clock()
            if self.missing_since is None:
                self.missing_since = now
            if now - self.missing_since < self.grace:
                return self.game
        self.game, self.missing_since = None, None
        return None


class Optimizer:
    """The PC changes for a game, each one optional in `modes.game` of the config."""

    def __init__(self, settings, system, journal_path, logger, ollama_url=None, models_server_name="models_server.py",
                 is_heavy=None):
        self.s = settings or {}
        self.is_heavy = is_heavy or (lambda game: False)
        self.system = system
        self.path = journal_path
        self.logger = logger
        self.ollama_url = (ollama_url or "").rstrip("/")
        self.models_server_name = models_server_name
        self.journal = self._load()
        self.offer = []

    # --- restore file ---
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.journal, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    @property
    def active(self):
        return self.journal is not None

    def _step(self, kind, **data):
        self.journal["steps"].append({"kind": kind, **data})
        self._save()

    # --- apply ---
    def apply(self, game=None):
        """Make the changes; returns a list of short notes (what was done or skipped)."""
        if self.journal is None:
            self.journal = {"game": game, "steps": [], "notes": []}
            self._save()
        elif game:
            self.journal["game"] = game
            self._save()
        notes = []
        for name, step in (("unload_local_llm", self._unload_llm), ("power_plan", self._power_plan),
                           ("lower_priority", self._lower_priority), ("game_priority", self._game_priority),
                           ("suspend", self._suspend), ("close_apps", self._close_apps),
                           ("minimize", self._minimize),
                           ("stop_services", self._stop_services)):
            if any(s.get("step") == name for s in self.journal.get("done", [])) and name != "game_priority":
                continue
            try:
                note = step(game)
            except Exception as e:
                note = f"{name}: {e}"
                self.logger.warning(f"game mode: {name} failed: {e}")
            if isinstance(note, list):
                notes.extend(note)
            elif note:
                notes.append(note)
            self.journal.setdefault("done", []).append({"step": name})
        self.journal["notes"] = notes
        self._save()
        return notes

    def unload_llm_now(self):
        """Unload every model Ollama holds in VRAM. Returns the names unloaded."""
        if not self.ollama_url:
            return []
        try:
            loaded = requests.get(f"{self.ollama_url}/api/ps", timeout=5).json().get("models") or []
        except (requests.RequestException, ValueError):
            return []
        names = []
        for model in loaded:
            name = model.get("name") or model.get("model")
            try:
                requests.post(f"{self.ollama_url}/api/generate", json={"model": name, "keep_alive": 0}, timeout=10)
                names.append(name)
            except requests.RequestException as e:
                self.logger.warning(f"game mode: could not unload {name}: {e}")
        return names

    def _unload_llm(self, game):
        if not self.s.get("unload_local_llm", True):
            return None
        names = self.unload_llm_now()
        return "llm:" + ",".join(names) if names else None

    def _power_plan(self, game):
        wanted = str(self.s.get("power_plan", "high") or "keep").lower()
        if wanted == "keep" or not self.system.is_windows:
            return None
        guid = POWER_PLANS.get(wanted, wanted).lower()
        current = self.system.active_power_plan()
        if not current or current == guid:
            return None
        if guid not in self.system.power_plans():
            if wanted == "ultimate" and POWER_PLANS["high"] in self.system.power_plans():
                guid = POWER_PLANS["high"]
            else:
                return "power:missing"
        self._step("power_plan", previous=current, set=guid)
        self.system.set_power_plan(guid)
        return "power:" + guid

    def _lower_priority(self, game):
        names = {n.lower() for n in self.s.get("lower_priority", ["ollama.exe", "ollama app.exe"]) or []}
        changed = []
        for proc in self.system.processes():
            is_helper = proc["name"].lower() in names or proc["pid"] == os.getpid() or any(
                self.models_server_name in str(part) for part in proc.get("cmdline") or [])
            if not is_helper or (game and proc["pid"] == game.get("pid")):
                continue
            try:
                previous = self.system.get_priority(proc["pid"])
                if PRIORITIES.index(previous) <= PRIORITIES.index("below_normal"):
                    continue
                self._step("priority", pid=proc["pid"], name=proc["name"], previous=previous)
                self.system.set_priority(proc["pid"], "below_normal")
                changed.append(proc["name"])
            except Exception as e:
                self.logger.debug(f"game mode: priority of {proc['name']}: {e}")
        return "lowered:" + ",".join(sorted(set(changed))) if changed else None

    def _game_priority(self, game):
        level = str(self.s.get("game_priority", "high") or "normal").lower()
        if not game or level == "normal":
            return None
        if level not in PRIORITIES:
            level = "high"
        if any(s["kind"] == "priority" and s["pid"] == game["pid"] for s in self.journal["steps"]):
            return None
        previous = self.system.get_priority(game["pid"])
        if previous == level:
            return None
        self._step("priority", pid=game["pid"], name=game["name"], previous=previous)
        self.system.set_priority(game["pid"], level)  # anti-cheat may refuse; that is fine
        return f"game:{level}"

    def _suspend(self, game):
        """Pause heavy background work for the whole game, e.g. LoRA training (train_lora.py).
        An entry matches a process name ("x.exe") or a part of its command line ("train_lora.py")."""
        wanted = [str(w).lower() for w in self.s.get("suspend_while_gaming", ["train_lora.py"]) or []]
        if not wanted:
            return None
        paused = []
        for proc in self.system.processes():
            name = proc["name"].lower()
            cmdline = " ".join(str(c) for c in proc.get("cmdline") or []).lower()
            if proc["pid"] == os.getpid() or (game and proc["pid"] == game.get("pid")):
                continue
            by_name = name in wanted and name not in PROTECTED  # never e.g. svchost.exe
            by_script = next((w for w in wanted if not w.endswith(".exe") and w in cmdline), None)  # python.exe train_lora.py
            if not (by_name or by_script):
                continue
            if any(s["kind"] == "suspended" and s["pid"] == proc["pid"] for s in self.journal["steps"]):
                continue
            self._step("suspended", pid=proc["pid"], name=proc["name"])
            self.system.suspend(proc["pid"])
            paused.append(by_script or proc["name"])
        return "paused:" + ",".join(sorted(set(paused))) if paused else None

    def _stop_services(self, game):
        """Windows services you listed (stop_services_while_gaming); needs JARVIS running as
        administrator. Only services that were running are stopped, and they are started again."""
        stopped = []
        for name in self.s.get("stop_services_while_gaming") or []:
            if str(name).lower() in PROTECTED or self.system.service_running(name) is not True:
                continue
            self._step("service", name=name)
            self.system.stop_service(name)
            stopped.append(name)
        return "services:" + ",".join(stopped) if stopped else None

    def _app_rules(self):
        """close_apps entries: "OneDrive.exe" or {name: WINWORD.EXE, save: true, restore: ask|auto|never}."""
        rules = []
        for item in self.s.get("close_apps") or []:
            rule = {"name": item} if isinstance(item, str) else dict(item or {})
            if not rule.get("name") or str(rule["name"]).lower() in PROTECTED:
                continue
            rule.setdefault("restore", self.s.get("restore_closed_apps", "ask"))
            if self.s.get("reopen_closed_apps") is False:  # the older switch
                rule["restore"] = "never"
            rules.append(rule)
        return rules

    def _close_apps(self, game):
        if game and self.is_heavy(game):
            return None  # Unreal Engine and other work apps: Word & co. stay open
        rules = self._app_rules()
        if not rules:
            return None
        running = {}
        for proc in self.system.processes():
            running.setdefault(proc["name"].lower(), proc)
        closed, kept = [], []
        for rule in rules:
            proc = running.get(str(rule["name"]).lower())
            if not proc or (game and proc["pid"] == game.get("pid")):
                continue
            folder = self.s.get("save_folder") or default_save_folder(self.s.get("assistant_name") or "ORION")
            result = self.system.save_and_close(proc, folder, float(self.s.get("close_wait_seconds", 10)))
            if result.get("closed"):
                self._step("closed", name=proc["name"], exe=proc["exe"], cmdline=proc.get("cmdline") or [],
                           files=result.get("files") or [], restore=str(rule.get("restore", "ask")))
                closed.append(proc["name"])
            else:
                self.logger.info(f"game mode: {proc['name']} stays open ({result.get('problem')})")
                kept.append(proc["name"])
        notes = []
        if closed:
            notes.append("closed:" + ",".join(closed))
        if kept:
            notes.append("kept:" + ",".join(kept))
        return notes

    def _minimize(self, game):
        """Other windows go to the taskbar (browsers, chat, ...): a clear desktop, nothing closed."""
        if not self.s.get("minimize_other_windows", True) or not game or self.is_heavy(game):
            return None
        count = self.system.minimize_windows({game["pid"]})
        return f"minimized:{count}" if count else None

    # --- restore ---
    def restore(self):
        """Undo every recorded change, newest first. Returns a list of what could not be undone.
        Closed apps with restore: ask are not reopened but left in self.offer."""
        if self.journal is None:
            return []
        problems, to_offer = [], []
        for step in reversed(self.journal.get("steps", [])):
            try:
                if step["kind"] == "power_plan":
                    # Only if nobody changed the plan meanwhile.
                    if self.system.active_power_plan() == step["set"]:
                        self.system.set_power_plan(step["previous"])
                elif step["kind"] == "priority":
                    if self.system.is_running(step["pid"], step["name"]):
                        self.system.set_priority(step["pid"], step["previous"])
                elif step["kind"] == "suspended":
                    if self.system.is_running(step["pid"], step["name"]):
                        self.system.resume(step["pid"])
                elif step["kind"] == "service":
                    if self.system.service_running(step["name"]) is False:
                        self.system.start_service(step["name"])
                elif step["kind"] == "closed":
                    if any(p["name"].lower() == step["name"].lower() for p in self.system.processes()):
                        continue  # already open again
                    policy = step.get("restore", "ask")
                    if policy == "auto":
                        self.system.reopen(step)
                    elif policy == "ask":
                        to_offer.append(step)
            except Exception as e:
                problems.append(f"{step['kind']}: {e}")
                self.logger.warning(f"game mode: could not undo {step}: {e}")
        self.journal = None
        self.offer = list(reversed(to_offer))  # closed apps the user may want back ("obnov")
        try:
            os.remove(self.path)
        except OSError:
            pass
        return problems
