"""Confirmations: a risky step waits until Tomáš answers "ano 1234" (in the JARVIS chat on the PC
or from the iPhone through the connector). The code is random, expires, and three wrong codes
cancel it, so a stray "ano" or text the screen agent sees on screen cannot approve anything."""
import re
import secrets
import threading
import time

from .policy import fold

YES = r"(ano|jo|potvrzuji|potvrdit|potvrzuju|souhlasim|ok|okay|yes|confirm|confirmed|proved|proved to)"
NO = r"(ne|nee|zrus|zrusit|zrus to|nepotvrzuji|nedelej to|no|cancel|stop|storno)"
YES_RE = re.compile(rf"^\W*{YES}\W*(\d{{4,6}})\W*$|^\W*(\d{{4,6}})\W*{YES}\W*$")
NO_RE = re.compile(rf"^\W*{NO}\W*(\d{{4,6}})?\W*$")


class Confirmations:
    def __init__(self, timeout_minutes=10, max_attempts=3, digits=4):
        self.timeout = timeout_minutes * 60
        self.max_attempts = max_attempts
        self.digits = digits
        self.pending = {}  # code -> {"kind", "payload", "created", "summary"}
        self.wrong = 0
        self.lock = threading.Lock()

    def _expire(self):
        now = time.time()
        for code in [c for c, p in self.pending.items() if now - p["created"] > self.timeout]:
            del self.pending[code]

    def create(self, kind, payload, summary):
        with self.lock:
            self._expire()
            while True:
                code = "".join(secrets.choice("0123456789") for _ in range(self.digits))
                if code not in self.pending:
                    break
            self.pending[code] = {"kind": kind, "payload": payload, "created": time.time(), "summary": summary}
            self.wrong = 0
            return code

    def active_codes(self):
        with self.lock:
            self._expire()
            return list(self.pending)

    def has_pending(self):
        return bool(self.active_codes())

    def parse(self, text):
        """('yes', code) / ('no', code or None) / None for a message that is not an answer."""
        t = fold(text)
        if len(t) > 40:
            return None
        m = YES_RE.match(t)
        if m:
            return "yes", m.group(2) or m.group(3)
        m = NO_RE.match(t)
        if m:
            return "no", m.group(2)
        return None

    def take(self, code):
        """The pending item for a correct code (and removes it), or a reason string."""
        with self.lock:
            self._expire()
            if code in self.pending:
                self.wrong = 0
                return self.pending.pop(code)
            if not self.pending:
                return "none"
            self.wrong += 1
            if self.wrong >= self.max_attempts:
                self.pending.clear()
                self.wrong = 0
                return "locked"
            return "wrong"

    def cancel(self, code=None):
        with self.lock:
            self._expire()
            if code:
                return [self.pending.pop(code)] if code in self.pending else []
            items = list(self.pending.values())
            self.pending.clear()
            return items
