"""ORION, game mode only: the game mode and the PC performance monitor without the rest of ORION.

What runs (the same code and settings as in the full ORION):
  - game mode (modes/): turns on when a game from your list runs, and also for Unreal Engine
    (UnrealEditor.exe, UE4Editor.exe; `modes.game.heavy_apps`). High performance power plan,
    higher priority for the game, background work paused; everything goes back after the game.
  - performance monitor (pc_control/monitor.py): watches CPU, RAM, GPU load, temperature and VRAM,
    disks and frozen windows; fixes what can be undone, reports the rest as a Windows notification.

No AI model, no chat, no cloud. Settings: configs/config.user.yaml (sections `modes` and
`pc_control.monitor`); without it configs/config.pc.yaml.

    pythonw orion_herni_rezim.py            run (the autostart shortcut does this, no window)
    python  orion_herni_rezim.py --status   what the PC does now (mode, CPU, GPU, temperatures)
    python  orion_herni_rezim.py --stop     stop the running one
    python  orion_herni_rezim.py --check    test that everything loads, then exit (the uninstaller uses it)
"""
import argparse
import json
import logging
import logging.handlers
import os
import sys
import time

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SERVER_DIR, "data", "herni-rezim")
PID_FILE = os.path.join(DATA_DIR, "pid.json")
STATUS_FILE = os.path.join(DATA_DIR, "status.txt")
STATUS_SECONDS = 15
ONLY_MODES = ("normal", "game")  # school, work and night belong to the full ORION (calendar, phone)


def load_config(path=None):
    import yaml
    candidates = [path] if path else [os.path.join(SERVER_DIR, "configs", "config.user.yaml"),
                                      os.path.join(SERVER_DIR, "configs", "config.pc.yaml")]
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            with open(candidate, encoding="utf-8") as f:
                return yaml.safe_load(f) or {}, candidate
    return {}, None


def settings(config):
    """(modes settings, pc_control settings) for game mode and the monitor only."""
    name = config.get("assistant_name") or "ORION"
    language = config.get("language") or "cs"
    endpoint = ((config.get("local") or {}).get("endpoint") or "http://127.0.0.1:11434").rstrip("/")
    ollama = endpoint[:-3] if endpoint.endswith("/v1") else endpoint  # unloads a local model, if Ollama is still there
    modes_cfg = dict(config.get("modes") or {})
    user_modes = dict(modes_cfg.get("modes") or {})
    for mode in ("school", "work", "night"):
        user_modes[mode] = False
    for mode in list(user_modes):
        if mode not in ONLY_MODES:
            user_modes[mode] = False
    modes_cfg["modes"] = user_modes
    modes_cfg["default_mode"] = "normal"
    modes_cfg.setdefault("data_dir", "data/modes")
    game = dict(modes_cfg.get("game") or {})
    game.setdefault("unload_local_llm", True)
    modes_cfg["game"] = game
    modes = {"language": language, "assistant_name": name,
             "timezone": (config.get("apps") or {}).get("timezone") or "Europe/Prague",
             "ollama_url": ollama, **modes_cfg}
    pc = dict(config.get("pc_control") or {})
    monitor = dict(pc.get("monitor") or {})
    monitor["enabled"] = True
    monitor["voice"] = False  # no voice: the speech part of ORION is gone
    pc["monitor"] = monitor
    pc.update({"language": language, "assistant_name": name, "ollama_url": ollama})
    return modes, pc


def build(config, logger, passive=False, modes_system=None, pc_system=None):
    """The mode manager and the performance monitor, wired like in the full ORION."""
    import modes as jarvis_modes
    import pc_control
    modes_settings, pc_settings = settings(config)
    manager = jarvis_modes.ModeManager(modes_settings, logger, system=modes_system, passive=passive)
    pc = pc_control.PCControl(pc_settings, logger, SERVER_DIR, system=pc_system)
    monitor = pc.monitor

    def notify(title, text, priority="default"):
        return manager.notify("system", title, text, priority)

    def propose(key, steps, title, why):
        # The full ORION asked "ano 1234" in its chat; here there is no chat, so it only tells you.
        return monitor.alert(key, title, why + " " + pc_control.tr("Udělej to ručně, pokud chceš.", "Do it yourself if you want."),
                             "high")

    monitor.notify = notify
    monitor.propose = propose
    return manager, pc


def setup_logging():
    os.makedirs(DATA_DIR, exist_ok=True)
    logger = logging.getLogger("orion-herni-rezim")
    logger.setLevel(logging.INFO)
    handler = logging.handlers.RotatingFileHandler(os.path.join(DATA_DIR, "herni-rezim.log"), maxBytes=1_000_000,
                                                   backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    if sys.stdout is not None and not sys.executable.lower().endswith("pythonw.exe"):
        logger.addHandler(logging.StreamHandler(sys.stdout))
    return logger


def running_pid():
    """The pid of a running instance, or None."""
    try:
        with open(PID_FILE, encoding="utf-8") as f:
            pid = int(json.load(f)["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        import psutil
        proc = psutil.Process(pid)
        if any("orion_herni_rezim" in str(part) for part in proc.cmdline()):
            return pid
    except Exception:
        return None
    return None


def write_status(manager, pc):
    game = manager.watcher.game if manager.current == "game" else None
    head = manager.status_text().splitlines()[0] if manager.current else ""
    lines = [time.strftime("%d.%m.%Y %H:%M:%S"),
             ("Herní režim: ZAPNUTÝ" + (f" ({game['name']})" if game else "")) if manager.current == "game"
             else "Herní režim: vypnutý (čeká na hru nebo Unreal Engine)",
             head, "", pc.monitor.status_text()]
    tmp = STATUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(line for line in lines if line is not None) + "\n")
    os.replace(tmp, STATUS_FILE)


def cmd_status():
    if not running_pid():
        print("ORION herní režim neběží. Spusť ho přes Spustit.cmd v této složce (jinak se spustí po přihlášení).")
    try:
        with open(STATUS_FILE, encoding="utf-8") as f:
            print(f.read())
    except OSError:
        print("Zatím žádná data.")
    return 0


def cmd_stop():
    pid = running_pid()
    if not pid:
        print("ORION herní režim neběží.")
        return 0
    import psutil
    psutil.Process(pid).terminate()
    print("ORION herní režim zastaven. Po dalším přihlášení se zase spustí.")
    return 0


def cmd_check(config_path):
    logger = logging.getLogger("orion-herni-rezim-check")
    logger.addHandler(logging.NullHandler())
    config, used = load_config(config_path)
    manager, pc = build(config, logger, passive=True)
    games = manager.games.all()
    print(f"OK: herní režim a hlídání výkonu se načetly (nastavení: {used or 'výchozí'}). Hry: {', '.join(games)}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="ORION: jen herní režim a hlídání výkonu PC")
    parser.add_argument("--config")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    os.chdir(SERVER_DIR)  # data/modes and data/pc are relative to the server folder, as in the full ORION
    sys.path.insert(0, SERVER_DIR)
    if args.status:
        return cmd_status()
    if args.stop:
        return cmd_stop()
    if args.check:
        return cmd_check(args.config)
    if running_pid():
        return 0  # already running
    logger = setup_logging()
    with open(PID_FILE, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "started": time.time()}, f)
    config, used = load_config(args.config)
    logger.info(f"ORION herní režim startuje (nastavení: {used or 'výchozí'})")
    manager, pc = build(config, logger)
    manager.tick()  # also puts the PC back after a game mode that did not finish (crash, restart)
    manager.start()
    try:
        pc.monitor.start()
    except Exception as e:  # game mode keeps working without the monitor
        logger.warning(f"hlídání výkonu se nespustilo: {e}")
    while True:
        try:
            write_status(manager, pc)
        except Exception as e:
            logger.warning(f"status: {e}")
        time.sleep(STATUS_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
