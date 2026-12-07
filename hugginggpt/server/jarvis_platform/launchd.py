"""macOS autostart: LaunchAgents for JARVIS, its iPhone bridge and Ollama.

A LaunchAgent runs as the signed-in user (never root) after login, and launchd restarts it if it
crashes. The plists are written with plistlib, so the paths and values are always valid XML.

    python -m jarvis_platform.launchd install     # write the plists and start them
    python -m jarvis_platform.launchd uninstall   # stop them and remove the plists (data stays)
    python -m jarvis_platform.launchd status

The labels stay the same when the assistant is renamed (assistant_name), so a rename never
leaves an old agent running.
"""
import argparse
import os
import plistlib
import shutil
import sys

LABEL_PREFIX = "cz.jarvis-assistant"
AGENTS_DIR = os.path.expanduser("~/Library/LaunchAgents")
SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _assistant_name():
    """The configured assistant_name (ORION by default), for the log folder people look into."""
    try:
        from .config import default_config_path, load_config
        name = (load_config(default_config_path(SERVER_DIR), resolve=False).get("assistant_name") or "").strip()
    except Exception:
        name = ""
    return "".join(c for c in name if c.isalnum() or c in " -_") or "Assistant"


LOG_DIR = os.path.expanduser(f"~/Library/Logs/{_assistant_name()}")


def ollama_env(context_length):
    """The Ollama settings JARVIS expects (the same as on the PC, see config.pc.yaml)."""
    return {"OLLAMA_CONTEXT_LENGTH": str(context_length), "OLLAMA_FLASH_ATTENTION": "1",
            "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_MAX_LOADED_MODELS": "1", "OLLAMA_HOST": "127.0.0.1:11434"}


def agent(label, program, args, workdir, env=None, keep_alive=True):
    path_env = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    return {
        "Label": label,
        "ProgramArguments": [program] + list(args),
        "WorkingDirectory": workdir,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False} if keep_alive else False,  # restart after a crash, not after a clean stop
        "ThrottleInterval": 30,
        "ProcessType": "Interactive",  # JARVIS answers people: not throttled like background jobs
        "EnvironmentVariables": {"PATH": path_env, "PYTHONUNBUFFERED": "1", "LANG": "cs_CZ.UTF-8", **(env or {})},
        "StandardOutPath": os.path.join(LOG_DIR, label.rsplit(".", 1)[-1] + ".log"),
        "StandardErrorPath": os.path.join(LOG_DIR, label.rsplit(".", 1)[-1] + ".log"),
    }


def plan(python, config="configs/config.mac.yaml", context_length=8192, ollama=None, bridge=False, server_dir=SERVER_DIR):
    """{label: plist dict} for everything JARVIS needs to start at login."""
    agents = {}
    ollama = ollama if ollama is not None else shutil.which("ollama")
    if ollama:
        agents[f"{LABEL_PREFIX}.ollama"] = agent(f"{LABEL_PREFIX}.ollama", ollama, ["serve"], os.path.expanduser("~"),
                                                 ollama_env(context_length))
    agents[f"{LABEL_PREFIX}.server"] = agent(f"{LABEL_PREFIX}.server", python,
                                             ["awesome_chat.py", "--config", config, "--mode", "server"], server_dir)
    if bridge:
        agents[f"{LABEL_PREFIX}.iphone-bridge"] = agent(f"{LABEL_PREFIX}.iphone-bridge", python,
                                                        ["iphone_bridge.py", "--config", config], server_dir)
    return agents


def write(agents, agents_dir=AGENTS_DIR):
    os.makedirs(agents_dir, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    paths = []
    for label, data in agents.items():
        path = os.path.join(agents_dir, label + ".plist")
        with open(path, "wb") as f:
            plistlib.dump(data, f)
        paths.append(path)
    return paths


def _launchctl(*args):
    import jarvis_platform as plat
    try:
        return plat.run(["launchctl", *args], timeout=30)
    except plat.CommandError as e:
        return 1, str(e)


def load(paths):
    uid = os.getuid()
    for path in paths:
        _launchctl("bootout", f"gui/{uid}", path)  # an older copy, if any
        code, out = _launchctl("bootstrap", f"gui/{uid}", path)
        print(("OK " if code == 0 else "CHYBA/ERROR ") + os.path.basename(path) + ("" if code == 0 else f": {out.strip()}"))


def installed(agents_dir=AGENTS_DIR):
    if not os.path.isdir(agents_dir):
        return []
    return sorted(os.path.join(agents_dir, n) for n in os.listdir(agents_dir) if n.startswith(LABEL_PREFIX))


def uninstall(agents_dir=AGENTS_DIR):
    uid = os.getuid() if hasattr(os, "getuid") else 0
    for path in installed(agents_dir):
        _launchctl("bootout", f"gui/{uid}", path)
        os.remove(path)
        print("odebráno / removed: " + os.path.basename(path))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["install", "uninstall", "status"])
    parser.add_argument("--python", default=sys.executable, help="the Python of JARVIS' virtual environment")
    parser.add_argument("--config", default="configs/config.mac.yaml")
    parser.add_argument("--context-length", type=int, default=0, help="0 = the hardware tier's")
    parser.add_argument("--no-ollama", action="store_true", help="Ollama is started some other way (e.g. the Ollama app)")
    parser.add_argument("--bridge", action="store_true",
                        help="also the iPhone bridge for Apple Shortcuts (make its token first: python iphone_bridge.py --new-token)")
    options = parser.parse_args(argv)
    if options.command == "uninstall":
        uninstall()
        return 0
    if options.command == "status":
        for path in installed():
            label = os.path.basename(path)[:-6]
            code, out = _launchctl("print", f"gui/{os.getuid()}/{label}")
            state = next((line.split("=", 1)[1].strip() for line in out.splitlines() if line.strip().startswith("state =")), "?")
            print(f"{label}: {state if code == 0 else 'not loaded'}")
        return 0
    context = options.context_length
    if not context:
        from .hardware import recommend
        context = recommend()["context_length"]
    agents = plan(options.python, options.config, context, ollama="" if options.no_ollama else None,
                  bridge=options.bridge)
    load(write(agents))
    print(f"Logy / logs: {LOG_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
