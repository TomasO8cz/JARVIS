"""Things the Hub starts: sign-ins, Jarvis' services, model downloads, undo, updates.

Interactive steps (sign-ins ask in a browser or console) open in their own console window,
so the Hub stays responsive. Nothing here runs a command built from text the UI sent:
every command is a fixed list, and only names from fixed sets are accepted.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error

import status

NEW_CONSOLE = 0x00000010 if os.name == "nt" else 0  # CREATE_NEW_CONSOLE
LOGIN_SERVICES = ("google", "microsoft", "spotify", "icloud")
SERVICES = ("jarvis", "models", "remote", "bridge", "ollama")


class Actions:
    def __init__(self, paths):
        self.p = paths  # dict: root, server, remote, hub, config, remote_config
        self.jobs = {}
        self.lock = threading.Lock()

    # --- python of the Jarvis install ----------------------------------------------------
    def python(self, console=True):
        """The server's virtual environment if there is one, else the Python running the Hub."""
        names = ["Scripts/python.exe", "bin/python"]
        for base in (os.path.join(self.p["server"], ".venv"), os.path.join(self.p["root"], ".venv"),
                     os.path.join(os.path.dirname(self.p["root"]), ".venv"), os.path.join(self.p["root"], "venv")):
            for n in names:
                exe = os.path.join(base, n)
                if os.path.isfile(exe):
                    return exe
        exe = sys.executable
        if console and exe.lower().endswith("pythonw.exe"):
            exe = exe[:-len("pythonw.exe")] + "python.exe"
        return exe

    def python_finetune(self):
        """Python for LoRA training: the installer's separate .venv-finetune (own PyTorch + unsloth),
        else the normal one. unsloth does not fit next to the server's torch, so training needs it."""
        for base in (os.path.join(self.p["root"], ".venv-finetune"),
                     os.path.join(os.path.dirname(self.p["root"]), ".venv-finetune")):
            for n in ("Scripts/python.exe", "bin/python"):
                exe = os.path.join(base, n)
                if os.path.isfile(exe):
                    return exe
        return self.python()

    def _spawn(self, cmd, cwd, console=True, title=None):
        kwargs = {"cwd": cwd}
        if os.name == "nt":
            kwargs["creationflags"] = NEW_CONSOLE if console else status.NO_WINDOW
        else:
            kwargs["start_new_session"] = True
            kwargs["stdout"] = subprocess.DEVNULL
            kwargs["stderr"] = subprocess.DEVNULL
        proc = subprocess.Popen(cmd, **kwargs)  # noqa: S603 (fixed command lists)
        return proc

    def _job(self, name, cmd, cwd, timeout=600):
        """Run in the background and keep the output for the UI (GET /api/jobs/<name>)."""
        job = {"name": name, "running": True, "output": "", "code": None, "started": time.time()}
        with self.lock:
            old = self.jobs.get(name)
            if old and old["running"]:
                return old
            self.jobs[name] = job

        def work():
            try:
                p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                                   encoding="utf-8", errors="replace", creationflags=status.NO_WINDOW)
                job["output"] = (p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).strip()[-20000:]
                job["code"] = p.returncode
            except subprocess.TimeoutExpired:
                job["output"], job["code"] = "timeout", -1
            except OSError as e:
                job["output"], job["code"] = str(e), -1
            job["running"] = False
        threading.Thread(target=work, daemon=True).start()
        return job

    def job(self, name):
        return self.jobs.get(name)

    # --- sign-ins ----------------------------------------------------------------------------
    def login(self, service):
        if service not in LOGIN_SERVICES:
            raise ValueError(service)
        self._spawn([self.python(), "apps_setup.py", "--config", self.p["config"], "login", service], self.p["server"])

    def logout(self, service):
        if service != "icloud":
            # token files: removing them signs out (Google/Microsoft/Spotify keep nothing else)
            name = {"google": "google_token.json", "microsoft": "ms_token.json", "spotify": "spotify_token.json"}.get(service)
            if not name:
                raise ValueError(service)
            path = os.path.join(self.p["server"], "data", "apps", name)
            if os.path.isfile(path):
                os.remove(path)
            return
        self._job("logout-icloud", [self.python(), "apps_setup.py", "--config", self.p["config"], "logout", "icloud"],
                  self.p["server"], 60)

    def check_apps(self):
        return self._job("check-apps", [self.python(), "apps_setup.py", "--config", self.p["config"], "check"], self.p["server"], 180)

    def login_tool(self, tool):
        if tool == "claude":
            exe = shutil.which("claude")
            if not exe:
                raise FileNotFoundError("claude")
            self._spawn([exe], os.path.expanduser("~"))
        elif tool == "chatgpt":
            exe = shutil.which("codex")
            if not exe:
                raise FileNotFoundError("codex")
            self._spawn([exe, "login"], os.path.expanduser("~"))
        else:
            raise ValueError(tool)

    # --- services ------------------------------------------------------------------------------
    def start(self, service):
        cfg = self.p["config"]
        if service == "jarvis":
            self._spawn([self.python(), "awesome_chat.py", "--config", cfg, "--mode", "server"], self.p["server"])
        elif service == "models":
            self._spawn([self.python(), "models_server.py", "--config", cfg], self.p["server"])
        elif service == "bridge":
            self._spawn([self.python(), "iphone_bridge.py", "--config", cfg], self.p["server"])
        elif service == "remote":
            script = os.path.join(self.p["remote"], "start_remote.ps1")
            if os.name == "nt" and os.path.isfile(script):
                self._spawn(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script], self.p["remote"])
            else:
                self._spawn([self.python(), "jarvis_mcp.py"], self.p["remote"])
        elif service == "ollama":
            exe = shutil.which("ollama")
            if not exe:
                raise FileNotFoundError("ollama")
            self._spawn([exe, "serve"], os.path.expanduser("~"), console=False)
        else:
            raise ValueError(service)

    def stop(self, service, port):
        """Stop the process listening on the service's port (only Jarvis' own ports)."""
        if service not in SERVICES or service == "ollama":
            raise ValueError(service)
        try:
            import psutil
        except ImportError:
            raise RuntimeError("psutil")
        stopped = 0
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == int(port) and c.status == psutil.CONN_LISTEN and c.pid:
                try:
                    proc = psutil.Process(c.pid)
                    if "python" not in proc.name().lower():
                        continue  # never stop something that is not Jarvis
                    proc.terminate()
                    stopped += 1
                except psutil.Error:
                    continue
        return stopped

    def restart_jarvis(self, port, wait=20):
        """Config is read only at start: stop Jarvis (if it runs) and start it again."""
        was = status.port_open("127.0.0.1", port)
        if was:
            self.stop("jarvis", port)
            for _ in range(wait * 2):
                if not status.port_open("127.0.0.1", port):
                    break
                time.sleep(0.5)
        self.start("jarvis")
        return {"ok": True, "was_running": was}

    # --- messages and calls (comms_setup.py of the comms PR) -------------------------------------
    COMMS_INTERACTIVE = ("telegram", "call")
    COMMS_JOBS = ("test", "status", "twilio-check", "twilio-test", "briefing")
    COMMS_SERVER = {"test": "ring", "twilio-check": "check", "twilio-test": "phone"}  # POST /comms/test-call kinds

    def comms(self, cmd, jarvis_url=None):
        """Through running Jarvis when it runs (POST /comms/test-call), else comms_setup.py."""
        if cmd not in self.COMMS_INTERACTIVE and cmd not in self.COMMS_JOBS:
            raise ValueError(cmd)
        if jarvis_url and cmd in self.COMMS_SERVER:
            try:
                r = status.http_json(jarvis_url.rstrip("/") + "/comms/test-call", timeout=90, data={"kind": self.COMMS_SERVER[cmd]})
                job = {"name": "comms", "running": False, "code": 0, "output": json.dumps(r, ensure_ascii=False, indent=1)}
                self.jobs["comms"] = job
                return job
            except urllib.error.HTTPError as e:  # 400 {ok: false, error, missing}
                body = e.read().decode("utf-8", "replace")
                job = {"name": "comms", "running": False, "code": 1, "output": body}
                self.jobs["comms"] = job
                return job
            except (OSError, ValueError, urllib.error.URLError):
                pass  # Jarvis is not running: use the command line
        script = os.path.join(self.p["server"], "comms_setup.py")
        if not os.path.isfile(script):
            raise FileNotFoundError("comms_setup.py")
        if cmd in self.COMMS_INTERACTIVE:  # asks for the bot token / shows the pairing steps
            self._spawn([self.python(), "comms_setup.py", "--config", self.p["config"], cmd], self.p["server"])
            return None
        extra = ["--json"] if cmd in ("status", "twilio-check", "twilio-test") else []
        return self._job("comms", [self.python(), "comms_setup.py", "--config", self.p["config"], cmd, *extra], self.p["server"], 180)

    # --- local models ------------------------------------------------------------------------
    def pull_model(self, name):
        exe = shutil.which("ollama")
        if not exe:
            raise FileNotFoundError("ollama")
        if not name or not all(ch.isalnum() or ch in ".:-_/" for ch in name) or len(name) > 100:
            raise ValueError(name)
        return self._job("pull", [exe, "pull", name], os.path.expanduser("~"), 7200)

    def train_lora(self):
        """LoRA training of the local model (finetune/train_lora.py) in its own console: 30 to 60 min on the GPU."""
        script = os.path.join(self.p["server"], "finetune", "train_lora.py")
        if not os.path.isfile(script):
            raise FileNotFoundError("finetune/train_lora.py")
        self._spawn([self.python_finetune(), script, "--config", self.p["config"]], self.p["server"])

    # --- PC control ----------------------------------------------------------------------------
    def undo(self, jarvis_url):
        """Undo the last PC change: through running Jarvis (so its memory stays right), else directly."""
        try:
            r = status.http_json(jarvis_url.rstrip("/") + "/hugginggpt", timeout=60,
                                 data={"messages": [{"role": "user", "content": "vrať to"}]})
            return (r or {}).get("message") or json.dumps(r, ensure_ascii=False)
        except (OSError, ValueError, urllib.error.URLError):
            pass
        p = subprocess.run([self.python(), os.path.join(self.p["hub"], "pc_undo.py"), "--config", self.p["config"]],
                           cwd=self.p["server"], capture_output=True, text=True, timeout=120, encoding="utf-8",
                           errors="replace", creationflags=status.NO_WINDOW)
        if p.returncode != 0:
            raise RuntimeError((p.stderr or p.stdout).strip()[-500:])
        return p.stdout.strip()

    # --- updates -------------------------------------------------------------------------------
    def _git(self, *args, timeout=60):
        git = shutil.which("git")
        if not git:
            return -1, "", "git"
        return status.run([git, "-C", self.p["root"], *args], timeout=timeout)

    def version(self):
        code, out, _ = self._git("describe", "--always", "--dirty", "--tags")
        _, branch, _ = self._git("rev-parse", "--abbrev-ref", "HEAD")
        _, date, _ = self._git("log", "-1", "--format=%cI")
        return {"git": code == 0, "version": out.strip() or None, "branch": branch.strip() or None, "date": date.strip() or None,
                "updater": self.updater()}

    def updater(self):
        for rel in ("installer/scripts/update-orion.ps1", "installer/scripts/update-jarvis.ps1", "installer/update.ps1", "update.ps1"):
            path = os.path.join(os.path.dirname(self.p["root"]), rel)
            if os.path.isfile(path):
                return path
        return None

    def check_updates(self):
        code, _, err = self._git("fetch", "--quiet", timeout=60)
        if code != 0:
            return {"ok": False, "error": err.strip()[:300]}
        _, behind, _ = self._git("rev-list", "--count", "HEAD..@{u}")
        _, log, _ = self._git("log", "--format=%h %s", "-15", "HEAD..@{u}")
        try:
            n = int(behind.strip())
        except ValueError:
            n = 0
        return {"ok": True, "behind": n, "changes": [l for l in log.splitlines() if l.strip()]}

    def update(self):
        upd = self.updater()
        if upd and upd.endswith(".ps1") and os.name == "nt":
            # the installer's updater: git pull, new packages, new config keys, missing models, check, restart
            self._spawn(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", upd, "-Command", "update"],
                        os.path.dirname(upd))
            return {"started": "updater"}
        git = shutil.which("git")
        if not git:
            raise FileNotFoundError("git")
        return self._job("update", [git, "-C", self.p["root"], "pull", "--ff-only"], self.p["root"], 300)

    # --- start as administrator ------------------------------------------------------------------
    ADMIN_TASK = "ORION (spravce)"  # the installer's task (installer/scripts/admin-autostart-orion.ps1)

    def admin_script(self):
        path = os.path.join(os.path.dirname(self.p["root"]), "installer", "scripts", "admin-autostart-orion.ps1")
        return path if os.path.isfile(path) else None

    def admin_autostart_status(self):
        """Is the Task Scheduler task that starts ORION as administrator at sign-in there?"""
        if os.name != "nt":
            return {"supported": False, "enabled": False, "script": bool(self.admin_script())}
        code, out, _ = status.run(["schtasks", "/Query", "/TN", self.ADMIN_TASK, "/FO", "LIST"], timeout=15)
        job = self.jobs.get("admin-autostart")
        return {"supported": True, "enabled": code == 0, "script": bool(self.admin_script()),
                "running": bool(job and job["running"])}

    def admin_autostart(self, enable):
        """Set up or remove the task. The script asks for administrator once (UAC) and waits for it."""
        script = self.admin_script()
        if not script:
            raise FileNotFoundError("installer/scripts/admin-autostart-orion.ps1")
        if os.name != "nt":
            raise RuntimeError("Windows only")
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script]
        if not enable:
            cmd.append("-Remove")
        return self._job("admin-autostart", cmd, os.path.dirname(script), 300)

    # --- folders -------------------------------------------------------------------------------
    def open_folder(self, which):
        target = {"config": os.path.dirname(self.p["config"]), "backups": os.path.join(os.path.dirname(self.p["config"]), "backups"),
                  "logs": os.path.join(self.p["server"], "logs"), "pc_data": os.path.join(self.p["server"], "data", "pc"),
                  "jarvis": self.p["root"]}.get(which)
        if not target:
            raise ValueError(which)
        os.makedirs(target, exist_ok=True)
        if os.name == "nt":
            os.startfile(target)  # noqa: S606
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", target])
        return target
