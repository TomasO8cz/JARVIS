"""JARVIS as a remote MCP server (custom connector) for the Claude apps on iPhone, web and desktop.

    python jarvis_mcp.py --set-password     # once: the password you type on the phone to connect
    python jarvis_mcp.py                    # run the server (keep JARVIS and the tunnel running too)
    python jarvis_mcp.py --sign-out-all     # sign out every phone/browser, e.g. if one was lost

The connector URL to add in Claude is <public_url>/mcp (see config.yaml and README.cs.md).
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import openai_api
import webapp
from oauth import SCOPE, OwnerOAuthProvider

HERE = Path(__file__).resolve().parent

MESSAGES = {
    "cs": {
        "instructions": (
            "Tento konektor ovládá JARVIS na Tomášově PC (Windows, RTX 4060). JARVIS plánuje úlohy přes Claude, "
            "ChatGPT a lokální model a spouští expertní modely (obrázky, řeč, OCR, ...). "
            "Pro úlohy s obrázky, zvukem a modely použij ask_jarvis, pro rychlé otázky bez Clauda ask_local_model, "
            "pro stav PC jarvis_status a pro akce na PC run_pc_action. Odpovědi lokálního modelu a asistenta JARVIS zkontroluj "
            "a oprav, než je předáš. Odpovídej česky, pokud uživatel nepíše jinak."
        ),
        "jarvis_down": "JARVIS na PC neběží nebo neodpovídá ({error}). Spusť na PC: "
                       "python awesome_chat.py --config configs/config.pc.yaml --mode server",
        "jarvis_timeout": "JARVIS neodpověděl do {seconds} s. Úloha může na PC ještě běžet; zkus to za chvíli "
                          "nebo jednodušší požadavek.",
        "jarvis_error": "JARVIS vrátil chybu: {error}",
        "ollama_down": "Lokální model (Ollama) neodpovídá ({error}). Spusť na PC Ollamu.",
        "no_action": "Akce „{name}“ není povolená. Povolené akce: {names}",
        "no_actions": "Na PC nejsou povolené žádné akce (sekce actions v remote/config.yaml).",
        "action_done": "Akce „{name}“ spuštěna.",
        "action_failed": "Akci „{name}“ se nepodařilo spustit: {error}",
        "bad_path": "Soubor musí být ve složce public/ asistenta JARVIS (např. /images/abc.jpg).",
        "not_found": "Soubor {path} neexistuje.",
        "too_big": "Soubor má {size} MB, víc než limit {limit} MB.",
        "audio_saved": "Zvuk je uložený na PC: {path}",
        "online": "běží", "offline": "neběží",
    },
    "en": {
        "instructions": (
            "This connector controls JARVIS on the owner's PC (Windows, RTX 4060). JARVIS plans tasks with Claude, "
            "ChatGPT and a local model and runs expert models (images, speech, OCR, ...). "
            "Use ask_jarvis for tasks with images, audio and models, ask_local_model for quick questions without "
            "Claude, jarvis_status for the PC state and run_pc_action for actions on the PC. Check and correct answers "
            "from the local model and JARVIS before passing them on."
        ),
        "jarvis_down": "JARVIS is not running on the PC or does not answer ({error}). On the PC run: "
                       "python awesome_chat.py --config configs/config.pc.yaml --mode server",
        "jarvis_timeout": "JARVIS did not answer within {seconds} s. The task may still be running on the PC; "
                          "try again shortly or with a simpler request.",
        "jarvis_error": "JARVIS returned an error: {error}",
        "ollama_down": "The local model (Ollama) does not answer ({error}). Start Ollama on the PC.",
        "no_action": "Action \"{name}\" is not allowed. Allowed actions: {names}",
        "no_actions": "No PC actions are allowed (actions section of remote/config.yaml).",
        "action_done": "Action \"{name}\" started.",
        "action_failed": "Action \"{name}\" failed to start: {error}",
        "bad_path": "The file must be in JARVIS' public/ folder (e.g. /images/abc.jpg).",
        "not_found": "File {path} does not exist.",
        "too_big": "The file is {size} MB, more than the {limit} MB limit.",
        "audio_saved": "The audio is saved on the PC: {path}",
        "online": "running", "offline": "not running",
    },
}

MAX_IMAGE_MB = 5
FILE_RE = re.compile(r"(?<![\w.])/(images|audios|videos)/[\w\-.]+\.\w+")


def load_config(path: Path) -> dict:
    config = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    config = config or {}
    if os.environ.get("JARVIS_PUBLIC_URL"):
        config["public_url"] = os.environ["JARVIS_PUBLIC_URL"]
    return config


def core_name(config: dict) -> str | None:
    """assistant_name of the JARVIS server config (config.pc.yaml), used when remote/config.yaml sets none."""
    path = HERE / (config.get("jarvis") or {}).get("server_config", "../server/configs/config.pc.yaml")
    try:
        return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("assistant_name")
    except (OSError, yaml.YAMLError):
        return None


def build(config: dict) -> tuple[MCPServer, OwnerOAuthProvider, dict]:
    lang = config.get("language", "cs")
    lang = lang if lang in MESSAGES else "cs"
    name = str(config.get("assistant_name") or core_name(config) or "ORION").strip()[:40]
    # the assistant's name is configurable; messages use it in nominative only
    m = {k: v.replace("JARVIS", name) for k, v in MESSAGES[lang].items()}

    def N(text: str) -> str:  # tool texts carry the configured name too
        return text.replace("JARVIS", name)
    public_url = str(config.get("public_url") or "").rstrip("/")
    if not public_url.startswith("https://") and not public_url.startswith("http://127.0.0.1"):
        sys.exit("public_url in config.yaml must be the https:// address of the tunnel (see README.cs.md)")
    listen = config.get("listen") or {}
    jarvis = config.get("jarvis") or {}
    ollama = config.get("ollama") or {}
    sec = config.get("security") or {}
    actions = config.get("actions") or {}
    jarvis_url = str(jarvis.get("url", "http://127.0.0.1:8004")).rstrip("/")
    public_dir = (HERE / jarvis.get("public_dir", "../server/public")).resolve()
    timeout = float(jarvis.get("timeout_seconds", 280))
    ollama_url = str(ollama.get("url", "http://127.0.0.1:11434")).rstrip("/")
    ollama_model = ollama.get("model", "llama3.1:8b")

    provider = OwnerOAuthProvider(
        HERE / sec.get("state_file", "data/oauth_state.json"), public_url,
        allow_loopback=bool(sec.get("allow_claude_code", True)),
        max_failed_logins=int(sec.get("max_failed_logins", 5)),
        lockout_minutes=int(sec.get("lockout_minutes", 15)),
        refresh_token_days=int(sec.get("refresh_token_days", 30)),
        language=lang, assistant_name=name)

    mcp = MCPServer(
        name=name, title=name, version="1.0.0", instructions=m["instructions"],
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=public_url,
            resource_server_url=f"{public_url}/mcp",
            validate_token_resource=False,  # one owner, one resource: every token is for this server
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=True),
            required_scopes=[SCOPE],
        ),
    )

    @mcp.custom_route("/login", methods=["GET", "POST"], include_in_schema=False)
    async def login(request: Request) -> Response:
        return await provider.login_page(request)

    @mcp.custom_route("/health", methods=["GET"], include_in_schema=False)
    async def health(request: Request) -> Response:
        return JSONResponse({"ok": True})

    web = config.get("web") or {}
    if web.get("enabled", True):
        webapp.register(mcp, provider, public_url=public_url,
                        dist_dir=(HERE / web.get("dist_dir", "../web/dist")).resolve(), public_dir=public_dir,
                        jarvis_url=jarvis_url, ollama_url=ollama_url, ollama_model=ollama_model,
                        timeout=timeout, lang=lang, assistant_name=name)

    if (config.get("openai_api") or {}).get("enabled", True):
        openai_api.register(mcp, provider, jarvis_url=jarvis_url, ollama_url=ollama_url,
                            ollama_model=ollama_model, timeout=timeout,
                            jarvis_model=re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip("-") or "jarvis")

    def public_file(path: str) -> Path | None:
        rel = path.strip().lstrip("/")
        if rel.startswith("public/"):
            rel = rel[len("public/"):]
        target = (public_dir / rel).resolve()
        if public_dir not in target.parents:
            return None
        return target

    def attach_files(text: str) -> list:
        out: list = []
        for match in dict.fromkeys(mm.group(0) for mm in FILE_RE.finditer(text)):
            target = public_file(match)
            if not target or not target.is_file():
                continue
            if match.startswith("/images/") and target.stat().st_size <= MAX_IMAGE_MB * 2**20:
                out.append(Image(path=target))
            else:
                out.append(m["audio_saved"].format(path=str(target)))
        return out

    @mcp.tool(
        title=N("Ask JARVIS"),
        description=N(
            "Send a request to JARVIS on the PC. JARVIS plans the task (Claude/ChatGPT/local model), runs the "
            "needed expert models on the PC (image generation and editing, captioning, object detection, OCR, "
            "speech recognition and synthesis, ...) and answers. Generated images are returned as images. "
            "Can take several minutes. To give JARVIS an image or audio, put its http(s) URL or a path under "
            "public/ in the request. `history` is optional earlier turns: [{role, content}]."),
        annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True),
    )
    async def ask_jarvis(request: str, history: list[dict] | None = None) -> list:
        messages = [{"role": h.get("role", "user"), "content": str(h.get("content", ""))}
                    for h in (history or [])[-10:] if h.get("role") in ("user", "assistant")]
        messages.append({"role": "user", "content": request})
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(f"{jarvis_url}/hugginggpt", json={"messages": messages})
                r.raise_for_status()
                data = r.json()
        except httpx.TimeoutException:
            return [m["jarvis_timeout"].format(seconds=int(timeout))]
        except (httpx.HTTPError, ValueError) as e:
            return [m["jarvis_down"].format(error=type(e).__name__)]
        if "error" in data and "message" not in data:
            err = data["error"]
            return [m["jarvis_error"].format(error=err.get("message") if isinstance(err, dict) else err)]
        answer = str(data.get("message", data))
        return [answer, *attach_files(answer)]

    @mcp.tool(
        title="Ask the local model",
        description=(f"Ask the local model on the PC ({ollama_model} in Ollama) directly. Fast, free and private; "
                     "no Claude usage. Good for short questions, drafts and summaries. `system` is optional."),
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    async def ask_local_model(prompt: str, system: str | None = None) -> str:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(f"{ollama_url}/api/chat",
                                      json={"model": ollama_model, "messages": messages, "stream": False})
                r.raise_for_status()
                return r.json()["message"]["content"]
        except (httpx.HTTPError, KeyError, ValueError) as e:
            return m["ollama_down"].format(error=type(e).__name__)

    @mcp.tool(
        title="JARVIS and PC status",
        description=N("Whether JARVIS, the expert models server and Ollama run on the PC, and CPU, RAM and GPU use."),
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    async def jarvis_status() -> dict:
        status: dict = {"pc": platform.node(), "os": f"{platform.system()} {platform.release()}"}

        async def up(url: str, method: str = "GET") -> bool:
            try:
                async with httpx.AsyncClient(timeout=3) as client:
                    await client.request(method, url)
                return True
            except httpx.HTTPError:
                return False

        jarvis_ok, models_ok, ollama_ok = await asyncio.gather(
            up(f"{jarvis_url}/"), up(f"{str(jarvis.get('models_server', 'http://127.0.0.1:8005')).rstrip('/')}/running"),
            up(f"{ollama_url}/api/tags"))
        status["jarvis"] = m["online"] if jarvis_ok else m["offline"]
        status["models_server"] = m["online"] if models_ok else m["offline"]
        status["ollama"] = m["online"] if ollama_ok else m["offline"]
        try:
            import psutil
            vm = psutil.virtual_memory()
            status["cpu_percent"] = psutil.cpu_percent(interval=0.5)
            status["ram"] = f"{vm.used / 2**30:.1f} / {vm.total / 2**30:.1f} GB"
            disk = psutil.disk_usage(str(HERE.anchor))
            status["disk_free"] = f"{disk.free / 2**30:.0f} GB"
        except ImportError:
            pass
        if shutil.which("nvidia-smi"):
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                     "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout.strip()
                name, util, used, total, temp = [x.strip() for x in out.splitlines()[0].split(",")]
                status["gpu"] = f"{name}: {util} %, VRAM {used}/{total} MB, {temp} °C"
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                pass
        status["pc_actions"] = sorted(actions)
        return status

    action_list = "; ".join(f"{k}: {v.get('description', '')}" for k, v in actions.items()) or "none"

    @mcp.tool(
        title="Run a PC action",
        description=("Run one of the actions the owner allowed on the PC. Only these names work, without "
                     f"arguments: {action_list}. Ask the user first before actions that lock, sleep or shut down."),
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False),
    )
    async def run_pc_action(name: str) -> str:
        if not actions:
            return m["no_actions"]
        action = actions.get(name)
        if not action or not action.get("command"):
            return m["no_action"].format(name=name, names=", ".join(sorted(actions)))
        command = [str(c) for c in action["command"]]
        try:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, shell=False)
            return m["action_done"].format(name=name)
        except OSError as e:
            return m["action_failed"].format(name=name, error=e.strerror or type(e).__name__)

    @mcp.tool(
        title="Get a JARVIS file",
        description=N("Return an image JARVIS generated (path such as /images/abc.jpg from an earlier answer)."),
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    async def get_jarvis_file(path: str) -> list:
        target = public_file(path)
        if target is None or not FILE_RE.fullmatch("/" + str(target.relative_to(public_dir)).replace("\\", "/")):
            return [m["bad_path"]]
        if not target.is_file():
            return [m["not_found"].format(path=path)]
        size_mb = target.stat().st_size / 2**20
        if size_mb > MAX_IMAGE_MB:
            return [m["too_big"].format(size=round(size_mb, 1), limit=MAX_IMAGE_MB)]
        if target.parent.name == "images":
            return [Image(path=target)]
        return [m["audio_saved"].format(path=str(target))]

    host = (listen.get("host") or "127.0.0.1")
    port = int(listen.get("port", 8010))
    public_host = urlparse(public_url).netloc
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[public_host, f"127.0.0.1:{port}", f"localhost:{port}"],
        allowed_origins=[public_url, "https://claude.ai", "https://claude.com",
                         f"http://127.0.0.1:{port}", f"http://localhost:{port}"],
    )
    return mcp, provider, {"host": host, "port": port, "security": security, "public_url": public_url}


def main() -> None:
    parser = argparse.ArgumentParser(description="ORION (JARVIS) connector for the Claude apps")
    parser.add_argument("--config", default=str(HERE / "config.yaml"))
    parser.add_argument("--set-password", action="store_true", help="set the sign-in password and sign out all devices")
    parser.add_argument("--sign-out-all", action="store_true", help="sign out every device, delete API keys and forget Claude's registrations")
    parser.add_argument("--new-api-key", action="store_true", help="create an API key for PocketPal AI (OpenAI-compatible API)")
    args = parser.parse_args()
    config = load_config(Path(args.config))
    mcp, provider, run = build(config)

    if args.set_password:
        password = os.environ.get("JARVIS_MCP_PASSWORD") or getpass.getpass("Nové heslo / New password (min. 12): ")
        if len(password) < 12:
            sys.exit("Heslo musí mít aspoň 12 znaků. / The password needs at least 12 characters.")
        if not os.environ.get("JARVIS_MCP_PASSWORD") and getpass.getpass("Znovu / Again: ") != password:
            sys.exit("Hesla se neshodují. / Passwords do not match.")
        provider.set_password(password)
        print("Heslo uloženo, všechna zařízení odhlášena. / Password saved, all devices signed out.")
        return
    if args.new_api_key:
        key = provider.new_api_key()
        print("API klíč pro PocketPal (ukáže se jen teď) / API key for PocketPal (shown only now):")
        print(key)
        print(f"Adresa serveru / Server URL: {run['public_url']}/v1")
        return
    if args.sign_out_all:
        provider.revoke_all()
        print("Všechna zařízení odhlášena. / All devices signed out.")
        return
    if not provider.has_password:
        sys.exit("Nejdřív nastav heslo: python jarvis_mcp.py --set-password / First run --set-password")
    if run["host"] not in ("127.0.0.1", "localhost", "::1"):
        print("VAROVÁNÍ: server poslouchá i mimo tento PC; doporučeno host: 127.0.0.1 / WARNING: listening beyond this PC")

    print(f"JARVIS konektor pro Claude: {run['public_url']}/mcp")
    print(f"JARVIS web v telefonu:      {run['public_url']}/app/")
    print(f"API pro PocketPal:          {run['public_url']}/v1  (lokálně http://{run['host']}:{run['port']})")
    mcp.run("streamable-http", host=run["host"], port=run["port"], transport_security=run["security"])


if __name__ == "__main__":
    main()
