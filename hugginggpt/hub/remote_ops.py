"""Password and PocketPal keys of the iPhone connector (remote/), without starting it.

Uses the same state file and format as remote/oauth.py (PBKDF2-SHA256 password hash,
SHA-256 hashes of API keys), so the connector accepts what the Hub writes. Only hashes are
stored; a new API key is shown once and never saved in plain text.
"""
import hashlib
import json
import os
import secrets
import threading
import time

PBKDF2_ITERATIONS = 600_000  # keep equal to remote/oauth.py
MIN_PASSWORD = 8
_lock = threading.Lock()


def _sha256(value):
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return {"salt": salt.hex(), "hash": digest.hex(), "iterations": PBKDF2_ITERATIONS}


class RemoteState:
    def __init__(self, path):
        self.path = os.path.abspath(path)

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        for key in ("clients", "access_tokens", "refresh_tokens", "web_sessions", "api_keys"):
            state.setdefault(key, {})
        return state

    def save(self, state):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def summary(self):
        s = self.load()
        now = time.time()
        live = [t for t in s["refresh_tokens"].values() if not t.get("expires_at") or t["expires_at"] > now]
        return {"has_password": "password" in s, "api_keys": len(s["api_keys"]), "devices": len(live),
                "clients": len(s["clients"])}

    def set_password(self, password):
        if not isinstance(password, str) or len(password) < MIN_PASSWORD:
            raise ValueError(f"min {MIN_PASSWORD}")
        with _lock:
            s = self.load()
            s["password"] = hash_password(password)
            # a new password signs out every device, like remote/oauth.py
            s["access_tokens"], s["refresh_tokens"], s["web_sessions"] = {}, {}, {}
            self.save(s)

    def new_api_key(self, name="phone"):
        key = "jarvis-" + secrets.token_urlsafe(32)
        with _lock:
            s = self.load()
            s["api_keys"][_sha256(key)] = {"name": name, "created": int(time.time())}
            self.save(s)
        return key

    def sign_out_all(self):
        with _lock:
            s = self.load()
            for k in ("access_tokens", "refresh_tokens", "clients", "web_sessions", "api_keys"):
                s[k] = {}
            self.save(s)
