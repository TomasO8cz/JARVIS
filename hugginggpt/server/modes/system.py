"""What the modes need from Windows: processes, priorities, power plans, toasts.

Everything here is reversible and uses only documented tools (psutil, powercfg, taskkill
without /F, a Windows toast through PowerShell). No registry writes, no overclocking, no
services stopped. Tests replace this class with a fake, so the rest runs on any OS.
"""
import ctypes
import os
import re
import subprocess
import sys

try:
    import psutil
except ImportError:  # pip install psutil (in requirements.txt)
    psutil = None

IS_WINDOWS = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW: no console flashing over the game

GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
POWER_PLANS = {  # built-in Windows schemes
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "high": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
    "ultimate": "e9a42b02-d5df-448d-aa00-03f14749eb61",  # only present if it was enabled on the PC
}
PRIORITIES = ["below_normal", "normal", "above_normal", "high"]  # never "realtime": it can freeze input and audio

# Processes the modes never close or touch, whatever the config says.
PROTECTED = {
    "system", "idle", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "svchost.exe", "dwm.exe", "explorer.exe", "fontdrvhost.exe", "audiodg.exe", "conhost.exe",
    "sihost.exe", "taskhostw.exe", "ctfmon.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "runtimebroker.exe", "securityhealthservice.exe", "msmpeng.exe",
    "python.exe", "pythonw.exe", "py.exe", "tailscale.exe", "tailscaled.exe", "tailscale-ipn.exe",
    "nvcontainer.exe", "nvdisplay.container.exe", "amdrsserv.exe", "easyanticheat.exe", "beservice.exe",
    "vgc.exe", "vgtray.exe", "faceitservice.exe",
}

TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$t = [System.Security.SecurityElement]::Escape($env:JARVIS_TOAST_TITLE)
$b = [System.Security.SecurityElement]::Escape($env:JARVIS_TOAST_TEXT)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def _psutil():
    if psutil is None:
        raise RuntimeError("psutil is missing: pip install psutil")
    return psutil


def _priority_constants():
    p = _psutil()
    if IS_WINDOWS:
        return {"below_normal": p.BELOW_NORMAL_PRIORITY_CLASS, "normal": p.NORMAL_PRIORITY_CLASS,
                "above_normal": p.ABOVE_NORMAL_PRIORITY_CLASS, "high": p.HIGH_PRIORITY_CLASS}
    return {"below_normal": 10, "normal": 0, "above_normal": -5, "high": -10}  # nice values elsewhere


class WindowsSystem:
    is_windows = IS_WINDOWS

    def _run(self, args, timeout=15, env=None):
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              creationflags=NO_WINDOW, env=env)

    # --- processes ---
    def processes(self):
        """[{pid, name, exe, cmdline}] of the processes this user can see."""
        result = []
        for proc in _psutil().process_iter(["pid", "name", "exe", "cmdline"]):
            info = proc.info
            result.append({"pid": info["pid"], "name": info.get("name") or "", "exe": info.get("exe") or "",
                           "cmdline": info.get("cmdline") or []})
        return result

    def is_running(self, pid, name=None):
        p = _psutil()
        try:
            proc = p.Process(pid)
            return proc.is_running() and (name is None or proc.name().lower() == name.lower())
        except (p.NoSuchProcess, p.AccessDenied):
            return False

    def get_priority(self, pid):
        p = _psutil()
        value = p.Process(pid).nice()
        for name, constant in _priority_constants().items():
            if constant == value:
                return name
        return "normal"

    def set_priority(self, pid, level):
        if level not in PRIORITIES:
            raise ValueError(f"priority {level} is not allowed")
        _psutil().Process(pid).nice(_priority_constants()[level])

    def close_app(self, name):
        """Ask the app to close, as clicking X would (taskkill without /F), so it can save its work."""
        result = self._run(["taskkill", "/IM", name])
        return result.returncode == 0

    def start(self, path):
        if IS_WINDOWS:
            os.startfile(path)  # noqa: S606 - a program the user listed in the config
        else:
            subprocess.Popen([path])

    def foreground_process(self):
        """The process of the window in front (the game the user is playing right now)."""
        if not IS_WINDOWS:
            return None
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        proc = _psutil().Process(pid.value)
        return {"pid": pid.value, "name": proc.name(), "exe": proc.exe()}

    # --- power plan ---
    def active_power_plan(self):
        if not IS_WINDOWS:
            return None
        match = GUID.search(self._run(["powercfg", "/getactivescheme"]).stdout)
        return match.group(0).lower() if match else None

    def power_plans(self):
        if not IS_WINDOWS:
            return []
        return [m.lower() for m in GUID.findall(self._run(["powercfg", "/list"]).stdout)]

    def set_power_plan(self, guid):
        result = self._run(["powercfg", "/setactive", guid])
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout).strip() or f"powercfg exit {result.returncode}")

    # --- notifications and settings ---
    def toast(self, title, text):
        """A Windows notification. Title and text go in environment variables, never into the script."""
        if not IS_WINDOWS:
            raise RuntimeError("Windows notifications work only on Windows")
        env = dict(os.environ, JARVIS_TOAST_TITLE=str(title)[:200], JARVIS_TOAST_TEXT=str(text)[:1000])
        result = self._run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", TOAST_SCRIPT], env=env, timeout=20)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip()[:300] or "toast failed")

    def windows_game_mode(self):
        """True/False whether Windows Game Mode is on (read only; None if unknown)."""
        if not IS_WINDOWS:
            return None
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as key:
                return bool(winreg.QueryValueEx(key, "AutoGameModeEnabled")[0])
        except OSError:
            return True  # missing value = the Windows default, which is on


# --- macOS --------------------------------------------------------------------------------------
MAC_PROTECTED = {
    "kernel_task", "launchd", "windowserver", "loginwindow", "finder", "dock", "systemuiserver", "controlcenter",
    "notificationcenter", "coreaudiod", "mds", "mds_stores", "securityd", "trustd", "tccd", "spotlight",
    "python", "python3", "python3.11", "python3.12", "python3.13", "ollama", "tailscale", "tailscaled",
    "io.tailscale.ipn.macsys.network-extension", "terminal", "iterm2", "claude",
}

FRONT_PROCESS = ('tell application "System Events" to set p to first process whose frontmost is true\n'
                 'return (unix id of p as text) & "\\n" & (name of p)')
QUIT_APP = 'on run argv\ntell application (item 1 of argv) to quit\nend run'


class MacSystem(WindowsSystem):
    """The same interface on macOS. Differences, all reversible:
    * no power plans (macOS has none to switch; `power_plan` is skipped), but `caffeinate` keeps
      the Mac awake while the game runs and ends with it;
    * priorities are nice values; raising a game above normal needs root, so macOS refuses and
      game mode just notes it, while lowering Ollama/JARVIS works;
    * closing an app asks it to quit (like Cmd+Q), so it can ask to save;
    * notifications go to Notification Center, and Focus modes are switched by Apple Shortcuts
      (macOS has no other way for apps to change Focus)."""

    is_windows = False
    is_mac = True

    def __init__(self):
        self._caffeinate = None

    def get_priority(self, pid):
        value = _psutil().Process(pid).nice()
        return min(_priority_constants().items(), key=lambda item: abs(item[1] - value))[0]

    def close_app(self, name):
        app = name[:-4] if name.lower().endswith(".app") else name
        try:
            from jarvis_platform import osascript
            osascript(QUIT_APP, app, timeout=20)
            return True
        except Exception:
            return False

    def start(self, path):
        from jarvis_platform import open_target
        open_target(path)

    def foreground_process(self):
        from jarvis_platform import osascript
        try:
            pid, name = osascript(FRONT_PROCESS, timeout=10).split("\n", 1)
            proc = _psutil().Process(int(pid))
            return {"pid": int(pid), "name": proc.name() or name, "exe": proc.exe()}
        except Exception:
            return None

    def active_power_plan(self):
        return None

    def power_plans(self):
        return []

    def keep_awake(self, pid):
        """caffeinate -w <game pid>: no sleep or display sleep until the game ends."""
        if self._caffeinate is not None and self._caffeinate.poll() is None:
            return False
        self._caffeinate = subprocess.Popen(["caffeinate", "-dims", "-w", str(int(pid))],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True

    def allow_sleep(self):
        if self._caffeinate is not None and self._caffeinate.poll() is None:
            self._caffeinate.terminate()
        self._caffeinate = None

    def toast(self, title, text):
        from jarvis_platform import mac_notification
        mac_notification(title, text)

    def windows_game_mode(self):
        return None  # macOS Game Mode turns on by itself for full-screen games (Sonoma and later)

    def set_focus(self, shortcut):
        """Run the Apple Shortcut that sets a Focus (e.g. "Jarvis Focus Hraní")."""
        from jarvis_platform import run_shortcut
        run_shortcut(shortcut, timeout=30)


def default_system():
    from jarvis_platform import is_mac
    return MacSystem() if is_mac() else WindowsSystem()
PROTECTED.update(MAC_PROTECTED)
