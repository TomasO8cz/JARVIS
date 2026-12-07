"""Where JARVIS' notifications go: a Windows notification on the PC, or a push to the iPhone.

The phone push uses ntfy (https://ntfy.sh): free, no account, an iPhone app from the App
Store. JARVIS publishes to a topic with a long random name; the phone app subscribes to it.
Anyone who knows the topic name can read it, so it is kept secret like a password (or use
your own ntfy server with an access token: `phone.server` and `phone.token`).
"""
import json
import os
import secrets

import requests

CATEGORIES = {
    "urgent": ("urgentní", "urgent"),
    "calendar": ("kalendář", "calendar"),
    "reminder": ("připomínky", "reminders"),
    "email": ("e-maily", "e-mail"),
    "jarvis": ("hotové úlohy asistenta", "finished assistant tasks"),
    "system": ("stav PC a asistenta", "PC and assistant status"),
    "briefing": ("ranní přehled", "morning briefing"),
}
DESTINATIONS = {"pc", "phone", "both", "later", "off"}
NTFY_PRIORITY = {"low": 2, "default": 3, "high": 4, "urgent": 5}


def new_topic():
    return "jarvis-" + secrets.token_urlsafe(18).replace("_", "").replace("-", "").lower()[:22]


class Ntfy:
    """`topic` from the config, else the one `modes_setup.py phone` saved in `topic_file`
    (read again when it changes, so JARVIS needs no restart after the setup)."""

    def __init__(self, server, topic, token=None, timeout=10, topic_file=None):
        self.server = (server or "https://ntfy.sh").rstrip("/")
        self._topic = topic
        self.topic_file = topic_file
        self.token = token
        self.timeout = timeout

    @property
    def topic(self):
        if self._topic or not self.topic_file:
            return self._topic
        try:
            with open(self.topic_file, encoding="utf-8") as f:
                return json.load(f).get("topic")
        except (OSError, ValueError):
            return None

    def save_topic(self, topic):
        os.makedirs(os.path.dirname(self.topic_file) or ".", exist_ok=True)
        with open(self.topic_file, "w", encoding="utf-8") as f:
            json.dump({"topic": topic}, f)

    @property
    def configured(self):
        return bool(self.topic)

    def send(self, title, text, priority="default", tags=None, click=None, actions=None):
        """click: a URL opened when the notification is tapped (e.g. the call page);
        actions: ntfy action buttons, e.g. [{"action": "view", "label": "Přijmout", "url": ...}]."""
        topic = self.topic
        if not topic:
            raise RuntimeError("phone.topic is not set (python modes_setup.py phone)")
        # JSON publishing keeps Czech letters intact (HTTP headers would not).
        body = {"topic": topic, "title": str(title)[:250], "message": str(text)[:3500],
                "priority": NTFY_PRIORITY.get(priority, 3)}
        if tags:
            body["tags"] = list(tags)
        if click:
            body["click"] = str(click)
        if actions:
            body["actions"] = list(actions)[:3]
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        response = requests.post(self.server, json=body, headers=headers, timeout=self.timeout)
        if response.status_code >= 300:
            raise RuntimeError(f"ntfy {response.status_code}: {response.text[:200]}")

    def subscribe_url(self):
        return f"{self.server}/{self.topic}"
