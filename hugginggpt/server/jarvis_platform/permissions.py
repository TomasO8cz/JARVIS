"""macOS privacy permissions JARVIS needs, checked without changing anything.

Each check answers True (granted), False (missing) or None (cannot tell / not a Mac). The
settings URL opens the right page of System Settings, for the Hub app or the installer.
"""
import ctypes
import os

from . import is_mac

PANE = "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?"
PERMISSIONS = {
    "full_disk_access": {"cs": "Plný přístup k disku", "en": "Full Disk Access", "url": PANE + "Privacy_AllFiles",
                         "why_cs": "Zprávy, hovory a knihovna Fotek", "why_en": "Messages, calls and the Photos library"},
    "accessibility": {"cs": "Zpřístupnění", "en": "Accessibility", "url": PANE + "Privacy_Accessibility",
                      "why_cs": "klávesnice, myš a okna aplikací", "why_en": "keyboard, mouse and app windows"},
    "screen_recording": {"cs": "Nahrávání obrazovky", "en": "Screen Recording", "url": PANE + "Privacy_ScreenCapture",
                         "why_cs": "snímky a čtení obrazovky", "why_en": "screenshots and reading the screen"},
    "automation": {"cs": "Automatizace", "en": "Automation", "url": PANE + "Privacy_Automation",
                   "why_cs": "ovládání Zpráv, Hudby a System Events (macOS se zeptá sám)",
                   "why_en": "controlling Messages, Music and System Events (macOS asks by itself)"},
}


def _framework(name):
    return ctypes.cdll.LoadLibrary(f"/System/Library/Frameworks/{name}.framework/{name}")


def full_disk_access(path=None):
    path = path or os.path.expanduser("~/Library/Messages/chat.db")
    if not os.path.exists(path):
        path = os.path.expanduser("~/Library/Safari/Bookmarks.plist")
        if not os.path.exists(path):
            return None
    try:
        with open(path, "rb") as f:
            f.read(1)
        return True
    except PermissionError:
        return False
    except OSError:
        return None


def accessibility():
    try:
        fn = _framework("ApplicationServices").AXIsProcessTrusted
        fn.restype = ctypes.c_bool
        return bool(fn())
    except (OSError, AttributeError):
        return None


def screen_recording():
    try:
        fn = _framework("CoreGraphics").CGPreflightScreenCaptureAccess  # macOS 10.15+, never shows a prompt
        fn.restype = ctypes.c_bool
        return bool(fn())
    except (OSError, AttributeError):
        return None


def check():
    """{name: {"granted": True/False/None, "label", "why", "url"}} in the configured language."""
    from apps.common import tr
    found = {}
    checks = {"full_disk_access": full_disk_access, "accessibility": accessibility,
              "screen_recording": screen_recording, "automation": lambda: None}
    for name, info in PERMISSIONS.items():
        granted = checks[name]() if is_mac() else None
        found[name] = {"granted": granted, "label": tr(info["cs"], info["en"]),
                       "why": tr(info["why_cs"], info["why_en"]), "url": info["url"]}
    return found
