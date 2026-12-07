"""Watching the PC's performance and keeping it stable.

Every `interval_seconds` the monitor reads CPU, memory, disks, the graphics card (load, temperature,
VRAM, throttling), the CPU temperature (if LibreHardwareMonitor runs) and windows that stopped
responding. When a value stays bad, it acts on its own only with steps that can be undone, and puts
them back once the PC is fine again:

  a background program eats the CPU   -> lower its priority (back to normal when it calms down)
  memory almost full                  -> unload the idle local model, trim background programs
  graphics card hot or VRAM full      -> unload the idle local model; if hot for long, Balanced power
                                         plan and a lower GPU power limit (back when cooled down)
  CPU hot                             -> Balanced power plan (back when cooled down)

Everything that cannot be undone (closing a frozen or greedy app, cleaning temp files) is only
proposed: Tomáš gets a notification with a code ("ano 1234").

Game mode (modes/, shared signal data/modes/game_mode.json): game mode itself owns the power plan,
priorities and pausing other work while a game runs. The monitor then changes nothing; it keeps
watching and reports only what matters (temperatures, memory) as urgent; the rest waits for after the game.
"""

import json
import os
import threading
import time
import traceback

SIGNAL_MAX_AGE = 90  # seconds; an older signal means game mode is off (e.g. the server crashed)


def read_game_signal(path, clock=time.time):
    """{"game": True, "pids": [...], "processes": [...]} while game mode is on, else {}."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    updated = data.get("updated")
    if isinstance(updated, str):
        try:
            import datetime as dt
            updated = dt.datetime.fromisoformat(updated).timestamp()
        except ValueError:
            updated = None
    if not data.get("game_active") or not updated or clock() - float(updated) > SIGNAL_MAX_AGE:
        return {}
    game = data.get("game") or {}
    return {"game": True, "pids": [game["pid"]] if game.get("pid") else [],
            "processes": [game["name"]] if game.get("name") else [], "name": game.get("name")}

from apps.common import tr

from .policy import PROTECTED_PROCESSES

DEFAULTS = {
    "enabled": True,
    "interval_seconds": 15,
    "sustain_seconds": 120,  # how long a value must stay bad before acting
    "recover_seconds": 600,  # how long it must stay fine before automatic changes are put back
    "alert_cooldown_minutes": 30,
    "cpu_process_percent": 50,  # one background program using this share of all cores
    "cpu_process_percent_game": 20,  # ... in game mode (protects the game's frame rate)
    "ram_percent": 90,
    "vram_percent": 95,
    "gpu_temp": 83,
    "gpu_temp_critical": 90,
    "cpu_temp": 90,
    "disk_free_percent": 10,
    "disk_free_gb": 15,
    "hung_seconds": 60,
    "gpu_power_limit_percent": 85,  # when the GPU stays hot: this share of its default power limit
    "ignore_processes": [],
    "overload_cpu": 90,  # PC overloaded: CPU this high ...
    "overload_ram": 92,  # ... or memory this full, for sustain_seconds
    "overload_apps": 3,  # how many of the heaviest apps to offer to save and close
    "voice": True,  # say the overload proposal aloud on the PC (not during game mode)
    "auto_actions": True,  # false = only report, never change anything
}


class Monitor:
    def __init__(self, settings, system_getter, pc, logger, notify=None, mode_signal=None, clock=time.time, ollama_url=None):
        self.s = {**DEFAULTS, **(settings or {})}
        self._system = system_getter
        self.pc = pc  # PCControl: journal, confirmations, actions
        self.logger = logger
        self.notify = notify or (lambda title, text, priority="default": logger.warning(f"{title}: {text}"))
        signal_file = os.path.join(self.s.get("jarvis_dir") or ".", "data", "modes", "game_mode.json")
        self.mode_signal = mode_signal or (lambda: read_game_signal(signal_file, time.time))
        self.clock = clock
        self.ollama_url = (ollama_url or "http://127.0.0.1:11434").rstrip("/")
        self.since = {}  # condition -> first time seen (bad)
        self.fine_since = {}  # condition -> first time seen fine again
        self.applied = {}  # condition -> list of undo items of automatic changes
        self.alerted = {}  # alert key -> last time
        self.last = {}  # last sample
        self.events = []  # recent notable things, for "stav PC"
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.cpu_seen = {}  # pid -> previous cpu_times total, for per-process load
        self.speak = None  # set by PCControl: say a text aloud on the PC

    @property
    def system(self):
        return self._system()

    # --- sampling ---------------------------------------------------------------------------------
    def sample(self):
        import psutil
        s = self.system
        cores = psutil.cpu_count() or 1
        data = {"time": self.clock(), "cpu": psutil.cpu_percent(interval=None), "ram": psutil.virtual_memory().percent,
                "processes": [], "disks": [], "gpu": None, "cpu_temp": None, "hung": []}
        for p in psutil.process_iter(["pid", "name", "cpu_times", "memory_info"]):
            try:
                t = p.info["cpu_times"]
                total = (t.user + t.system) if t else 0.0
            except Exception:
                continue
            prev = self.cpu_seen.get(p.pid)
            self.cpu_seen[p.pid] = (total, data["time"])
            share = 0.0
            if prev and data["time"] > prev[1]:
                share = 100.0 * (total - prev[0]) / ((data["time"] - prev[1]) * cores)
            mem = p.info.get("memory_info")
            data["processes"].append({"pid": p.pid, "name": p.info.get("name") or "", "cpu": round(max(share, 0.0), 1),
                                      "ram_mb": round((mem.rss if mem else 0) / 2 ** 20)})
        for part in psutil.disk_partitions():
            try:
                u = psutil.disk_usage(part.mountpoint)
                data["disks"].append({"mount": part.mountpoint, "free_percent": round(100 - u.percent, 1), "free_gb": round(u.free / 2 ** 30, 1)})
            except (OSError, PermissionError):
                continue
        for name, key in (("gpu_stats", "gpu"), ("cpu_temperature", "cpu_temp"), ("hung_windows", "hung"), ("foreground_pid", "foreground")):
            try:
                data[key] = getattr(s, name)()
            except Exception:
                pass
        return data

    # --- rules --------------------------------------------------------------------------------------
    def bad_for(self, key, bad, now):
        """Seconds a condition has been bad (0 if it is fine now); tracks recovery too."""
        if bad:
            self.fine_since.pop(key, None)
            self.since.setdefault(key, now)
            return now - self.since[key]
        self.since.pop(key, None)
        self.fine_since.setdefault(key, now)
        return 0

    def recovered(self, key, now):
        return key in self.fine_since and now - self.fine_since[key] >= self.s["recover_seconds"]

    def alert(self, key, title, text, priority="default", now=None):
        now = now or self.clock()
        if now - self.alerted.get(key, -1e12) < self.s["alert_cooldown_minutes"] * 60:
            return False
        self.alerted[key] = now
        self.event(f"{title}: {text}")
        try:
            self.notify(title, text, priority)
        except Exception as e:
            self.logger.warning(f"monitor notification failed: {e}")
        return True

    def event(self, text):
        with self.lock:
            self.events = (self.events + [(time.strftime("%H:%M"), text)])[-20:]

    def apply(self, key, step, why):
        """Run a reversible step on its own, log it and remember how to put it back."""
        if not self.s["auto_actions"]:
            return None
        batch = self.pc.journal.new_id()
        try:
            result = self.pc.actions.execute(step, batch, {})
        except Exception as e:
            self.pc.journal.log(batch=batch, action=step["action"], args=step["args"], status="failed", error=str(e),
                                summary=why, source="monitor")
            return None
        undo = result.get("undo") or []
        self.pc.journal.log(batch=batch, action=step["action"], args=step["args"], status="done", risk="low",
                            summary=why, source="monitor", undo=bool(undo))
        self.pc.journal.push_undo(batch, tr("hlídání výkonu: ", "performance monitor: ") + why, undo)
        self.applied.setdefault(key, []).extend(undo)
        self.event(why)
        return result

    def restore(self, key):
        items = self.applied.pop(key, [])
        for item in reversed(items):
            try:
                self.pc.actions.undo(item)
            except Exception as e:
                self.logger.info(f"monitor restore {item}: {e}")
        if items:
            self.pc.journal.log(action="monitor_restore", summary=key, status="undone", source="monitor")
            self.event(tr(f"PC je v pořádku, vrátil jsem zpět: {key}", f"The PC is fine, put back: {key}"))

    def propose(self, key, steps, title, why):
        """An irreversible fix: ask Tomáš with a code (once per cooldown)."""
        now = self.clock()
        if now - self.alerted.get(key, -1e12) < self.s["alert_cooldown_minutes"] * 60:
            return None
        batch = self.pc.journal.new_id()
        checked = self.pc.check(steps, True)
        if any(c[3] == "deny" for c in checked):
            return None
        text = self.pc.ask(batch, "plan", {"batch": batch, "request": why, "steps": steps, "verified": True}, checked, True)
        self.alert(key, title, why + "\n" + text, "high", now)
        return text

    def candidates(self, sample, game):
        """Background programs that may be pushed down (never the foreground app, a game, Windows or JARVIS)."""
        ignore = {n.lower() for n in self.s["ignore_processes"]} | {n.lower() for n in (game.get("processes") or [])}
        own = self.pc.actions.own_pids()
        fg = sample.get("foreground")
        for p in sample["processes"]:
            name = p["name"].lower()
            if p["pid"] in own or p["pid"] == fg or name in PROTECTED_PROCESSES or name in ignore or p["pid"] in (game.get("pids") or []):
                continue
            yield p

    def evaluate(self, sample):
        now = sample["time"]
        mode = self.mode_signal() or {}
        game = mode if mode.get("game") else {}
        if game:
            self.game_started()
        self.last = sample

        # 1. greedy background programs -> lower priority; back to normal when calm.
        # In game mode, game mode itself sets the priorities: the monitor leaves them alone.
        limit = self.s["cpu_process_percent"]
        busy = {} if game else {p["pid"]: p for p in self.candidates(sample, game) if p["cpu"] >= limit}
        for pid, p in busy.items():
            key = f"cpu:{pid}"
            if self.bad_for(key, True, now) >= self.s["sustain_seconds"] and key not in self.applied:
                self.apply(key, {"action": "set_priority", "args": {"pid": pid, "priority": "below_normal"}},
                           tr(f"{p['name']} vytěžoval CPU ({p['cpu']:.0f} %), snížil jsem mu prioritu",
                              f"{p['name']} was loading the CPU ({p['cpu']:.0f} %), lowered its priority"))
            if self.bad_for(key, True, now) >= 3 * self.s["sustain_seconds"]:
                self.propose(f"close:{p['name']}", [{"action": "stop_process", "args": {"pid": pid}}],
                             tr("Program zatěžuje PC", "A program loads the PC"),
                             tr(f"{p['name']} už {int((now - self.since[key]) / 60)} min bere {p['cpu']:.0f} % CPU i se sníženou prioritou.",
                                f"{p['name']} has used {p['cpu']:.0f} % CPU for {int((now - self.since[key]) / 60)} min, even with a lower priority."))
        for key in [k for k in list(self.since) + list(self.applied) if k.startswith("cpu:")]:
            if int(key[4:]) not in busy:
                self.bad_for(key, False, now)
                if key in self.applied and (self.recovered(key, now) or not any(p["pid"] == int(key[4:]) for p in sample["processes"])):
                    self.restore(key)
                    self.fine_since.pop(key, None)

        # 2. memory
        if self.bad_for("ram", sample["ram"] >= self.s["ram_percent"], now) >= self.s["sustain_seconds"] / 2 and "ram" not in self.applied:
            self.applied["ram"] = []
            if not game:  # game mode already unloads the local model
                self.apply("ram", {"action": "unload_local_model", "args": {}}, tr("Paměť skoro plná: uvolnil jsem lokální model", "Memory almost full: unloaded the local model"))
            for p in ([] if game else sorted(self.candidates(sample, game), key=lambda p: -p["ram_mb"])[:5]):
                try:
                    self.system.trim_memory(p["pid"])
                except Exception:
                    pass
            top = ", ".join(f"{p['name']} {p['ram_mb'] / 1024:.1f} GB" for p in sorted(self.candidates(sample, game), key=lambda p: -p["ram_mb"])[:3])
            self.alert("ram", tr("Dochází paměť", "Memory is running out"),
                       tr(f"RAM {sample['ram']:.0f} %. Nejvíc berou: {top}.", f"RAM {sample['ram']:.0f} %. Biggest: {top}."), "urgent" if game else "high", now)
        elif "ram" in self.applied and self.recovered("ram", now):
            self.applied.pop("ram", None)

        # 3. graphics card
        gpu = sample.get("gpu") or {}
        temp = gpu.get("temperature")
        vram = 100 * gpu["memory_used_mb"] / gpu["memory_total_mb"] if gpu.get("memory_total_mb") else 0
        if not game and self.bad_for("vram", vram >= self.s["vram_percent"], now) >= 30 and "vram" not in self.applied:
            self.apply("vram", {"action": "unload_local_model", "args": {}}, tr("VRAM plná: uvolnil jsem lokální model", "VRAM full: unloaded the local model"))
        elif "vram" in self.applied and self.recovered("vram", now):
            self.applied.pop("vram", None)
        hot = temp is not None and temp >= self.s["gpu_temp"]
        hot_for = self.bad_for("gpu_temp", hot, now)
        if hot and game:
            # the game wins: no power limit or plan change, only a report (and the local model goes away)
            if temp >= self.s["gpu_temp_critical"]:
                self.alert("gpu_temp", tr("Grafika je velmi horká", "The graphics card is very hot"),
                           tr(f"{temp:.0f} °C při hře. Zkontroluj větrání; výkon hry neomezuji.", f"{temp:.0f} °C while gaming. Check the airflow; I don't limit the game."), "urgent", now)
        elif hot and hot_for >= self.s["sustain_seconds"] and "gpu_temp" not in self.applied:
            self.applied["gpu_temp"] = []
            self.apply("gpu_temp", {"action": "unload_local_model", "args": {}}, tr("Grafika horká: uvolnil jsem lokální model", "GPU hot: unloaded the local model"))
            if gpu.get("default_power_limit_w"):
                watts = int(gpu["default_power_limit_w"] * self.s["gpu_power_limit_percent"] / 100)
                self.apply("gpu_temp", {"action": "gpu_power_limit", "args": {"watts": watts}},
                           tr(f"Grafika {temp:.0f} °C: limit výkonu {watts} W", f"GPU {temp:.0f} °C: power limit {watts} W"))
            self.apply("gpu_temp", {"action": "power_plan", "args": {"plan": "balanced"}}, tr("Grafika horká: úsporný režim napájení Vyvážený", "GPU hot: Balanced power plan"))
            self.alert("gpu_temp", tr("Grafika se přehřívá", "The graphics card overheats"),
                       tr(f"{temp:.0f} °C přes {int(hot_for / 60)} min. Snížil jsem zátěž; vrátím to, až vychladne.",
                          f"{temp:.0f} °C for {int(hot_for / 60)} min. I reduced the load and will put it back once it cools."), "high", now)
        elif "gpu_temp" in self.applied and self.recovered("gpu_temp", now):
            self.restore("gpu_temp")
        if gpu.get("thermal_throttle") and not game:
            self.alert("throttle", tr("Grafika zpomaluje kvůli teplotě", "The graphics card throttles because of heat"),
                       tr("Vyčisti prach z větráků nebo zlepši proudění vzduchu.", "Clean the fans or improve the airflow."), "default", now)

        # 4. CPU temperature
        ctemp = sample.get("cpu_temp")
        chot = ctemp is not None and ctemp >= self.s["cpu_temp"]
        if self.bad_for("cpu_temp", chot, now) >= self.s["sustain_seconds"] and "cpu_temp" not in self.applied:
            if game:
                self.alert("cpu_temp", tr("Procesor je horký", "The CPU is hot"), f"{ctemp:.0f} °C", "urgent", now)
            else:
                self.applied["cpu_temp"] = []
                self.apply("cpu_temp", {"action": "power_plan", "args": {"plan": "balanced"}}, tr(f"Procesor {ctemp:.0f} °C: režim napájení Vyvážený", f"CPU {ctemp:.0f} °C: Balanced power plan"))
                self.alert("cpu_temp", tr("Procesor se přehřívá", "The CPU overheats"), f"{ctemp:.0f} °C", "high", now)
        elif "cpu_temp" in self.applied and self.recovered("cpu_temp", now):
            self.restore("cpu_temp")

        # 5. disks
        for d in ([] if game else sample["disks"]):  # asked after the game
            if d["free_percent"] < self.s["disk_free_percent"] and d["free_gb"] < self.s["disk_free_gb"]:
                self.propose(f"disk:{d['mount']}", [{"action": "clean_temp", "args": {"older_than_days": 2}}],
                             tr("Dochází místo na disku", "Disk space is running out"),
                             tr(f"Na {d['mount']} zbývá {d['free_gb']} GB ({d['free_percent']} %). Můžu smazat dočasné soubory starší než 2 dny.",
                                f"{d['mount']} has {d['free_gb']} GB left ({d['free_percent']} %). I can delete temp files older than 2 days."))

        # 6. overloaded PC: offer (voice, phone, chat) to save and close the heaviest apps one by one
        over = sample["cpu"] >= self.s["overload_cpu"] or sample["ram"] >= self.s["overload_ram"]
        if not game and self.bad_for("overload", over, now) >= self.s["sustain_seconds"]:
            self.offer_relief(sample, now)

        # 7. frozen windows
        hung_now = {} if game else {pid: title for pid, title in (sample.get("hung") or [])}
        for pid, title in hung_now.items():
            if self.bad_for(f"hung:{pid}", True, now) >= self.s["hung_seconds"] and pid not in (game.get("pids") or []):
                self.propose(f"hung:{pid}", [{"action": "stop_process", "args": {"pid": pid, "force": True}}],
                             tr("Aplikace neodpovídá", "An app is not responding"),
                             tr(f"„{title}“ neodpovídá přes {int(self.s['hung_seconds'])} s. Zavřením přijdeš o neuloženou práci.",
                                f"\"{title}\" has not responded for {int(self.s['hung_seconds'])} s. Closing it loses unsaved work."))
        for key in [k for k in self.since if k.startswith("hung:") and int(k[5:]) not in hung_now]:
            self.bad_for(key, False, now)

    def heavy_apps(self, sample):
        """The heaviest programs that have a window (what Tomáš can save and close), heaviest first."""
        try:
            windows = self.system.list_windows()
        except Exception:
            return []
        with_window = {w.get("pid") for w in windows}
        by_name = {}
        for p in self.candidates(sample, {}):
            if p["pid"] not in with_window:
                continue
            app = by_name.setdefault(p["name"].lower(), {"name": p["name"], "pid": p["pid"], "ram_mb": 0, "cpu": 0.0})
            app["ram_mb"] += p["ram_mb"]
            app["cpu"] += p["cpu"]
        # memory in GB and CPU in % weigh about the same
        return sorted(by_name.values(), key=lambda a: -(a["ram_mb"] / 1024 * 10 + a["cpu"]))[: self.s["overload_apps"]]

    def offer_relief(self, sample, now):
        now = self.clock()
        if now - self.alerted.get("overload", -1e12) < self.s["alert_cooldown_minutes"] * 60:
            return None
        apps = self.heavy_apps(sample)
        if not apps:
            return None
        frozen = bool(sample.get("hung"))
        names = ", ".join(f"{a['name'].replace('.exe', '')} ({a['ram_mb'] / 1024:.1f} GB, {a['cpu']:.0f} % CPU)" for a in apps)
        why = tr(f"PC je přetížené (CPU {sample['cpu']:.0f} %, RAM {sample['ram']:.0f} %). Navrhuju postupně uložit a zavřít: {names}.",
                 f"The PC is overloaded (CPU {sample['cpu']:.0f} %, RAM {sample['ram']:.0f} %). I suggest saving and closing, one by one: {names}.")
        why += " " + (tr("PC nereaguje, takže to můžu udělat za tebe.", "The PC is not responding, so I can do it for you.") if frozen else
                      tr("Můžeš to udělat i sám na PC, nebo to potvrď a udělám to já.", "You can also do it yourself on the PC, or confirm and I'll do it."))
        steps = [{"action": "save_and_close_app", "args": {"pid": a["pid"], "app": a["name"]}} for a in apps]  # app: readable in the proposal
        text = self.propose("overload", steps, tr("PC je přetížené", "The PC is overloaded"), why)
        if text and self.s["voice"] and self.speak:
            first = " a ".join(a["name"].replace(".exe", "") for a in apps[:2])
            said = tr(f"Počítač je přetížený. Navrhuju uložit a zavřít {first}. Potvrď to na telefonu nebo v chatu, nebo to udělej sám.",
                      f"The computer is overloaded. I suggest saving and closing {first}. Confirm on your phone or in the chat, or do it yourself.")
            threading.Thread(target=self._say, args=(said,), daemon=True).start()
        return text

    def _say(self, text):
        try:
            self.speak(text)
        except Exception as e:
            self.logger.info(f"monitor voice: {e}")

    def game_started(self):
        """Game mode just switched on: put back everything the monitor still has applied, before game
        mode records the "previous" power plan and priorities, and stay hands-off until it ends."""
        if self.applied:
            for key in list(self.applied):
                self.restore(key)
            self.since = {k: v for k, v in self.since.items() if not k.startswith("cpu:")}

    # --- status and thread ---------------------------------------------------------------------------
    def status_text(self):
        s = self.last
        if not s:
            return tr("Hlídání výkonu ještě nemá data.", "The performance monitor has no data yet.")
        lines = [f"CPU {s['cpu']:.0f} %, RAM {s['ram']:.0f} %"]
        g = s.get("gpu")
        if g:
            lines.append(f"GPU {g.get('load') or 0:.0f} %, {g.get('temperature') or 0:.0f} °C, VRAM {g.get('memory_used_mb') or 0:.0f}/{g.get('memory_total_mb') or 0:.0f} MB"
                         + (tr(", zpomaluje kvůli teplotě", ", thermal throttling") if g.get("thermal_throttle") else ""))
        if s.get("cpu_temp"):
            lines.append(tr(f"Procesor {s['cpu_temp']:.0f} °C", f"CPU {s['cpu_temp']:.0f} °C"))
        for d in s["disks"]:
            lines.append(tr(f"Disk {d['mount']}: volno {d['free_gb']} GB", f"Disk {d['mount']}: {d['free_gb']} GB free"))
        top = sorted(s["processes"], key=lambda p: -p["cpu"])[:3]
        if top:
            lines.append(tr("Nejvíc CPU: ", "Top CPU: ") + ", ".join(f"{p['name']} {p['cpu']:.0f} %" for p in top))
        if s.get("hung"):
            lines.append(tr("Neodpovídá: ", "Not responding: ") + ", ".join(t for _, t in s["hung"]))
        if self.applied:
            lines.append(tr("Dočasné zásahy: ", "Temporary changes: ") + ", ".join(self.applied))
        with self.lock:
            if self.events:
                lines.append(tr("Poslední události:", "Recent events:"))
                lines += [f"  {t} {e}" for t, e in self.events[-5:]]
        return "\n".join(lines)

    def start(self):
        if not self.s["enabled"] or self.thread is not None:
            return None
        self.stop_event.clear()

        def loop():
            next_sample = time.monotonic() + self.s["interval_seconds"]
            # The game signal is checked every 2 s, so a starting game finds the monitor's changes
            # already put back (game mode waits ~5 s before it optimizes).
            while not self.stop_event.wait(2):
                try:
                    if (self.mode_signal() or {}).get("game"):
                        self.game_started()
                    if time.monotonic() >= next_sample:
                        next_sample = time.monotonic() + self.s["interval_seconds"]
                        self.evaluate(self.sample())
                except Exception:
                    self.logger.warning(f"performance monitor: {traceback.format_exc()}")
        self.sample()  # first per-process CPU readings
        self.thread = threading.Thread(target=loop, name="jarvis-monitor", daemon=True)
        self.thread.start()
        return self.thread

    def stop(self):
        self.stop_event.set()
        self.thread = None
        for key in list(self.applied):
            self.restore(key)
