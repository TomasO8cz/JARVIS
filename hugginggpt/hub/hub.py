"""ORION Hub (formerly Jarvis Hub): one app for every Jarvis setting, status and sign-in.

    pythonw hugginggpt/hub/hub.py                 # open the Hub (window; no console)
    python  hugginggpt/hub/hub.py --browser       # open it in the browser instead
    python  hugginggpt/hub/hub.py --auto-config   # set what depends on this PC's hardware, then exit
    python  hugginggpt/hub/hub.py --first-run     # open on the welcome page (the installer does this)
    python  hugginggpt/hub/hub.py --config PATH   # another config (default server/configs/config.user.yaml)

The Hub reads and writes server/configs/config.user.yaml (created from config.pc.yaml when it
is missing) and remote/config.yaml. Every change is validated, the old file is backed up to
configs/backups/, and comments in the YAML stay. The UI is a local web page served only on
127.0.0.1 with a random token, shown in a native window (pywebview) or in Edge/Chrome app mode.
"""
import argparse
import copy
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_NAME = "ORION"  # Operational Reasoning and Intelligent Orchestration Network; changeable in settings
HUB = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HUB)

import actions as actions_mod  # noqa: E402
import autoconfig  # noqa: E402
import learning  # noqa: E402
import lora_schedule  # noqa: E402
import schema  # noqa: E402
import status  # noqa: E402
from config_store import ConfigStore, get_path, to_plain  # noqa: E402
from remote_ops import RemoteState  # noqa: E402

ROOT = os.path.dirname(HUB)  # hugginggpt/
SERVER = os.path.join(ROOT, "server")
REMOTE = os.path.join(ROOT, "remote")
WEB = os.path.join(HUB, "web")
# Windows takes MIME types from the registry, where .js is sometimes text/plain; with nosniff the
# browser would then refuse the script, so the Hub's own file types are fixed here.
for _ext, _type in ((".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"), (".html", "text/html")):
    mimetypes.add_type(_type, _ext)
INSTANCE_FILE = os.path.join(HUB, ".hub_instance.json")
MODES = ["normal", "game", "school", "work", "night"]


class Hub:
    def __init__(self, config_path=None, remote_path=None):
        self.config_path = os.path.abspath(config_path or os.path.join(SERVER, "configs", "config.user.yaml"))
        template = os.path.join(SERVER, "configs", "config.pc.yaml")
        self.main = ConfigStore(self.config_path, template=template)
        self.remote = ConfigStore(remote_path or os.path.join(REMOTE, "config.yaml"),
                                  template=os.path.join(REMOTE, "config.example.yaml"),
                                  backup_dir=os.path.join(os.path.dirname(self.config_path), "backups"),
                                  backup_prefix="remote-config")
        self.paths = {"root": ROOT, "server": SERVER, "remote": REMOTE, "hub": HUB, "config": self.config_path,
                      "remote_config": self.remote.path}
        self.actions = actions_mod.Actions(self.paths)
        self.created = False
        self._resolved = (0, None, None)
        self.last_ping = time.time()

    # --- config --------------------------------------------------------------------------
    def ensure(self):
        self.created = self.main.ensure()
        return self.created

    def store(self, file):
        return self.main if file == schema.MAIN else self.remote

    def remote_available(self):
        return os.path.isdir(REMOTE)

    def values(self):
        main = self.main.plain()
        remote = self.remote.plain() if self.remote_available() else {}
        out = {schema.MAIN: {}, schema.REMOTE: {}}
        present = {schema.MAIN: [], schema.REMOTE: []}
        for (file, key), f in schema.FIELDS.items():
            data = main if file == schema.MAIN else remote
            if f.get("virtual") and f["type"] == "notify":
                routes, any_present = {}, False
                for m in MODES:
                    r = get_path(data, f"modes.modes.{m}.notifications")
                    if isinstance(r, dict):
                        routes[m], any_present = r, True
                    else:
                        routes[m] = f["default"].get(m, {"default": "pc"})
                out[file][key] = routes
                if any_present:
                    present[file].append(key)
                continue
            v = get_path(data, key, KeyError)
            if v is KeyError:
                out[file][key] = copy.deepcopy(f.get("default"))
            else:
                present[file].append(key)
                out[file][key] = "" if v is None and f["type"] in ("text", "secret", "select", "date") else v
                if v is None and f["type"] in ("list", "paths", "multiselect", "schedule", "nightly"):
                    out[file][key] = []
                if v is None and f["type"] == "stages":
                    out[file][key] = "auto"
                if v is None and f["type"] == "dict":
                    out[file][key] = {}
        return out, present, main

    def resolved(self, main):
        """What the `auto` values become (core's tiers.py), cached for 30 s."""
        stamp = os.path.getmtime(self.config_path) if os.path.exists(self.config_path) else 0
        t, s, cached = self._resolved
        if cached is not None and s == stamp and time.time() - t < 30:
            return cached
        result = {}
        tiers_path = os.path.join(SERVER, "tiers.py")
        if os.path.isfile(tiers_path):
            try:
                if SERVER not in sys.path:
                    sys.path.append(SERVER)
                import tiers
                cfg = tiers.apply(copy.deepcopy(main), log=lambda *a, **k: None)
                for key in ("primary_provider", "anthropic.backend", "routing.budget.weekly_budget_usd", "routing.stages",
                            "local.model", "local.vision_model", "chatgpt.enabled"):
                    result[key] = get_path(cfg, key)
            except Exception as e:  # an invalid subscription value: show it, do not crash
                result["error"] = str(e)
        self._resolved = (time.time(), stamp, result)
        return result

    def state(self):
        values, present, main = self.values()
        return {"schema": schema.public_schema(), "values": values, "present": present,
                "resolved": self.resolved(main), "lang": main.get("language") or "cs",
                "assistant_name": main.get("assistant_name") or DEFAULT_NAME,
                "paths": {"config": self.config_path, "remote": self.remote.path if self.remote_available() else None},
                "remote_exists": self.remote.exists(), "remote_available": self.remote_available(),
                "created": self.created, "warnings": self.warnings(values[schema.MAIN])}

    def warnings(self, main_values):
        return schema.cross_check(main_values, status.ram_total_gb())

    def save(self, changes):
        """changes = {"main": {key: value}, "remote": {key: value}} -> {ok, errors, warnings}"""
        errors, clean = {}, {schema.MAIN: {}, schema.REMOTE: {}}
        for file in (schema.MAIN, schema.REMOTE):
            for key, value in (changes.get(file) or {}).items():
                f = schema.find(key, file)
                if f is None:
                    errors[f"{file}:{key}"] = {"cs": "Neznámé nastavení.", "en": "Unknown setting."}
                    continue
                try:
                    clean[file][key] = schema.validate(f, value)
                except schema.Invalid as e:
                    errors[f"{file}:{key}"] = e.msg
        if errors:
            return {"ok": False, "errors": errors}
        written = []
        main_changes = {}
        for key, value in clean[schema.MAIN].items():
            f = schema.find(key)
            if f.get("virtual") and f["type"] == "notify":
                for m, routes in value.items():
                    main_changes[f"modes.modes.{m}.notifications"] = routes
            else:
                main_changes[key] = value
        if main_changes:
            self.main.ensure()
            self.main.update(main_changes)
            written.append(self.config_path)
        remote_changes = dict(clean[schema.REMOTE])
        if self.remote_available() and (remote_changes or ("language" in main_changes and self.remote.exists())):
            if "language" in main_changes:
                remote_changes["language"] = main_changes["language"]  # the connector speaks the same language
            self.remote.ensure()
            self.remote.update(remote_changes)
            written.append(self.remote.path)
        values, _, _ = self.values()
        result = {"ok": True, "written": written, "warnings": self.warnings(values[schema.MAIN]),
                  "restart": bool(main_changes) or bool(remote_changes)}
        if any(k.startswith("routing.learning.lora.") for k in main_changes):
            result["lora"] = self.sync_lora()
        main = self.main.plain()
        result["jarvis_running"] = status.port_open("127.0.0.1", get_path(main, "http_listen.port", 8004))
        return result

    def sync_lora(self):
        settings = get_path(self.main.plain(), "routing.learning.lora") or {}
        try:
            return lora_schedule.sync(settings, self.actions.python_finetune(), HUB, self.config_path)
        except OSError as e:
            return {"ok": False, "state": "error", "error": str(e)}

    # --- auto config ------------------------------------------------------------------------
    def auto_preview(self):
        hw = autoconfig.detect()
        main = self.main.plain()
        return {"hardware": hw, "changes": autoconfig.diff(main, autoconfig.recommend(hw), get_path)}

    def auto_apply(self, keys=None):
        preview = self.auto_preview()
        changes = {c["key"]: c["new"] for c in preview["changes"] if keys is None or c["key"] in keys}
        result = {"hardware": preview["hardware"], "applied": changes}
        if changes:
            self.main.ensure()
            self.main.update(changes, reason="auto")
            if any(k.startswith("routing.learning.lora.") for k in changes):
                result["lora"] = self.sync_lora()  # the scheduled training task follows the config
        return result

    # --- PC control log ------------------------------------------------------------------------
    def pc_log(self, count=50):
        main = self.main.plain()
        data_dir = get_path(main, "pc_control.data_dir") or "data/pc"
        if not os.path.isabs(data_dir):
            data_dir = os.path.join(SERVER, data_dir)
        entries = []
        try:
            with open(os.path.join(data_dir, "actions.jsonl"), encoding="utf-8") as f:
                lines = f.readlines()[-count:]
            for line in lines:
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
        except OSError:
            pass
        try:
            with open(os.path.join(data_dir, "undo.json"), encoding="utf-8") as f:
                undo = json.load(f)
        except (OSError, ValueError):
            undo = []
        return {"entries": list(reversed(entries)), "undo": [{"time": u.get("time"), "request": u.get("request"),
                                                              "items": len(u.get("items") or [])} for u in reversed(undo)][:20]}

    def jarvis_url(self):
        main = self.main.plain()
        host = get_path(main, "http_listen.host", "127.0.0.1")
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        return f"http://{host}:{get_path(main, 'http_listen.port', 8004)}"

    def modes_now(self):
        main = self.main.plain()
        data_dir = get_path(main, "modes.data_dir") or "data/modes"
        if not os.path.isabs(data_dir):
            data_dir = os.path.join(SERVER, data_dir)
        for name in ("state.json", "current.json", "manual.json"):
            try:
                with open(os.path.join(data_dir, name), encoding="utf-8") as f:
                    st = json.load(f)
                mode = st.get("mode") or st.get("current")
                if mode:
                    return {"mode": mode, "until": st.get("until")}
            except (OSError, ValueError, AttributeError):
                continue
        return None


# --- HTTP ---------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    hub: Hub = None
    token: str = ""
    first_run = False
    server_version = "JarvisHub"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                         "connect-src 'self'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        # against DNS rebinding: only our own address
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _auth(self):
        return self._host_ok() and secrets.compare_digest(self.headers.get("X-Hub-Token") or "", self.token)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            raise ValueError("too large")
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "host"})
        url = urllib.parse.urlparse(self.path)
        if not url.path.startswith("/api/"):
            return self._static(url.path)
        if not self._auth():
            return self._send(401, {"error": "token"})
        q = dict(urllib.parse.parse_qsl(url.query))
        try:
            return self._send(200, self.route_get(url.path, q))
        except Exception as e:
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        if not self._auth():
            return self._send(401, {"error": "token"})
        url = urllib.parse.urlparse(self.path)
        try:
            body = self._body()
            return self._send(200, self.route_post(url.path, body))
        except (ValueError, KeyError, FileNotFoundError, RuntimeError, PermissionError) as e:
            return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        except Exception as e:
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def _static(self, path):
        if path in ("/", "/index.html"):
            with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
                html = f.read()
            html = html.replace("__HUB_TOKEN__", self.token).replace("__FIRST_RUN__", "true" if self.first_run else "false")
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        name = os.path.normpath(path.lstrip("/"))
        full = os.path.join(WEB, name)
        if name.startswith("..") or os.path.isabs(name) or not os.path.isfile(full):
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            return self._send(200, f.read(), ctype)

    def route_get(self, path, q):
        h = self.hub
        h.last_ping = time.time()
        if path == "/api/ping":
            return {"ok": True}
        if path == "/api/state":
            return h.state()
        if path == "/api/status":
            main = h.main.plain()
            remote = h.remote.plain() if h.remote.exists() else (None if not h.remote_available() else {})
            return {"system": status.system(), "services": status.services(main, remote), "tools": status.tools(),
                    "budget": status.budget(SERVER, main, h.resolved(main)), "mode": h.modes_now(),
                    "assistant_name": main.get("assistant_name") or DEFAULT_NAME}
        if path == "/api/signins":
            return {"items": status.signins(SERVER, h.main.plain())}
        if path == "/api/ollama":
            main = h.main.plain()
            o = status.ollama(get_path(main, "local.endpoint"))
            g = status.gpus()
            o["vram_gb"] = max((x["vram_total_gb"] for x in g), default=0)
            o["ram_gb"] = round(status.ram_total_gb() or 0)
            o["installed"] = bool(shutil.which("ollama"))
            return o
        if path == "/api/drives":
            return {"drives": status.drives(with_kind=True)}
        if path == "/api/job":
            return h.actions.job(q.get("name", "")) or {"running": False, "missing": True}
        if path == "/api/pc/log":
            return h.pc_log(int(q.get("count", 50)))
        if path == "/api/remote":
            rs = RemoteState(os.path.join(REMOTE, get_path(h.remote.plain(), "security.state_file") or "data/oauth_state.json"))
            return {"available": h.remote_available(), "exists": h.remote.exists(), "state": rs.summary(),
                    "tailscale": status.tailscale(), "public_url": get_path(h.remote.plain(), "public_url")}
        if path == "/api/profile":
            main = h.main.plain()
            return {"profile": learning.read_profile(SERVER, main), "learning": learning.learning_status(SERVER, main),
                    "jarvis_running": status.port_open("127.0.0.1", get_path(main, "http_listen.port", 8004))}
        if path == "/api/memory":
            return learning.read_memory(SERVER, h.main.plain(), q.get("q", ""), q.get("offset", 0), q.get("limit", 50))
        if path == "/api/lora":
            return lora_schedule.status()
        if path == "/api/version":
            return h.actions.version()
        if path == "/api/admin-autostart":
            return h.actions.admin_autostart_status()
        if path == "/api/backups":
            return {"main": h.main.backups(), "remote": h.remote.backups() if h.remote_available() else []}
        if path == "/api/autoconfig":
            return h.auto_preview()
        raise KeyError(path)

    def route_post(self, path, b):
        h = self.hub
        if path == "/api/save":
            return h.save(b)
        if path == "/api/autoconfig":
            return h.auto_apply(b.get("keys"))
        if path == "/api/login":
            if b.get("service") in ("claude", "chatgpt"):
                h.actions.login_tool(b["service"])
            else:
                h.actions.login(b.get("service"))
            return {"ok": True}
        if path == "/api/logout":
            h.actions.logout(b.get("service"))
            return {"ok": True}
        if path == "/api/check-apps":
            return h.actions.check_apps()
        if path == "/api/service":
            sid, action = b.get("id"), b.get("action")
            if action == "start":
                h.actions.start(sid)
                return {"ok": True}
            if action == "stop":
                main = h.main.plain()
                port = {"jarvis": get_path(main, "http_listen.port", 8004),
                        "models": get_path(main, "local_inference_endpoint.port", 8005),
                        "bridge": get_path(main, "apps.iphone.bridge_port", 8011),
                        "remote": get_path(h.remote.plain(), "listen.port", 8010)}.get(sid)
                if port is None:
                    raise ValueError(sid)
                return {"ok": True, "stopped": h.actions.stop(sid, port)}
            raise ValueError(action)
        if path == "/api/pull":
            return h.actions.pull_model(b.get("name", ""))
        if path == "/api/pc/undo":
            return {"message": h.actions.undo(h.jarvis_url())}
        if path == "/api/remote/password":
            rs = RemoteState(os.path.join(REMOTE, get_path(h.remote.plain(), "security.state_file") or "data/oauth_state.json"))
            rs.set_password(b.get("password") or "")
            return {"ok": True}
        if path == "/api/remote/apikey":
            rs = RemoteState(os.path.join(REMOTE, get_path(h.remote.plain(), "security.state_file") or "data/oauth_state.json"))
            return {"key": rs.new_api_key(str(b.get("name") or "phone")[:40])}
        if path == "/api/remote/signout":
            rs = RemoteState(os.path.join(REMOTE, get_path(h.remote.plain(), "security.state_file") or "data/oauth_state.json"))
            rs.sign_out_all()
            return {"ok": True}
        if path == "/api/profile":
            return learning.write_profile(SERVER, h.main.plain(), b.get("facts"), bool(b.get("clear_habits")), b.get("lessons"))
        if path == "/api/memory/delete":
            return learning.delete_memory(SERVER, h.main.plain(), b.get("items"), bool(b.get("all")))
        if path == "/api/lora":
            h.actions.train_lora()
            return {"ok": True}
        if path == "/api/admin-autostart":
            if not isinstance(b.get("enabled"), bool):
                raise ValueError("enabled")
            h.actions.admin_autostart(b["enabled"])
            return {"ok": True}
        if path == "/api/comms":
            return h.actions.comms(b.get("cmd", ""), h.jarvis_url()) or {"ok": True}
        if path == "/api/restart":
            main = h.main.plain()
            return h.actions.restart_jarvis(get_path(main, "http_listen.port", 8004))
        if path == "/api/update/check":
            return h.actions.check_updates()
        if path == "/api/update":
            return h.actions.update()
        if path == "/api/backups/restore":
            store = h.store(b.get("file", schema.MAIN))
            store.restore(b.get("name", ""))
            return {"ok": True}
        if path == "/api/open":
            return {"path": h.actions.open_folder(b.get("which"))}
        if path == "/api/quit":
            threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
            return {"ok": True}
        raise KeyError(path)


def serve(hub, first_run=False, port=0):
    Handler.hub = hub
    Handler.token = secrets.token_urlsafe(24)
    Handler.first_run = first_run
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    return httpd, url


def find_app_browser():
    if os.name != "nt":
        return shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("microsoft-edge")
    for base in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("LOCALAPPDATA", "")):
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            p = os.path.join(base, rel)
            if base and os.path.isfile(p):
                return p
    return None


def open_window(url, title, browser=False):
    """Native window (pywebview) -> blocks until closed. Else app-mode browser and wait for pings."""
    if not browser:
        try:
            import webview  # pywebview: Edge WebView2 on Windows
            webview.create_window(title, url, width=1240, height=860, min_size=(900, 600))
            webview.start()
            return "window"
        except Exception:
            pass
    exe = find_app_browser() if not browser else None
    if exe:
        profile = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "JarvisHub", "browser")
        subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1240,860", "--no-first-run"])
    else:
        webbrowser.open(url)
    return "browser"


def write_instance(url, token, config):
    try:
        with open(INSTANCE_FILE, "w", encoding="utf-8") as f:
            json.dump({"url": url, "token": token, "pid": os.getpid(), "config": config}, f)
    except OSError:
        pass


def running_instance():
    try:
        with open(INSTANCE_FILE, encoding="utf-8") as f:
            inst = json.load(f)
        import urllib.request
        req = urllib.request.Request(inst["url"] + "api/ping", headers={"X-Hub-Token": inst["token"]})
        with urllib.request.urlopen(req, timeout=1) as r:  # noqa: S310
            if r.status == 200:
                return inst
    except Exception:
        return None
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description="ORION Hub")
    parser.add_argument("--config", help="config to edit (default: server/configs/config.user.yaml)")
    parser.add_argument("--remote-config", help="iPhone connector config (default: remote/config.yaml)")
    parser.add_argument("--auto-config", action="store_true", help="set hardware-dependent values and exit")
    parser.add_argument("--first-run", action="store_true", help="open on the welcome page")
    parser.add_argument("--browser", action="store_true", help="open in the default browser")
    parser.add_argument("--no-window", action="store_true", help="only serve (prints the URL); for tests")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)

    hub = Hub(args.config, args.remote_config)
    if args.auto_config:
        hub.ensure()
        result = hub.auto_apply()
        hw = result["hardware"]
        print(f"RAM {hw['ram_gb']:.0f} GB, GPU {hw['gpu'] or '-'} ({hw['vram_gb']:.1f} GB), {hw['language']}")
        for k, v in result["applied"].items():
            print(f"  {k}: {v}")
        print(f"{len(result['applied'])} changed in {hub.config_path}")
        return 0

    if not args.no_window:
        inst = running_instance()
        if inst and os.path.normcase(inst.get("config") or "") == os.path.normcase(hub.config_path):
            # already open: show it again instead of a second Hub
            open_window(inst["url"], "ORION Hub", browser=True)
            return 0

    hub.ensure()
    httpd, url = serve(hub, args.first_run, args.port)
    if not args.no_window:
        write_instance(url, Handler.token, hub.config_path)
    title = f"{hub.main.plain().get('assistant_name') or DEFAULT_NAME} Hub"
    if args.no_window:
        print(url, Handler.token, flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0
    how = open_window(url, title, args.browser)
    if how == "browser":
        # no native window: stay while the page pings (every 5 s); quit 2 minutes after it is closed
        while time.time() - hub.last_ping < 120:
            time.sleep(5)
    try:
        os.remove(INSTANCE_FILE)
    except OSError:
        pass
    httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
