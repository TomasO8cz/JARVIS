"""The operating system layer: which OS JARVIS runs on and the small helpers that differ
between Windows and macOS (opening things, AppleScript, Shortcuts, notifications).

Windows code stays where it was (pc_control/system_windows.py, modes/system.py, ...); the
macOS equivalents live next to it and are picked through `current()` / `is_mac()`. Nothing
here runs a command at import time, so every module imports on any OS and tests can fake
`run` to check the exact commands without a Mac.
"""
import os
import platform as _platform
import subprocess
import sys

WINDOWS, MACOS, LINUX = "windows", "macos", "linux"


def current():
    """windows, macos or linux. JARVIS_PLATFORM overrides it (tests, previews of the Mac UI)."""
    forced = os.environ.get("JARVIS_PLATFORM")
    if forced in (WINDOWS, MACOS, LINUX):
        return forced
    if sys.platform == "win32":
        return WINDOWS
    if sys.platform == "darwin":
        return MACOS
    return LINUX


def is_windows():
    return current() == WINDOWS


def is_mac():
    return current() == MACOS


def computer_word():
    """How answers name the computer: "PC" on Windows, "Mac" on macOS."""
    return "Mac" if is_mac() else "PC"


def os_name():
    return {WINDOWS: "Windows", MACOS: "macOS", LINUX: "Linux"}[current()]


def apple_silicon():
    return sys.platform == "darwin" and _platform.machine() == "arm64"


class CommandError(RuntimeError):
    pass


def run(args, timeout=30, input=None, env=None):
    """Run a program, return (exit code, stdout + stderr). Never goes through a shell."""
    try:
        out = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=timeout, input=input, env=env)
    except subprocess.TimeoutExpired:
        raise CommandError(f"{args[0]} did not finish within {timeout} s")
    except FileNotFoundError as e:
        raise CommandError(f"program not found: {e}")
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def osascript(script, *argv, timeout=30, language="AppleScript"):
    """Run AppleScript (or JavaScript for Automation). Values go in as `argv` of `on run argv`,
    never pasted into the script, so a message text or a name cannot change what the script does.
    Returns stdout stripped; raises CommandError with the AppleScript error on failure."""
    args = ["osascript", "-l", language, "-e", script]
    if argv:
        args += [str(a) for a in argv]
    code, out = run(args, timeout=timeout)
    if code != 0:
        raise CommandError(permission_hint(out) or out.strip()[:400] or f"osascript exit {code}")
    return out.strip()


def permission_hint(output):
    """A clear Czech/English hint for the macOS privacy errors (TCC), or None."""
    text = str(output or "")
    if "-1743" in text or "Not authorized to send Apple events" in text:
        return ("macOS nepovolil ovládání aplikace (Soukromí a zabezpečení → Automatizace: povol Terminálu/Pythonu danou aplikaci). "
                "/ macOS blocked controlling the app (Privacy & Security → Automation).")
    if "-25211" in text or "assistive access" in text.lower() or "not allowed to send keystrokes" in text.lower():
        return ("Chybí oprávnění Zpřístupnění (Soukromí a zabezpečení → Zpřístupnění). "
                "/ Accessibility permission is missing (Privacy & Security → Accessibility).")
    if "authorization denied" in text.lower() or "operation not permitted" in text.lower():
        return ("Chybí Plný přístup k disku (Soukromí a zabezpečení → Plný přístup k disku). "
                "/ Full Disk Access is missing (Privacy & Security → Full Disk Access).")
    return None


def run_shortcut(name, text=None, timeout=60):
    """Run an Apple Shortcut by name (macOS 12+). Text input goes through stdin."""
    if not is_mac():
        raise CommandError("Apple Shortcuts run only on macOS")
    args = ["shortcuts", "run", str(name)]
    if text is not None:
        args += ["--input-path", "-"]
    code, out = run(args, timeout=timeout, input=None if text is None else str(text))
    if code != 0:
        raise CommandError(out.strip()[:300] or f"shortcut {name} failed ({code})")
    return out.strip()


def list_shortcuts():
    if not is_mac():
        return []
    code, out = run(["shortcuts", "list"], timeout=20)
    return [line.strip() for line in out.splitlines() if line.strip()] if code == 0 else []


def open_target(target, app=None):
    """Open a file, folder, URL or URI with its default app (Windows: os.startfile, macOS: open)."""
    target = os.path.expandvars(os.path.expanduser(str(target)))
    if is_windows():
        os.startfile(target)  # noqa: S606 - what the user asked to open
        return
    if is_mac():
        args = ["open"] + (["-a", app] if app else []) + ([target] if target else [])
        code, out = run(args, timeout=30)
        if code != 0:
            raise CommandError(out.strip()[:300] or f"open failed ({code})")
        return
    code, out = run(["xdg-open", target], timeout=30)
    if code != 0:
        raise CommandError(out.strip()[:300])


NOTIFY_SCRIPT = 'on run argv\n display notification (item 2 of argv) with title (item 1 of argv)\nend run'


def mac_notification(title, text):
    """A macOS notification (Notification Center)."""
    osascript(NOTIFY_SCRIPT, str(title)[:200], str(text)[:1000], timeout=15)


# --- Prompts: the Windows wording of the LLM instructions, adapted on a Mac -------------------
MAC_PROMPT_REPLACEMENTS = [
    ("the user's Windows PC", "the user's Mac (macOS)"),
    ("this Windows PC", "this Mac (macOS)"),
    ("their Windows PC", "their Mac"),
    ("Use full Windows paths", "Use full macOS paths (/Users/...)"),
    ("Never touch Windows or program folders", "Never touch /System, /Library, /Applications or other system folders"),
    ("To open an app, press win, type its name and press enter", "To open an app, press cmd+space, type its name and press enter"),
    ("e.g. ctrl+s, enter, alt+tab, win (action key)", "e.g. cmd+s, enter, cmd+tab, cmd+space (action key; macOS shortcuts use cmd)"),
    ('"shell": "powershell" | "cmd"', '"shell": "zsh" | "bash"'),
    ("install an app with winget", "install an app with Homebrew (brew)"),
    ("uninstall an app with winget", "uninstall an app with Homebrew (brew)"),
    ("find apps to install (winget)", "find apps to install (Homebrew)"),
    ("app name or winget id", "app name or Homebrew formula/cask name"),
    ("start an app (also Start menu apps)", "start an app (anything in Applications)"),
    ('"ctrl+s", "win+d", "enter"', '"cmd+s", "cmd+space", "enter"'),
    ('"extend" | "duplicate" | "pc_only" | "second_only"}: several monitors',
     '"extend" | "duplicate"}: several monitors (on a Mac only opens Settings → Displays)'),
    ("and Windows settings", "and macOS System Settings"),
    ("lock/sleep/shutdown", "lock/sleep/shutdown"),
    ("graphics card, battery", "Apple chip, battery"),
]


def adapt_prompt(text):
    """The prompt as written (Windows), or with the Mac wording on macOS."""
    if not is_mac():
        return text
    for old, new in MAC_PROMPT_REPLACEMENTS:
        text = text.replace(old, new)
    return text
