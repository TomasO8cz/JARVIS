"""Open apps, folders and web pages on Windows and macOS.

Names are looked up in `apps.launcher.aliases` (config) first, then in a built-in list of
common apps, then among the Start menu shortcuts. JARVIS only opens things; it never closes
apps (that could lose unsaved work).
"""
import difflib
import glob
import os
import subprocess
import sys
import webbrowser

import jarvis_platform as plat

from .calendars import _fold
from .common import AppError, ask_json, tr

BUILT_IN = {
    "spotify": "spotify:", "kalkulacka": "calc", "calculator": "calc", "poznamkovy blok": "notepad", "notepad": "notepad",
    "pruzkumnik": "explorer", "explorer": "explorer", "nastaveni": "ms-settings:", "settings": "ms-settings:",
    "outlook": "outlook", "kalendar": "outlookcal:", "calendar": "outlookcal:", "posta": "outlookmail:", "mail": "outlookmail:",
    "excel": "excel", "word": "winword", "powerpoint": "powerpnt", "onenote": "onenote:", "teams": "msteams:",
    "onedrive": "%OneDrive%", "edge": "microsoft-edge:", "chrome": "chrome", "firefox": "firefox",
    "spravce uloh": "taskmgr", "task manager": "taskmgr", "terminal": "wt", "prikazovy radek": "cmd",
    "malovani": "mspaint", "paint": "mspaint", "fotky": "ms-photos:", "photos": "ms-photos:", "obchod": "ms-windows-store:",
    "steam": "steam:", "discord": "discord:", "vs code": "code", "visual studio code": "code",
    "dokumenty": "%USERPROFILE%\\Documents", "stazene soubory": "%USERPROFILE%\\Downloads", "downloads": "%USERPROFILE%\\Downloads",
    "plocha": "%USERPROFILE%\\Desktop", "desktop": "%USERPROFILE%\\Desktop",
}

BUILT_IN_MAC = {  # macOS: app names for `open -a`, URLs and folders
    "spotify": "spotify:", "kalkulacka": "Calculator", "calculator": "Calculator", "poznamkovy blok": "TextEdit",
    "notepad": "TextEdit", "textedit": "TextEdit", "poznamky": "Notes", "notes": "Notes", "pruzkumnik": "Finder",
    "explorer": "Finder", "finder": "Finder", "nastaveni": "System Settings", "settings": "System Settings",
    "outlook": "Microsoft Outlook", "kalendar": "Calendar", "calendar": "Calendar", "posta": "Mail", "mail": "Mail",
    "excel": "Microsoft Excel", "word": "Microsoft Word", "powerpoint": "Microsoft PowerPoint", "onenote": "Microsoft OneNote",
    "teams": "Microsoft Teams", "onedrive": "OneDrive", "edge": "Microsoft Edge", "chrome": "Google Chrome",
    "firefox": "Firefox", "safari": "Safari", "spravce uloh": "Activity Monitor", "task manager": "Activity Monitor",
    "monitor aktivity": "Activity Monitor", "terminal": "Terminal", "prikazovy radek": "Terminal",
    "malovani": "Preview", "paint": "Preview", "nahled": "Preview", "fotky": "Photos", "photos": "Photos",
    "obchod": "App Store", "app store": "App Store", "steam": "steam:", "discord": "discord:", "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code", "zpravy": "Messages", "messages": "Messages", "imessage": "Messages",
    "facetime": "FaceTime", "hudba": "Music", "music": "Music", "apple music": "Music", "zkratky": "Shortcuts",
    "shortcuts": "Shortcuts", "pripominky": "Reminders", "reminders": "Reminders", "kontakty": "Contacts",
    "contacts": "Contacts", "mapy": "Maps", "maps": "Maps", "icloud drive": "~/Library/Mobile Documents/com~apple~CloudDocs",
    "dokumenty": "~/Documents", "stazene soubory": "~/Downloads", "downloads": "~/Downloads",
    "plocha": "~/Desktop", "desktop": "~/Desktop", "aplikace": "/Applications", "applications": "/Applications",
}
MAC_APP_FOLDERS = ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
                   "~/Applications"]

SYSTEM = """The user wants to open something on their Windows PC. Reply with ONLY a JSON object:
{"targets": [{"kind": "app" | "web" | "folder", "name": app name as the user said it (e.g. "Spotify", "Word"), or a full https URL for web, or a folder path}]}
For a website named without a URL, give its usual https address."""


def start_menu_shortcuts():
    roots = [os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")]
    found = {}
    for root in roots:
        for path in glob.glob(os.path.join(root, "**", "*.lnk"), recursive=True):
            name = _fold(os.path.splitext(os.path.basename(path))[0])
            if "uninstall" not in name and "odinstal" not in name:
                found.setdefault(name, path)
    return found


def mac_applications():
    """{folded app name: path of the .app} from the Applications folders."""
    found = {}
    for root in MAC_APP_FOLDERS:
        for path in glob.glob(os.path.join(os.path.expanduser(root), "*.app")):
            found.setdefault(_fold(os.path.splitext(os.path.basename(path))[0]), path)
    return found


def installed_apps():
    if plat.is_mac():
        return mac_applications()
    return start_menu_shortcuts() if sys.platform == "win32" else {}


class Launcher:
    def __init__(self, settings):
        launcher = settings.get("launcher") or {}
        self.aliases = {_fold(k): str(v) for k, v in (launcher.get("aliases") or {}).items()}

    def resolve(self, name):
        key = _fold(name)
        built_in = BUILT_IN_MAC if plat.is_mac() else BUILT_IN
        for table in (self.aliases, built_in):
            if key in table:
                return table[key]
        shortcuts = installed_apps()
        if key in shortcuts:
            return shortcuts[key]
        starts = [v for k, v in shortcuts.items() if k.startswith(key)]
        if starts:
            return starts[0]
        close = difflib.get_close_matches(key, list(shortcuts) + list(self.aliases) + list(built_in), n=1, cutoff=0.75)
        if close:
            return self.aliases.get(close[0]) or built_in.get(close[0]) or shortcuts[close[0]]
        raise AppError(tr(f"Aplikaci „{name}“ jsem nenašel. Přidej ji do apps.launcher.aliases v configu.", f"I couldn't find the app \"{name}\". Add it to apps.launcher.aliases in the config."))

    def open(self, target):
        if plat.is_mac():
            return self._open_mac(target)
        if sys.platform != "win32":
            raise AppError(tr("Spouštění aplikací funguje jen ve Windows.", "Opening apps works on Windows only."))
        target = os.path.expandvars(target)
        try:
            os.startfile(target)  # URIs (spotify:, ms-settings:), shortcuts, folders, files
        except OSError:
            subprocess.Popen(target, shell=False)  # programs on PATH, e.g. "calc", "code"

    @staticmethod
    def _open_mac(target):
        """An app name ("Calculator") opens with `open -a`; paths, .app bundles and URLs with `open`."""
        target = os.path.expanduser(str(target))
        looks_like_app = not (os.sep in target or ":" in target or target.endswith(".app"))
        try:
            if looks_like_app:
                plat.open_target("", app=target)
            else:
                plat.open_target(target)
        except plat.CommandError as e:
            raise AppError(tr(f"Nepodařilo se otevřít {target}: {e}", f"Could not open {target}: {e}"))

    def run(self, text, llm):
        command = ask_json(llm, plat.adapt_prompt(SYSTEM), text)
        done = []
        for target in command.get("targets") or []:
            kind, name = target.get("kind"), str(target.get("name") or "").strip()
            if not name:
                continue
            if kind == "web":
                if not name.startswith(("https://", "http://")):
                    name = "https://" + name
                webbrowser.open(name)
                done.append(name)
            elif kind == "folder":
                path = os.path.expandvars(os.path.expanduser(name))
                if not os.path.isdir(path):
                    path = self.resolve(name)
                self.open(path)
                done.append(name)
            else:
                self.open(self.resolve(name))
                done.append(name)
        if not done:
            raise AppError(tr("Nevím, co mám otevřít.", "I don't know what to open."))
        return {"generated text": tr("Otevírám: ", "Opening: ") + ", ".join(done) + "."}
