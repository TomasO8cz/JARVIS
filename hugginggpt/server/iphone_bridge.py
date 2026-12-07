"""Bridge between Apple Shortcuts (Zkratky) on the iPhone and JARVIS on the PC.

Shortcuts call these addresses with "Get Contents of URL" (Získat obsah URL) and the header
`Authorization: Bearer <token>`:

    POST /ask       {"text": "..."}             -> JARVIS answers (plain text, for "Speak")
    POST /message   {"from": "...", "text": ""} -> a received message goes to the iPhone inbox
    POST /event     {"type": "...", "text": ""} -> anything else (battery, arrived home, alarm ...)
    POST /file?name=photo.jpg  (file as body)    -> saved to data/apps/iphone_uploads
    GET  /outbox                                 -> messages JARVIS should send (then cleared)
    GET  /health                                 -> {"ok": true} (no token needed)

Every path also works with the /iphone prefix (for `tailscale funnel --set-path /iphone`).
The server listens only on 127.0.0.1; Tailscale (Funnel or the tailnet) brings it to the iPhone.

    python iphone_bridge.py --new-token     # make the token (shown once, stored only as a hash)
    python iphone_bridge.py                 # run (port from apps.iphone.bridge_port, default 8011)
"""
import argparse
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import threading
import time

import requests
import yaml

from jarvis_platform.config import default_config_path, load_config
from flask import Flask, Response, jsonify, request

from apps.common import assistant_name, set_assistant_name, set_language, timezone, tr
from apps.phone import Inbox, Outbox

MAX_UPLOAD = 200 * 1024 * 1024


def token_file(settings):
    return os.path.join(settings.get("data_dir", "data/apps"), "iphone_bridge.json")


def new_token(settings):
    token = secrets.token_urlsafe(32)
    os.makedirs(settings.get("data_dir", "data/apps"), exist_ok=True)
    with open(token_file(settings), "w", encoding="utf-8") as f:
        json.dump({"sha256": hashlib.sha256(token.encode()).hexdigest(), "created": time.time()}, f)
    return token


def load_token_hash(settings):
    try:
        with open(token_file(settings), "r", encoding="utf-8") as f:
            return json.load(f)["sha256"]
    except (OSError, ValueError, KeyError):
        return None


def safe_name(name):
    name = os.path.basename(str(name or "").replace("\\", "/")).strip()
    name = re.sub(r"[^\w.\- ()]", "_", name)[:120].lstrip(".")
    return name or f"iphone_{dt.datetime.now():%Y%m%d_%H%M%S}"


def create_app(settings, jarvis_url="http://127.0.0.1:8004", ask=None):
    """`ask(text) -> answer` can be replaced in tests; by default it calls JARVIS /hugginggpt."""
    tz = timezone(settings)
    inbox, outbox = Inbox(settings, tz), Outbox(settings)
    uploads = os.path.join(settings.get("data_dir", "data/apps"), "iphone_uploads")
    phone = settings.get("iphone") or {}
    timeout = float(phone.get("ask_timeout_seconds", 120))
    failures = {"count": 0, "since": time.time(), "locked_until": 0.0}
    lock = threading.Lock()
    app = Flask("jarvis-iphone-bridge")
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
    log = logging.getLogger("iphone-bridge")

    def default_ask(text):
        r = requests.post(f"{jarvis_url}/hugginggpt", json={"messages": [{"role": "user", "content": text}]}, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        return str(data.get("message") or data.get("error") or data)

    ask = ask or default_ask

    def authorized():
        expected = load_token_hash(settings)
        now = time.time()
        with lock:
            if now < failures["locked_until"]:
                return False
            if now - failures["since"] > 600:
                failures.update(count=0, since=now)
        header = request.headers.get("Authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        ok = bool(expected and token) and hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected)
        if not ok:
            with lock:
                failures["count"] += 1
                if failures["count"] >= 20:
                    failures["locked_until"] = now + 600
                    log.warning("iphone bridge: too many wrong tokens, locked for 10 minutes")
        return ok

    def body():
        data = request.get_json(silent=True)
        if isinstance(data, dict):
            return data
        return dict(request.form) or {"text": request.get_data(as_text=True)}

    @app.before_request
    def check():
        path = request.path
        if path.startswith("/iphone"):
            path = path[len("/iphone"):] or "/"
        if path != "/health" and not authorized():
            return jsonify({"error": tr("Neplatný token.", "Invalid token.")}), 401
        return None

    def route(path, **kwargs):
        def wrap(fn):
            app.add_url_rule(path, fn.__name__, fn, **kwargs)
            app.add_url_rule("/iphone" + path, fn.__name__ + "_prefixed", fn, **kwargs)
            return fn
        return wrap

    @route("/health", methods=["GET"])
    def health():
        return jsonify({"ok": True})

    @route("/ask", methods=["POST"])
    def ask_route():
        text = str(body().get("text") or "").strip()
        if not text:
            return jsonify({"error": tr("Prázdný dotaz.", "Empty request.")}), 400
        inbox.add_one("shortcut", "request", tr("Dotaz z iPhonu", "Request from the iPhone"), text, app="Siri")
        try:
            answer = ask(text)
        except Exception as e:
            answer = tr(f"{assistant_name()} teď neodpovídá ({e.__class__.__name__}). Běží na PC?", f"{assistant_name()} is not answering ({e.__class__.__name__}). Is it running on the PC?")
        if request.args.get("format") == "json":
            return jsonify({"answer": answer})
        return Response(answer, mimetype="text/plain; charset=utf-8")

    @route("/message", methods=["POST"])
    def message():
        data = body()
        sender = str(data.get("from") or data.get("sender") or "").strip()
        text = str(data.get("text") or data.get("message") or "").strip()
        if not text:
            return jsonify({"error": tr("Zpráva je prázdná.", "The message is empty.")}), 400
        item = inbox.add_one("shortcut", "message", sender or tr("neznámý odesílatel", "unknown sender"), text, app="Zprávy")
        return jsonify({"ok": True, "id": item["id"]})

    @route("/event", methods=["POST"])
    def event():
        data = body()
        kind = str(data.get("type") or "event").strip()[:60]
        item = inbox.add_one("shortcut", "event", kind, str(data.get("text") or ""), app="iPhone")
        return jsonify({"ok": True, "id": item["id"]})

    @route("/file", methods=["POST"])
    def file():
        os.makedirs(uploads, exist_ok=True)
        if request.files:
            upload = next(iter(request.files.values()))
            name, content = safe_name(request.args.get("name") or upload.filename), upload.read()
        else:
            name, content = safe_name(request.args.get("name") or request.headers.get("X-Filename")), request.get_data()
        if not content:
            return jsonify({"error": tr("Soubor je prázdný.", "The file is empty.")}), 400
        base, ext = os.path.splitext(name)
        target, n = os.path.join(uploads, name), 1
        while os.path.exists(target):
            target, n = os.path.join(uploads, f"{base} ({n}){ext}"), n + 1
        with open(target, "wb") as f:
            f.write(content)
        inbox.add_one("shortcut", "file", os.path.basename(target), tr(f"Soubor z iPhonu uložen: {target}", f"File from the iPhone saved: {target}"), app="iPhone")
        return jsonify({"ok": True, "saved": os.path.basename(target)})

    @route("/outbox", methods=["GET"])
    def outbox_route():
        items = outbox.take()
        return jsonify({"count": len(items), "messages": [{"to": i["to"], "text": i["text"]} for i in items]})

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=default_config_path())  # config.mac.yaml on a Mac
    parser.add_argument("--new-token", action="store_true", help="make a new token (the old one stops working)")
    options = parser.parse_args()
    config = load_config(options.config)  # `base:` (config.mac.yaml) is followed
    settings = {"language": config.get("language", "cs"), **(config.get("apps") or {})}
    settings.setdefault("data_dir", "data/apps")
    set_language(settings.get("language"))
    set_assistant_name(config.get("assistant_name"))
    if options.new_token:
        token = new_token(settings)
        print(tr("Nový token pro Zkratky (ukáže se jen teď, ulož si ho do zkratek):", "New token for Shortcuts (shown only now; put it in the shortcuts):"))
        print(token)
        return
    if not load_token_hash(settings):
        print(tr("Nejdřív vytvoř token: python iphone_bridge.py --new-token", "Make a token first: python iphone_bridge.py --new-token"))
        sys.exit(1)
    listen = config.get("http_listen") or {}
    jarvis_url = f"http://127.0.0.1:{listen.get('port', 8004)}"
    port = int((settings.get("iphone") or {}).get("bridge_port", 8011))
    import waitress
    logging.basicConfig(level=logging.INFO)
    print(tr(f"Most pro Zkratky běží na 127.0.0.1:{port}", f"The Shortcuts bridge runs on 127.0.0.1:{port}"))
    waitress.serve(create_app(settings, jarvis_url), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
