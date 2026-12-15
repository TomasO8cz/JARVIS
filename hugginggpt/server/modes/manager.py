"""Modes decide where JARVIS' notifications go, and game mode also makes room on the PC.

Which mode is on, strongest first:
  1. a command ("herní režim", "jsem ve škole do 14:30") or a detected game, whichever came later;
  2. a calendar event (work shifts: an event titled e.g. "Směna" turns on the work mode);
  3. a schedule (e.g. a two-week school timetable);
  4. the default mode (normal).
"""
import copy
import ntpath
import os
import datetime as dt
import threading
import time

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    from backports.zoneinfo import ZoneInfo  # type: ignore

from apps.common import AppError, StateStore, ask_json, set_language, tr

from . import commands
from .game import GameList, GameWatcher, Optimizer, exe_key
from .notify import CATEGORIES, DESTINATIONS, Ntfy
from .schedule import CalendarTrigger, Schedule, fold
from .signal import DEFAULT_PATH as SIGNAL_PATH, HEARTBEAT_SECONDS, write_signal
from .system import WindowsSystem

DEFAULT_MODES = {
    "normal": {"notifications": {"briefing": "both", "default": "pc"}},
    "game": {"notifications": {"default": "phone"}, "digest_to": "phone"},
    "school": {"notifications": {"urgent": "phone", "calendar": "phone", "reminder": "phone", "briefing": "phone",
                                 "default": "later"}, "digest_to": "phone"},
    "work": {"notifications": {"urgent": "phone", "calendar": "phone", "reminder": "phone", "email": "phone",
                               "briefing": "phone", "default": "later"}, "digest_to": "phone"},
    "night": {"notifications": {"urgent": "phone", "default": "later"}, "digest_to": "both"},
}
LABELS = {"normal": ("normální", "normal"), "game": ("herní", "game"), "school": ("školní", "school"),
          "work": ("pracovní", "work"), "night": ("noční", "night")}
DEST_TEXT = {"pc": ("na PC", "to the PC"), "phone": ("na iPhone", "to the iPhone"), "both": ("na PC i iPhone", "to the PC and iPhone"),
             "later": ("souhrnem po skončení režimu", "as a summary when the mode ends"), "off": ("vůbec", "not at all")}
LLM_SYSTEM = """You control the notification modes of a personal assistant. Modes: {modes}.
Reply with ONLY a JSON object, one of:
{{"action": "set", "mode": "<mode>", "until": "HH:MM" or null, "minutes": number or null}}
{{"action": "auto"}}   (back to the automatic mode: schedule, calendar, games)
{{"action": "status"}}
{{"action": "add_game", "game": "<exe file name or full path, or the game's name>"}}
{{"action": "add_game", "foreground": true}}   (the app in front right now is a game)
{{"action": "remove_game", "game": "<exe or name>"}}
{{"action": "list_games"}}
{{"action": "test_phone"}}
Turning a mode off means {{"action": "set", "mode": "normal"}}."""


def label(mode):
    cs, en = LABELS.get(mode, (mode, mode))
    return tr(cs, en)


def dest_text(dest):
    cs, en = DEST_TEXT.get(dest, (dest, dest))
    return tr(cs, en)


def merged_modes(user):
    modes = copy.deepcopy(DEFAULT_MODES)
    for name, cfg in (user or {}).items():
        if cfg is False:  # `night: false` removes a mode
            modes.pop(name, None)
            continue
        base = modes.setdefault(name, {"notifications": {"default": "pc"}})
        for key, value in (cfg or {}).items():
            if key == "notifications":
                base["notifications"] = {**base.get("notifications", {}), **(value or {})}
            else:
                base[key] = value
    modes.setdefault("normal", copy.deepcopy(DEFAULT_MODES["normal"]))
    for name, cfg in modes.items():
        for category, dest in cfg["notifications"].items():
            if dest not in DESTINATIONS:
                raise ValueError(f"modes.{name}.notifications.{category}: {dest} (use pc, phone, both, later or off)")
    return modes


class ModeManager:
    def __init__(self, settings, logger, system=None, now=None, calendar_source=None, monotonic=time.monotonic,
                 passive=False):
        """passive=True (modes_setup.py): only look, never switch modes or change the PC,
        because the running JARVIS server does that."""
        self.passive = passive
        self.s = dict(settings or {})
        self.name = str(self.s.get("assistant_name") or "ORION")  # assistant_name in the config
        set_language(self.s.get("language") or "cs")
        self.logger = logger
        self.tz = ZoneInfo(self.s.get("timezone") or "Europe/Prague")
        self.now = now or (lambda: dt.datetime.now(self.tz))
        self.system = system or WindowsSystem()
        data_dir = self.s.get("data_dir") or "data/modes"
        self.state = StateStore(f"{data_dir}/state.json")
        self.modes = merged_modes(self.s.get("modes"))
        self.default_mode = self.s.get("default_mode") if self.s.get("default_mode") in self.modes else "normal"
        self.schedules, self.triggers = {}, {}
        for name, cfg in self.modes.items():
            if cfg.get("schedule"):
                self.schedules[name] = Schedule(cfg["schedule"], cfg.get("except_dates"), cfg.get("cycle_start"),
                                                cfg.get("cycle_weeks", 2))
            if (cfg.get("calendar") or {}).get("keywords"):
                self.triggers[name] = CalendarTrigger(cfg["calendar"], calendar_source, logger)
        self.game_cfg = dict(self.s.get("game") or {})
        self.game_cfg.setdefault("assistant_name", self.name)
        self.games = GameList(self.game_cfg.get("games"), f"{data_dir}/games.json", self.game_cfg.get("heavy_apps"))
        self.watcher = GameWatcher(self.games, self.system, int(self.game_cfg.get("exit_grace_seconds", 15)), clock=monotonic)
        self.optimizer = Optimizer(self.game_cfg, self.system, f"{data_dir}/restore.json", logger,
                                   ollama_url=self.s.get("ollama_url"), is_heavy=self.games.is_heavy)
        phone = self.s.get("phone") or {}
        self.phone = Ntfy(phone.get("server"), phone.get("topic"), phone.get("token"), topic_file=f"{data_dir}/phone.json")
        self.lock = threading.RLock()
        self.current = None
        self.reason = ""
        self.last_unload = 0.0
        self.monotonic = monotonic
        self.thread = None
        self.signal_path = self.s.get("signal_file") or SIGNAL_PATH
        self.last_signal = None
        self.apply_at = None  # when the game mode PC changes are due
        self.since = None

    # --- which mode ---
    def _manual(self, now):
        manual = self.state.get("modes", "manual")
        if not manual or manual.get("mode") not in self.modes:
            return None
        until = dt.datetime.fromisoformat(manual["until"]) if manual.get("until") else None
        if until and now >= until:
            if not self.passive:
                self.state.put("modes", "manual", None)
            return None
        return manual

    def resolve(self, now=None):
        """(mode, reason) for this moment."""
        now = now or self.now()
        game = self.watcher.game if "game" in self.modes else None
        manual = self._manual(now)
        if manual and game:
            if manual.get("set_at", 0) >= game["started"]:
                return manual["mode"], "manual"
            return "game", "game:" + game["name"]
        if manual:
            return manual["mode"], "manual"
        if game:
            return "game", "game:" + game["name"]
        for name in self.modes:
            trigger = self.triggers.get(name)
            event = trigger.current(now) if trigger else None
            if event:
                return name, "calendar:" + event.get("title", "")
            if name in self.schedules and self.schedules[name].active(now):
                return name, "schedule"
        return self.default_mode, "default"

    def tick(self):
        """One check: games, schedule, calendar; switch mode and apply/restore when it changes."""
        with self.lock:
            game = self.watcher.check() if "game" in self.modes and self.game_cfg.get("detect", True) else None
            mode, reason = self.resolve()
            if self.passive:
                self.current, self.reason = mode, reason
                return mode
            first = self.current is None
            if mode != self.current:
                self._switch(self.current, mode, reason, game)
            elif self._optimizes(mode):
                if self.apply_at is not None:
                    if self.monotonic() >= self.apply_at:
                        self._apply_game(game)
                elif game and (self.optimizer.journal or {}).get("game", {}) != game:
                    self.optimizer.apply(game)  # a new game process (e.g. launcher -> game)
                self._keep_vram_free()
            self.reason = reason
            if self.last_signal is None or self.monotonic() - self.last_signal >= HEARTBEAT_SECONDS:
                self._write_signal()
            if first and not self._optimizes(mode) and self.optimizer.active:
                self.logger.info("modes: restoring the PC after an unfinished game mode")
                self.optimizer.restore()
            return mode

    def _write_signal(self):
        """The shared mode signal for other processes (modes/signal.py)."""
        game = self.watcher.game if self.current == "game" else None
        try:
            write_signal({"mode": self.current, "reason": self.reason, "game_active": self.current == "game",
                          "game": {k: game[k] for k in ("pid", "name", "exe")} if game else None,
                          "since": self.since}, self.signal_path)
            self.last_signal = self.monotonic()
        except OSError as e:
            self.logger.warning(f"modes: could not write the mode signal: {e}")

    def _optimizes(self, mode):
        return bool(self.modes.get(mode, {}).get("optimize", mode == "game"))

    def _keep_vram_free(self):
        # Something else (e.g. the iPhone connector) may have loaded the local model again.
        if self.game_cfg.get("unload_local_llm", True) and self.monotonic() - self.last_unload > 60:
            self.last_unload = self.monotonic()
            names = self.optimizer.unload_llm_now()
            if names:
                self.logger.info(f"game mode: unloaded {names} from VRAM again")

    def _switch(self, old, new, reason, game):
        self.logger.info(f"modes: {old} -> {new} ({reason})")
        notes = []
        offer_after = False
        if self._optimizes(new) and not (old and self._optimizes(old)):
            # The signal goes out first; the PC changes follow after apply_delay_seconds, so the
            # performance monitor (PC control) can first undo its own changes (power plan, priorities).
            delay = float(self.game_cfg.get("apply_delay_seconds", 5))
            self.apply_at = self.monotonic() + delay
        elif old and self._optimizes(old) and not self._optimizes(new):
            self.apply_at = None
            problems = self.optimizer.restore()
            if problems:
                self.logger.warning(f"game mode: could not undo: {problems}")
            if self.optimizer.offer:
                self.state.put("modes", "offer", {"apps": self.optimizer.offer, "at": self.now().isoformat()})
                self.optimizer.offer = []
                offer_after = True
        self.current = new
        self.reason = reason
        self.since = self.now().isoformat(timespec="seconds")
        self.state.put("modes", "current", {"mode": new, "reason": reason, "at": self.since})
        self._write_signal()
        if old:
            self._flush_held(old)
        if offer_after:
            self._deliver(self.route("system"), "system", tr("Hra skončila", "The game ended"),
                          tr(f"Obnovit, co bylo otevřené? ({self._offer_text()}) Řekni „obnov“, nebo „neobnovuj“.",
                             f"Open again what was open? ({self._offer_text()}) Say \"restore\" or \"don't restore\"."))
        if self.apply_at is not None and self.apply_at <= self.monotonic():
            notes = self._apply_game(game)
        return notes

    def _apply_game(self, game):
        self.apply_at = None
        notes = self.optimizer.apply(game)
        self.last_unload = self.monotonic()
        if self.current == "game" and self.game_cfg.get("announce", True) and self.phone.configured:
            what = game["name"] if game else tr("ručně", "manually")
            self._send_phone(tr(f"{self.name}: herní režim zapnut", f"{self.name}: game mode on"),
                             tr(f"{what}. Oznámení teď chodí sem.", f"{what}. Notifications now come here.")
                             + self._notes_text(notes), "low")
        return notes

    # --- notifications ---
    def route(self, category, mode=None):
        rules = self.modes.get(mode or self.current or self.default_mode, self.modes["normal"])["notifications"]
        return rules.get(category, rules.get("default", "pc"))

    def notify(self, category, title, text, priority="default"):
        """Send a JARVIS notification where the current mode says. Returns where it went."""
        category = "urgent" if priority == "urgent" else (category if category in CATEGORIES else "jarvis")
        with self.lock:
            if self.current is None:
                self.tick()
            dest = self.route(category)
            return self._deliver(dest, category, title, text, priority)

    def _deliver(self, dest, category, title, text, priority="default"):
        if not str(title).startswith(self.name):
            title = f"{self.name}: {title}"  # the phone shows the ntfy topic, the PC shows PowerShell as the sender
        if dest == "off":
            self.logger.info(f"notification dropped ({self.current}): {title}")
            return "off"
        if dest == "later":
            self._hold(category, title, text)
            return "later"
        sent = []
        if dest in ("phone", "both"):
            if self._send_phone(title, text, priority):
                sent.append("phone")
        if dest in ("pc", "both") or (dest == "phone" and not sent and self.current == "normal"):
            if self._send_pc(title, text):
                sent.append("pc")
        if not sent:
            if dest == "phone" and not self.phone.configured:
                self.logger.warning("modes: phone notifications are not set up (python modes_setup.py phone)")
            self._hold(category, title, text)
            return "later"
        return "+".join(sent)

    def _send_phone(self, title, text, priority="default"):
        if not self.phone.configured:
            return False
        try:
            self.phone.send(title, text, priority)
            return True
        except Exception as e:
            self.logger.warning(f"modes: phone notification failed: {e}")
            return False

    def _send_pc(self, title, text):
        try:
            self.system.toast(title, text)
            return True
        except Exception as e:
            self.logger.warning(f"modes: PC notification failed: {e}")
            return False

    def _hold(self, category, title, text):
        held = self.state.get("modes", "held") or []
        held.append({"category": category, "title": title, "text": text, "at": self.now().isoformat(timespec="minutes"),
                     "mode": self.current})
        self.state.put("modes", "held", held[-100:])

    def _flush_held(self, old):
        held = self.state.get("modes", "held") or []
        if not held:
            return
        keep, deliver = [], []
        for item in held:
            dest = self.route(item["category"])
            if dest == "later":
                keep.append(item)
            elif dest != "off":
                deliver.append(item)
        self.state.put("modes", "held", keep)
        if not deliver:
            return
        target = self.modes.get(old, {}).get("digest_to") or self.route("jarvis")
        lines = [f"• {i['at'][11:16]} {i['title']}: {i['text']}"[:400] for i in deliver]
        title = tr(f"{self.name}: co přišlo během režimu {label(old)} ({len(deliver)})",
                   f"{self.name}: while in {label(old)} mode ({len(deliver)})")
        result = self._deliver(target if target != "later" else "both", "jarvis", title, "\n".join(lines))
        if result == "later":  # nothing could be sent; it is held again for next time
            self.logger.warning("modes: summary could not be sent")

    # --- what other parts of JARVIS ask ---
    def in_game(self):
        return self.current == "game"

    def local_llm_policy(self):
        """normal, last_resort (only when Claude and ChatGPT cannot answer) or never."""
        if not self.in_game():
            return "normal"
        value = str(self.game_cfg.get("local_llm_while_gaming", "last_resort")).lower()
        return value if value in ("normal", "last_resort", "never") else "last_resort"

    def blocks_gpu(self):
        return self.in_game() and str(self.game_cfg.get("expert_models_while_gaming", "online")).lower() != "allow"

    def background_paused(self):
        return self.in_game() and bool(self.game_cfg.get("pause_background", True))

    # --- background loop ---
    def start(self):
        if self.thread:
            return self.thread
        interval = max(float(self.game_cfg.get("check_seconds", 5)), 1.0)

        def loop():
            while True:
                try:
                    self.tick()
                except Exception as e:
                    self.logger.warning(f"modes: {e}")
                time.sleep(interval)

        self.thread = threading.Thread(target=loop, name="jarvis-modes", daemon=True)
        self.thread.start()
        return self.thread

    # --- commands ---
    def quick(self, text):
        """Run a short mode command without any LLM call; None if the text is not one."""
        command = commands.parse(text, list(self.modes), self.now())
        return self.handle(command) if command else None

    def run(self, text, llm):
        command = commands.parse(text, list(self.modes), self.now())
        if command is None:
            if llm is None:
                return {"error": tr("Nerozumím příkazu pro režim.", "I don't understand the mode command.")}
            command = ask_json(llm, LLM_SYSTEM.format(modes=", ".join(self.modes)), text)
            if not isinstance(command, dict):
                return {"error": tr("Nerozumím příkazu pro režim.", "I don't understand the mode command.")}
            command = self._from_llm(command)
        return self.handle(command)

    def _from_llm(self, command):
        if command.get("action") == "set":
            now = self.now()
            until = None
            if command.get("minutes"):
                until = now + dt.timedelta(minutes=float(command["minutes"]))
            elif command.get("until"):
                until = commands._duration("do " + str(command["until"]), now)
            command["until"] = until
        return command

    def handle(self, command):
        try:
            action = command.get("action")
            if action == "set":
                return self._set(command["mode"], command.get("until"))
            if action == "auto":
                self.state.put("modes", "manual", None)
                self.tick()
                return {"generated text": tr("Režimy jsou zase automatické. ", "Modes are automatic again. ") + self.status_text()}
            if action == "status":
                self.tick()
                return {"generated text": self.status_text()}
            if action == "add_game":
                return self._add_game(command)
            if action == "remove_game":
                return self._remove_game(command.get("game"))
            if action == "list_games":
                games = self.games.all()
                if not games:
                    return {"generated text": tr("Zatím nemám žádné hry. Spusť hru a řekni „tohle je hra“, nebo „přidej hru název.exe“.",
                                                 "No games yet. Start a game and say \"this is a game\", or \"add game name.exe\".")}
                return {"generated text": tr("Hry: ", "Games: ") + ", ".join(games)}
            if action == "restore_session":
                return self._restore_session()
            if action == "discard_session":
                if not self.state.get("modes", "offer"):
                    raise AppError(tr("Nic čekajícího na obnovení není.", "Nothing is waiting to be restored."))
                self.state.put("modes", "offer", None)
                return {"generated text": tr("Dobře, nechávám to zavřené.", "OK, leaving it closed.")}
            if action == "test_phone":
                if not self.phone.configured:
                    raise AppError(tr("Oznámení na iPhone nejsou nastavená. Na PC spusť: python modes_setup.py phone",
                                      "Phone notifications are not set up. On the PC run: python modes_setup.py phone"))
                self.phone.send(tr(f"{self.name}: zkouška", f"{self.name}: test"), tr("Oznámení na iPhone fungují.", "Phone notifications work."))
                return {"generated text": tr("Zkušební oznámení je odeslané na iPhone.", "A test notification was sent to the iPhone.")}
            raise AppError(tr("Nerozumím příkazu pro režim.", "I don't understand the mode command."))
        except AppError as e:
            return {"error": str(e)}
        except Exception as e:
            self.logger.warning(f"modes command {command}: {e}")
            return {"error": tr(f"Režim se nepodařilo změnit: {e}", f"The mode could not be changed: {e}")}

    def _set(self, mode, until=None):
        if mode not in self.modes:
            raise AppError(tr(f"Režim {mode} není nastavený.", f"The mode {mode} is not configured."))
        now = self.now()
        if until is None:
            until = now + dt.timedelta(hours=float(self.s.get("manual_max_hours", 12)))
        self.state.put("modes", "manual", {"mode": mode, "until": until.isoformat(), "set_at": time.time()})
        notes = []
        with self.lock:
            before = self.current
            self.tick()
        if self.current == "game" and before != "game":
            if self.apply_at is not None:  # wait for the monitor to step back, then apply
                time.sleep(max(self.apply_at - self.monotonic(), 0))
                with self.lock:
                    if self.apply_at is not None:
                        self._apply_game(self.watcher.game)
            notes = (self.optimizer.journal or {}).get("notes", [])
        text = tr(f"Zapnut {label(mode)} režim do {until:%H:%M}. ", f"{label(mode).capitalize()} mode on until {until:%H:%M}. ")
        if mode == self.default_mode:
            text = tr(f"Zapnut {label(mode)} režim (do {until:%H:%M} bez automatického přepínání). ",
                      f"{label(mode).capitalize()} mode on (no automatic switching until {until:%H:%M}). ")
        return {"generated text": text + self.rules_text(mode) + self._notes_text(notes)}

    def _offer_text(self):
        parts = []
        for app in (self.state.get("modes", "offer") or {}).get("apps", []):
            files = app.get("files") or []
            label_ = os.path.splitext(app["name"])[0]
            parts.append(f"{label_}: " + ", ".join(ntpath.basename(f) for f in files[:3]) + ("…" if len(files) > 3 else "")
                         if files else label_)
        return "; ".join(parts)

    def _restore_session(self):
        offer = self.state.get("modes", "offer")
        if not offer or not offer.get("apps"):
            raise AppError(tr("Nic čekajícího na obnovení není.", "Nothing is waiting to be restored."))
        if self.current == "game":
            raise AppError(tr("Hra ještě běží; obnovím to, až skončí.", "The game is still running; I'll restore it after."))
        text = self._offer_text()
        opened, failed = [], []
        for app in offer["apps"]:
            try:
                self.system.reopen(app)
                opened.append(os.path.splitext(app["name"])[0])
            except Exception as e:
                self.logger.warning(f"modes: could not reopen {app['name']}: {e}")
                failed.append(f"{app['name']} ({e})")
        self.state.put("modes", "offer", None)
        result = tr(f"Otevírám znovu: {text}.", f"Opening again: {text}.")
        if failed:
            result += tr(" Nepodařilo se: ", " Failed: ") + ", ".join(failed)
        return {"generated text": result}

    def _add_game(self, command):
        if command.get("foreground"):
            proc = self.system.foreground_process()
            if not proc:
                raise AppError(tr("Nevidím, jaká aplikace je vepředu. Řekni název .exe.",
                                  "I can't see which app is in front. Say the .exe name."))
            game = proc["exe"] or proc["name"]
        else:
            game = (command.get("game") or "").strip()
            if not game:
                raise AppError(tr("Jakou hru? Řekni název .exe, nebo spusť hru a řekni „tohle je hra“.",
                                  "Which game? Say the .exe name, or start the game and say \"this is a game\"."))
            if not game.lower().endswith(".exe"):
                game = self._find_running(game)
        if exe_key(game) in ("explorer.exe", "python.exe", "pythonw.exe"):
            raise AppError(tr(f"{exe_key(game)} nemůže být hra.", f"{exe_key(game)} cannot be a game."))
        added = self.games.add(game)
        self.tick()
        text = tr(f"{game} je teď hra; když ho spustíš, zapne se herní režim.", f"{game} is now a game; starting it turns on game mode.") \
            if added else tr(f"{game} už mezi hrami je.", f"{game} is already a game.")
        if self.current == "game":
            text += tr(" Hra běží, herní režim je zapnutý.", " The game is running, game mode is on.")
        return {"generated text": text}

    def _find_running(self, name):
        key = fold(name).replace(" ", "")
        found = {}
        for proc in self.system.processes():
            pname = fold(proc["name"]).replace(" ", "")
            pexe = fold(proc.get("exe") or "").replace(" ", "")
            if key and (key in pname or key in pexe) and pname not in ("explorer.exe", "python.exe"):
                found[(proc.get("exe") or proc["name"]).lower()] = proc.get("exe") or proc["name"]
        if len(found) == 1:
            return next(iter(found.values()))
        if len(found) > 1:
            raise AppError(tr("Běží víc programů s tímhle názvem: ", "Several running programs match: ")
                           + ", ".join(sorted(found.values())[:5]) + tr(". Řekni přesný název .exe.", ". Say the exact .exe name."))
        raise AppError(tr(f"„{name}“ teď neběží. Spusť hru a řekni „tohle je hra“, nebo řekni název .exe (např. hra.exe).",
                          f"\"{name}\" is not running. Start the game and say \"this is a game\", or say the .exe name."))

    def _remove_game(self, game):
        if not game:
            raise AppError(tr("Jakou hru mám odebrat?", "Which game should I remove?"))
        removed, in_config = self.games.remove(game)
        if in_config:
            return {"generated text": tr(f"{game} je v configu (modes.game.games); odeber ho tam.",
                                         f"{game} is in the config (modes.game.games); remove it there.")}
        if not removed:
            return {"error": tr(f"{game} mezi hrami není.", f"{game} is not a game.")}
        self.tick()
        return {"generated text": tr(f"{game} už není hra.", f"{game} is no longer a game.")}

    # --- texts ---
    def rules_text(self, mode):
        rules = self.modes[mode]["notifications"]
        default = rules.get("default", "pc")
        exceptions = [f"{tr(*CATEGORIES[c]) if c in CATEGORIES else c} {dest_text(d)}" for c, d in rules.items()
                      if c != "default" and d != default]
        text = tr("Oznámení: ", "Notifications: ")
        if exceptions:
            text += ", ".join(exceptions) + tr(", ostatní ", ", the rest ") + dest_text(default)
        else:
            text += tr("všechna ", "all ") + dest_text(default)
        return text + "."

    def _notes_text(self, notes):
        parts = []
        for note in notes or []:
            kind, _, value = note.partition(":")
            if kind == "llm":
                parts.append(tr(f"lokální model uvolněn z grafické karty ({value})", f"local model unloaded from the GPU ({value})"))
            elif kind == "power" and value == "missing":
                parts.append(tr("plán napájení Vysoký výkon na PC není, nechávám ten současný",
                                "the High performance power plan is missing, keeping the current one"))
            elif kind == "power":
                parts.append(tr("plán napájení Vysoký výkon", "High performance power plan"))
            elif kind == "lowered":
                parts.append(tr(f"{self.name} a pomocné programy běží s nižší prioritou ({value})", f"{self.name} and helpers at lower priority ({value})"))
            elif kind == "game":
                parts.append(tr(f"hra má prioritu {value}", f"the game has priority {value}"))
            elif kind == "paused":
                parts.append(tr(f"pozastaveno do konce hry: {value}", f"paused until the game ends: {value}"))
            elif kind == "services":
                parts.append(tr(f"zastavené služby: {value}", f"stopped services: {value}"))
            elif kind == "closed":
                parts.append(tr(f"uloženo a zavřeno: {value} (po hře nabídnu obnovení)", f"saved and closed: {value} (I'll offer to reopen after the game)"))
            elif kind == "minimized":
                parts.append(tr(f"ostatní okna ({value}) shozena na lištu", f"other windows ({value}) minimized to the taskbar"))
            elif kind == "kept":
                parts.append(tr(f"nechávám otevřené, má neuložené změny: {value}", f"left open, it has unsaved changes: {value}"))
            else:
                parts.append(note)
        return (" " + tr("PC: ", "PC: ") + "; ".join(parts) + ".") if parts else ""

    def status_text(self):
        mode = self.current or self.default_mode
        text = tr(f"Režim: {label(mode)}", f"Mode: {label(mode)}")
        kind, _, detail = self.reason.partition(":")
        if kind == "game":
            text += tr(f" (běží {detail})", f" ({detail} is running)")
        elif kind == "calendar":
            text += tr(f" (v kalendáři: {detail})", f" (calendar: {detail})")
        elif kind == "schedule":
            end = self.schedules[mode].end_of_block(self.now()) if mode in self.schedules else None
            text += tr(" (podle rozvrhu", " (by schedule") + (f" {tr('do', 'until')} {end:%H:%M})" if end else ")")
        elif kind == "manual":
            manual = self.state.get("modes", "manual") or {}
            if manual.get("until"):
                text += tr(f" (ručně do {dt.datetime.fromisoformat(manual['until']):%H:%M})",
                           f" (manual until {dt.datetime.fromisoformat(manual['until']):%H:%M})")
        text += ". " + self.rules_text(mode)
        if mode == "game" and self.optimizer.active:
            text += self._notes_text((self.optimizer.journal or {}).get("notes"))
        held = self.state.get("modes", "held") or []
        if held:
            text += tr(f" Čeká {len(held)} oznámení na souhrn.", f" {len(held)} notifications wait for the summary.")
        if not self.phone.configured:
            text += tr(" iPhone zatím není nastavený (python modes_setup.py phone).", " The iPhone is not set up yet (python modes_setup.py phone).")
        return text
