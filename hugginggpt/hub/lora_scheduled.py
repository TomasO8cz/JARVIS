"""Run by the "Jarvis LoRA" scheduled task: train the local model only when it is worth it.

Checks (in hugginggpt/server): enough new examples (train_lora.py --check --min-new N) and
no game running (game mode's state). Output goes to server/logs/lora.log.
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys

HUB = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(os.path.dirname(HUB), "server")


def game_running(server_dir):
    for name in ("state.json", "current.json"):
        try:
            with open(os.path.join(server_dir, "data", "modes", name), encoding="utf-8") as f:
                if (json.load(f) or {}).get("mode") == "game":
                    return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=os.path.join(SERVER, "configs", "config.user.yaml"))
    args = parser.parse_args(argv)
    sys.path.insert(0, HUB)
    from config_store import ConfigStore, get_path
    cfg = ConfigStore(args.config).plain()
    min_new = int(get_path(cfg, "routing.learning.lora.min_new") or 300)
    os.makedirs(os.path.join(SERVER, "logs"), exist_ok=True)
    python = sys.executable
    if python.lower().endswith("pythonw.exe"):
        python = python[:-len("pythonw.exe")] + "python.exe"
    with open(os.path.join(SERVER, "logs", "lora.log"), "a", encoding="utf-8") as log:
        log.write(f"\n=== {dt.datetime.now().isoformat(timespec='seconds')}\n")
        if game_running(SERVER):
            log.write("game mode is on: not training now\n")
            return 0
        script = os.path.join(SERVER, "finetune", "train_lora.py")
        check = subprocess.run([python, script, "--config", args.config, "--check", "--min-new", str(min_new)],
                               cwd=SERVER, stdout=log, stderr=subprocess.STDOUT)
        if check.returncode != 0:
            log.write("not enough new examples yet\n")
            return 0
        log.flush()
        return subprocess.run([python, script, "--config", args.config, "--min-new", str(min_new)],
                              cwd=SERVER, stdout=log, stderr=subprocess.STDOUT).returncode


if __name__ == "__main__":
    sys.exit(main())
