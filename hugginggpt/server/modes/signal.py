"""One shared signal: which mode is on, and whether a game is running.

The mode manager (inside the JARVIS server) writes it; every other part of JARVIS reads it,
also from other processes: models_server.py, finetune/train_lora.py, PC control and its
performance monitor. A reader needs nothing but this file:

    from modes.signal import game_active, read_signal
    if game_active():
        ...  # do not start heavy GPU/CPU work, do not touch the game's priority or power plan

The file is refreshed every `HEARTBEAT_SECONDS`; when it is older than `max_age` (the JARVIS
server stopped or crashed), readers treat the game mode as off, so nothing waits forever.
"""
import datetime as dt
import json
import os

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(SERVER_DIR, "data", "modes", "game_mode.json")
HEARTBEAT_SECONDS = 30


def write_signal(state, path=None):
    """state: {"mode", "reason", "game_active", "game": {pid, name, exe} | None, "since"}."""
    path = path or DEFAULT_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    body = dict(state, updated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), writer_pid=os.getpid())
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_signal(path=None, max_age=3 * HEARTBEAT_SECONDS):
    """The current signal, or None when there is none or it is stale."""
    try:
        with open(path or DEFAULT_PATH, encoding="utf-8") as f:
            body = json.load(f)
        updated = dt.datetime.fromisoformat(body["updated"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if (dt.datetime.now(dt.timezone.utc) - updated).total_seconds() > max_age:
        return None
    return body


def game_active(path=None):
    body = read_signal(path)
    return bool(body and body.get("game_active"))
