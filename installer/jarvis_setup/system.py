"""Running commands on Windows: winget, PATH, user environment variables, shortcuts, processes.

With dry_run every command is only printed, so the whole install can be rehearsed on any OS.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

IS_WINDOWS = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


class CommandError(RuntimeError):
    pass


class System:
    def __init__(self, log, dry_run=False):
        self.log = log
        self.dry_run = dry_run
        self.commands = []  # what was run (dry run: what would run), for tests and the log

    # --- commands -------------------------------------------------------------------
    def run(self, cmd, check=True, cwd=None, env=None, capture=False, timeout=None, input_text=None, interactive=False):
        shown = cmd if isinstance(cmd, str) else " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd)
        self.commands.append(shown)
        self.log.debug(f"$ {shown}" + (f"   (in {cwd})" if cwd else ""))
        if self.dry_run:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        full_env = dict(os.environ, **(env or {}))
        try:
            if interactive:
                result = subprocess.run(cmd, cwd=cwd, env=full_env, timeout=timeout)
            else:
                result = subprocess.run(cmd, cwd=cwd, env=full_env, timeout=timeout, input=input_text,
                                        capture_output=True, text=True, encoding="utf-8", errors="replace")
                if result.stdout:
                    self.log.debug(result.stdout[-4000:])
                if result.stderr:
                    self.log.debug(result.stderr[-4000:])
        except FileNotFoundError as e:
            if check:
                raise CommandError(f"{shown}: {e}")
            return subprocess.CompletedProcess(cmd, 127, "", str(e))
        except subprocess.TimeoutExpired:
            if check:
                raise CommandError(f"{shown}: timeout")
            return subprocess.CompletedProcess(cmd, 124, "", "timeout")
        if check and result.returncode != 0:
            tail = ((result.stderr or "") + (result.stdout or ""))[-1500:] if not interactive else ""
            raise CommandError(f"{shown} -> {result.returncode}\n{tail}")
        return result

    def powershell(self, script, check=True, capture=True, timeout=None):
        return self.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                        check=check, timeout=timeout)

    def start_detached(self, cmd, cwd=None, env=None, log_file=None):
        self.commands.append("start " + " ".join(map(str, cmd)))
        if self.dry_run:
            return None
        out = open(log_file, "ab") if log_file else subprocess.DEVNULL
        flags = (DETACHED | CREATE_NO_WINDOW) if IS_WINDOWS else 0
        return subprocess.Popen(cmd, cwd=cwd, env=dict(os.environ, **(env or {})), stdout=out, stderr=out,
                                stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True)

    def which(self, name):
        return shutil.which(name)

    # --- PATH and environment -------------------------------------------------------------
    def refresh_path(self):
        """Picks up PATH entries that installers just added (a new console would see them)."""
        if not IS_WINDOWS:
            return
        import winreg
        parts = []
        for root, key in [(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                          (winreg.HKEY_CURRENT_USER, "Environment")]:
            try:
                with winreg.OpenKey(root, key) as k:
                    value, _ = winreg.QueryValueEx(k, "Path")
                    parts += os.path.expandvars(value).split(";")
            except OSError:
                pass
        extra = [os.path.expandvars(p) for p in [r"%USERPROFILE%\.local\bin", r"%LOCALAPPDATA%\Programs\Ollama",
                                                 r"%APPDATA%\npm", r"%ProgramFiles%\nodejs", r"%ProgramFiles%\Git\cmd",
                                                 r"%ProgramFiles%\Tailscale"]]
        seen, merged = set(), []
        for p in os.environ.get("PATH", "").split(";") + parts + extra:
            if p and p.lower() not in seen and os.path.isdir(p):
                seen.add(p.lower())
                merged.append(p)
        os.environ["PATH"] = ";".join(merged)

    def set_user_env(self, name, value):
        """A permanent user environment variable (like setx), also set for this process."""
        os.environ[name] = value
        self.commands.append(f"setenv {name}={value}")
        if self.dry_run or not IS_WINDOWS:
            return
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        self.powershell("[Environment]::SetEnvironmentVariable('JARVIS_ENV_REFRESH', $null, 'User')", check=False)

    # --- packages --------------------------------------------------------------------------
    def winget(self, package_id, extra=None, check=True):
        if not (self.dry_run or self.which("winget")):
            raise CommandError("winget")
        cmd = ["winget", "install", "--id", package_id, "-e", "--source", "winget", "--silent",
               "--accept-source-agreements", "--accept-package-agreements", "--disable-interactivity"] + (extra or [])
        result = self.run(cmd, check=False, timeout=3600)
        # 0 = installed; -1978335189 / 0x8A15002B = already installed, no newer version
        if result.returncode not in (0, -1978335189, 2316632107, -1978335135, 2316632161) and check:
            raise CommandError(f"winget {package_id} -> {result.returncode}: {(result.stdout or '')[-800:]}")
        self.refresh_path()
        return result

    def download(self, url, target, log_every_mb=100):
        """Resumable download (HTTP Range) to target."""
        self.commands.append(f"download {url} -> {target}")
        if self.dry_run:
            return target
        os.makedirs(os.path.dirname(target), exist_ok=True)
        part = target + ".part"
        done = os.path.getsize(part) if os.path.exists(part) else 0
        request = urllib.request.Request(url, headers={"User-Agent": "jarvis-installer", **({"Range": f"bytes={done}-"} if done else {})})
        with urllib.request.urlopen(request, timeout=60) as response:
            if done and response.status != 206:
                done = 0  # the server ignored the range: start again
            with open(part, "ab" if done else "wb") as f:
                next_log = done + log_every_mb * 2**20
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if done >= next_log:
                        self.log.info(f"    {done / 2**20:.0f} MB")
                        next_log += log_every_mb * 2**20
        os.replace(part, target)
        return target

    # --- shortcuts -------------------------------------------------------------------------
    def shortcut(self, path, target, arguments="", workdir="", icon="", description="", minimized=False):
        self.commands.append(f"shortcut {path} -> {target} {arguments}")
        if self.dry_run or not IS_WINDOWS:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        q = lambda s: str(s).replace("'", "''")
        self.powershell(
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('" + q(path) + "');"
            f"$s.TargetPath = '{q(target)}'; $s.Arguments = '{q(arguments)}'; $s.WorkingDirectory = '{q(workdir)}';"
            f"$s.Description = '{q(description)}';" + (f"$s.IconLocation = '{q(icon)}';" if icon else "")
            + ("$s.WindowStyle = 7;" if minimized else "") + "$s.Save()")

    @staticmethod
    def special_folder(name):
        """Desktop, Programs (Start menu) or Startup of the current user."""
        if not IS_WINDOWS:
            return os.path.join(os.path.expanduser("~"), name)
        base = os.environ.get("APPDATA", "")
        return {"Programs": os.path.join(base, r"Microsoft\Windows\Start Menu\Programs"),
                "Startup": os.path.join(base, r"Microsoft\Windows\Start Menu\Programs\Startup"),
                "Desktop": desktop_folder()}[name]

    # --- network ---------------------------------------------------------------------------
    @staticmethod
    def http_ok(url, timeout=3):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return 200 <= r.status < 500
        except Exception:
            return False

    def wait_http(self, url, seconds):
        if self.dry_run:
            return True
        end = time.time() + seconds
        while time.time() < end:
            if self.http_ok(url):
                return True
            time.sleep(2)
        return False

    @staticmethod
    def online(url="https://huggingface.co"):
        try:
            urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=8)
            return True
        except Exception:
            return False


def desktop_folder():
    """The real Desktop (OneDrive can move it)."""
    if IS_WINDOWS:
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf)  # CSIDL_DESKTOPDIRECTORY
            if buf.value:
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
