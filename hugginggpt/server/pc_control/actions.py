"""What JARVIS can do on the PC. Each action has a check (`assess_*`: validates the arguments
and gives the risk) and a runner (`do_*`: does it and returns what to say plus how to undo it).
"""
import datetime as dt
import fnmatch
import os
import shutil
import time

from apps.common import AppError, tr

from .policy import FORBIDDEN, HIGH, LOW, PROTECTED_PROCESSES, READ, MESSAGING_APPS, classify_command, fold, norm, sensitive_words

# Shown to the LLM that turns a request into steps (stage pc_command).
CATALOG = {
    # files and folders
    "list_folder": '{"path"}: what is in a folder',
    "find_files": '{"query": part of the name or a pattern like *.pdf, "folder"?: where (default: the user\'s folders), "extension"?, "modified_within_days"?, "larger_than_mb"?}',
    "file_info": '{"path"}: size, dates of a file or folder',
    "read_text_file": '{"path"}: read a text file (txt, md, csv, json, log, code)',
    "create_folder": '{"path"}',
    "write_text_file": '{"path", "text", "mode": "create" | "overwrite" | "append"}',
    "copy": '{"source", "destination": folder or new path}',
    "move": '{"source", "destination": folder or new path}',
    "rename": '{"path", "new_name": the new file name only}',
    "organize_folder": '{"folder", "by": "type" | "extension" | "month"}: sort the files of a folder into subfolders',
    "delete": '{"paths": [..]}: delete files or folders (kept in a trash so they can be restored)',
    "open_file": '{"path"}: open a file or folder in its app',
    # apps and processes
    "start_app": '{"name"}: start an app (also Start menu apps)',
    "list_processes": '{"name"?, "sort": "memory" | "cpu"}: running programs',
    "stop_process": '{"name" or "pid", "force"?: false}: close a running program',
    "save_and_close_app": '{"name" or "pid"}: save the open documents (Ctrl+S) and close the app properly',
    "list_windows": "{}: open windows",
    "window": '{"title": part of the window title, "action": "focus" | "minimize" | "maximize" | "restore" | "close"}',
    "install_app": '{"name": app name or winget id}: install an app with winget',
    "uninstall_app": '{"name"}: uninstall an app with winget',
    "search_apps": '{"query"}: find apps to install (winget)',
    # system
    "system_info": "{}: CPU, memory, disks, graphics card, battery",
    "get_volume": "{}", "set_volume": '{"level": 0-100}', "mute": '{"on": true | false}',
    "get_brightness": "{}", "set_brightness": '{"level": 0-100}',
    "wifi_status": "{}", "wifi_networks": "{}: Wi-Fi networks in range", "wifi_connect": '{"network": saved network name}',
    "wifi_disconnect": "{}",
    "power": '{"action": "lock" | "sleep" | "hibernate" | "shutdown" | "restart" | "sign_out"}',
    "open_settings": '{"page": e.g. display, sound, wifi, bluetooth, update, apps, power, background, notifications, storage, night light}',
    "set_dark_mode": '{"on": true | false}',
    "display_mode": '{"mode": "extend" | "duplicate" | "pc_only" | "second_only"}: several monitors',
    # clipboard, screen, keyboard
    "get_clipboard": "{}", "set_clipboard": '{"text"}',
    "take_screenshot": "{}: save a screenshot and show it",
    "read_screen": '{"question": what to find out from the screen}',
    "type_text": '{"text"}: type into the active window', "press_keys": '{"keys": e.g. "ctrl+s", "win+d", "enter"}',
    "ui_task": '{"goal": what to do in an app, step by step, by looking at the screen and using mouse and keyboard}',
    # commands and history
    "run_command": '{"command", "shell": "powershell" | "cmd"}: only when no other action fits',
    "show_log": '{"count"?: 10}: what the assistant did on the PC',
    # performance
    "performance_status": "{}: current load, temperatures, disks and what the performance monitor did",
    "set_priority": '{"name" or "pid", "priority": "below_normal" | "normal" | "above_normal" | "high"}',
    "power_plan": '{"plan": "balanced" | "high" | "ultimate" | "power_saver"}',
    "gpu_power_limit": '{"watts"}: NVIDIA power limit (lower = cooler and quieter)',
    "unload_local_model": "{}: free RAM/VRAM used by the local model (it loads again when needed)",
    "clean_temp": '{"older_than_days"?: 2}: delete temporary files',
    # full system access (system_access: full)
    "registry_get": '{"key": e.g. HKCU\\Software\\..., "value"?}',
    "registry_set": '{"key", "value", "data", "type": "string" | "dword" | "qword" | "expand_string" | "multi_string"}',
    "registry_delete": '{"key", "value"?: without value the whole key}',
    "service_list": '{"name"?}: Windows services',
    "service_control": '{"name", "action": "start" | "stop" | "restart"}',
    "service_startup": '{"name", "startup": "automatic" | "manual" | "disabled"}',
    "create_restore_point": '{"description"}',
    "drivers_list": "{}: installed drivers and versions",
}
POWER_PLANS = {"balanced": "381b4222-f694-41f0-9685-ff5bb260df2e", "high": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
               "ultimate": "e9a42b02-d5df-448d-aa00-03f14749eb61", "power_saver": "a1841308-3541-4fab-bc81-f71556f20b4a"}
# Services Windows needs to run or stay secure: never stopped or disabled.
CRITICAL_SERVICES = {"rpcss", "dcomlaunch", "rpceptmapper", "lsm", "samss", "eventlog", "plugplay", "power", "profsvc",
                     "schedule", "winmgmt", "cryptsvc", "bfe", "mpssvc", "windefend", "wscsvc", "securityhealthservice",
                     "brokerinfrastructure", "systemeventsbroker", "coremessagingregistrar", "audiosrv", "audioendpointbuilder",
                     "dhcp", "dnscache", "nsi", "lanmanworkstation", "usermanager", "staterepository", "trustedinstaller",
                     "gpsvc", "wuauserv", "sense", "wdnissvc", "vaultsvc", "keyiso", "netlogon", "termservice"}
SYSTEM_ACTIONS = {"registry_set", "registry_delete", "service_control", "service_startup", "install_app", "uninstall_app"}

TEXT_EXT = {".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html", ".css", ".xml", ".yaml", ".yml",
            ".ini", ".cfg", ".bat", ".ps1", ".sh", ".tex", ".srt", ".toml", ".sql", ".java", ".c", ".cpp", ".h", ".cs"}
RUNNABLE_EXT = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".scr", ".com", ".lnk", ".reg",
                ".msix", ".appx", ".appinstaller", ".jar", ".py", ".hta", ".cpl"}
TYPE_FOLDERS = [  # organize_folder by="type"
    (("Obrázky", "Pictures"), {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".svg", ".tif", ".tiff", ".raw"}),
    (("Videa", "Videos"), {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v"}),
    (("Hudba", "Music"), {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"}),
    (("Dokumenty", "Documents"), {".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".xls", ".xlsx", ".csv", ".ods",
                                  ".ppt", ".pptx", ".odp", ".epub"}),
    (("Archivy", "Archives"), {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"}),
    (("Instalace", "Installers"), {".exe", ".msi", ".msix", ".appx"}),
]
SKIP_DIRS = {"appdata", "node_modules", ".git", "$recycle.bin", "__pycache__", ".cache", "venv", ".venv", "windows",
             "program files", "program files (x86)", "programdata"}
# Apps where Ctrl+S makes no sense (browsers keep their tabs, players and chats have nothing to save).
NO_SAVE_APPS = {"chrome", "msedge", "firefox", "opera", "brave", "vivaldi", "spotify", "discord", "steam", "teams", "ms-teams",
                "slack", "telegram", "whatsapp", "vlc", "explorer", "epicgameslauncher", "battle.net", "obs64"}
SAVE_DIALOG_WORDS = ["ulozit jako", "save as", "ulozit soubor", "save file"]
RISKY_KEYS = {"alt+f4": "zavře okno", "shift+delete": "trvale smaže", "delete": "maže", "ctrl+shift+delete": "maže data prohlížeče",
              "ctrl+alt+delete": "", "win+l": ""}


def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def folder_size(path, limit=20000):
    total = count = 0
    for root, dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
            count += 1
            if count > limit:
                return total
    return total


class Actions:
    def __init__(self, settings, policy, journal, system, launcher=None, public_dir="public"):
        self.settings = settings or {}
        self.policy = policy
        self.journal = journal
        self._system = system  # object or a function that builds it on first use
        self._launcher = launcher
        self.public_dir = public_dir
        files = self.settings.get("files") or {}
        self.trash_max_mb = float(files.get("trash_max_mb", 2048))
        commands = self.settings.get("commands") or {}
        self.commands_enabled = commands.get("enabled", True)
        self.command_timeout = int(commands.get("timeout_seconds", 120))
        self.screen_agent = None  # set by PCControl
        self.lenient = False

    @property
    def system(self):
        if callable(self._system):
            self._system = self._system()
        return self._system

    @property
    def launcher(self):
        if self._launcher is None:
            from apps.windows_apps import Launcher
            self._launcher = Launcher(self.settings)
        return self._launcher

    # --- helpers --------------------------------------------------------------------------
    @staticmethod
    def arg(step, name, required=True):
        value = (step.get("args") or {}).get(name)
        if required and (value is None or (isinstance(value, str) and not value.strip())):
            raise AppError(tr(f"Akci {step['action']} chybí „{name}“.", f"The action {step['action']} is missing \"{name}\"."))
        return value

    @staticmethod
    def path(value):
        return os.path.abspath(os.path.expandvars(os.path.expanduser(str(value).strip().strip('"'))))

    def must_exist(self, path):
        # While the whole plan is checked up front, a file may still be made by an earlier step;
        # every step is checked again, strictly, right before it runs.
        if not os.path.exists(path) and not self.lenient:
            raise AppError(tr(f"{path} neexistuje.", f"{path} does not exist."))

    def target(self, source, destination):
        """copy/move: into a folder keeps the name, else the full new path. Never overwrites."""
        dest = self.path(destination)
        if os.path.isdir(dest) or (self.lenient and str(destination).rstrip().endswith(("\\", "/"))):
            dest = os.path.join(dest, os.path.basename(os.path.normpath(source)))
        if os.path.exists(dest):
            raise AppError(tr(f"{dest} už existuje, nic nepřepisuji.", f"{dest} already exists; I don't overwrite anything."))
        return dest

    def worst(self, *risks):
        best = max(risks, key=lambda r: r[0])
        return best

    # --- risk of one step -----------------------------------------------------------------
    def assess(self, step):
        """(risk, reason). Raises AppError for an unknown action or bad arguments."""
        action = step.get("action")
        if action not in CATALOG:
            raise AppError(tr(f"Neznámá akce „{action}“.", f"Unknown action \"{action}\"."))
        step.setdefault("args", {})
        if not isinstance(step["args"], dict):
            raise AppError(tr(f"Akce {action} má špatné argumenty.", f"The action {action} has bad arguments."))
        check = getattr(self, "assess_" + action, None)
        if check:
            return check(step)
        static = {"list_processes": READ, "list_windows": READ, "system_info": READ, "get_volume": READ,
                  "get_brightness": READ, "wifi_status": READ, "wifi_networks": READ, "get_clipboard": READ,
                  "take_screenshot": READ, "read_screen": READ, "show_log": READ, "search_apps": READ,
                  "set_volume": LOW, "mute": LOW, "set_brightness": LOW, "wifi_connect": LOW, "open_settings": LOW,
                  "set_dark_mode": LOW, "display_mode": LOW, "set_clipboard": LOW, "type_text": LOW, "start_app": LOW,
                  "ui_task": LOW, "install_app": HIGH, "uninstall_app": HIGH, "performance_status": READ,
                  "unload_local_model": LOW, "create_restore_point": LOW, "drivers_list": READ}
        if action == "wifi_disconnect":
            return HIGH, tr("odpojí PC od internetu – pak nepůjde ovládat z iPhonu", "disconnects the PC – the iPhone can no longer reach it")
        return static.get(action, HIGH), ""

    def assess_list_folder(self, step):
        return self.policy.read_risk(self.path(self.arg(step, "path")))

    assess_file_info = assess_list_folder

    def assess_read_text_file(self, step):
        return self.policy.read_risk(self.path(self.arg(step, "path")))

    def assess_find_files(self, step):
        self.arg(step, "query")
        folder = self.arg(step, "folder", required=False)
        return self.policy.read_risk(self.path(folder)) if folder else (READ, "")

    def assess_create_folder(self, step):
        return self.policy.change_risk(self.path(self.arg(step, "path")))

    def assess_write_text_file(self, step):
        path = self.path(self.arg(step, "path"))
        self.arg(step, "text")
        mode = (step["args"].get("mode") or "create")
        if mode not in ("create", "overwrite", "append"):
            raise AppError("mode: create | overwrite | append")
        risk = self.policy.change_risk(path)
        if os.path.splitext(path)[1].lower() in RUNNABLE_EXT:
            risk = self.worst(risk, (HIGH, tr("zapisuje spustitelný soubor", "writes a runnable file")))
        return risk

    def _copy_move(self, step):
        source = self.path(self.arg(step, "source"))
        self.must_exist(source)
        dest = self.target(source, self.arg(step, "destination"))
        return source, dest

    def assess_copy(self, step):
        source, dest = self._copy_move(step)
        return self.worst(self.policy.read_risk(source), self.policy.change_risk(dest))

    def assess_move(self, step):
        source, dest = self._copy_move(step)
        return self.worst(self.policy.change_risk(source), self.policy.change_risk(dest))

    def assess_rename(self, step):
        path = self.path(self.arg(step, "path"))
        self.must_exist(path)
        name = str(self.arg(step, "new_name")).strip()
        if os.sep in name or "/" in name or name in (".", ".."):
            raise AppError(tr("Nové jméno nesmí obsahovat cestu.", "The new name must not contain a path."))
        return self.worst(self.policy.change_risk(path), self.policy.change_risk(os.path.join(os.path.dirname(path), name)))

    def assess_organize_folder(self, step):
        folder = self.path(self.arg(step, "folder"))
        if not os.path.isdir(folder) and self.lenient:
            return self.policy.change_risk(folder)
        if not os.path.isdir(folder):
            raise AppError(tr(f"Složka {folder} neexistuje.", f"The folder {folder} does not exist."))
        if (step["args"].get("by") or "type") not in ("type", "extension", "month"):
            raise AppError("by: type | extension | month")
        risk = self.policy.change_risk(folder)
        moves = self.organize_plan(folder, step["args"].get("by") or "type")
        if not moves:
            return risk
        if self.policy.bulk_limit and len(moves) > self.policy.bulk_limit:
            risk = self.worst(risk, (HIGH, tr(f"přesune {len(moves)} souborů", f"moves {len(moves)} files")))
        return risk

    def assess_delete(self, step):
        paths = self.arg(step, "paths")
        paths = [paths] if isinstance(paths, str) else list(paths)
        if not paths:
            raise AppError(tr("Není co smazat.", "Nothing to delete."))
        risk = (HIGH, tr("mazání", "deleting"))
        for p in paths:
            full = self.path(p)
            self.must_exist(full)
            risk = self.worst(risk, self.policy.change_risk(full))
        return risk

    def assess_open_file(self, step):
        path = self.path(self.arg(step, "path"))
        self.must_exist(path)
        if os.path.splitext(path)[1].lower() in RUNNABLE_EXT:
            return HIGH, tr("spouští program nebo instalaci", "runs a program or an installer")
        return self.worst((LOW, ""), self.policy.read_risk(path))

    def assess_stop_process(self, step):
        procs = self.find_processes(step)
        for p in procs:
            name = (p.info.get("name") or "").lower()
            if name in PROTECTED_PROCESSES or p.pid in self.own_pids():
                return FORBIDDEN, tr(f"{name} je součást Windows nebo mě samotného", f"{name} is part of Windows or of the assistant itself")
        return HIGH, tr("neuložená práce v programu se může ztratit", "unsaved work in the program can be lost")

    def assess_save_and_close_app(self, step):
        risk = self.assess_stop_process(step)
        if risk[0] == FORBIDDEN:
            return risk
        return HIGH, tr("zavře aplikaci (předtím uloží, co jde)", "closes the app (saves what it can first)")

    def assess_window(self, step):
        action = self.arg(step, "action")
        self.arg(step, "title")
        if action not in ("focus", "minimize", "maximize", "restore", "close"):
            raise AppError("action: focus | minimize | maximize | restore | close")
        if action == "close":
            return HIGH, tr("neuložená práce v okně se může ztratit", "unsaved work in the window can be lost")
        return LOW, ""

    def assess_press_keys(self, step):
        keys = fold(self.arg(step, "keys")).replace(" ", "")
        if keys in RISKY_KEYS or keys.endswith("+delete"):
            return HIGH, tr("klávesy mohou zavřít okno nebo smazat data", "the keys can close a window or delete data")
        if keys in ("enter", "ctrl+enter", "alt+s"):
            try:
                title = fold(self.system.foreground_title())
            except Exception:
                title = ""
            if any(app in title for app in MESSAGING_APPS):
                return HIGH, tr("Enter v této aplikaci může něco odeslat", "Enter in this app may send something")
        return LOW, ""

    def assess_power(self, step):
        action = self.arg(step, "action")
        if action == "lock":
            return LOW, ""
        if action not in ("sleep", "hibernate", "shutdown", "restart", "sign_out"):
            raise AppError("power action: lock | sleep | hibernate | shutdown | restart | sign_out")
        return HIGH, tr("neuložená práce se může ztratit a PC nepůjde ovládat z iPhonu",
                        "unsaved work can be lost and the iPhone can no longer reach the PC")

    def assess_run_command(self, step):
        if not self.commands_enabled:
            return FORBIDDEN, tr("příkazy jsou vypnuté (pc_control.commands.enabled)", "commands are switched off")
        return classify_command(self.arg(step, "command"), self.policy.private_markers, self.policy.full_access)

    # performance and full system access ------------------------------------------------------------
    def assess_set_priority(self, step):
        if self.arg(step, "priority") not in ("below_normal", "normal", "above_normal", "high", "idle"):
            raise AppError("priority: below_normal | normal | above_normal | high")
        for p in self.find_processes(step):
            if (p.info.get("name") or "").lower() in PROTECTED_PROCESSES:
                return FORBIDDEN, tr("systémový proces", "a system process")
        return LOW, ""

    def assess_power_plan(self, step):
        if self.arg(step, "plan") not in POWER_PLANS:
            raise AppError("plan: " + " | ".join(POWER_PLANS))
        return LOW, ""

    def assess_gpu_power_limit(self, step):
        int(self.arg(step, "watts"))
        return LOW, ""

    def assess_clean_temp(self, step):
        return HIGH, tr("trvale smaže dočasné soubory", "permanently deletes temporary files")

    def reg_scope(self, key):
        k = fold(key).replace("/", "\\").replace("hkey_current_user", "hkcu").replace("hkey_local_machine", "hklm")
        k = k.replace("hkcu:", "hkcu").replace("hklm:", "hklm")
        if k.startswith("hklm\\sam") or k.startswith("hklm\\security"):
            return "secret"
        return "user" if k.startswith("hkcu") else "system"

    def assess_registry_get(self, step):
        return (FORBIDDEN, tr("hesla a klíče Windows", "Windows passwords and keys")) if self.reg_scope(self.arg(step, "key")) == "secret" else (READ, "")

    def assess_registry_set(self, step):
        key = self.arg(step, "key")
        self.arg(step, "value")
        scope = self.reg_scope(key)
        if scope == "user":
            return LOW, ""
        if scope == "secret" or not self.policy.full_access:
            return FORBIDDEN, tr("systémový registr – povolí ho plný přístup (system_access: full)", "system registry – needs full access (system_access: full)")
        if fold(key).replace("hkey_local_machine", "hklm").replace("hklm:", "hklm").startswith("hklm\\system"):
            return HIGH, tr("nastavení spouštění Windows (předtím udělám bod obnovení)", "Windows startup settings (a restore point is made first)")
        return LOW, ""

    def assess_registry_delete(self, step):
        risk = self.assess_registry_set(dict(step, args=dict(step["args"], value=step["args"].get("value") or "-")))
        if risk[0] == LOW and not step["args"].get("value") and self.reg_scope(step["args"]["key"]) != "user":
            return HIGH, tr("maže celý klíč systémového registru", "deletes a whole system registry key")
        return risk

    def assess_service_list(self, step):
        return READ, ""

    def _service_risk(self, step, stopping):
        name = fold(self.arg(step, "name"))
        if not self.policy.full_access:
            return FORBIDDEN, tr("služby Windows – povolí je plný přístup (system_access: full)", "Windows services – need full access")
        if stopping and name in CRITICAL_SERVICES:
            return FORBIDDEN, tr(f"služba {name} je pro Windows nezbytná", f"the service {name} is essential for Windows")
        return LOW, ""

    def assess_service_control(self, step):
        if self.arg(step, "action") not in ("start", "stop", "restart"):
            raise AppError("action: start | stop | restart")
        return self._service_risk(step, step["args"]["action"] != "start")

    def assess_service_startup(self, step):
        if self.arg(step, "startup") not in ("automatic", "manual", "disabled"):
            raise AppError("startup: automatic | manual | disabled")
        return self._service_risk(step, step["args"]["startup"] == "disabled")

    def is_system_change(self, step):
        """A change of Windows itself: a restore point is made before it (system_access: full)."""
        a, args = step.get("action"), step.get("args") or {}
        if a in SYSTEM_ACTIONS:
            return a not in ("registry_set", "registry_delete") or self.reg_scope(args.get("key", "")) != "user"
        if a == "run_command":
            from .policy import _ADMIN_RE
            return any(p.search(str(args.get("command", "")).lower()) for p in _ADMIN_RE)
        for k in ("path", "source", "destination", "folder"):
            if args.get(k) and self.policy.is_system(self.path(args[k])):
                return True
        paths = args.get("paths")
        if paths:
            return any(self.policy.is_system(self.path(p)) for p in ([paths] if isinstance(paths, str) else paths))
        return False

    def assess_set_volume(self, step):
        int(self.arg(step, "level"))
        return LOW, ""

    assess_set_brightness = assess_set_volume

    # --- describing a step for the confirmation message ---------------------------------
    def describe(self, step):
        a, args = step["action"], step.get("args") or {}
        cs = {
            "delete": lambda: "smazat " + ", ".join(args["paths"] if isinstance(args.get("paths"), list) else [str(args.get("paths"))]),
            "stop_process": lambda: f"zavřít program {args.get('name') or args.get('pid')}" + (" (násilně)" if args.get("force") else ""),
            "save_and_close_app": lambda: f"uložit a zavřít {(args.get('app') or args.get('name') or args.get('pid'))}".replace(".exe", ""),
            "power": lambda: {"sleep": "uspat PC", "hibernate": "hibernovat PC", "shutdown": "vypnout PC (za 60 s, jde zrušit)",
                              "restart": "restartovat PC (za 60 s, jde zrušit)", "sign_out": "odhlásit tě z Windows", "lock": "zamknout PC"}.get(args.get("action"), "napájení"),
            "run_command": lambda: f"spustit příkaz ({args.get('shell') or 'powershell'}): {args.get('command')}",
            "install_app": lambda: f"nainstalovat {args.get('name')} (winget)",
            "uninstall_app": lambda: f"odinstalovat {args.get('name')} (winget)",
            "move": lambda: f"přesunout {args.get('source')} → {args.get('destination')}",
            "copy": lambda: f"zkopírovat {args.get('source')} → {args.get('destination')}",
            "rename": lambda: f"přejmenovat {args.get('path')} na {args.get('new_name')}",
            "organize_folder": lambda: f"roztřídit soubory ve {args.get('folder')} podle {args.get('by') or 'type'}",
            "write_text_file": lambda: f"zapsat do souboru {args.get('path')} ({args.get('mode') or 'create'})",
            "create_folder": lambda: f"vytvořit složku {args.get('path')}",
            "open_file": lambda: f"otevřít/spustit {args.get('path')}",
            "window": lambda: f"okno „{args.get('title')}“: {args.get('action')}",
            "wifi_disconnect": lambda: "odpojit Wi-Fi",
            "press_keys": lambda: f"stisknout {args.get('keys')}",
            "read_text_file": lambda: f"přečíst {args.get('path')}",
        }
        if tr("cs", "en") == "cs" and a in cs:
            try:
                return cs[a]()
            except Exception:
                pass
        return f"{a} {args}" if args else a

    # --- running a step --------------------------------------------------------------------
    def execute(self, step, batch_id, ctx=None):
        """{"text": what happened, "undo": [items] (optional), "image": path (optional)}"""
        return getattr(self, "do_" + step["action"])(step["args"], batch_id, ctx or {})

    # files ------------------------------------------------------------------------------
    def do_list_folder(self, args, batch, ctx):
        path = self.path(args["path"])
        if not os.path.isdir(path):
            raise AppError(tr(f"Složka {path} neexistuje.", f"The folder {path} does not exist."))
        entries = sorted(os.scandir(path), key=lambda e: (not e.is_dir(), e.name.lower()))
        lines = []
        for e in entries[:100]:
            try:
                lines.append(f"📁 {e.name}" if e.is_dir() else f"📄 {e.name} ({human_size(e.stat().st_size)})")
            except OSError:
                continue
        more = tr(f"\n… a dalších {len(entries) - 100}", f"\n… and {len(entries) - 100} more") if len(entries) > 100 else ""
        return {"text": f"{path}:\n" + ("\n".join(lines) or tr("(prázdná)", "(empty)")) + more}

    def search_roots(self, folder):
        if folder:
            return [self.path(folder)]
        return [r for r in self.policy.allowed if os.path.isdir(r)]

    def do_find_files(self, args, batch, ctx):
        query = fold(args["query"])
        ext = fold(args.get("extension") or "").lstrip(".")
        days = args.get("modified_within_days")
        min_size = float(args.get("larger_than_mb") or 0) * 1024 * 1024
        since = time.time() - float(days) * 86400 if days else None
        limit = int(args.get("limit") or 30)
        pattern = any(c in query for c in "*?[")
        found, scanned, start = [], 0, time.time()
        for root_dir in self.search_roots(args.get("folder")):
            for root, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if fold(d) not in SKIP_DIRS and not d.startswith(".")]
                for name in files + dirs:
                    scanned += 1
                    n = fold(name)
                    if pattern and not fnmatch.fnmatch(n, query):
                        continue
                    if not pattern and query not in n:
                        continue
                    if ext and not n.endswith("." + ext):
                        continue
                    full = os.path.join(root, name)
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    if since and st.st_mtime < since:
                        continue
                    if min_size and st.st_size < min_size:
                        continue
                    if self.policy.is_private(full):
                        continue
                    found.append((st.st_mtime, full, st.st_size, os.path.isdir(full)))
                if len(found) >= limit * 3 or scanned > 300000 or time.time() - start > 25:
                    break
        found.sort(reverse=True)
        found = found[:limit]
        if not found:
            return {"text": tr(f"Nic jsem nenašel pro „{args['query']}“.", f"Nothing found for \"{args['query']}\"."), "data": []}
        lines = [f"{'📁' if d else '📄'} {p} ({'' if d else human_size(s) + ', '}{dt.datetime.fromtimestamp(m):%d.%m.%Y %H:%M})"
                 for m, p, s, d in found]
        return {"text": tr(f"Našel jsem {len(found)}:\n", f"Found {len(found)}:\n") + "\n".join(lines), "data": [p for _, p, _, _ in found]}

    def do_file_info(self, args, batch, ctx):
        path = self.path(args["path"])
        self.must_exist(path)
        st = os.stat(path)
        size = folder_size(path) if os.path.isdir(path) else st.st_size
        return {"text": f"{path}\n{tr('velikost', 'size')}: {human_size(size)}\n{tr('změněno', 'modified')}: "
                        f"{dt.datetime.fromtimestamp(st.st_mtime):%d.%m.%Y %H:%M}\n{tr('vytvořeno', 'created')}: "
                        f"{dt.datetime.fromtimestamp(st.st_ctime):%d.%m.%Y %H:%M}"}

    def do_read_text_file(self, args, batch, ctx):
        path = self.path(args["path"])
        self.must_exist(path)
        if os.path.splitext(path)[1].lower() not in TEXT_EXT:
            raise AppError(tr("Umím číst jen textové soubory (Word a Excel čtu přes aplikace).",
                              "I can only read text files (Word, Excel and PDF are read by the app tasks)."))
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(int(args.get("max_chars") or 6000))
        return {"text": f"{path}:\n{text}"}

    def do_create_folder(self, args, batch, ctx):
        path = self.path(args["path"])
        if os.path.isdir(path):
            return {"text": tr(f"Složka {path} už existuje.", f"The folder {path} already exists.")}
        os.makedirs(path)
        return {"text": tr(f"Vytvořil jsem složku {path}.", f"Created the folder {path}."), "undo": [{"type": "rmdir", "path": path}]}

    def do_write_text_file(self, args, batch, ctx):
        path = self.path(args["path"])
        mode = args.get("mode") or "create"
        exists = os.path.exists(path)
        if exists and mode == "create":
            raise AppError(tr(f"{path} už existuje (pro přepsání řekni „přepiš“).", f"{path} already exists (say overwrite to replace it)."))
        undo = []
        if exists:
            backup = self.journal.trash_path(batch, path)
            shutil.copy2(path, backup)
            undo.append({"type": "restore_copy", "path": path, "backup": backup})
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            undo.append({"type": "remove_new", "path": path})
        with open(path, "a" if mode == "append" else "w", encoding="utf-8") as f:
            f.write(str(args["text"]))
        return {"text": tr(f"Zapsáno do {path}.", f"Written to {path}."), "undo": undo}

    def do_copy(self, args, batch, ctx):
        source = self.path(args["source"])
        dest = self.target(source, args["destination"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isdir(source):
            shutil.copytree(source, dest)
        else:
            shutil.copy2(source, dest)
        return {"text": tr(f"Zkopírováno: {source} → {dest}", f"Copied: {source} → {dest}"), "undo": [{"type": "remove_new", "path": dest}]}

    def do_move(self, args, batch, ctx):
        source = self.path(args["source"])
        dest = self.target(source, args["destination"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(source, dest)
        return {"text": tr(f"Přesunuto: {source} → {dest}", f"Moved: {source} → {dest}"), "undo": [{"type": "move", "from": dest, "to": source}]}

    def do_rename(self, args, batch, ctx):
        path = self.path(args["path"])
        new = os.path.join(os.path.dirname(path), str(args["new_name"]).strip())
        if os.path.exists(new):
            raise AppError(tr(f"{new} už existuje.", f"{new} already exists."))
        os.rename(path, new)
        return {"text": tr(f"Přejmenováno na {os.path.basename(new)}.", f"Renamed to {os.path.basename(new)}."),
                "undo": [{"type": "move", "from": new, "to": path}]}

    def organize_plan(self, folder, by):
        moves = []
        for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
            if not entry.is_file() or entry.name.startswith(".") or entry.name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            ext = os.path.splitext(entry.name)[1].lower()
            if by == "extension":
                sub = ext.lstrip(".").upper() or tr("Bez přípony", "No extension")
            elif by == "month":
                sub = dt.datetime.fromtimestamp(entry.stat().st_mtime).strftime("%Y-%m")
            else:
                sub = next((tr(*names) for names, exts in TYPE_FOLDERS if ext in exts), tr("Ostatní", "Other"))
            moves.append((entry.path, os.path.join(folder, sub, entry.name)))
        return moves

    def do_organize_folder(self, args, batch, ctx):
        folder = self.path(args["folder"])
        moves = self.organize_plan(folder, args.get("by") or "type")
        undo, created, counts = [], [], {}
        for source, dest in moves:
            sub = os.path.dirname(dest)
            if not os.path.isdir(sub):
                os.makedirs(sub)
                created.append(sub)
            if os.path.exists(dest):
                continue
            shutil.move(source, dest)
            undo.append({"type": "move", "from": dest, "to": source})
            counts[os.path.basename(sub)] = counts.get(os.path.basename(sub), 0) + 1
        undo = [{"type": "rmdir", "path": p} for p in created] + undo  # undone last, once empty
        if not counts:
            return {"text": tr("Ve složce nebylo co třídit.", "There was nothing to sort in the folder.")}
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
        return {"text": tr(f"Roztříděno {sum(counts.values())} souborů ({summary}).", f"Sorted {sum(counts.values())} files ({summary})."), "undo": undo}

    def do_delete(self, args, batch, ctx):
        paths = args["paths"]
        paths = [paths] if isinstance(paths, str) else paths
        undo, done = [], []
        for p in paths:
            path = self.path(p)
            size = folder_size(path) if os.path.isdir(path) else os.path.getsize(path)
            if size > self.trash_max_mb * 1024 * 1024:
                try:
                    from send2trash import send2trash
                except ImportError:
                    raise AppError(tr(f"{path} je moc velký pro můj koš a chybí send2trash (pip install send2trash).",
                                      f"{path} is too big for my trash and send2trash is missing."))
                send2trash(path)
                done.append(path + tr(" (do Koše Windows)", " (to the Windows Recycle Bin)"))
                undo.append({"type": "recycle_bin", "path": path})
            else:
                kept = self.journal.trash_path(batch, path)
                shutil.move(path, kept)
                done.append(path)
                undo.append({"type": "move", "from": kept, "to": path})
        return {"text": tr("Smazáno (dá se vrátit: „vrať to“): ", "Deleted (can be restored: \"undo\"): ") + ", ".join(done), "undo": undo}

    def do_open_file(self, args, batch, ctx):
        path = self.path(args["path"])
        self.system.open(path)
        return {"text": tr(f"Otevírám {path}.", f"Opening {path}.")}

    # apps and processes ------------------------------------------------------------------------
    def do_start_app(self, args, batch, ctx):
        target = self.launcher.resolve(args["name"])
        self.launcher.open(target)
        return {"text": tr(f"Spouštím {args['name']}.", f"Starting {args['name']}.")}

    @staticmethod
    def own_pids():
        import psutil
        pids = {os.getpid()}
        try:
            for parent in psutil.Process().parents():
                pids.add(parent.pid)
        except Exception:
            pass
        return pids

    def find_processes(self, step):
        import psutil
        args = step["args"]
        pid, name = args.get("pid"), fold(args.get("name") or "")
        if not pid and not name:
            raise AppError(tr("Řekni, který program zavřít.", "Say which program to close."))
        out = []
        for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            pname = fold(p.info.get("name") or "")
            if (pid and p.pid == int(pid)) or (name and (pname == name or pname == name + ".exe" or pname.startswith(name))):
                out.append(p)
        if not out:
            raise AppError(tr(f"Program {args.get('name') or pid} neběží.", f"{args.get('name') or pid} is not running."))
        return out

    def do_list_processes(self, args, batch, ctx):
        import psutil
        sort = args.get("sort") or "memory"
        name = fold(args.get("name") or "")
        procs = []
        for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            if name and name not in fold(p.info.get("name") or ""):
                continue
            mem = p.info.get("memory_info")
            procs.append((p.info.get("cpu_percent") or 0, mem.rss if mem else 0, p.info.get("name"), p.pid))
        if sort == "cpu":
            psutil.cpu_percent(None)
            procs.sort(key=lambda x: -x[0])
        else:
            procs.sort(key=lambda x: -x[1])
        lines = [f"{n} (PID {pid}): {human_size(mem)} RAM, CPU {cpu:.0f} %" for cpu, mem, n, pid in procs[:int(args.get("limit") or 15)]]
        return {"text": "\n".join(lines) or tr("Nic takového neběží.", "Nothing like that is running.")}

    def do_stop_process(self, args, batch, ctx):
        import psutil
        procs = self.find_processes({"args": args})
        undo, names = [], []
        for p in procs:
            if (p.info.get("name") or "").lower() in PROTECTED_PROCESSES or p.pid in self.own_pids():
                continue  # checked again right before stopping
            exe = p.info.get("exe")
            try:
                p.kill() if args.get("force") else p.terminate()
            except psutil.NoSuchProcess:
                continue
            names.append(p.info.get("name"))
            if exe and exe not in [u["exe"] for u in undo]:
                undo.append({"type": "start", "exe": exe})
        psutil.wait_procs(procs, timeout=5)
        still = [p for p in procs if p.is_running()]
        text = tr(f"Zavřeno: {', '.join(sorted(set(names)))}.", f"Closed: {', '.join(sorted(set(names)))}.")
        if still:
            text += tr(" Některé ještě běží (možná se ptají na uložení) – můžeš říct „zavři násilně“.",
                       " Some are still running (maybe asking to save) – you can say \"force close\".")
        return {"text": text, "undo": undo}

    def do_save_and_close_app(self, args, batch, ctx):
        """App by app: focus its window, Ctrl+S (not for browsers and players), close it gently.
        Stops at a "Save as" or "Do you want to save" question: that one is for Tomáš."""
        procs = self.find_processes({"args": args})
        pids = {p.pid for p in procs if (p.info.get("name") or "").lower() not in PROTECTED_PROCESSES and p.pid not in self.own_pids()}
        name = procs[0].info.get("name") or str(args.get("name") or args.get("pid"))
        windows = [w for w in self.system.list_windows() if w.get("pid") in pids]
        saves = fold(name).replace(".exe", "") not in NO_SAVE_APPS
        undo, report = [], []
        exe = procs[0].info.get("exe")
        for w in windows:
            title = w["title"]
            try:
                self.system.window_action(title, "focus")
            except AppError:
                continue
            time.sleep(0.4)
            if saves:
                self.system.press_keys("ctrl+s")
                time.sleep(1.5)
                now = self.system.foreground_title()
                if now != title and any(k in fold(now) for k in SAVE_DIALOG_WORDS):
                    self.system.press_keys("esc")
                    report.append(tr(f"„{title}“ ještě nemá kam se uložit – nechávám ho otevřené pro tebe",
                                     f"\"{title}\" has nowhere to be saved yet – left open for you"))
                    continue
            self.system.window_action(title, "close")
            time.sleep(1.0)
            now = self.system.foreground_title()
            if any(k in fold(now) for k in SAVE_DIALOG_WORDS + ["chcete", "do you want", "neulozen", "unsaved"]):
                report.append(tr(f"„{title}“ se ptá na uložení – rozhodni prosím ty", f"\"{title}\" asks about saving – please decide"))
                continue
            report.append(tr(f"„{title}“ uloženo a zavřeno" if saves else f"„{title}“ zavřeno", f"\"{title}\" saved and closed" if saves else f"\"{title}\" closed"))
        if not windows:
            report.append(tr(f"{name} nemá otevřené okno, nic nezavírám.", f"{name} has no open window; not closing it."))
        elif exe:
            undo.append({"type": "start", "exe": exe})
        return {"text": "\n".join(report), "undo": undo}

    def do_list_windows(self, args, batch, ctx):
        return {"text": "\n".join(w["title"] for w in self.system.list_windows()) or tr("Žádná okna.", "No windows.")}

    def do_window(self, args, batch, ctx):
        title = self.system.window_action(args["title"], args["action"])
        return {"text": tr(f"Okno „{title}“: hotovo ({args['action']}).", f"Window \"{title}\": done ({args['action']}).")}

    def do_search_apps(self, args, batch, ctx):
        code, out = self.system.winget(["search", str(args["query"]), "--accept-source-agreements"], timeout=120)
        return {"text": out.strip()[:3000]}

    def do_install_app(self, args, batch, ctx):
        name = str(args["name"])
        code, out = self.system.winget(["install", name, "--accept-package-agreements", "--accept-source-agreements", "--silent"])
        if code != 0:
            raise AppError(tr(f"Instalace {name} se nepovedla: ", f"Installing {name} failed: ") + out.strip()[-800:])
        return {"text": tr(f"Nainstalováno: {name}.", f"Installed: {name}."), "undo": [{"type": "uninstall", "name": name}]}

    def do_uninstall_app(self, args, batch, ctx):
        name = str(args["name"])
        code, out = self.system.winget(["uninstall", name, "--silent"])
        if code != 0:
            raise AppError(tr(f"Odinstalace {name} se nepovedla: ", f"Uninstalling {name} failed: ") + out.strip()[-800:])
        return {"text": tr(f"Odinstalováno: {name}.", f"Uninstalled: {name}.")}

    # system --------------------------------------------------------------------------------------
    def do_system_info(self, args, batch, ctx):
        import psutil
        mem = psutil.virtual_memory()
        lines = [f"CPU: {psutil.cpu_percent(interval=0.5):.0f} %", f"RAM: {human_size(mem.used)} / {human_size(mem.total)} ({mem.percent:.0f} %)"]
        for part in psutil.disk_partitions():
            try:
                u = psutil.disk_usage(part.mountpoint)
                lines.append(tr(f"Disk {part.mountpoint}: volno {human_size(u.free)} z {human_size(u.total)}",
                                f"Disk {part.mountpoint}: {human_size(u.free)} free of {human_size(u.total)}"))
            except (OSError, PermissionError):
                continue
        gpu = None
        try:
            gpu = self.system.gpu_info()
        except Exception:
            pass
        if gpu:
            lines.append(f"GPU {gpu['name']}: {gpu['load']} %, VRAM {gpu['memory_used_mb']} / {gpu['memory_total_mb']} MB, {gpu['temperature']} °C")
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if battery:
            lines.append(tr(f"Baterie: {battery.percent:.0f} %", f"Battery: {battery.percent:.0f} %"))
        up = dt.timedelta(seconds=int(time.time() - psutil.boot_time()))
        lines.append(tr(f"Zapnuto: {up}", f"Up: {up}"))
        return {"text": "\n".join(lines)}

    def do_get_volume(self, args, batch, ctx):
        level, muted = self.system.get_volume()
        return {"text": tr(f"Hlasitost {level} %", f"Volume {level} %") + (tr(" (ztlumeno)", " (muted)") if muted else "")}

    def do_set_volume(self, args, batch, ctx):
        old, _ = self.system.get_volume()
        self.system.set_volume(int(args["level"]))
        return {"text": tr(f"Hlasitost {int(args['level'])} %.", f"Volume {int(args['level'])} %."), "undo": [{"type": "volume", "level": old}]}

    def do_mute(self, args, batch, ctx):
        _, old = self.system.get_volume()
        on = bool(args.get("on", True))
        self.system.set_mute(on)
        return {"text": tr("Ztlumeno." if on else "Zvuk zapnut.", "Muted." if on else "Unmuted."), "undo": [{"type": "mute", "on": old}]}

    def do_get_brightness(self, args, batch, ctx):
        return {"text": tr(f"Jas {self.system.get_brightness()} %", f"Brightness {self.system.get_brightness()} %")}

    def do_set_brightness(self, args, batch, ctx):
        old = self.system.get_brightness()
        self.system.set_brightness(int(args["level"]))
        return {"text": tr(f"Jas {int(args['level'])} %.", f"Brightness {int(args['level'])} %."), "undo": [{"type": "brightness", "level": old}]}

    def do_wifi_status(self, args, batch, ctx):
        s = self.system.wifi_status()
        if not s["connected"]:
            return {"text": tr("Wi-Fi není připojená.", "Wi-Fi is not connected.")}
        return {"text": tr(f"Připojeno k {s['network']}", f"Connected to {s['network']}") + (f" ({s['signal']} %)" if s.get("signal") else "")}

    def do_wifi_networks(self, args, batch, ctx):
        nets = self.system.wifi_networks()
        return {"text": tr("Sítě v dosahu: ", "Networks in range: ") + (", ".join(nets) or "-")}

    def do_wifi_connect(self, args, batch, ctx):
        old = self.system.wifi_status().get("network")
        self.system.wifi_connect(str(args["network"]))
        return {"text": tr(f"Připojuji k {args['network']}.", f"Connecting to {args['network']}."),
                "undo": [{"type": "wifi", "network": old}] if old else []}

    def do_wifi_disconnect(self, args, batch, ctx):
        old = self.system.wifi_status().get("network")
        self.system.wifi_disconnect()
        return {"text": tr("Wi-Fi odpojena.", "Wi-Fi disconnected."), "undo": [{"type": "wifi", "network": old}] if old else []}

    def do_power(self, args, batch, ctx):
        action = args["action"]
        self.system.power(action)
        texts = {"lock": tr("PC zamčeno.", "PC locked."), "sleep": tr("Uspávám PC.", "Putting the PC to sleep."),
                 "hibernate": tr("Hibernuji PC.", "Hibernating the PC."),
                 "shutdown": tr("PC se vypne za 60 s. Zrušit: „vrať to“.", "The PC shuts down in 60 s. Cancel: \"undo\"."),
                 "restart": tr("PC se restartuje za 60 s. Zrušit: „vrať to“.", "The PC restarts in 60 s. Cancel: \"undo\"."),
                 "sign_out": tr("Odhlašuji.", "Signing out.")}
        undo = [{"type": "cancel_shutdown"}] if action in ("shutdown", "restart") else []
        return {"text": texts[action], "undo": undo}

    def do_open_settings(self, args, batch, ctx):
        from .system_windows import SETTINGS_PAGES
        page = fold(args["page"])
        uri = SETTINGS_PAGES.get(page, page.replace(" ", ""))
        self.system.open_settings(uri)
        return {"text": tr(f"Otevírám nastavení: {args['page']}.", f"Opening settings: {args['page']}.")}

    def do_set_dark_mode(self, args, batch, ctx):
        old = self.system.get_dark_mode()
        on = bool(args.get("on", True))
        self.system.set_dark_mode(on)
        return {"text": tr("Tmavý režim zapnut." if on else "Světlý režim zapnut.", "Dark mode on." if on else "Light mode on."),
                "undo": [{"type": "dark_mode", "on": old}]}

    def do_display_mode(self, args, batch, ctx):
        from .system_windows import DISPLAY_MODES
        mode = args.get("mode")
        if mode not in DISPLAY_MODES:
            raise AppError("mode: extend | duplicate | pc_only | second_only")
        self.system.display_mode(mode)
        return {"text": tr(f"Režim obrazovek: {mode}.", f"Display mode: {mode}.")}

    # clipboard, screen, keyboard -------------------------------------------------------------------
    def do_get_clipboard(self, args, batch, ctx):
        text = self.system.get_clipboard() or ""
        return {"text": tr("Ve schránce: ", "Clipboard: ") + (text[:3000] or tr("(prázdná)", "(empty)"))}

    def do_set_clipboard(self, args, batch, ctx):
        old = self.system.get_clipboard()
        self.system.set_clipboard(str(args["text"]))
        return {"text": tr("Zkopírováno do schránky.", "Copied to the clipboard."), "undo": [{"type": "clipboard", "text": old}]}

    def screenshot_file(self, prefix="screen"):
        folder = os.path.join(self.public_dir, "images")
        os.makedirs(folder, exist_ok=True)
        name = f"{prefix}-{dt.datetime.now():%Y%m%d-%H%M%S-%f}.png"
        return os.path.join(folder, name), f"/images/{name}"

    def do_take_screenshot(self, args, batch, ctx):
        path, url = self.screenshot_file()
        self.system.screenshot(path)
        return {"text": tr(f"Snímek obrazovky: {url}", f"Screenshot: {url}"), "image": url}

    def do_read_screen(self, args, batch, ctx):
        vision = ctx.get("vision")
        if vision is None:
            raise AppError(tr("Čtení obrazovky potřebuje Clauda (s obrázky).", "Reading the screen needs Claude (with images)."))
        path, url = self.screenshot_file("read")
        self.system.screenshot(path)
        answer = vision("You see a screenshot of the user's Windows PC. Answer the question about it briefly, in "
                        + tr("Czech", "English") + ". Never repeat passwords or payment card numbers.", str(args["question"]), path)
        return {"text": str(answer).strip()}

    def do_type_text(self, args, batch, ctx):
        self.system.type_text(str(args["text"]))
        return {"text": tr("Napsáno.", "Typed.")}

    def do_press_keys(self, args, batch, ctx):
        self.system.press_keys(str(args["keys"]))
        return {"text": tr(f"Stisknuto {args['keys']}.", f"Pressed {args['keys']}.")}

    def do_ui_task(self, args, batch, ctx):
        if (ctx.get("monitor") is not None and (ctx["monitor"].mode_signal() or {}).get("game")):
            raise AppError(tr("Teď hraješ – myší a klávesnicí do hry nesahám. Řekni mi to po hře, nebo vypni herní režim.",
                              "You are gaming – I won't take over mouse and keyboard now. Ask me after the game or turn game mode off."))
        if self.screen_agent is None:
            raise AppError(tr("Ovládání aplikací přes obrazovku je vypnuté.", "Operating apps through the screen is off."))
        return self.screen_agent.run(str(args["goal"]), batch, ctx)

    # commands and history ---------------------------------------------------------------------------
    def do_run_command(self, args, batch, ctx):
        shell = args.get("shell") or "powershell"
        code, out = self.system.run_command(str(args["command"]), shell=shell, timeout=self.command_timeout)
        out = out.strip()
        if len(out) > 4000:
            out = out[:4000] + "\n…"
        status = tr("Hotovo", "Done") if code == 0 else tr(f"Skončilo s chybou {code}", f"Exited with code {code}")
        return {"text": f"{status}:\n{out}" if out else status}

    def do_show_log(self, args, batch, ctx):
        entries = self.journal.recent(int(args.get("count") or 10))
        if not entries:
            return {"text": tr("Zatím jsem na PC nic nedělal.", "I haven't done anything on the PC yet.")}
        lines = [f"{e['time'][5:16].replace('T', ' ')} {e.get('status', '')}: {e.get('summary') or e.get('action')}" for e in entries]
        return {"text": "\n".join(lines)}

    # performance --------------------------------------------------------------------------------------
    def do_performance_status(self, args, batch, ctx):
        monitor = ctx.get("monitor")
        if monitor is not None and monitor.last:
            return {"text": monitor.status_text()}
        return self.do_system_info(args, batch, ctx)

    def do_set_priority(self, args, batch, ctx):
        undo, names = [], []
        for p in self.find_processes({"args": args}):
            if (p.info.get("name") or "").lower() in PROTECTED_PROCESSES:
                continue
            old = self.system.get_priority(p.pid)
            self.system.set_priority(p.pid, args["priority"])
            undo.append({"type": "priority", "pid": p.pid, "priority": old})
            names.append(p.info.get("name"))
        return {"text": tr(f"Priorita {args['priority']}: {', '.join(sorted(set(names)))}.", f"Priority {args['priority']}: {', '.join(sorted(set(names)))}."), "undo": undo}

    def do_power_plan(self, args, batch, ctx):
        old = self.system.active_power_plan()
        guid = POWER_PLANS[args["plan"]]
        if old == guid:
            return {"text": tr(f"Režim napájení už je {args['plan']}.", f"The power plan already is {args['plan']}.")}
        if guid not in self.system.power_plans():
            raise AppError(tr(f"Režim napájení {args['plan']} v tomto PC není.", f"This PC has no {args['plan']} power plan."))
        self.system.set_power_plan(guid)
        return {"text": tr(f"Režim napájení: {args['plan']}.", f"Power plan: {args['plan']}."), "undo": [{"type": "power_plan", "guid": old}] if old else []}

    def do_gpu_power_limit(self, args, batch, ctx):
        stats = self.system.gpu_stats() or {}
        old = stats.get("power_limit_w")
        self.system.set_gpu_power_limit(int(args["watts"]))
        return {"text": tr(f"Limit výkonu grafiky {int(args['watts'])} W.", f"GPU power limit {int(args['watts'])} W."),
                "undo": [{"type": "gpu_power_limit", "watts": old}] if old else []}

    def do_unload_local_model(self, args, batch, ctx):
        import requests
        url = (self.settings.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
        try:
            loaded = requests.get(f"{url}/api/ps", timeout=5).json().get("models") or []
        except Exception:
            return {"text": tr("Lokální model neběží.", "The local model is not running.")}
        for m in loaded:
            requests.post(f"{url}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=15)
        names = ", ".join(m["name"] for m in loaded)
        return {"text": tr(f"Uvolněno: {names}." if loaded else "Žádný model nebyl načtený.", f"Unloaded: {names}." if loaded else "No model was loaded.")}

    def do_clean_temp(self, args, batch, ctx):
        import tempfile
        limit = time.time() - float(args.get("older_than_days") or 2) * 86400
        roots = {tempfile.gettempdir(), os.path.expandvars(r"%LOCALAPPDATA%\Temp")}
        freed = count = 0
        for root in roots:
            if not os.path.isdir(root):
                continue
            for dirpath, dirs, files in os.walk(root, topdown=False):
                for f in files:
                    path = os.path.join(dirpath, f)
                    try:
                        st = os.stat(path)
                        if st.st_mtime < limit:
                            os.remove(path)
                            freed += st.st_size
                            count += 1
                    except OSError:
                        continue  # in use
                for d in dirs:
                    try:
                        os.rmdir(os.path.join(dirpath, d))
                    except OSError:
                        pass
        return {"text": tr(f"Smazáno {count} dočasných souborů, uvolněno {human_size(freed)}.", f"Deleted {count} temp files, freed {human_size(freed)}.")}

    # full system access ------------------------------------------------------------------------------
    def do_registry_get(self, args, batch, ctx):
        result = self.system.registry_get(args["key"], args.get("value"))
        if result is None:
            return {"text": tr("V registru to není.", "Not in the registry.")}
        if isinstance(result, dict):
            return {"text": "\n".join(f"{k or '(výchozí)'} = {v}" for k, v in list(result.items())[:100]) or tr("(prázdný klíč)", "(empty key)")}
        return {"text": f"{args['value']} = {result[0]} ({result[1]})"}

    def do_registry_set(self, args, batch, ctx):
        key, value = args["key"], args["value"]
        old = self.system.registry_get(key, value)
        self.system.registry_set(key, value, args["data"], args.get("type") or "string")
        return {"text": tr(f"Registr: {key}\\{value} = {args['data']}", f"Registry: {key}\\{value} = {args['data']}"),
                "undo": [{"type": "registry_value", "key": key, "value": value, "old": list(old) if old else None}]}

    def do_registry_delete(self, args, batch, ctx):
        key, value = args["key"], args.get("value")
        backup = self.journal.trash_path(batch, "registry.reg")
        self.system.registry_export(key, backup)
        if value:
            old = self.system.registry_get(key, value)
            self.system.registry_delete_value(key, value)
            undo = [{"type": "registry_value", "key": key, "value": value, "old": list(old) if old else None}]
        else:
            self.system.registry_delete_key(key)
            undo = [{"type": "registry_import", "path": backup}]
        return {"text": tr(f"Smazáno z registru (záloha {backup}).", f"Deleted from the registry (backup {backup})."), "undo": undo}

    def do_service_list(self, args, batch, ctx):
        services = self.system.services(args.get("name"))
        lines = [f"{s['display_name']} ({s['name']}): {s['status']}, {s['start_type']}" for s in services[:60]]
        return {"text": "\n".join(lines) or tr("Žádná taková služba.", "No such service.")}

    def _service(self, name):
        found = [s for s in self.system.services(name) if fold(s["name"]) == fold(name) or fold(s["display_name"]) == fold(name)]
        if not found:
            found = self.system.services(name)
        if len(found) != 1:
            raise AppError(tr(f"Služba „{name}“: nalezeno {len(found)}, upřesni název.", f"Service \"{name}\": {len(found)} found, be more specific."))
        return found[0]

    def do_service_control(self, args, batch, ctx):
        s = self._service(args["name"])
        if fold(s["name"]) in CRITICAL_SERVICES and args["action"] != "start":
            raise AppError(tr("Tuhle službu Windows potřebují.", "Windows needs this service."))
        was_running = s["status"] == "running"
        self.system.service_control(s["name"], args["action"])
        undo = [{"type": "service_state", "name": s["name"], "running": was_running}] if args["action"] != "restart" else []
        return {"text": tr(f"Služba {s['display_name']}: {args['action']}.", f"Service {s['display_name']}: {args['action']}."), "undo": undo}

    def do_service_startup(self, args, batch, ctx):
        s = self._service(args["name"])
        if fold(s["name"]) in CRITICAL_SERVICES and args["startup"] == "disabled":
            raise AppError(tr("Tuhle službu Windows potřebují.", "Windows needs this service."))
        old = s["start_type"]
        self.system.service_startup(s["name"], args["startup"])
        return {"text": tr(f"Služba {s['display_name']} se spouští: {args['startup']}.", f"Service {s['display_name']} starts: {args['startup']}."),
                "undo": [{"type": "service_startup", "name": s["name"], "startup": old}]}

    def do_create_restore_point(self, args, batch, ctx):
        self.system.create_restore_point(str(args.get("description") or "ORION"))
        return {"text": tr("Bod obnovení vytvořen.", "Restore point created.")}

    def do_drivers_list(self, args, batch, ctx):
        return {"text": self.system.drivers().strip()[:4000]}

    # --- undo ---------------------------------------------------------------------------------------
    def undo(self, item):
        t = item["type"]
        if t == "move":
            if os.path.exists(item["to"]):
                raise AppError(tr(f"{item['to']} už zase existuje, nepřepisuji ho.", f"{item['to']} exists again; not overwriting it."))
            os.makedirs(os.path.dirname(item["to"]), exist_ok=True)
            shutil.move(item["from"], item["to"])
            return tr(f"vráceno {item['to']}", f"restored {item['to']}")
        if t == "rmdir":
            try:
                os.rmdir(item["path"])
            except OSError:
                return tr(f"složka {item['path']} zůstala (není prázdná)", f"left {item['path']} (not empty)")
            return tr(f"odstraněna složka {item['path']}", f"removed {item['path']}")
        if t == "remove_new":
            if os.path.exists(item["path"]):
                kept = self.journal.trash_path("undo-" + self.journal.new_id(), item["path"])
                shutil.move(item["path"], kept)
            return tr(f"odstraněno {item['path']} (je v mém koši)", f"removed {item['path']} (in my trash)")
        if t == "restore_copy":
            shutil.copy2(item["backup"], item["path"])
            return tr(f"obnoven obsah {item['path']}", f"restored the content of {item['path']}")
        if t == "recycle_bin":
            return tr(f"{item['path']} obnov z Koše Windows (pravý klik → Obnovit)", f"restore {item['path']} from the Recycle Bin")
        if t == "volume":
            self.system.set_volume(item["level"])
            return tr(f"hlasitost {item['level']} %", f"volume {item['level']} %")
        if t == "mute":
            self.system.set_mute(item["on"])
            return tr("zvuk vrácen", "sound restored")
        if t == "brightness":
            self.system.set_brightness(item["level"])
            return tr(f"jas {item['level']} %", f"brightness {item['level']} %")
        if t == "clipboard":
            self.system.set_clipboard(item["text"] or "")
            return tr("schránka vrácena", "clipboard restored")
        if t == "dark_mode":
            self.system.set_dark_mode(item["on"])
            return tr("barevný režim vrácen", "color mode restored")
        if t == "wifi":
            self.system.wifi_connect(item["network"])
            return tr(f"připojuji zpět k {item['network']}", f"reconnecting to {item['network']}")
        if t == "cancel_shutdown":
            self.system.power("cancel_shutdown")
            return tr("vypnutí/restart zrušen", "shutdown/restart cancelled")
        if t == "start":
            self.system.open(item["exe"])
            return tr(f"znovu spuštěno {os.path.basename(item['exe'])}", f"started {os.path.basename(item['exe'])} again")
        if t == "priority":
            try:
                self.system.set_priority(item["pid"], item["priority"])
            except Exception:
                return tr("program už neběží", "the program is no longer running")
            return tr(f"priorita zpět na {item['priority']}", f"priority back to {item['priority']}")
        if t == "power_plan":
            self.system.set_power_plan(item["guid"])
            return tr("režim napájení vrácen", "power plan restored")
        if t == "gpu_power_limit":
            self.system.set_gpu_power_limit(int(item["watts"]))
            return tr(f"limit grafiky zpět na {int(item['watts'])} W", f"GPU limit back to {int(item['watts'])} W")
        if t == "registry_value":
            if item["old"] is None:
                try:
                    self.system.registry_delete_value(item["key"], item["value"])
                except FileNotFoundError:
                    pass
            else:
                self.system.registry_set(item["key"], item["value"], item["old"][0], item["old"][1])
            return tr(f"registr {item['value']} vrácen", f"registry {item['value']} restored")
        if t == "registry_import":
            self.system.registry_import(item["path"])
            return tr("klíč registru obnoven ze zálohy", "registry key restored from the backup")
        if t == "service_state":
            self.system.service_control(item["name"], "start" if item["running"] else "stop")
            return tr(f"služba {item['name']} vrácena", f"service {item['name']} restored")
        if t == "service_startup":
            self.system.service_startup(item["name"], {"auto": "automatic"}.get(item["startup"], item["startup"]))
            return tr(f"spouštění služby {item['name']} vráceno", f"startup of {item['name']} restored")
        if t == "uninstall":
            return tr(f"{item['name']} odinstaluj příkazem „odinstaluj {item['name']}“ (potvrzuje se)",
                      f"uninstall {item['name']} with \"uninstall {item['name']}\" (needs a confirmation)")
        raise AppError(f"unknown undo {t}")
