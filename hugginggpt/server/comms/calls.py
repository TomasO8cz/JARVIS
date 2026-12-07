"""Jarvis "calls" Tomáš.

Free (default): the iPhone rings with a push ("📞 Jarvis volá", ntfy at high priority and a
Telegram voice message with a button). Tapping it opens the call page on the PC (through
Tailscale), Jarvis says why he is calling and then listens: a hands-free voice conversation.

Paid (off until Tomáš agrees): a real phone call to his number through Twilio, in which
Jarvis reads the message aloud in Czech. Twilio bills each call (see KOMUNIKACE_NAVOD.md),
so it is behind `calls.phone.enabled: false` and a daily limit.

Whether Jarvis may call at all depends on the mode: by default only urgent things call during
school, work, night and games; otherwise he just writes.
"""
import html
import secrets
import threading
import time

import requests

DEFAULT_POLICY = {"normal": "allow", "game": "urgent_only", "school": "urgent_only", "work": "urgent_only",
                  "night": "urgent_only"}
POLICIES = {"allow", "urgent_only", "never"}


class CallSessions:
    """Short-lived links to the call page, one per call; the owner key opens it any time."""

    def __init__(self, unopened_seconds=15 * 60, idle_seconds=60 * 60, clock=time.time):
        self.unopened = unopened_seconds
        self.idle = idle_seconds
        self.clock = clock
        self.items = {}
        self.lock = threading.Lock()

    def create(self, opening="", reason=""):
        token = secrets.token_urlsafe(24)
        with self.lock:
            self._expire()
            self.items[token] = {"opening": opening, "reason": reason, "created": self.clock(), "last": None,
                                 "history": []}
        return token

    def get(self, token):
        with self.lock:
            self._expire()
            item = self.items.get(str(token or ""))
            if item:
                item["last"] = self.clock()
            return item

    def end(self, token):
        with self.lock:
            self.items.pop(str(token or ""), None)

    def _expire(self):
        now = self.clock()
        for token, item in list(self.items.items()):
            limit = (item["last"] + self.idle) if item["last"] else (item["created"] + self.unopened)
            if now > limit:
                del self.items[token]


class TwilioCaller:
    """A real phone call through Twilio's REST API (paid). The words are spoken by Twilio's
    Czech voice, so no public address of the PC is needed."""

    def __init__(self, settings, logger, state, now, session=None):
        self.s = dict(settings or {})
        self.logger = logger
        self.state = state
        self.now = now
        self.http = session or requests

    @property
    def enabled(self):
        return bool(self.s.get("enabled"))

    def missing(self):
        return [k for k in ("account_sid", "auth_token", "from_number", "to_number") if not self.s.get(k)]

    def calls_today(self):
        log = self.state.get("calls", "twilio_log") or {}
        return int(log.get(self.now().date().isoformat(), 0))

    def twiml(self, text, name):
        voice = self.s.get("voice") or "Google.cs-CZ-Standard-A"
        language = self.s.get("language") or "cs-CZ"
        said = html.escape(f"{text}", quote=False)
        again = html.escape(self.s.get("repeat_text") or "Opakuji.", quote=False)
        bye = html.escape(self.s.get("bye_text") or f"Víc ti napíšu do Telegramu. {name}.", quote=False)
        say = f'<Say voice="{voice}" language="{language}">'
        return (f'<?xml version="1.0" encoding="UTF-8"?><Response><Pause length="1"/>{say}{said}</Say>'
                f'<Pause length="1"/>{say}{again} {said}</Say>{say}{bye}</Say></Response>')

    def call(self, text, name="Jarvis"):
        if not self.enabled:
            raise RuntimeError("calls.phone.enabled is false (paid; turn on only after agreeing to the cost)")
        missing = self.missing()
        if missing:
            raise RuntimeError("calls.phone: missing " + ", ".join(missing))
        limit = int(self.s.get("max_calls_per_day", 3))
        if self.calls_today() >= limit:
            raise RuntimeError(f"calls.phone.max_calls_per_day ({limit}) reached")
        sid = self.s["account_sid"]
        response = self.http.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
            data={"To": self.s["to_number"], "From": self.s["from_number"], "Twiml": self.twiml(text, name),
                  "Timeout": str(int(self.s.get("ring_seconds", 30))), "TimeLimit": str(int(self.s.get("max_seconds", 90)))},
            auth=(sid, self.s["auth_token"]), timeout=20)
        if response.status_code >= 300:
            raise RuntimeError(f"Twilio {response.status_code}: {response.text[:200]}")
        log = self.state.get("calls", "twilio_log") or {}
        day = self.now().date().isoformat()
        log = {day: int(log.get(day, 0)) + 1}  # only today is kept
        self.state.put("calls", "twilio_log", log)
        return response.json().get("sid")


class Calls:
    def __init__(self, settings, logger, name, now, state, notify, current_mode, phone=None, telegram=None,
                 speech=None, sessions=None, twilio=None):
        """notify(category, title, text, priority) is the modes' notify (writes instead of calling);
        current_mode() -> the mode now; phone: the ntfy channel; telegram: the bot."""
        self.s = dict(settings or {})
        self.logger = logger
        self.name = name
        self.now = now
        self.state = state
        self.notify = notify
        self.current_mode = current_mode
        self.phone = phone
        self.telegram = telegram
        self.speech = speech
        self.sessions = sessions or CallSessions()
        self.twilio = twilio
        self.saved_public_url = lambda: None  # set by Comms: the address comms_setup.py call saved

    def policy(self, mode):
        rules = {**DEFAULT_POLICY, **(self.s.get("policy") or {})}
        value = str(rules.get(mode, rules.get("default", "urgent_only")))
        return value if value in POLICIES else "urgent_only"

    def allowed(self, urgent, mode=None):
        mode = mode or self.current_mode() or "normal"
        policy = self.policy(mode)
        return policy == "allow" or (policy == "urgent_only" and urgent)

    def call_url(self, token):
        base = str(self.s.get("public_url") or self.saved_public_url() or "").rstrip("/")
        return f"{base}/call#s={token}" if base else None

    def ring(self, text, reason="", urgent=False, force=False):
        """Call Tomáš about `text`. force=True: he asked for it ("zavolej mi"), the mode does
        not matter. Returns what happened, for the log and the answer in chat."""
        mode = self.current_mode() or "normal"
        if not force and not self.allowed(urgent, mode):
            dest = self.notify("urgent" if urgent else "reminder", reason or self.name, text,
                               "urgent" if urgent else "high")
            return {"called": False, "mode": mode, "written": dest}
        token = self.sessions.create(opening=text, reason=reason)
        url = self.call_url(token)
        title = f"📞 {self.name} volá" + (f": {reason}" if reason else "")
        priority = "urgent" if urgent else "high"
        via = []
        if self.phone is not None and self.phone.configured:
            try:
                actions = [{"action": "view", "label": "Přijmout", "url": url, "clear": True}] if url else None
                self.phone.send(title, text, priority, tags=["telephone_receiver"], click=url, actions=actions)
                via.append("ntfy")
            except Exception as e:
                self.logger.warning(f"comms: call push failed: {e}")
        if self.telegram is not None and self.telegram.configured:
            try:
                self._telegram_ring(title, text, url)
                via.append("telegram")
            except Exception as e:
                self.logger.warning(f"comms: call via Telegram failed: {e}")
        if self.twilio is not None and self.twilio.enabled and (urgent or not self.twilio.s.get("only_urgent", True)):
            try:
                self.twilio.call(text, self.name)
                via.append("phone")
            except Exception as e:
                self.logger.warning(f"comms: phone call failed: {e}")
        if not via:  # nothing reached the phone: at least write it where the mode says
            dest = self.notify("urgent" if urgent else "reminder", reason or self.name, text, priority)
            return {"called": False, "mode": mode, "written": dest, "url": url}
        self.state.put("calls", "last", {"at": self.now().isoformat(timespec="seconds"), "reason": reason, "via": via})
        return {"called": True, "mode": mode, "via": via, "url": url, "token": token}

    def _telegram_ring(self, title, text, url):
        voice = None
        if self.speech is not None and (self.s.get("voice_message", True)):
            try:
                voice = self.speech.synthesize(text, fmt="ogg") or self.speech.synthesize(text, fmt="mp3")
            except Exception as e:
                self.logger.warning(f"comms: speech for the call failed: {e}")
        button = ("📞 Přijmout hovor", url) if url else None
        self.telegram.send_text(f"{title}\n{text}", button=button)
        if voice:
            self.telegram.send_voice(voice)

