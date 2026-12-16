"""Apple ID sign-in for iCloud Calendar (CalDAV) and Contacts (CardDAV).

Only Apple's official, documented way is used: your Apple ID e-mail and an
*app-specific password* made at https://account.apple.com (Sign-In and Security ->
App-Specific Passwords). Your real Apple ID password is never asked for or stored, and the
app-specific password can only reach Calendar, Contacts, Mail and Reminders-over-CalDAV;
it cannot change your Apple ID, buy anything or reach Photos, Messages or Find My. You can
revoke it at account.apple.com at any time.

The password is kept in the Windows Credential Manager (package `keyring`); without keyring
it falls back to data/apps/icloud.json, which never leaves the PC (data/ is in .gitignore).
"""
import json
import os

from .common import AppError, tr

SERVICE = "JARVIS iCloud"


def _file(settings):
    return os.path.join(settings.get("data_dir", "data/apps"), "icloud.json")


def _keyring():
    try:
        import keyring  # Windows Credential Manager on Windows
        keyring.get_keyring()
        return keyring
    except Exception:
        return None


def apple_id(settings):
    configured = str((settings.get("icloud") or {}).get("apple_id") or "").strip()
    if configured:
        return configured
    try:
        with open(_file(settings), "r", encoding="utf-8") as f:
            return json.load(f).get("apple_id", "")
    except (OSError, ValueError):
        return ""


def credentials(settings):
    """(apple_id, app_password) or AppError with what to do."""
    user = apple_id(settings)
    password = os.environ.get("JARVIS_ICLOUD_APP_PASSWORD", "")
    if not password and user:
        kr = _keyring()
        if kr is not None:
            try:
                password = kr.get_password(SERVICE, user) or ""
            except Exception:
                password = ""
    if not password:
        try:
            with open(_file(settings), "r", encoding="utf-8") as f:
                stored = json.load(f)
            if not user or stored.get("apple_id") == user:
                user, password = stored.get("apple_id", user), stored.get("app_password", "")
        except (OSError, ValueError):
            pass
    if not user or not password:
        raise AppError(tr("iCloud není připojený. Na PC spusť: python apps_setup.py login icloud",
                          "iCloud is not connected. On the PC run: python apps_setup.py login icloud"))
    return user, password


def save(settings, user, password):
    """Store the app-specific password; returns where it went."""
    password = password.replace(" ", "").strip()
    os.makedirs(settings.get("data_dir", "data/apps"), exist_ok=True)
    kr = _keyring()
    record = {"apple_id": user}
    where = "Windows Credential Manager" if os.name == "nt" else "keyring"
    if kr is not None:
        try:
            kr.set_password(SERVICE, user, password)
        except Exception:
            kr = None
    if kr is None:
        record["app_password"] = password
        where = _file(settings)
    with open(_file(settings), "w", encoding="utf-8") as f:
        json.dump(record, f)
    return where


def forget(settings):
    user = apple_id(settings)
    kr = _keyring()
    if kr is not None and user:
        try:
            kr.delete_password(SERVICE, user)
        except Exception:
            pass
    try:
        os.remove(_file(settings))
    except OSError:
        pass


def check_password_format(password):
    """App-specific passwords look like abcd-efgh-ijkl-mnop (16 letters)."""
    letters = password.replace("-", "").replace(" ", "")
    return len(letters) == 16 and letters.isalpha()
