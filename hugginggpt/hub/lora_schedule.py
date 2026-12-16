"""Automatic LoRA training of the local model: a Windows scheduled task the Hub keeps in step
with routing.learning.lora in the config.

    schedule: off | daily | weekly     (weekly on `weekday`, 0 = Monday)
    time: "03:00"
    min_new: 300                       new examples needed; otherwise the run ends at once

The task runs `lora_scheduled.py`, which asks finetune/train_lora.py --check first and trains
only when there are enough new examples, and never while a game runs (game mode).
"""
import os
import subprocess
import sys

TASK = "Jarvis LoRA"
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def command(python, hub_dir, config):
    exe = python
    if exe.lower().endswith("python.exe"):
        exe = exe[:-len("python.exe")] + "pythonw.exe" if os.path.isfile(exe[:-len("python.exe")] + "pythonw.exe") else exe
    return f'"{exe}" "{os.path.join(hub_dir, "lora_scheduled.py")}" --config "{config}"'


def schtasks_args(settings, python, hub_dir, config):
    """The schtasks.exe arguments for the settings, or None when the task should not exist."""
    schedule = str(settings.get("schedule") or "off")
    if schedule not in ("daily", "weekly"):
        return None
    time = str(settings.get("time") or "03:00")
    args = ["schtasks", "/Create", "/F", "/TN", TASK, "/TR", command(python, hub_dir, config), "/ST", time]
    if schedule == "daily":
        args += ["/SC", "DAILY"]
    else:
        day = int(settings.get("weekday", 6)) % 7
        args += ["/SC", "WEEKLY", "/D", DAYS[day]]
    return args


def sync(settings, python, hub_dir, config, run=subprocess.run):
    """Create, change or delete the task. Returns {"ok", "state", "error"}."""
    if os.name != "nt" and run is subprocess.run:
        return {"ok": False, "state": "unsupported", "error": "Windows only"}
    args = schtasks_args(settings or {}, python, hub_dir, config)
    if args is None:
        p = run(["schtasks", "/Delete", "/F", "/TN", TASK], capture_output=True, text=True, creationflags=NO_WINDOW)
        return {"ok": True, "state": "off"}
    p = run(args, capture_output=True, text=True, creationflags=NO_WINDOW)
    if p.returncode != 0:
        return {"ok": False, "state": "error", "error": (p.stderr or p.stdout or "").strip()[:300]}
    return {"ok": True, "state": settings.get("schedule")}


def status(run=subprocess.run):
    if os.name != "nt" and run is subprocess.run:
        return {"exists": False, "supported": False}
    p = run(["schtasks", "/Query", "/TN", TASK, "/FO", "LIST"], capture_output=True, text=True, creationflags=NO_WINDOW)
    if p.returncode != 0:
        return {"exists": False, "supported": True}
    info = {}
    for line in p.stdout.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            info[k.strip()] = v.strip()
    return {"exists": True, "supported": True, "next_run": info.get("Next Run Time") or info.get("Příští spuštění"),
            "last_run": info.get("Last Run Time") or info.get("Poslední spuštění")}


if __name__ == "__main__":
    print(status())
    sys.exit(0)
