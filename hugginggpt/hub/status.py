"""What runs and how the PC is doing: services, CPU/RAM/GPU/disks, sign-ins, Ollama models, Tailscale.

Every check is read-only and has a short timeout, so the dashboard never hangs.
"""
import datetime as dt
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from config_store import get_path

NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flashing


def run(cmd, timeout=6):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e)


def port_open(host, port, timeout=0.4):
    if host in ("0.0.0.0", "", None, "::"):
        host = "127.0.0.1"
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def http_json(url, timeout=2.0, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"} if data is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (local URLs from the config)
        return json.loads(r.read().decode("utf-8") or "null")


# --- hardware --------------------------------------------------------------------------
def gpus():
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    code, out, _ = run([smi, "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu",
                        "--format=csv,noheader,nounits"])
    if code != 0:
        return []
    result = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue

        def num(x):
            try:
                return float(x)
            except ValueError:
                return None
        result.append({"name": parts[0], "vram_total_gb": round((num(parts[1]) or 0) / 1024, 1),
                       "vram_used_gb": round((num(parts[2]) or 0) / 1024, 1), "util": num(parts[3]), "temp": num(parts[4])})
    return result


def drive_kind(mountpoint):
    """'SSD', 'HDD' or None (Windows: Get-PhysicalDisk via the partition's disk)."""
    if os.name != "nt":
        return None
    letter = mountpoint[:1]
    ps = ("$p = Get-Partition -DriveLetter '%s' -ErrorAction SilentlyContinue; if ($p) { "
          "(Get-PhysicalDisk | Where-Object DeviceId -eq $p.DiskNumber).MediaType }" % letter)
    code, out, _ = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=8)
    out = out.strip()
    return out if out in ("SSD", "HDD") else None


_drive_cache = {"time": 0, "value": []}


def drives(with_kind=False):
    try:
        import psutil
    except ImportError:
        return []
    if with_kind and time.time() - _drive_cache["time"] < 600:
        return _drive_cache["value"]
    out = []
    for part in psutil.disk_partitions(all=False):
        if os.name == "nt" and ("cdrom" in part.opts or not part.fstype):
            continue
        if os.name != "nt" and not (part.mountpoint == "/" or part.mountpoint.startswith(("/mnt", "/media", "/home"))):
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        if u.total < 2**30:
            continue
        d = {"mount": part.mountpoint, "total_gb": round(u.total / 2**30), "free_gb": round(u.free / 2**30), "percent": u.percent}
        if with_kind:
            d["kind"] = drive_kind(part.mountpoint)
        out.append(d)
    if with_kind:
        _drive_cache.update(time=time.time(), value=out)
    return out


def system():
    info = {"platform": sys.platform, "time": dt.datetime.now().isoformat(timespec="seconds")}
    try:
        import psutil
        vm = psutil.virtual_memory()
        info.update(cpu=psutil.cpu_percent(interval=0.2), cpu_count=psutil.cpu_count(),
                    ram_total_gb=round(vm.total / 2**30, 1), ram_used_gb=round((vm.total - vm.available) / 2**30, 1),
                    ram_percent=vm.percent, uptime_h=round((time.time() - psutil.boot_time()) / 3600, 1))
    except ImportError:
        info["psutil_missing"] = True
    info["gpus"] = gpus()
    info["drives"] = drives()
    return info


def ram_total_gb():
    try:
        import psutil
        return psutil.virtual_memory().total / 2**30
    except ImportError:
        return None


# --- services ----------------------------------------------------------------------------
def ollama(endpoint, timeout=1.5):
    base = (endpoint or "http://localhost:11434").rstrip("/").removesuffix("/v1")
    try:
        tags = http_json(base + "/api/tags", timeout)
    except (OSError, ValueError, urllib.error.URLError):
        return {"running": False, "models": [], "loaded": []}
    try:
        loaded = [m.get("name") for m in (http_json(base + "/api/ps", timeout) or {}).get("models", [])]
    except (OSError, ValueError, urllib.error.URLError):
        loaded = []
    models = [{"name": m.get("name"), "size_gb": round((m.get("size") or 0) / 1e9, 1)} for m in (tags or {}).get("models", [])]
    return {"running": True, "models": models, "loaded": loaded}


def tailscale():
    exe = shutil.which("tailscale") or (r"C:\Program Files\Tailscale\tailscale.exe"
                                        if os.path.isfile(r"C:\Program Files\Tailscale\tailscale.exe") else None)
    if not exe:
        return {"installed": False}
    code, out, err = run([exe, "status", "--json"])
    if code != 0 and not out:
        return {"installed": True, "running": False, "error": (err or "").strip()[:200]}
    try:
        st = json.loads(out)
    except ValueError:
        return {"installed": True, "running": False}
    me = st.get("Self") or {}
    return {"installed": True, "running": st.get("BackendState") == "Running", "state": st.get("BackendState"),
            "name": (me.get("DNSName") or "").rstrip("."), "online": me.get("Online")}


def services(cfg, remote_cfg):
    host = get_path(cfg, "http_listen.host", "127.0.0.1")
    items = [
        {"id": "jarvis", "name": {"cs": "Jarvis (server)", "en": "Jarvis (server)"},
         "running": port_open(host, get_path(cfg, "http_listen.port", 8004)), "port": get_path(cfg, "http_listen.port", 8004),
         "startable": True},
        {"id": "models", "name": {"cs": "Expertní modely", "en": "Expert models"},
         "running": port_open(get_path(cfg, "local_inference_endpoint.host", "localhost"),
                              get_path(cfg, "local_inference_endpoint.port", 8005)),
         "port": get_path(cfg, "local_inference_endpoint.port", 8005), "startable": True},
    ]
    oll = ollama(get_path(cfg, "local.endpoint"))
    items.append({"id": "ollama", "name": {"cs": "Ollama (lokální LLM)", "en": "Ollama (local LLM)"}, "running": oll["running"],
                  "detail": ", ".join(oll["loaded"]) or None, "startable": bool(shutil.which("ollama"))})
    if remote_cfg is not None:
        rport = get_path(remote_cfg, "listen.port", 8010)
        items.append({"id": "remote", "name": {"cs": "Připojení z iPhonu", "en": "iPhone connector"},
                      "running": port_open("127.0.0.1", rport), "port": rport, "startable": True})
    if get_path(cfg, "apps.iphone") is not None:
        bport = get_path(cfg, "apps.iphone.bridge_port", 8011)
        items.append({"id": "bridge", "name": {"cs": "Most pro Zkratky iPhonu", "en": "iPhone Shortcuts bridge"},
                      "running": port_open("127.0.0.1", bport), "port": bport, "startable": True})
    return items


def tools():
    """Programs Jarvis relies on (found on PATH)."""
    out = {}
    for name in ("claude", "codex", "ollama", "tailscale", "git", "nvidia-smi"):
        out[name] = bool(shutil.which(name))
    return out


# --- usage ---------------------------------------------------------------------------------
def budget(server_dir, cfg, resolved):
    path = get_path(cfg, "routing.budget.state_file") or "data/claude_budget.json"
    if not os.path.isabs(path):
        path = os.path.join(server_dir, path)
    weekly = get_path(resolved, "routing.budget.weekly_budget_usd")
    out = {"enabled": bool(get_path(cfg, "routing.budget.enabled", False)), "weekly": weekly if isinstance(weekly, (int, float)) else None}
    try:
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return out
    spent = st.get("spent") or {}
    out["spent"] = round(sum(float(v or 0) for v in spent.values()), 2)
    out["spent_by"] = spent
    if st.get("calibrated_budget"):
        out["weekly"] = st["calibrated_budget"]
    if st.get("week_start"):
        out["week_start"] = dt.datetime.fromtimestamp(st["week_start"]).isoformat(timespec="minutes")
        out["week_reset"] = dt.datetime.fromtimestamp(st["week_start"] + 7 * 86400).isoformat(timespec="minutes")
    if out.get("weekly"):
        out["percent"] = round(100 * out["spent"] / out["weekly"], 1)
    return out


# --- sign-ins -------------------------------------------------------------------------------
def _age(path):
    try:
        return dt.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="minutes")
    except OSError:
        return None


def signins(server_dir, cfg):
    """Fast check from the token files; `apps_setup.py check` does the real online test."""
    apps = get_path(cfg, "apps") or {}
    data_dir = apps.get("data_dir") or "data/apps"
    if not os.path.isabs(data_dir):
        data_dir = os.path.join(server_dir, data_dir)

    def p(name):
        return os.path.join(data_dir, name)

    google = get_path(apps, "google") or {}
    client_file = google.get("client_file") or "data/apps/google_client.json"
    if not os.path.isabs(client_file):
        client_file = os.path.join(server_dir, client_file)
    out = [
        {"id": "google", "name": "Google", "enabled": bool(google.get("enabled", False)),
         "configured": os.path.isfile(client_file), "signed_in": os.path.isfile(p("google_token.json")),
         "since": _age(p("google_token.json")),
         "need": {"cs": "Chybí soubor OAuth klienta (google_client.json).", "en": "The OAuth client file (google_client.json) is missing."}},
        {"id": "microsoft", "name": "Microsoft 365", "enabled": bool(get_path(apps, "microsoft.client_id")),
         "configured": bool(get_path(apps, "microsoft.client_id")), "signed_in": os.path.isfile(p("ms_token.json")),
         "since": _age(p("ms_token.json")),
         "need": {"cs": "Vyplň Client ID v části Microsoft 365.", "en": "Fill in the client ID under Microsoft 365."}},
        {"id": "spotify", "name": "Spotify", "enabled": bool(get_path(apps, "spotify.client_id")),
         "configured": bool(get_path(apps, "spotify.client_id")), "signed_in": os.path.isfile(p("spotify_token.json")),
         "since": _age(p("spotify_token.json")),
         "need": {"cs": "Bez Client ID ovládá hudbu mediálními klávesami.", "en": "Without a client ID music uses the media keys."}},
        {"id": "icloud", "name": "iCloud", "enabled": bool(get_path(apps, "icloud.enabled", False)),
         "configured": True, "signed_in": os.path.isfile(p("icloud.json")),
         "since": _age(p("icloud.json")),
         "need": {"cs": "", "en": ""}},
    ]
    out.append({"id": "claude", "name": "Claude Code", "enabled": True, "configured": bool(shutil.which("claude")),
                "signed_in": _claude_signed_in(), "since": None,
                "need": {"cs": "Nainstaluj Claude Code a jednou spusť „claude“.", "en": "Install Claude Code and run “claude” once."}})
    out.append({"id": "chatgpt", "name": "ChatGPT (Codex)", "enabled": True, "configured": bool(shutil.which("codex")),
                "signed_in": os.path.isfile(os.path.join(os.path.expanduser("~"), ".codex", "auth.json")), "since": None,
                "need": {"cs": "Nainstaluj Codex CLI a spusť „codex login“.", "en": "Install the Codex CLI and run “codex login”."}})
    return out


def _claude_signed_in():
    home = os.path.expanduser("~")
    for f in (os.path.join(home, ".claude", ".credentials.json"), os.path.join(home, ".claude.json")):
        if os.path.isfile(f):
            try:
                with open(f, encoding="utf-8") as fh:
                    data = json.load(fh)
                if "credentials" in f or data.get("oauthAccount") or data.get("primaryApiKey"):
                    return True
            except (OSError, ValueError):
                continue
    return False
