"""A small OAuth 2.1 authorization server for one person: the owner of this PC.

The Claude apps (web, desktop, iPhone) sign in to the JARVIS connector with OAuth. Claude
registers itself (Dynamic Client Registration), sends the owner to /login, and gets a token
once the owner types the password set with `python jarvis_mcp.py --set-password`.

Security choices:
+ only redirect URIs of the Claude apps (and loopback ones for Claude Code) can be registered,
  so a code can never be sent to another site;
+ PKCE (S256) is required by the MCP SDK; codes live 5 minutes and work once;
+ the password is stored as a PBKDF2 hash; after `max_failed_logins` wrong passwords the login
  is locked for `lockout_minutes`;
+ tokens are random 256-bit strings, stored only as SHA-256 hashes; access tokens live 1 hour,
  refresh tokens rotate on every use and live `refresh_token_days`.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

SCOPE = "jarvis"
ACCESS_TOKEN_SECONDS = 3600
CODE_SECONDS = 300
PENDING_SECONDS = 600
PBKDF2_ITERATIONS = 600_000
MAX_CLIENTS = 50

# Redirect URIs of the hosted Claude apps (claude.ai, Claude Desktop, Claude for iPhone/Android).
CLAUDE_CALLBACKS = {
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
}


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> dict:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return {"salt": salt.hex(), "hash": digest.hex(), "iterations": PBKDF2_ITERATIONS}


def check_password(password: str, stored: dict) -> bool:
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(stored["salt"]), int(stored["iterations"])
    )
    return hmac.compare_digest(digest.hex(), stored["hash"])


def redirect_uri_allowed(uri: str, allow_loopback: bool) -> bool:
    if uri in CLAUDE_CALLBACKS:
        return True
    if not allow_loopback:
        return False
    parsed = urlparse(uri)
    return parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1") and not parsed.username


class OwnerOAuthProvider:
    """OAuthAuthorizationServerProvider for the single owner of this PC."""

    def __init__(self, state_file: Path, public_url: str, *, allow_loopback: bool = True,
                 max_failed_logins: int = 5, lockout_minutes: int = 15, refresh_token_days: int = 30,
                 language: str = "cs", assistant_name: str = "JARVIS"):
        self.lang = language if language in TEXTS else "cs"
        self.name = assistant_name
        # the assistant's name is configurable (`assistant_name`); texts use it in nominative only
        self.t = {k: v.replace("JARVIS", assistant_name) for k, v in TEXTS[self.lang].items()}
        self.state_file = state_file
        self.public_url = public_url.rstrip("/")
        self.allow_loopback = allow_loopback
        self.max_failed_logins = max_failed_logins
        self.lockout_seconds = lockout_minutes * 60
        self.refresh_seconds = refresh_token_days * 86400
        self._lock = threading.Lock()
        self._pending: dict[str, dict] = {}  # login requests waiting for the password
        self._codes: dict[str, AuthorizationCode] = {}
        self._failed: list[float] = []
        self.state = self._load()

    # --- storage -------------------------------------------------------------------------
    def _load(self) -> dict:
        if self.state_file.exists():
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
        else:
            state = {}
        for key in ("clients", "access_tokens", "refresh_tokens", "web_sessions", "api_keys"):
            state.setdefault(key, {})
        return state

    def _save(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_file)
        try:
            os.chmod(self.state_file, 0o600)
        except OSError:
            pass

    def _prune(self) -> None:
        now = time.time()
        for kind in ("access_tokens", "refresh_tokens", "web_sessions"):
            self.state[kind] = {k: v for k, v in self.state[kind].items()
                                if not v.get("expires_at") or v["expires_at"] > now}
        self._pending = {k: v for k, v in self._pending.items() if v["created"] + PENDING_SECONDS > now}
        self._codes = {k: v for k, v in self._codes.items() if v.expires_at > now}

    def set_password(self, password: str) -> None:
        with self._lock:
            self.state["password"] = hash_password(password)
            # a new password signs out every device
            self.state["access_tokens"] = {}
            self.state["refresh_tokens"] = {}
            self.state["web_sessions"] = {}
            self._save()

    def revoke_all(self) -> None:
        with self._lock:
            self.state["access_tokens"] = {}
            self.state["refresh_tokens"] = {}
            self.state["clients"] = {}
            self.state["web_sessions"] = {}
            self.state["api_keys"] = {}
            self._save()

    @property
    def has_password(self) -> bool:
        return "password" in self.state

    # --- clients (Dynamic Client Registration) -------------------------------------------------
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        data = self.state["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(data) if data else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris or not all(redirect_uri_allowed(u, self.allow_loopback) for u in uris):
            raise RegistrationError("invalid_redirect_uri", self.t["only_claude"])
        with self._lock:
            clients = self.state["clients"]
            if len(clients) >= MAX_CLIENTS:  # drop the oldest registrations
                for old in sorted(clients, key=lambda c: clients[c].get("client_id_issued_at") or 0)[:10]:
                    del clients[old]
            clients[client_info.client_id] = client_info.model_dump(mode="json", exclude_none=True)
            self._save()

    # --- authorization --------------------------------------------------------------------------
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if not self.has_password:
            raise AuthorizeError("server_error", self.t["no_password"])
        if not redirect_uri_allowed(str(params.redirect_uri), self.allow_loopback):
            raise AuthorizeError("invalid_request", "Redirect URI not allowed.")
        request_id = secrets.token_urlsafe(32)
        with self._lock:
            self._prune()
            self._pending[request_id] = {"client_id": client.client_id, "client_name": client.client_name,
                                         "params": params, "created": time.time()}
        return f"{self.public_url}/login?request={request_id}"

    # --- API keys for phone chat apps (PocketPal AI) on the OpenAI-compatible API -------------------
    def new_api_key(self, name: str = "phone") -> str:
        key = "jarvis-" + secrets.token_urlsafe(32)
        with self._lock:
            self.state["api_keys"][_sha256(key)] = {"name": name, "created": int(time.time())}
            self._save()
        return key

    def api_key_valid(self, key: str | None) -> bool:
        return bool(key) and _sha256(key) in self.state["api_keys"]

    # --- sign-in of the JARVIS web app in the phone's browser (cookie session) ---------------------
    def verify_owner(self, password: str) -> str:
        """'ok', 'wrong' or 'locked'; shares the lockout with the OAuth sign-in."""
        with self._lock:
            if self._locked_out():
                return "locked"
            if not self.has_password or not check_password(password, self.state["password"]):
                self._failed.append(time.time())
                return "wrong"
            self._failed.clear()
            return "ok"

    def create_web_session(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._prune()
            self.state["web_sessions"][_sha256(token)] = {"expires_at": time.time() + self.refresh_seconds}
            self._save()
        return token

    def web_session_valid(self, token: str | None) -> bool:
        if not token:
            return False
        data = self.state["web_sessions"].get(_sha256(token))
        return bool(data) and data["expires_at"] > time.time()

    def end_web_session(self, token: str | None) -> None:
        if token:
            with self._lock:
                if self.state["web_sessions"].pop(_sha256(token), None) is not None:
                    self._save()

    def _msg(self, title_key: str, body_key: str) -> str:
        return _page(self.lang, self.t[title_key], f"<p>{html.escape(self.t[body_key])}</p>")

    def _locked_out(self) -> bool:
        now = time.time()
        self._failed = [t for t in self._failed if t + self.lockout_seconds > now]
        return len(self._failed) >= self.max_failed_logins

    async def login_page(self, request: Request) -> Response:
        if request.method == "GET":
            request_id = request.query_params.get("request", "")
            pending = self._pending.get(request_id)
            if not pending:
                return HTMLResponse(self._msg("expired_title", "expired"), 400)
            return HTMLResponse(_login_form(self.lang, self.t, self.name, request_id, pending), headers=_NO_FRAME)

        form = await request.form()
        request_id = str(form.get("request", ""))
        password = str(form.get("password", ""))
        with self._lock:
            pending = self._pending.get(request_id)
            if not pending:
                return HTMLResponse(self._msg("expired_title", "expired"), 400)
            if self._locked_out():
                return HTMLResponse(self._msg("locked_title", "locked"), 429)
            if not check_password(password, self.state["password"]):
                self._failed.append(time.time())
                return HTMLResponse(_login_form(self.lang, self.t, self.name, request_id, pending, error=True), 401, headers=_NO_FRAME)
            self._failed.clear()
            del self._pending[request_id]
            params: AuthorizationParams = pending["params"]
            code = secrets.token_urlsafe(32)
            self._codes[code] = AuthorizationCode(
                code=code, scopes=params.scopes or [SCOPE], expires_at=time.time() + CODE_SECONDS,
                client_id=pending["client_id"], code_challenge=params.code_challenge,
                redirect_uri=params.redirect_uri,
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                resource=params.resource, subject="owner")
        target = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        return RedirectResponse(target, status_code=302)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        code = self._codes.get(authorization_code)
        if code and code.client_id == client.client_id and code.expires_at > time.time():
            return code
        return None

    def _issue(self, client_id: str, scopes: list[str], resource: str | None) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = int(time.time())
        self.state["access_tokens"][_sha256(access)] = {
            "client_id": client_id, "scopes": scopes, "expires_at": now + ACCESS_TOKEN_SECONDS, "resource": resource}
        self.state["refresh_tokens"][_sha256(refresh)] = {
            "client_id": client_id, "scopes": scopes, "expires_at": now + self.refresh_seconds, "resource": resource}
        self._save()
        return OAuthToken(access_token=access, expires_in=ACCESS_TOKEN_SECONDS, scope=" ".join(scopes),
                          refresh_token=refresh)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        with self._lock:
            if self._codes.pop(authorization_code.code, None) is None:
                raise TokenError("invalid_grant", "Authorization code already used.")
            self._prune()
            return self._issue(client.client_id, authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str):
        data = self.state["refresh_tokens"].get(_sha256(refresh_token))
        if not data or data["client_id"] != client.client_id or data["expires_at"] < time.time():
            return None
        return RefreshToken(token=refresh_token, client_id=data["client_id"], scopes=data["scopes"],
                            expires_at=data["expires_at"], resource=data.get("resource"), subject="owner")

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        with self._lock:
            if self.state["refresh_tokens"].pop(_sha256(refresh_token.token), None) is None:
                raise TokenError("invalid_grant", "Refresh token already used.")
            self._prune()
            return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str) -> AccessToken | None:
        data = self.state["access_tokens"].get(_sha256(token))
        if not data or data["expires_at"] < time.time():
            return None
        return AccessToken(token=token, client_id=data["client_id"], scopes=data["scopes"],
                           expires_at=data["expires_at"], resource=data.get("resource"), subject="owner")

    async def revoke_token(self, token) -> None:
        with self._lock:
            key = _sha256(token.token)
            self.state["access_tokens"].pop(key, None)
            self.state["refresh_tokens"].pop(key, None)
            self._save()


TEXTS = {
    "cs": {
        "expired_title": "Odkaz vypršel",
        "expired": "Přihlášení vypršelo. Zkuste konektor v Claude připojit znovu.",
        "locked_title": "Zamčeno",
        "locked": "Příliš mnoho špatných hesel. Zkuste to znovu za několik minut.",
        "wants": "chce ovládat asistenta JARVIS na tomto PC.",
        "return_to": "Po přihlášení se vrátíte na:",
        "wrong": "Špatné heslo.",
        "placeholder": "Heslo (JARVIS)",
        "allow": "Povolit",
        "only_claude": "K tomuto serveru (JARVIS) se mohou připojit jen aplikace Claude.",
        "no_password": "Není nastavené heslo. Spusťte: python jarvis_mcp.py --set-password",
    },
    "en": {
        "expired_title": "Link expired",
        "expired": "The sign-in expired. Connect the connector in Claude again.",
        "locked_title": "Locked",
        "locked": "Too many wrong passwords. Try again in a few minutes.",
        "wants": "wants to control JARVIS on this PC.",
        "return_to": "After signing in you return to:",
        "wrong": "Wrong password.",
        "placeholder": "JARVIS password",
        "allow": "Allow",
        "only_claude": "Only the Claude apps can connect to this JARVIS server.",
        "no_password": "No password set. Run: python jarvis_mcp.py --set-password",
    },
}


_NO_FRAME = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'",
             "Cache-Control": "no-store", "Referrer-Policy": "same-origin"}


def _page(lang: str, title: str, body: str) -> str:
    return f"""<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>body{{font-family:-apple-system,system-ui,sans-serif;max-width:420px;margin:40px auto;padding:0 20px;color:#222}}
input{{width:100%;font-size:18px;padding:12px;margin:8px 0;box-sizing:border-box;border:1px solid #bbb;border-radius:10px}}
button{{width:100%;font-size:18px;padding:12px;border:0;border-radius:10px;background:#c96442;color:#fff}}
.err{{color:#b00020}} .muted{{color:#666;font-size:14px}}</style></head><body><h1>{html.escape(title)}</h1>{body}</body></html>"""


def _login_form(lang: str, t: dict, title: str, request_id: str, pending: dict, error: bool = False) -> str:
    params: AuthorizationParams = pending["params"]
    host = urlparse(str(params.redirect_uri)).hostname or "?"
    name = pending.get("client_name") or "Claude"
    err = f'<p class="err">{t["wrong"]}</p>' if error else ""
    return _page(lang, title, f"""<p><b>{html.escape(name)}</b> {html.escape(t["wants"])}</p>
<p class="muted">{t["return_to"]} <b>{html.escape(host)}</b></p>{err}
<form method="post" action="/login"><input type="hidden" name="request" value="{html.escape(request_id)}">
<input type="password" name="password" placeholder="{html.escape(t["placeholder"])}" autocomplete="current-password" autofocus required>
<button type="submit">{t["allow"]}</button></form>""")
