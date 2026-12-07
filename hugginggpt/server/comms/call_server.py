"""The call page: a hands-free voice conversation with Jarvis in Safari on the iPhone.

It runs on the PC at 127.0.0.1:<calls.port> and reaches the iPhone only through Tailscale
(`tailscale serve`, visible only to your own devices; Safari needs HTTPS for the microphone).
Every request needs either the owner key (the bookmark made by `comms_setup.py call`) or the
one-time link of a call Jarvis started. Keys travel in the URL fragment (#...), which the
browser never sends to a server, and then in a header.
"""
import os
import re
import secrets
import tempfile
import threading

from flask import Flask, jsonify, request, send_from_directory

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob: data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
AUDIO_NAME = re.compile(r"^[A-Za-z0-9_-]{20,40}\.mp3$")
MAX_AUDIO = 8 * 1024 * 1024


def create_app(*, owner_key, sessions, speech, ask, name="Jarvis", greeting=None, logger=None):
    """ask(text, history) -> Jarvis' answer; history is a list of {"role", "content"}."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_AUDIO

    def owner_ok():
        key = request.headers.get("X-Jarvis-Key", "")
        current = owner_key() if callable(owner_key) else owner_key
        return bool(current and key and secrets.compare_digest(key, current))

    def session():
        token = request.headers.get("X-Jarvis-Session", "")
        return token, (sessions.get(token) if token else None)

    def same_origin():
        origin = request.headers.get("Origin")
        return origin is None or origin.rstrip("/") == request.host_url.rstrip("/")

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/call")
    def page():
        return send_from_directory(STATIC, "call.html")

    @app.get("/call/<path:asset>")
    def asset(asset):
        if asset not in ("call.js", "call.css"):
            return "", 404
        return send_from_directory(STATIC, asset)

    @app.get("/call/audio/<fname>")
    def audio(fname):
        if not AUDIO_NAME.match(fname):
            return "", 404
        return send_from_directory(os.path.abspath(speech.out_dir), fname, mimetype="audio/mpeg")

    def spoken(text):
        try:
            if hasattr(speech, "cleanup"):
                speech.cleanup()
            path = speech.synthesize(text, fmt="mp3")
        except Exception as e:
            if logger:
                logger.warning(f"comms: speech failed: {e}")
            return None
        return f"/call/audio/{os.path.basename(path)}" if path else None

    @app.post("/call/api/hello")
    def hello():
        if not same_origin():
            return jsonify({"error": "origin"}), 403
        token, item = session()
        if item is None:
            if not owner_ok():
                return jsonify({"error": "unauthorized"}), 401
            token = sessions.create()
            item = sessions.get(token)
        text = item.get("opening") or greeting or f"Tady {name}. Co potřebuješ?"
        if not item["history"]:
            item["history"].append({"role": "assistant", "content": text})
        return jsonify({"session": token, "name": name, "text": text, "audio": spoken(text)})

    @app.post("/call/api/turn")
    def turn():
        if not same_origin():
            return jsonify({"error": "origin"}), 403
        token, item = session()
        if item is None:
            return jsonify({"error": "unauthorized"}), 401
        upload = request.files.get("audio")
        typed = (request.form.get("text") or "").strip()
        heard = typed
        if upload is not None and not typed:
            suffix = os.path.splitext(upload.filename or "")[1][:6] or ".m4a"
            fd, path = tempfile.mkstemp(suffix=suffix)
            os.close(fd)
            try:
                upload.save(path)
                heard = speech.transcribe(path)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
        if not heard:
            return jsonify({"heard": "", "reply": "", "audio": None})
        history = item["history"]
        try:
            reply = ask(heard, list(history))
        except Exception as e:
            reply = f"Promiň, nepovedlo se to: {e}"
        history += [{"role": "user", "content": heard}, {"role": "assistant", "content": reply}]
        del history[:-20]
        return jsonify({"heard": heard, "reply": reply, "audio": spoken(reply)})

    @app.post("/call/api/hangup")
    def hangup():
        token, item = session()
        if item is not None:
            sessions.end(token)
        return jsonify({"ok": True})

    @app.get("/call/health")
    def health():
        return jsonify({"ok": True})

    return app


def serve(app, host, port, logger):
    import waitress

    def run():
        try:
            waitress.serve(app, host=host, port=port, threads=4)
        except Exception as e:
            logger.warning(f"comms: call page did not start on {host}:{port}: {e}")

    thread = threading.Thread(target=run, name="jarvis-call-page", daemon=True)
    thread.start()
    return thread
