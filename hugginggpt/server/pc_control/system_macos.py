"""macOS parts of PC control, with the same methods as system_windows.WindowsSystem.

Only tools that come with macOS are used (osascript/AppleScript and JavaScript for Automation,
networksetup, pmset, screencapture, pbcopy/pbpaste, open, shortcuts) plus Homebrew for apps and
pyautogui for the mouse and keyboard. Values (names, texts) always go to AppleScript as
arguments, never pasted into the script.

macOS asks for permissions the first time (System Settings → Privacy & Security), for the app
that runs JARVIS (Terminal, iTerm or Python): Accessibility (keyboard, mouse, windows),
Screen Recording (screenshots), Automation (controlling System Events, Music, Messages...).
Errors caused by a missing permission say which one.
"""
import json
import os
import re
import shutil
import threading
import time

import jarvis_platform as plat
from apps.common import AppError, tr

PANE = "x-apple.systempreferences:"
SETTINGS_PAGES = {  # System Settings panes (macOS 13+), same keys as the Windows pages
    "display": "com.apple.Displays-Settings.extension", "obrazovka": "com.apple.Displays-Settings.extension",
    "displej": "com.apple.Displays-Settings.extension", "sound": "com.apple.Sound-Settings.extension",
    "zvuk": "com.apple.Sound-Settings.extension", "wifi": "com.apple.wifi-settings-extension",
    "network": "com.apple.Network-Settings.extension", "sit": "com.apple.Network-Settings.extension",
    "bluetooth": "com.apple.BluetoothSettings", "power": "com.apple.Battery-Settings.extension",
    "napajeni": "com.apple.Battery-Settings.extension", "battery": "com.apple.Battery-Settings.extension",
    "baterie": "com.apple.Battery-Settings.extension", "update": "com.apple.Software-Update-Settings.extension",
    "aktualizace": "com.apple.Software-Update-Settings.extension", "apps": "com.apple.settings.Storage",
    "aplikace": "com.apple.settings.Storage", "startup": "com.apple.LoginItems-Settings.extension",
    "po spusteni": "com.apple.LoginItems-Settings.extension", "personalization": "com.apple.Appearance-Settings.extension",
    "prizpusobeni": "com.apple.Appearance-Settings.extension", "background": "com.apple.Wallpaper-Settings.extension",
    "pozadi": "com.apple.Wallpaper-Settings.extension", "colors": "com.apple.Appearance-Settings.extension",
    "barvy": "com.apple.Appearance-Settings.extension", "notifications": "com.apple.Notifications-Settings.extension",
    "oznameni": "com.apple.Notifications-Settings.extension", "focus": "com.apple.Focus-Settings.extension",
    "nerusit": "com.apple.Focus-Settings.extension", "soustredeni": "com.apple.Focus-Settings.extension",
    "storage": "com.apple.settings.Storage", "uloziste": "com.apple.settings.Storage",
    "mouse": "com.apple.Mouse-Settings.extension", "mys": "com.apple.Mouse-Settings.extension",
    "trackpad": "com.apple.Trackpad-Settings.extension", "keyboard": "com.apple.Keyboard-Settings.extension",
    "klavesnice": "com.apple.Keyboard-Settings.extension", "language": "com.apple.Localization-Settings.extension",
    "jazyk": "com.apple.Localization-Settings.extension", "time": "com.apple.Date-Time-Settings.extension",
    "cas": "com.apple.Date-Time-Settings.extension", "privacy": "com.apple.settings.PrivacySecurity.extension",
    "soukromi": "com.apple.settings.PrivacySecurity.extension", "accounts": "com.apple.systempreferences.AppleIDSettings",
    "ucty": "com.apple.systempreferences.AppleIDSettings", "icloud": "com.apple.systempreferences.AppleIDSettings",
    "printers": "com.apple.Print-Scan-Settings.extension", "tiskarny": "com.apple.Print-Scan-Settings.extension",
    "night light": "com.apple.Displays-Settings.extension", "nocni svetlo": "com.apple.Displays-Settings.extension",
    "night shift": "com.apple.Displays-Settings.extension", "about": "com.apple.SystemProfiler.AboutExtension",
    "o systemu": "com.apple.SystemProfiler.AboutExtension", "default apps": "com.apple.Desktop-Settings.extension",
    "vychozi aplikace": "com.apple.Desktop-Settings.extension", "vpn": "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension",
    "lock screen": "com.apple.Lock-Screen-Settings.extension", "zamykaci obrazovka": "com.apple.Lock-Screen-Settings.extension",
    "users": "com.apple.Users-Groups-Settings.extension", "uzivatele": "com.apple.Users-Groups-Settings.extension",
    # the permissions JARVIS needs
    "accessibility": "com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility",
    "zpristupneni": "com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility",
    "full disk access": "com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles",
    "plny pristup k disku": "com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles",
    "automation": "com.apple.settings.PrivacySecurity.extension?Privacy_Automation",
    "automatizace": "com.apple.settings.PrivacySecurity.extension?Privacy_Automation",
    "screen recording": "com.apple.settings.PrivacySecurity.extension?Privacy_ScreenCapture",
    "nahravani obrazovky": "com.apple.settings.PrivacySecurity.extension?Privacy_ScreenCapture",
}
DISPLAY_MODES = {}  # macOS has no command for mirroring/extending; display_mode opens the Displays pane instead

VOLUME_GET = "set s to get volume settings\nreturn ((output volume of s) as text) & \",\" & ((output muted of s) as text)"
VOLUME_SET = "on run argv\nset volume output volume ((item 1 of argv) as integer)\nend run"
MUTE_SET = "on run argv\nset volume output muted ((item 1 of argv) is \"true\")\nend run"
DARK_GET = 'tell application "System Events" to tell appearance preferences to return dark mode'
DARK_SET = 'on run argv\ntell application "System Events" to tell appearance preferences to set dark mode to ((item 1 of argv) is "true")\nend run'
LOCK = 'tell application "System Events" to keystroke "q" using {control down, command down}'
SHUT_DOWN = 'tell application "System Events" to shut down'  # apps are asked to quit (they can ask to save)
RESTART = 'tell application "System Events" to restart'
LOG_OUT = 'tell application "System Events" to log out'

WINDOWS_JXA = """
function run(argv) {
  const se = Application('System Events');
  const out = [];
  se.processes.whose({visible: true})().forEach(p => {
    try {
      p.windows().forEach(w => {
        let t = ''; try { t = w.name() || ''; } catch (e) {}
        out.push({title: t || p.name(), app: p.name(), pid: p.unixId()});
      });
    } catch (e) {}
  });
  return JSON.stringify(out);
}"""

WINDOW_ACTION_JXA = """
function run(argv) {
  const wanted = argv[0].toLowerCase(), action = argv[1];
  const se = Application('System Events');
  const procs = se.processes.whose({visible: true})();
  let found = null, exact = null;
  procs.forEach(p => { try { p.windows().forEach(w => {
    const t = ((w.name() || '') + ' ' + p.name()).toLowerCase();
    const title = (w.name() || p.name()).toLowerCase();
    if (title === wanted && !exact) exact = [p, w];
    if (t.indexOf(wanted) >= 0 && !found) found = [p, w];
  }); } catch (e) {} });
  const hit = exact || found;
  if (!hit) throw new Error('NOT_FOUND');
  const [p, w] = hit;
  const button = role => w.buttons.whose({subrole: role})()[0];
  if (action === 'focus' || action === 'restore') {
    try { w.attributes.byName('AXMinimized').value = false; } catch (e) {}
    p.frontmost = true;
    try { w.actions.byName('AXRaise').perform(); } catch (e) {}
  } else if (action === 'minimize') {
    w.attributes.byName('AXMinimized').value = true;
  } else if (action === 'maximize') {
    p.frontmost = true; button('AXZoomButton').click();
  } else if (action === 'close') {
    button('AXCloseButton').click();
  }
  return w.name() || p.name();
}"""

FRONT_JXA = """
function run(argv) {
  const se = Application('System Events');
  const p = se.processes.whose({frontmost: true})()[0];
  if (!p) return '';
  let t = '';
  try { t = p.windows()[0].name() || ''; } catch (e) {}
  return t ? t + ' – ' + p.name() : p.name();
}"""

ELEMENTS_JXA = """
function run(argv) {
  const limit = parseInt(argv[0]);
  const wanted = {AXButton:'Button', AXTextField:'Edit', AXTextArea:'Edit', AXSecureTextField:'Edit', AXMenuItem:'MenuItem',
                  AXCheckBox:'CheckBox', AXRadioButton:'RadioButton', AXPopUpButton:'ComboBox', AXComboBox:'ComboBox',
                  AXLink:'Hyperlink', AXTab:'TabItem', AXRow:'ListItem', AXStaticText:'Text', AXImage:'Image'};
  const se = Application('System Events');
  const p = se.processes.whose({frontmost: true})()[0];
  const out = [];
  if (!p) return '[]';
  let items = [];
  try { items = p.windows()[0].entireContents(); } catch (e) { return '[]'; }
  for (let i = 0; i < items.length && out.length < limit; i++) {
    try {
      const el = items[i], role = el.role(), type = wanted[role];
      if (!type) continue;
      const pos = el.position(), size = el.size();
      if (!pos || !size || size[0] <= 2 || size[1] <= 2) continue;
      let name = '';
      try { name = el.title() || el.description() || el.name() || ''; } catch (e) {}
      if ((type === 'Text' || type === 'Image') && !name) continue;
      out.push({type: type, name: String(name).slice(0, 80), rect: [pos[0], pos[1], pos[0] + size[0], pos[1] + size[1]],
                password: role === 'AXSecureTextField'});
    } catch (e) {}
  }
  return JSON.stringify(out);
}"""


def _need(package, feature):
    return AppError(tr(f"Pro {feature} chybí balíček {package}: pip install {package}",
                       f"{feature} needs the package {package}: pip install {package}"))


def _osa(script, *argv, timeout=30, language="AppleScript"):
    try:
        return plat.osascript(script, *argv, timeout=timeout, language=language)
    except plat.CommandError as e:
        raise AppError(str(e))


def _run(args, timeout=30, input=None, env=None):
    try:
        return plat.run(args, timeout=timeout, input=input, env=env)
    except plat.CommandError as e:
        raise AppError(str(e))


def brew_path():
    for path in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):  # Apple Silicon, Intel
        if os.path.exists(path):
            return path
    return shutil.which("brew")


class MacSystem:
    settings_pages = SETTINGS_PAGES
    display_modes = DISPLAY_MODES
    shells = ("zsh", "bash")
    default_shell = "zsh"
    package_manager = "Homebrew"

    def __init__(self):
        if not plat.is_mac():
            raise AppError(tr("Ovládání macOS funguje jen na Macu.", "macOS control works on a Mac only."))
        self._shutdown_timer = None
        self._scale = None

    @staticmethod
    def is_admin():
        return os.geteuid() == 0

    # Sound -------------------------------------------------------------------------
    def get_volume(self):
        out = _osa(VOLUME_GET)
        level, muted = (out.split(",") + ["false"])[:2]
        try:
            level = int(float(level))
        except ValueError:  # "missing value": e.g. an HDMI output without volume control
            raise AppError(tr("Tento zvukový výstup nemá ovládání hlasitosti.", "This sound output has no volume control."))
        return level, muted.strip() == "true"

    def set_volume(self, level):
        _osa(VOLUME_SET, int(max(0, min(100, float(level)))))

    def set_mute(self, on):
        _osa(MUTE_SET, "true" if on else "false")

    # Brightness: macOS has no command for it; the free `brightness` tool (brew install brightness)
    # works for the built-in screen, otherwise the brightness keys are pressed.
    def _brightness_tool(self):
        return shutil.which("brightness") or next((p for p in ("/opt/homebrew/bin/brightness", "/usr/local/bin/brightness")
                                                   if os.path.exists(p)), None)

    def get_brightness(self):
        tool = self._brightness_tool()
        if not tool:
            raise AppError(tr("Jas umím přečíst jen s nástrojem brightness: brew install brightness",
                              "Reading brightness needs the brightness tool: brew install brightness"))
        code, out = _run([tool, "-l"], timeout=10)
        m = re.search(r"brightness\s+([0-9.]+)", out)
        if code != 0 or not m:
            raise AppError(tr("Tahle obrazovka nepodporuje ovládání jasu.", "This screen does not support brightness control."))
        return round(float(m.group(1)) * 100)

    def set_brightness(self, level):
        level = max(0, min(100, int(level)))
        tool = self._brightness_tool()
        if tool:
            code, out = _run([tool, f"{level / 100:.2f}"], timeout=10)
            if code == 0:
                return
        # Fallback: brightness keys (16 steps): all the way down, then up to the level.
        steps = round(level / 100 * 16)
        script = ('on run argv\ntell application "System Events"\nrepeat 16 times\nkey code 145\nend repeat\n'
                  'repeat ((item 1 of argv) as integer) times\nkey code 144\nend repeat\nend tell\nend run')
        _osa(script, steps)

    # Wi-Fi -------------------------------------------------------------------------------
    def wifi_device(self):
        code, out = _run(["networksetup", "-listallhardwareports"], timeout=10)
        m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s*\nDevice: (\S+)", out)
        return m.group(1) if m else "en0"

    def wifi_status(self):
        device = self.wifi_device()
        code, out = _run(["networksetup", "-getairportnetwork", device], timeout=10)
        m = re.search(r"Current Wi-Fi Network: (.+)", out)
        name = m.group(1).strip() if m else None
        if not name:  # macOS 15 can hide the name here; ipconfig still has it
            code, summary = _run(["ipconfig", "getsummary", device], timeout=10)
            m = re.search(r"^\s*SSID : (.+)$", summary, re.MULTILINE)
            name = m.group(1).strip() if m and "redacted" not in m.group(1) else None
        power = _run(["networksetup", "-getairportpower", device], timeout=10)[1]
        return {"connected": bool(name), "network": name, "signal": None, "on": power.strip().endswith("On")}

    def wifi_networks(self):
        code, out = _run(["system_profiler", "SPAirPortDataType"], timeout=40)
        names, inside = set(), False
        for line in out.splitlines():
            if re.match(r"\s*(Other Local Wi-Fi Networks|Current Network Information):", line):
                inside = True
                continue
            if inside:
                m = re.match(r"^(\s{12})(\S.*):\s*$", line)
                if m:
                    names.add(m.group(2).strip())
                elif re.match(r"^\s{0,8}\S", line):
                    inside = False
        return sorted(names)

    def wifi_connect(self, name):
        device = self.wifi_device()
        _run(["networksetup", "-setairportpower", device, "on"], timeout=10)
        code, out = _run(["networksetup", "-setairportnetwork", device, str(name)], timeout=40)
        if code != 0 or "Could not" in out or "Error" in out:
            raise AppError(tr(f"Připojení k „{name}“ se nepovedlo (síť musí být uložená v Macu): {out.strip()[:200]}",
                              f"Could not connect to \"{name}\" (the network must be saved on the Mac): {out.strip()[:200]}"))

    def wifi_disconnect(self):
        _run(["networksetup", "-setairportpower", self.wifi_device(), "off"], timeout=10)

    # Power -------------------------------------------------------------------------------
    def power(self, action, delay=60):
        if action == "lock":
            _osa(LOCK)
        elif action in ("sleep", "hibernate"):  # macOS decides itself when to hibernate (pmset hibernatemode)
            _run(["pmset", "sleepnow"], timeout=10)
        elif action in ("shutdown", "restart"):
            # `shutdown -h +1` needs root, so JARVIS waits itself: the 60 s can be cancelled ("vrať to").
            self.power("cancel_shutdown")
            script = SHUT_DOWN if action == "shutdown" else RESTART
            timer = threading.Timer(float(delay), lambda: _osa(script))
            timer.daemon = True
            timer.start()
            self._shutdown_timer = timer
        elif action == "sign_out":
            _osa(LOG_OUT)
        elif action == "cancel_shutdown":
            if self._shutdown_timer is not None:
                self._shutdown_timer.cancel()
                self._shutdown_timer = None
        else:
            raise AppError(f"unknown power action {action}")

    # Clipboard -----------------------------------------------------------------------------
    _UTF8 = dict(os.environ, LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8")  # pbcopy keeps Czech letters

    def get_clipboard(self):
        return _run(["pbpaste"], timeout=10, env=self._UTF8)[1]

    def set_clipboard(self, text):
        _run(["pbcopy"], timeout=10, input=str(text), env=self._UTF8)

    # Screen, mouse, keyboard -----------------------------------------------------------------
    def _gui(self):
        try:
            import pyautogui
        except ImportError:
            raise _need("pyautogui", tr("ovládání myši a klávesnice", "mouse and keyboard control"))
        pyautogui.FAILSAFE = True  # move the mouse into a screen corner to stop JARVIS at once
        pyautogui.PAUSE = 0.1
        return pyautogui

    def screenshot(self, path):
        """Saved in screen points (not Retina pixels), so the coordinates Claude picks are the
        ones the mouse uses."""
        code, out = _run(["screencapture", "-x", "-t", "png", path], timeout=20)
        if code != 0 or not os.path.exists(path):
            raise AppError(plat.permission_hint("operation not permitted") if "not permitted" in out.lower() else
                           tr("Snímek obrazovky se nepovedl. Povol Nahrávání obrazovky (Soukromí a zabezpečení).",
                              "The screenshot failed. Allow Screen Recording (Privacy & Security)."))
        from PIL import Image
        image = Image.open(path)
        try:
            width, height = self._gui().size()
        except AppError:
            return image.size
        if image.size != (width, height):  # Retina: 2x pixels
            image = image.resize((width, height))
            image.save(path)
        return image.size

    def click(self, x, y, button="left", double=False):
        gui = self._gui()
        gui.moveTo(x, y, duration=0.15)
        gui.click(x, y, clicks=2 if double else 1, button=button)

    def scroll(self, x, y, amount):
        gui = self._gui()
        gui.moveTo(x, y, duration=0.1)
        gui.scroll(int(amount))

    def type_text(self, text):
        gui = self._gui()
        text = str(text)
        if text.isascii():
            gui.write(text, interval=0.01)
            return
        old = None  # Czech letters: paste them and put the clipboard back
        try:
            old = self.get_clipboard()
        except Exception:
            pass
        self.set_clipboard(text)
        gui.hotkey("command", "v")
        time.sleep(0.2)
        if old is not None:
            self.set_clipboard(old)

    KEY_ALIAS = {"cmd": "command", "win": "command", "windows": "command", "super": "command", "meta": "command",
                 "alt": "option", "opt": "option", "control": "ctrl", "escape": "esc", "del": "delete",
                 "page up": "pageup", "page down": "pagedown", "return": "enter", "backspace": "backspace"}

    def press_keys(self, keys):
        gui = self._gui()
        names = [k.strip().lower() for k in re.split(r"[+ ]", str(keys)) if k.strip()]
        names = [self.KEY_ALIAS.get(k, k) for k in names]
        bad = [k for k in names if k not in gui.KEYBOARD_KEYS]
        if bad:
            raise AppError(tr(f"Neznámé klávesy: {', '.join(bad)}", f"Unknown keys: {', '.join(bad)}"))
        gui.hotkey(*names)

    # Windows of apps (System Events, needs Accessibility) ---------------------------------------
    def list_windows(self):
        try:
            return json.loads(_osa(WINDOWS_JXA, language="JavaScript", timeout=20) or "[]")
        except ValueError:
            return []

    def window_action(self, title, action):
        try:
            return _osa(WINDOW_ACTION_JXA, str(title), action, language="JavaScript", timeout=20)
        except AppError as e:
            if "NOT_FOUND" in str(e):
                raise AppError(tr(f"Okno „{title}“ nevidím.", f"I don't see a window \"{title}\"."))
            raise

    def foreground_title(self):
        try:
            return _osa(FRONT_JXA, language="JavaScript", timeout=10)
        except AppError:
            return ""

    def ui_elements(self, limit=150):
        try:
            items = json.loads(_osa(ELEMENTS_JXA, limit, language="JavaScript", timeout=15) or "[]")
        except (AppError, ValueError):
            return []  # the screenshot alone is enough for the screen agent
        for i, item in enumerate(items):
            item["id"] = i
        return items

    # Settings and display --------------------------------------------------------------------
    def open_settings(self, page):
        page = str(page)
        target = page if page.startswith(PANE) else PANE + page
        _run(["open", target], timeout=15)

    def get_dark_mode(self):
        return _osa(DARK_GET) == "true"

    def set_dark_mode(self, on):
        _osa(DARK_SET, "true" if on else "false")

    def display_mode(self, mode):
        self.open_settings(SETTINGS_PAGES["display"])
        raise AppError(tr("Zrcadlení a rozšíření obrazovek macOS příkazem nastavit nedovolí, otevřel jsem Nastavení → Displeje.",
                          "macOS has no command for mirroring or extending displays; I opened Settings → Displays."))

    def open(self, target):
        try:
            plat.open_target(target)
        except plat.CommandError as e:
            raise AppError(str(e))

    # Commands and apps -----------------------------------------------------------------------
    def run_command(self, command, shell="zsh", timeout=120):
        program = "/bin/bash" if shell == "bash" else "/bin/zsh"  # powershell/cmd from a Windows habit -> zsh
        return _run([program, "-c", command], timeout=timeout, env=dict(os.environ, LANG="en_US.UTF-8"))

    def _brew(self, args, timeout=900):
        brew = brew_path()
        if not brew:
            raise AppError(tr("Chybí Homebrew (https://brew.sh). Nainstaluje ho install_mac.sh.",
                              "Homebrew is missing (https://brew.sh). install_mac.sh installs it."))
        return _run([brew] + list(args), timeout=timeout, env=dict(os.environ, HOMEBREW_NO_ENV_HINTS="1"))

    def search_packages(self, query):
        return self._brew(["search", str(query)], timeout=120)

    def install_package(self, name):
        # `brew install` finds casks (apps like firefox, spotify) as well as command line tools.
        return self._brew(["install", str(name)])

    def uninstall_package(self, name):
        return self._brew(["uninstall", str(name)])

    def gpu_info(self):
        return None  # Apple GPU load is not readable without sudo (powermetrics)

    # Apple Shortcuts (Focus modes and anything the user builds in Zkratky) -----------------------
    def run_shortcut(self, name, text=None):
        try:
            return plat.run_shortcut(name, text)
        except plat.CommandError as e:
            raise AppError(str(e))
