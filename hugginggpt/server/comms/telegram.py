"""Telegram bot: ORION writes to Tomáš and Tomáš writes or speaks back (free, two-way).

The bot uses the Telegram Bot API with long polling, so the PC needs no public address.
Only one chat is served: the owner's, paired once with a one-time code
(`python comms_setup.py telegram`). Messages from anyone else are ignored.

A bot cannot make a Telegram call (the Bot API has no calls), so "ORION is calling"
is a voice message plus a button that opens the call page (see calls.py).
"""
import json
import os
import secrets
import threading
import time

import requests

API = "https://api.telegram.org"


class TelegramError(RuntimeError):
    pass


class TelegramBot:
    def __init__(self, settings, logger, state_file="data/comms/telegram.json", session=None):
        self.s = dict(settings or {})
        self.logger = logger
        self.state_file = state_file
        self.http = session or requests.Session()
        self.lock = threading.RLock()  # the saved state
        self.handling = threading.Lock()  # one message at a time, in order
        self.state = self._load()
        self.thread = None
        self.stopped = threading.Event()

    # --- saved state: token (if not in the config), owner chat, pairing code, update offset ---
    def _load(self):
        try:
            with open(self.state_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self):
        with self.lock:
            os.makedirs(os.path.dirname(self.state_file) or ".", exist_ok=True)
            tmp = self.state_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f)
            os.replace(tmp, self.state_file)

    @property
    def token(self):
        return self.s.get("token") or self.state.get("token")

    @property
    def owner(self):
        return self.s.get("chat_id") or self.state.get("chat_id")

    @property
    def configured(self):
        return bool(self.token and self.owner)

    def set_token(self, token):
        self.state["token"] = token.strip()
        self._save()

    def new_pairing_code(self):
        code = f"{secrets.randbelow(10**6):06d}"
        self.state["pairing"] = {"code": code, "until": time.time() + 15 * 60}
        self._save()
        return code

    def forget_owner(self):
        self.state.pop("chat_id", None)
        self._save()

    # --- Bot API ---
    def call(self, method, files=None, timeout=20, **params):
        if not self.token:
            raise TelegramError("Telegram bot token is not set (python comms_setup.py telegram)")
        url = f"{API}/bot{self.token}/{method}"
        if files:
            response = self.http.post(url, data=params, files=files, timeout=timeout)
        else:
            response = self.http.post(url, json=params, timeout=timeout)
        try:
            data = response.json()
        except ValueError:
            raise TelegramError(f"Telegram {response.status_code}")
        if not data.get("ok"):
            raise TelegramError(f"Telegram {method}: {data.get('description', response.status_code)}")
        return data.get("result")

    def me(self):
        return self.call("getMe")

    # --- sending to the owner ---
    def send_text(self, text, button=None, silent=False, chat_id=None, choices=None):
        """button: (label, url) shown under the message, e.g. the call page; choices: [(label, data)]
        answer buttons (e.g. ✅ Ano / ❌ Ne); a tap comes back as a message whose text is `data`."""
        params = {"chat_id": chat_id or self.owner, "text": str(text)[:4000], "disable_notification": bool(silent),
                  "link_preview_options": {"is_disabled": True}}
        rows = []
        if choices:
            rows.append([{"text": label, "callback_data": str(data)[:64]} for label, data in choices])
        if button:
            rows.append([{"text": button[0], "url": button[1]}])
        if rows:
            params["reply_markup"] = {"inline_keyboard": rows}
        return self.call("sendMessage", **params)

    def send_voice(self, path, caption=None, chat_id=None):
        """An OGG/Opus file shows as a voice message; anything else is sent as audio."""
        method, field = ("sendVoice", "voice") if path.endswith(".ogg") else ("sendAudio", "audio")
        params = {"chat_id": chat_id or self.owner}
        if caption:
            params["caption"] = str(caption)[:1000]
        with open(path, "rb") as f:
            return self.call(method, files={field: f}, timeout=60, **params)

    def send_photo(self, path, caption=None, chat_id=None):
        params = {"chat_id": chat_id or self.owner}
        if caption:
            params["caption"] = str(caption)[:1000]
        with open(path, "rb") as f:
            return self.call("sendPhoto", files={"photo": f}, timeout=60, **params)

    def typing(self, action="typing", chat_id=None):
        try:
            self.call("sendChatAction", chat_id=chat_id or self.owner, action=action)
        except Exception:
            pass

    def download(self, file_id, dest):
        info = self.call("getFile", file_id=file_id)
        response = self.http.get(f"{API}/file/bot{self.token}/{info['file_path']}", timeout=60)
        response.raise_for_status()
        with open(dest, "wb") as f:
            f.write(response.content)
        return dest

    # --- receiving ---
    def accept(self, message):
        """True for the owner's messages. A stranger is ignored, except the pairing command
        `/start CODE` with the valid one-time code, which makes that chat the owner."""
        chat = (message.get("chat") or {}).get("id")
        if chat is None or (message.get("chat") or {}).get("type") != "private":
            return False
        if self.owner:
            return str(chat) == str(self.owner)
        text = (message.get("text") or "").strip()
        pairing = self.state.get("pairing") or {}
        parts = text.split()
        if len(parts) == 2 and parts[0].split("@")[0] == "/start" and pairing.get("code") \
                and time.time() < pairing.get("until", 0) and secrets.compare_digest(parts[1], pairing["code"]):
            self.state["chat_id"] = chat
            self.state.pop("pairing", None)
            self._save()
            self.logger.info("comms: Telegram owner paired")
            return "paired"
        self.logger.info("comms: ignored a Telegram message from an unknown chat")
        return False

    def from_button(self, query):
        """A tap on an answer button, as a message whose text is the button's data. The buttons
        disappear from the message, so one proposal is answered once."""
        if not query or not query.get("message"):
            return None
        chat = query["message"].get("chat") or {}
        if not self.owner or str(chat.get("id")) != str(self.owner) or str((query.get("from") or {}).get("id")) != str(self.owner):
            return None
        for method, params in (("answerCallbackQuery", {"callback_query_id": query.get("id")}),
                               ("editMessageReplyMarkup", {"chat_id": chat.get("id"), "message_id": query["message"].get("message_id"),
                                                           "reply_markup": {"inline_keyboard": []}})):
            try:
                self.call(method, **params)
            except Exception:
                pass
        return {"chat": chat, "message_id": query["message"].get("message_id"), "text": str(query.get("data") or ""),
                "button": True}

    def updates(self, wait=50):
        params = {"offset": self.state.get("offset", 0), "allowed_updates": ["message", "callback_query"], "timeout": wait}
        url = f"{API}/bot{self.token}/getUpdates"
        response = self.http.post(url, json=params, timeout=wait + 15)
        data = response.json()
        if not data.get("ok"):
            raise TelegramError(f"getUpdates: {data.get('description')}")
        result = data.get("result") or []
        if result:
            self.state["offset"] = result[-1]["update_id"] + 1
            self._save()
        return result

    def start(self, handler):
        """handler(message, paired) runs for each accepted message in a worker thread."""
        if self.thread or not self.token:
            return self.thread

        def loop():
            backoff = 5
            while not self.stopped.is_set():
                try:
                    for update in self.updates():
                        message = update.get("message") or self.from_button(update.get("callback_query"))
                        if not message:
                            continue
                        accepted = self.accept(message)
                        if accepted:
                            threading.Thread(target=self._safe, args=(handler, message, accepted == "paired"),
                                             daemon=True).start()
                    backoff = 5
                except Exception as e:  # offline, Telegram down: try again later
                    self.logger.warning(f"comms: Telegram polling: {e}")
                    self.stopped.wait(backoff)
                    backoff = min(backoff * 2, 300)

        self.thread = threading.Thread(target=loop, name="jarvis-telegram", daemon=True)
        self.thread.start()
        return self.thread

    def _safe(self, handler, message, paired):
        with self.handling:
            try:
                handler(message, paired)
            except Exception as e:
                self.logger.warning(f"comms: Telegram message failed: {e}")
                try:
                    self.send_text(f"⚠️ {e}")
                except Exception:
                    pass


class TelegramPhone:
    """The Telegram bot as a phone channel for the modes (same interface as Ntfy)."""

    def __init__(self, bot):
        self.bot = bot

    @property
    def configured(self):
        return self.bot.configured

    def send(self, title, text, priority="default", tags=None, click=None, actions=None):
        icon = {"urgent": "🚨 ", "high": "❗ "}.get(priority, "")
        body = f"{icon}{title}\n{text}".strip()
        button = None
        if click:
            button = ((actions or [{}])[0].get("label") or "Otevřít", click)
        self.bot.send_text(body, button=button, silent=priority == "low")
