"""Microsoft 365 sign-in (Outlook mail and calendar, OneDrive, To Do) through Microsoft Graph.

One-time setup on the PC (see README "Propojení s aplikacemi"):
1. In the Azure portal (Microsoft Entra ID > App registrations > New registration) register
   an app for "Accounts in any organizational directory and personal Microsoft accounts",
   platform "Mobile and desktop applications" with the redirect URI http://localhost,
   and turn on "Allow public client flows". Put its Application (client) ID into
   `apps.microsoft.client_id`. No client secret is needed.
2. Run `python apps_setup.py login microsoft`: a browser opens, you sign in and allow access.
   The token cache is saved in `data/apps/ms_token.json` and refreshed automatically.

Permissions: Mail.Read (read mail and attachments; JARVIS never sends or deletes mail),
Calendars.ReadWrite, Files.ReadWrite (OneDrive) and Tasks.ReadWrite (Microsoft To Do).
"""
import os
import threading

import requests

from .common import AppError, tr

# offline_access (refresh tokens) is added by MSAL itself.
SCOPES = ["User.Read", "Mail.Read", "Calendars.ReadWrite", "Files.ReadWrite", "Tasks.ReadWrite"]
GRAPH = "https://graph.microsoft.com/v1.0"

_lock = threading.Lock()
_apps = {}


def _app(settings):
    import msal

    outlook = settings.get("microsoft") or {}
    client_id = outlook.get("client_id")
    if not client_id:
        raise AppError(tr("Microsoft 365 není nastavený: chybí apps.microsoft.client_id (návod v README).", "Microsoft 365 is not set up: apps.microsoft.client_id is missing (see the README)."))
    token_file = outlook.get("token_file") or os.path.join(settings.get("data_dir", "data/apps"), "ms_token.json")
    key = (client_id, token_file)
    if key not in _apps:
        cache = msal.SerializableTokenCache()
        if os.path.exists(token_file):
            with open(token_file, "r", encoding="utf-8") as f:
                cache.deserialize(f.read())
        authority = "https://login.microsoftonline.com/" + (outlook.get("tenant") or "common")
        _apps[key] = (msal.PublicClientApplication(client_id, authority=authority, token_cache=cache), cache, token_file)
    return _apps[key]


def _save(cache, token_file):
    if cache.has_state_changed:
        os.makedirs(os.path.dirname(token_file) or ".", exist_ok=True)
        with open(token_file, "w", encoding="utf-8") as f:
            f.write(cache.serialize())


def access_token(settings, interactive=False):
    with _lock:
        app, cache, token_file = _app(settings)
        result = None
        accounts = app.get_accounts()
        if accounts:
            result = app.acquire_token_silent(SCOPES, account=accounts[0])
        if not result and interactive:
            result = app.acquire_token_interactive(SCOPES, prompt="select_account")
        _save(cache, token_file)
        if not result:
            raise AppError(tr("Microsoft účet není připojený. Spusť na PC: python apps_setup.py login microsoft", "The Microsoft account is not connected. On the PC run: python apps_setup.py login microsoft"))
        if "access_token" not in result:
            raise AppError(tr(f"Přihlášení k Microsoftu selhalo: {result.get('error_description') or result.get('error')}", f"Microsoft sign-in failed: {result.get('error_description') or result.get('error')}"))
        return result["access_token"]


def graph(settings, method, path, **kwargs):
    """One Microsoft Graph request. Returns the JSON body (or None for 204)."""
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = "Bearer " + access_token(settings)
    url = path if path.startswith("http") else GRAPH + path
    response = requests.request(method, url, headers=headers, timeout=30, **kwargs)
    if response.status_code == 401:
        raise AppError(tr("Microsoft odmítl přihlášení. Spusť na PC: python apps_setup.py login microsoft", "Microsoft refused the sign-in. On the PC run: python apps_setup.py login microsoft"))
    if response.status_code >= 400:
        try:
            message = response.json()["error"]["message"]
        except Exception:
            message = response.text[:300]
        raise AppError(tr(f"Outlook (Microsoft Graph) vrátil chybu {response.status_code}: {message}", f"Microsoft Graph returned error {response.status_code}: {message}"))
    if response.status_code == 204 or not response.content:
        return None
    return response.json()
