"""The JARVIS web app (hugginggpt/web) in the phone's browser, behind the connector's password.

Served under <public_url>/app/ by the same server as the Claude connector, so only one port is
public. The browser signs in with the same password and gets an HttpOnly session cookie; the
app's API calls go to /app/api/..., which this server forwards to JARVIS and Ollama on the PC.

Build the app once with `npm run build:phone` in hugginggpt/web (see README.cs.md).
"""

from __future__ import annotations

import html
import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from oauth import OwnerOAuthProvider, _page

COOKIE = "jarvis_web"
MAX_BODY = 1_000_000
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
       "media-src 'self' blob: https:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "form-action 'self'; object-src 'none'")
HEADERS = {"Content-Security-Policy": CSP, "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
           "X-Content-Type-Options": "nosniff"}
MEDIA_DIRS = ("images", "audios", "videos")

TEXTS = {
    "cs": {"title": "JARVIS", "intro": "Přihlášení do webu asistenta JARVIS na tomto PC.", "password": "Heslo (JARVIS)",
           "login": "Přihlásit", "wrong": "Špatné heslo.", "locked": "Příliš mnoho špatných hesel. Zkuste to za pár minut.",
           "not_built": "Web asistenta JARVIS není sestavený. Na PC spusť v hugginggpt/web: npm install a npm run build:phone",
           "signed_out": "Odhlášeno."},
    "en": {"title": "JARVIS", "intro": "Sign in to the JARVIS web app on this PC.", "password": "JARVIS password",
           "login": "Sign in", "wrong": "Wrong password.", "locked": "Too many wrong passwords. Try again in a few minutes.",
           "not_built": "The JARVIS web app is not built. On the PC run in hugginggpt/web: npm install and npm run build:phone",
           "signed_out": "Signed out."},
}


def register(mcp, provider: OwnerOAuthProvider, *, public_url: str, dist_dir: Path, public_dir: Path,
             jarvis_url: str, ollama_url: str, ollama_model: str, timeout: float, lang: str,
             assistant_name: str = "JARVIS") -> None:
    t = {k: v.replace("JARVIS", assistant_name) for k, v in TEXTS.get(lang, TEXTS["cs"]).items()}
    safe_name = html.escape(assistant_name, quote=True)
    secure = public_url.startswith("https://")
    origin = f"{urlparse(public_url).scheme}://{urlparse(public_url).netloc}"

    def signed_in(request: Request) -> bool:
        return provider.web_session_valid(request.cookies.get(COOKIE))

    def same_origin(request: Request) -> bool:
        # browsers send Origin on POST; a request from another site is refused (CSRF).
        # Our pages use Referrer-Policy same-origin, so a form on them sends the real origin, not "null".
        return request.headers.get("origin", origin) == origin

    def login_form(error: str = "", status: int = 200) -> HTMLResponse:
        err = f'<p class="err">{html.escape(error)}</p>' if error else ""
        body = f"""<p>{t["intro"]}</p>{err}<form method="post" action="/app/login">
<input type="password" name="password" placeholder="{html.escape(t["password"])}" autocomplete="current-password" autofocus required>
<button type="submit">{t["login"]}</button></form>"""
        return HTMLResponse(_page(lang, t["title"], body), status, headers={**HEADERS, "Cache-Control": "no-store"})

    @mcp.custom_route("/app/login", methods=["GET", "POST"], include_in_schema=False)
    async def app_login(request: Request) -> Response:
        if request.method == "GET":
            return RedirectResponse("/app/", 302) if signed_in(request) else login_form()
        if not same_origin(request):
            return Response(status_code=403)
        form = await request.form()
        result = provider.verify_owner(str(form.get("password", "")))
        if result == "locked":
            return login_form(t["locked"], 429)
        if result != "ok":
            return login_form(t["wrong"], 401)
        response = RedirectResponse("/app/", 303)
        response.set_cookie(COOKIE, provider.create_web_session(), max_age=provider.refresh_seconds, path="/app",
                            httponly=True, secure=secure, samesite="lax")
        return response

    @mcp.custom_route("/app/logout", methods=["POST"], include_in_schema=False)
    async def app_logout(request: Request) -> Response:
        if not same_origin(request):
            return Response(status_code=403)
        provider.end_web_session(request.cookies.get(COOKIE))
        response = RedirectResponse("/app/login", 303)
        response.delete_cookie(COOKIE, path="/app")
        return response

    async def read_json(request: Request) -> dict | None:
        if not signed_in(request) or not same_origin(request):
            return None
        body = await request.body()
        if len(body) > MAX_BODY:
            return None
        try:
            data = json.loads(body)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def clean_messages(data: dict) -> list[dict]:
        out = []
        for m in data.get("messages") or []:
            if isinstance(m, dict) and m.get("role") in ("user", "assistant", "system") and isinstance(m.get("content"), str):
                out.append({"role": m["role"], "content": m["content"]})
        return out[-30:]

    @mcp.custom_route("/app/api/hugginggpt", methods=["POST"], include_in_schema=False)
    async def app_jarvis(request: Request) -> Response:
        data = await read_json(request)
        if data is None:
            return JSONResponse({"error": "unauthorized"}, 401)
        # only the messages are forwarded: the phone cannot change JARVIS' API keys or endpoints
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(f"{jarvis_url}/hugginggpt", json={"messages": clean_messages(data)})
            return Response(r.content, r.status_code, media_type="application/json")
        except httpx.HTTPError as e:
            return JSONResponse({"error": f"JARVIS: {type(e).__name__}"}, 502)

    @mcp.custom_route("/app/api/ollama/v1/chat/completions", methods=["POST"], include_in_schema=False)
    async def app_ollama(request: Request) -> Response:
        data = await read_json(request)
        if data is None:
            return JSONResponse({"error": "unauthorized"}, 401)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(f"{ollama_url}/v1/chat/completions",
                                      json={"model": ollama_model, "messages": clean_messages(data)})
            return Response(r.content, r.status_code, media_type="application/json")
        except httpx.HTTPError as e:
            return JSONResponse({"error": f"Ollama: {type(e).__name__}"}, 502)

    def safe_file(base: Path, rel: str) -> Path | None:
        target = (base / rel).resolve()
        return target if base in target.parents and target.is_file() else None

    @mcp.custom_route("/app/api/{kind}/{name}", methods=["GET"], include_in_schema=False)
    async def app_media(request: Request) -> Response:
        if not signed_in(request):
            return Response(status_code=401)
        kind, name = request.path_params["kind"], request.path_params["name"]
        target = safe_file(public_dir, f"{kind}/{name}") if kind in MEDIA_DIRS else None
        if not target:
            return Response(status_code=404)
        return FileResponse(target, headers=HEADERS)

    @mcp.custom_route("/app", methods=["GET"], include_in_schema=False)
    async def app_root(request: Request) -> Response:
        return RedirectResponse("/app/", 302)

    @mcp.custom_route("/app/{path:path}", methods=["GET"], include_in_schema=False)
    async def app_static(request: Request) -> Response:
        rel = request.path_params.get("path") or "index.html"
        is_shell = rel in ("index.html", "")
        # the icon and manifest are public so "Add to Home Screen" works before signing in
        public_asset = rel in ("manifest.webmanifest", "apple-touch-icon.png", "icon-512.png", "favicon.ico")
        if not public_asset and not signed_in(request):
            return RedirectResponse("/app/login", 302)
        if not (dist_dir / "index.html").is_file():
            return HTMLResponse(_page(lang, t["title"], f"<p>{html.escape(t['not_built'])}</p>"), 503)
        target = safe_file(dist_dir, rel) or (safe_file(dist_dir, "index.html") if "." not in rel.rsplit("/", 1)[-1] else None)
        if not target:
            return Response(status_code=404)
        headers = dict(HEADERS)
        headers["Cache-Control"] = "no-cache" if is_shell or target.name == "index.html" else "private, max-age=86400"
        media_type = mimetypes.guess_type(target.name)[0]
        if target.suffix == ".webmanifest":
            # the home-screen name follows `assistant_name`
            manifest = json.loads(target.read_text(encoding="utf-8"))
            manifest["name"] = manifest["short_name"] = assistant_name
            return Response(json.dumps(manifest, ensure_ascii=False), headers=headers,
                            media_type="application/manifest+json")
        if target.name == "index.html":
            # the app reads its name from <meta name="assistant-name">, so renaming needs no rebuild
            page = target.read_text(encoding="utf-8")
            page = re.sub(r"<title>[^<]*</title>", f"<title>{safe_name}</title>", page, count=1)
            page = re.sub(r'(name="apple-mobile-web-app-title" content=")[^"]*', lambda mm: mm.group(1) + safe_name, page)
            page = page.replace("<head>", f'<head>\n    <meta name="assistant-name" content="{safe_name}" />', 1)
            return HTMLResponse(page, headers=headers)
        return FileResponse(target, headers=headers, media_type=media_type)
