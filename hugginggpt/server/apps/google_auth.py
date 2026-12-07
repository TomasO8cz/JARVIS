"""Google sign-in (OAuth) for Gmail, Google Calendar and Google Workspace (Drive, Docs,
Sheets, Slides).

One-time setup on the PC (see README "Propojení s aplikacemi"):
1. In Google Cloud Console create a project, enable the Gmail, Google Calendar, Google
   Drive, Google Docs, Google Sheets and Google Slides APIs, create an OAuth client of type "Desktop app" and download it as
   `data/apps/google_client.json` (path set in `apps.google.client_file`).
2. Run `python apps_setup.py login google`: a browser opens, you sign in and allow access.
   The token is saved in `data/apps/google_token.json` and refreshed automatically.

Scopes: read-only access to Gmail (to read mail and attachments), calendar events, and
Google Drive (to find, read, create and edit Docs, Sheets, Slides and files).
JARVIS never sends, deletes or changes e-mails, and never deletes or shares files.
"""
import os
import threading

from .common import AppError, tr

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive",  # Drive, Docs, Sheets and Slides files
]

_lock = threading.Lock()
_services = {}


def _paths(settings):
    folder = settings.get("data_dir", "data/apps")
    google = settings.get("google") or {}
    return (google.get("client_file") or os.path.join(folder, "google_client.json"),
            google.get("token_file") or os.path.join(folder, "google_token.json"))


def credentials(settings, interactive=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    client_file, token_file = _paths(settings)
    with _lock:
        creds = None
        if os.path.exists(token_file):
            creds = Credentials.from_authorized_user_file(token_file, SCOPES)
        if creds and creds.valid and set(SCOPES).issubset(set(creds.scopes or SCOPES)):
            return creds
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:  # revoked or expired refresh token
                if not interactive:
                    raise AppError(tr(f"Přihlášení ke Googlu vypršelo ({e}). Spusť na PC: python apps_setup.py login google", f"The Google sign-in expired ({e}). On the PC run: python apps_setup.py login google"))
                creds = None
            else:
                _save(creds, token_file)
                return creds
        if not interactive:
            raise AppError(tr("Google účet není připojený. Spusť na PC: python apps_setup.py login google", "The Google account is not connected. On the PC run: python apps_setup.py login google"))
        if not os.path.exists(client_file):
            raise AppError(tr(f"Chybí soubor OAuth klienta Googlu: {client_file} (návod v README).", f"The Google OAuth client file is missing: {client_file} (see the README)."))
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(client_file, SCOPES)
        creds = flow.run_local_server(port=0, prompt="consent")
        _save(creds, token_file)
        _services.clear()
        return creds


def _save(creds, token_file):
    os.makedirs(os.path.dirname(token_file) or ".", exist_ok=True)
    with open(token_file, "w", encoding="utf-8") as f:
        f.write(creds.to_json())


def service(settings, name, version):
    """A Google API client (gmail v1, calendar v3). Built once, refreshed when needed."""
    from googleapiclient.discovery import build

    creds = credentials(settings)
    key = (name, version)
    cached = _services.get(key)
    if cached is None or cached[0] is not creds:
        cached = (creds, build(name, version, credentials=creds, cache_discovery=False))
        _services[key] = cached
    return cached[1]
