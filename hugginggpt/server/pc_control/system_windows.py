"""Windows parts of PC control: sound, brightness, Wi-Fi, power, clipboard, screen, mouse and
keyboard, windows and their buttons (UI Automation), settings, commands.

Each library is imported only when its feature is used, so a missing package only switches
that feature off (with a message saying what to install). Tests replace this class with a fake.
"""
import ctypes
import os
import re
import subprocess
import sys
import time

from apps.common import AppError, tr

SETTINGS_PAGES = {  # Windows settings pages (ms-settings:...)
    "display": "display", "obrazovka": "display", "displej": "display", "sound": "sound", "zvuk": "sound",
    "wifi": "network-wifi", "network": "network", "sit": "network", "bluetooth": "bluetooth", "power": "powersleep",
    "napajeni": "powersleep", "battery": "batterysaver", "baterie": "batterysaver", "update": "windowsupdate",
    "aktualizace": "windowsupdate", "apps": "appsfeatures", "aplikace": "appsfeatures", "startup": "startupapps",
    "po spusteni": "startupapps", "personalization": "personalization", "prizpusobeni": "personalization",
    "background": "personalization-background", "pozadi": "personalization-background", "colors": "colors",
    "barvy": "colors", "notifications": "notifications", "oznameni": "notifications", "focus": "quiethours",
    "nerusit": "quiethours", "storage": "storagesense", "uloziste": "storagesense", "mouse": "mousetouchpad",
    "mys": "mousetouchpad", "keyboard": "keyboard", "klavesnice": "keyboard", "language": "regionlanguage",
    "jazyk": "regionlanguage", "time": "dateandtime", "cas": "dateandtime", "privacy": "privacy",
    "soukromi": "privacy", "accounts": "yourinfo", "ucty": "yourinfo", "printers": "printers", "tiskarny": "printers",
    "gaming": "gaming-gamebar", "hry": "gaming-gamebar", "night light": "nightlight", "nocni svetlo": "nightlight",
    "about": "about", "o systemu": "about", "default apps": "defaultapps", "vychozi aplikace": "defaultapps",
    "vpn": "network-vpn", "hotspot": "network-mobilehotspot", "graphics": "display-advancedgraphics",
}
DISPLAY_MODES = {"extend": "/extend", "rozsirit": "/extend", "duplicate": "/clone", "duplikovat": "/clone",
                 "pc_only": "/internal", "jen pc": "/internal", "second_only": "/external", "jen druha": "/external"}


def _run(args, timeout=30, encoding=None):
    enc = encoding or ("oem" if sys.platform == "win32" else "utf-8")
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    try:
        out = subprocess.run(args, capture_output=True, text=True, encoding=enc, errors="replace",
                             timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        raise AppError(tr(f"Příkaz neskončil do {timeout} s.", f"The command did not finish within {timeout} s."))
    except FileNotFoundError as e:
        raise AppError(tr(f"Program nenalezen: {e}", f"Program not found: {e}"))
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def _need(package, feature):
    return AppError(tr(f"Pro {feature} chybí balíček {package}: pip install {package}",
                       f"{feature} needs the package {package}: pip install {package}"))


class WindowsSystem:
    def __init__(self):
        if sys.platform != "win32":
            raise AppError(tr("Ovládání systému funguje jen ve Windows.", "System control works on Windows only."))
        try:  # real pixels for screenshots and clicks, also with display scaling (125 %, 150 %)
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

    @staticmethod
    def is_admin():
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    # Sound -------------------------------------------------------------------------
    def _endpoint(self):
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        except ImportError:
            raise _need("pycaw", tr("ovládání hlasitosti", "volume control"))
        speakers = AudioUtilities.GetSpeakers()
        volume = getattr(speakers, "EndpointVolume", None)
        if volume is None:  # pycaw before 2024
            from comtypes import CLSCTX_ALL, cast, POINTER
            interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
        return volume

    def get_volume(self):
        v = self._endpoint()
        return round(v.GetMasterVolumeLevelScalar() * 100), bool(v.GetMute())

    def set_volume(self, level):
        self._endpoint().SetMasterVolumeLevelScalar(max(0, min(100, float(level))) / 100.0, None)

    def set_mute(self, on):
        self._endpoint().SetMute(1 if on else 0, None)

    # Brightness (laptop screens and monitors with DDC/CI) -----------------------------
    def get_brightness(self):
        try:
            import screen_brightness_control as sbc
        except ImportError:
            raise _need("screen-brightness-control", tr("jas", "brightness"))
        values = sbc.get_brightness()
        if not values:
            raise AppError(tr("Monitor nepodporuje ovládání jasu (zapni DDC/CI v menu monitoru).",
                              "The monitor does not support brightness control (turn on DDC/CI in its menu)."))
        return int(values[0])

    def set_brightness(self, level):
        import screen_brightness_control as sbc
        sbc.set_brightness(max(0, min(100, int(level))))

    # Wi-Fi (netsh; output is in the Windows language, so only SSID lines are parsed) --
    def wifi_status(self):
        code, out = _run(["netsh", "wlan", "show", "interfaces"])
        if code != 0:
            raise AppError(tr("Wi-Fi adaptér nenalezen.", "No Wi-Fi adapter found.") + " " + out.strip()[:200])
        ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.MULTILINE)
        signal = re.search(r"(\d+)\s*%", out)
        return {"connected": bool(ssid), "network": ssid.group(1).strip() if ssid else None,
                "signal": int(signal.group(1)) if signal else None}

    def wifi_networks(self):
        code, out = _run(["netsh", "wlan", "show", "networks"])
        return sorted(set(m.strip() for m in re.findall(r"^\s*SSID \d+\s*:\s*(.*)$", out, re.MULTILINE) if m.strip()))

    def wifi_connect(self, name):
        code, out = _run(["netsh", "wlan", "connect", f"name={name}"])
        if code != 0:
            raise AppError(tr(f"Připojení k „{name}“ se nepovedlo (síť musí být uložená ve Windows): {out.strip()[:200]}",
                              f"Could not connect to \"{name}\" (the network must be saved in Windows): {out.strip()[:200]}"))

    def wifi_disconnect(self):
        _run(["netsh", "wlan", "disconnect"])

    # Power -------------------------------------------------------------------------------
    def power(self, action, delay=60):
        if action == "lock":
            ctypes.windll.user32.LockWorkStation()
        elif action == "sleep":
            _run(["powershell", "-NoProfile", "-Command",
                  "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"])
        elif action == "hibernate":
            _run(["shutdown", "/h"])
        elif action == "shutdown":
            _run(["shutdown", "/s", "/t", str(delay)])
        elif action == "restart":
            _run(["shutdown", "/r", "/t", str(delay)])
        elif action == "sign_out":
            _run(["shutdown", "/l"])
        elif action == "cancel_shutdown":
            _run(["shutdown", "/a"])
        else:
            raise AppError(f"unknown power action {action}")

    # Clipboard -----------------------------------------------------------------------------
    def get_clipboard(self):
        try:
            import pyperclip
            return pyperclip.paste()
        except ImportError:
            return _run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], encoding="utf-8")[1]

    def set_clipboard(self, text):
        try:
            import pyperclip
        except ImportError:
            raise _need("pyperclip", tr("schránku", "the clipboard"))
        pyperclip.copy(str(text))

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
        image = self._gui().screenshot()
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
        # Czech letters cannot be typed key by key: paste them and put the clipboard back.
        old = None
        try:
            old = self.get_clipboard()
        except Exception:
            pass
        self.set_clipboard(text)
        gui.hotkey("ctrl", "v")
        time.sleep(0.2)
        if old is not None:
            self.set_clipboard(old)

    def press_keys(self, keys):
        gui = self._gui()
        names = [k.strip().lower() for k in re.split(r"[+ ]", str(keys)) if k.strip()]
        alias = {"win": "winleft", "windows": "winleft", "control": "ctrl", "escape": "esc", "del": "delete",
                 "page up": "pageup", "page down": "pagedown", "return": "enter"}
        names = [alias.get(k, k) for k in names]
        bad = [k for k in names if k not in gui.KEYBOARD_KEYS]
        if bad:
            raise AppError(tr(f"Neznámé klávesy: {', '.join(bad)}", f"Unknown keys: {', '.join(bad)}"))
        gui.hotkey(*names)

    # Windows and their controls (UI Automation) --------------------------------------------
    def _desktop(self):
        try:
            from pywinauto import Desktop
        except ImportError:
            raise _need("pywinauto", tr("práci s okny", "working with windows"))
        return Desktop(backend="uia")

    def list_windows(self):
        out = []
        for w in self._desktop().windows():
            try:
                title = w.window_text()
                if title and w.is_visible():
                    out.append({"title": title, "pid": w.process_id(), "handle": w.handle})
            except Exception:
                continue
        return out

    def _find_window(self, title):
        from .policy import fold
        wanted = fold(title)
        windows = [w for w in self._desktop().windows() if w.window_text()]
        for w in windows:
            if fold(w.window_text()) == wanted:
                return w
        for w in windows:
            if wanted in fold(w.window_text()):
                return w
        raise AppError(tr(f"Okno „{title}“ nevidím.", f"I don't see a window \"{title}\"."))

    def window_action(self, title, action):
        w = self._find_window(title)
        if action == "focus":
            if w.is_minimized():
                w.restore()
            w.set_focus()
        elif action == "minimize":
            w.minimize()
        elif action == "maximize":
            w.maximize()
        elif action == "restore":
            w.restore()
        elif action == "close":
            w.close()
        return w.window_text()

    def foreground_title(self):
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value

    def ui_elements(self, limit=150):
        """Buttons, fields, links... of the active window, with their screen positions."""
        try:
            from pywinauto import Application
        except ImportError:
            return []
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        try:
            window = Application(backend="uia").connect(handle=hwnd, timeout=2).window(handle=hwnd)
            items = window.descendants(depth=12)
        except Exception:
            return []
        wanted = {"Button", "Edit", "MenuItem", "ListItem", "TabItem", "Hyperlink", "CheckBox", "RadioButton",
                  "ComboBox", "TreeItem", "SplitButton", "Document", "Text", "DataItem", "Image"}
        out = []
        for item in items:
            try:
                info = item.element_info
                if info.control_type not in wanted or not item.is_visible():
                    continue
                r = info.rectangle
                if r.width() <= 2 or r.height() <= 2:
                    continue
                name = (info.name or "").strip()
                if info.control_type in ("Text", "Image") and not name:
                    continue
                password = False
                try:
                    password = bool(info.element.CurrentIsPassword)
                except Exception:
                    pass
                out.append({"id": len(out), "type": info.control_type, "name": name[:80],
                            "rect": [r.left, r.top, r.right, r.bottom], "password": password})
                if len(out) >= limit:
                    break
            except Exception:
                continue
        return out

    # Settings and display --------------------------------------------------------------------
    def open_settings(self, page):
        os.startfile("ms-settings:" + page)

    def get_dark_mode(self):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0

    def set_dark_mode(self, on):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                            0, winreg.KEY_SET_VALUE) as key:
            for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if on else 1)

    def display_mode(self, mode):
        _run(["DisplaySwitch.exe", DISPLAY_MODES[mode]])

    def open(self, target):
        os.startfile(target)

    # Commands and programs -------------------------------------------------------------------
    def run_command(self, command, shell="powershell", timeout=120):
        if shell == "cmd":
            return _run(["cmd", "/d", "/c", command], timeout=timeout)
        prefix = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; "
        return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", prefix + command],
                    timeout=timeout, encoding="utf-8")

    def winget(self, args, timeout=900):
        return _run(["winget"] + list(args) + ["--disable-interactivity"], timeout=timeout, encoding="utf-8")

    def gpu_info(self):
        try:
            code, out = _run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                              "--format=csv,noheader,nounits"], timeout=10)
        except AppError:
            return None
        if code != 0 or not out.strip():
            return None
        name, util, used, total, temp = [p.strip() for p in out.strip().splitlines()[0].split(",")]
        return {"name": name, "load": int(util), "memory_used_mb": int(used), "memory_total_mb": int(total), "temperature": int(temp)}

    # --- Full system access (system_access: full) ---------------------------------------------
    # Registry --------------------------------------------------------------------------------
    HIVES = {"HKCU": "HKEY_CURRENT_USER", "HKEY_CURRENT_USER": "HKEY_CURRENT_USER", "HKLM": "HKEY_LOCAL_MACHINE",
             "HKEY_LOCAL_MACHINE": "HKEY_LOCAL_MACHINE", "HKCR": "HKEY_CLASSES_ROOT", "HKEY_CLASSES_ROOT": "HKEY_CLASSES_ROOT",
             "HKU": "HKEY_USERS", "HKEY_USERS": "HKEY_USERS"}
    REG_TYPES = {"string": "REG_SZ", "expand_string": "REG_EXPAND_SZ", "dword": "REG_DWORD", "qword": "REG_QWORD",
                 "multi_string": "REG_MULTI_SZ", "binary": "REG_BINARY"}

    def _reg(self, key):
        import winreg
        hive, _, sub = str(key).replace("/", "\\").partition("\\")
        name = self.HIVES.get(hive.upper().rstrip(":"))
        if not name:
            raise AppError(tr(f"Neznámá větev registru: {hive}", f"Unknown registry hive: {hive}"))
        return winreg, getattr(winreg, name), sub

    def registry_get(self, key, value=None):
        """(data, type name) of a value, a dict of all values when value is None; None if missing."""
        winreg, hive, sub = self._reg(key)
        try:
            with winreg.OpenKey(hive, sub) as k:
                if value is not None:
                    data, kind = winreg.QueryValueEx(k, value)
                    return data, {v: n for n, v in self._kind_ids(winreg).items()}.get(kind, str(kind))
                out, i = {}, 0
                while True:
                    try:
                        name, data, _ = winreg.EnumValue(k, i)
                    except OSError:
                        return out
                    out[name] = data
                    i += 1
        except FileNotFoundError:
            return None

    @staticmethod
    def _kind_ids(winreg):
        return {"string": winreg.REG_SZ, "expand_string": winreg.REG_EXPAND_SZ, "dword": winreg.REG_DWORD,
                "qword": winreg.REG_QWORD, "multi_string": winreg.REG_MULTI_SZ, "binary": winreg.REG_BINARY}

    def registry_set(self, key, value, data, kind="string"):
        winreg, hive, sub = self._reg(key)
        kind_id = self._kind_ids(winreg).get(kind)
        if kind_id is None:
            raise AppError("type: " + ", ".join(self.REG_TYPES))
        if kind in ("dword", "qword"):
            data = int(data)
        with winreg.CreateKeyEx(hive, sub, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, value, 0, kind_id, data)

    def registry_delete_value(self, key, value):
        winreg, hive, sub = self._reg(key)
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, value)

    def registry_export(self, key, path):
        """Backup of a whole key (reg export); restored with registry_import."""
        code, out = _run(["reg", "export", str(key).replace("/", "\\"), path, "/y"], timeout=60)
        if code != 0:
            raise AppError(tr("Zálohu registru se nepodařilo udělat: ", "Could not back up the registry: ") + out.strip()[:200])

    def registry_import(self, path):
        code, out = _run(["reg", "import", path], timeout=60)
        if code != 0:
            raise AppError(tr("Obnova registru selhala: ", "Restoring the registry failed: ") + out.strip()[:200])

    def registry_delete_key(self, key):
        code, out = _run(["reg", "delete", str(key).replace("/", "\\"), "/f"], timeout=60)
        if code != 0:
            raise AppError(out.strip()[:200])

    # Services ---------------------------------------------------------------------------------
    def services(self, name=None):
        import psutil
        out = []
        for s in psutil.win_service_iter():
            try:
                info = s.as_dict()
            except Exception:
                continue
            if name and fold_text(name) not in fold_text(info["name"] + " " + info["display_name"]):
                continue
            out.append({"name": info["name"], "display_name": info["display_name"], "status": info["status"],
                        "start_type": info["start_type"]})
        return out

    def service_control(self, name, action):
        verb = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[action]
        code, out = self.run_command(f"{verb} -Name '{name}' -ErrorAction Stop" + (" -Force" if action != "start" else ""), timeout=90)
        if code != 0:
            raise AppError(out.strip()[:300])

    def service_startup(self, name, start_type):
        st = {"automatic": "Automatic", "manual": "Manual", "disabled": "Disabled", "auto": "Automatic"}[start_type]
        code, out = self.run_command(f"Set-Service -Name '{name}' -StartupType {st} -ErrorAction Stop", timeout=60)
        if code != 0:
            raise AppError(out.strip()[:300])

    # Power plans, priorities, memory -----------------------------------------------------------------
    def power_plans(self):
        code, out = _run(["powercfg", "/list"])
        plans = {}
        for line in out.splitlines():
            m = re.search(r"([0-9a-fA-F-]{36})\s+\((.+?)\)(\s*\*)?", line)
            if m:
                plans[m.group(1).lower()] = {"name": m.group(2), "active": bool(m.group(3))}
        return plans

    def active_power_plan(self):
        return next((g for g, p in self.power_plans().items() if p["active"]), None)

    def set_power_plan(self, guid):
        code, out = _run(["powercfg", "/setactive", guid])
        if code != 0:
            raise AppError(out.strip()[:200])

    PRIORITY = {"idle": 0x40, "below_normal": 0x4000, "normal": 0x20, "above_normal": 0x8000, "high": 0x80}

    def get_priority(self, pid):
        import psutil
        value = psutil.Process(pid).nice()
        return next((k for k, v in self.PRIORITY.items() if v == value), "normal")

    def set_priority(self, pid, priority):
        import psutil
        psutil.Process(pid).nice(self.PRIORITY[priority])

    def trim_memory(self, pid):
        """Ask Windows to page out memory a background program is not using (safe; it comes back on use)."""
        PROCESS_SET_QUOTA, PROCESS_QUERY = 0x0100, 0x0400
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY, False, pid)
        if not handle:
            return False
        try:
            return bool(ctypes.windll.psapi.EmptyWorkingSet(handle))
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)

    def hung_windows(self):
        """[(pid, title)] of windows that do not respond ("Neodpovídá")."""
        user32 = ctypes.windll.user32
        found = []
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _):
            if user32.IsWindowVisible(hwnd) and user32.IsHungAppWindow(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if buffer.value:
                    found.append((pid.value, buffer.value))
            return True
        user32.EnumWindows(EnumProc(callback), 0)
        return found

    def foreground_pid(self):
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value

    # Restore points, drivers, sensors -------------------------------------------------------------
    def create_restore_point(self, description):
        code, out = self.run_command(
            f"Checkpoint-Computer -Description '{description[:60]}' -RestorePointType MODIFY_SETTINGS -ErrorAction Stop", timeout=300)
        if code != 0 or "warning" in out.lower() or "upozorn" in out.lower():
            raise AppError(out.strip()[:300] or tr("Bod obnovení nevznikl (zapni Ochranu systému pro disk C:).",
                                                   "No restore point (turn on System Protection for C:)."))

    def drivers(self):
        code, out = self.run_command("Get-CimInstance Win32_PnPSignedDriver | Where-Object DeviceName | "
                                     "Select-Object DeviceName, DriverVersion, DriverDate | Format-Table -AutoSize | Out-String -Width 200",
                                     timeout=120)
        return out

    def gpu_stats(self):
        """Load, temperature, VRAM, power and throttling of the NVIDIA card (None without nvidia-smi)."""
        fields = "name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,power.limit,power.default_limit,clocks_throttle_reasons.active"
        try:
            code, out = _run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"], timeout=10)
        except AppError:
            return None
        if code != 0 or not out.strip():
            return None
        v = [p.strip() for p in out.strip().splitlines()[0].split(",")]

        def num(x):
            try:
                return float(x)
            except ValueError:
                return None
        reasons = int(v[8], 16) if v[8].startswith("0x") else 0
        return {"name": v[0], "load": num(v[1]), "temperature": num(v[2]), "memory_used_mb": num(v[3]),
                "memory_total_mb": num(v[4]), "power_w": num(v[5]), "power_limit_w": num(v[6]), "default_power_limit_w": num(v[7]),
                # 0x20 sw thermal, 0x40 hw slowdown, 0x80 hw thermal, 0x04 sw power cap
                "thermal_throttle": bool(reasons & (0x20 | 0x40 | 0x80)), "power_throttle": bool(reasons & 0x04)}

    def set_gpu_power_limit(self, watts):
        code, out = _run(["nvidia-smi", "-pl", str(int(watts))], timeout=20)
        if code != 0:
            raise AppError(tr("Limit výkonu grafiky nejde nastavit (potřebuje správce): ", "Cannot set the GPU power limit (needs administrator): ") + out.strip()[:200])

    def cpu_temperature(self):
        """°C from LibreHardwareMonitor/OpenHardwareMonitor if it runs, else from ACPI (often missing)."""
        for ns in ("root/LibreHardwareMonitor", "root/OpenHardwareMonitor"):
            code, out = self.run_command(
                f"Get-CimInstance -Namespace {ns} -ClassName Sensor -ErrorAction Stop | Where-Object {{$_.SensorType -eq 'Temperature' -and $_.Name -match 'CPU Package|Core \\(Tctl|Tdie|Core Max'}} | "
                "Measure-Object -Property Value -Maximum | Select-Object -ExpandProperty Maximum", timeout=20)
            if code == 0 and out.strip():
                try:
                    return float(out.strip().splitlines()[-1].replace(",", "."))
                except ValueError:
                    pass
        return None


def fold_text(text):
    from .policy import fold
    return fold(text)


def _speak_windows(self, text, voice=None):
    """Say a short text aloud: Edge's Czech voice (edge-tts, online) played by Windows, else the
    built-in Windows voice (System.Speech)."""
    import tempfile
    path = None
    try:
        import asyncio
        import edge_tts
        path = os.path.join(tempfile.gettempdir(), f"orion-say-{os.getpid()}.mp3")
        asyncio.run(edge_tts.Communicate(str(text), voice or "cs-CZ-AntoninNeural").save(path))
        script = ("Add-Type -AssemblyName PresentationCore; $p = New-Object System.Windows.Media.MediaPlayer; "
                  "$p.Open([Uri]$env:OS_SAY_FILE); Start-Sleep -Milliseconds 400; $p.Play(); "
                  "while (-not $p.NaturalDuration.HasTimeSpan) { Start-Sleep -Milliseconds 100 }; "
                  "Start-Sleep -Milliseconds ([int]$p.NaturalDuration.TimeSpan.TotalMilliseconds + 300); $p.Close()")
        subprocess.run(["powershell", "-NoProfile", "-Command", script], env=dict(os.environ, OS_SAY_FILE=path),
                       timeout=120, capture_output=True, creationflags=0x08000000)
        return True
    except Exception:
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'cs-CZ' } | Select-Object -First 1; "
                  "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; $s.Speak($env:OS_SAY_TEXT)")
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", script], env=dict(os.environ, OS_SAY_TEXT=str(text)),
                           timeout=120, capture_output=True, creationflags=0x08000000)
            return True
        except Exception:
            return False
    finally:
        if path:
            try:
                os.remove(path)
            except OSError:
                pass


WindowsSystem.speak = _speak_windows
