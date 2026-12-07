"""ORION installer for Windows: one run installs and sets up everything; it can be re-run and resumed.

    python -m orion_setup install   [--lang en] [--yes] [--bundle E:\\ORIONBundle] [--claude pro] [--chatgpt none] ...
    python -m orion_setup update    # new code, packages and models; settings are kept
    python -m orion_setup check     # tests everything and writes a report
    python -m orion_setup signin    # the sign-ins again (Claude, ChatGPT, iCloud, iPhone...)
    python -m orion_setup bundle --out F:\\ORIONBundle   # offline copy for a USB drive

Normally started by installer/install.ps1 (the one-line PowerShell command) or ORIONSetup.exe.
Runs on the plain Python 3.10 from uv (standard library only); the parts that need packages
(config, model downloads) run in ORION's own environment, .venv.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import bundle as bundle_mod
from . import hardware, plan as plan_mod
from .i18n import lang, set_lang, t
from .system import IS_WINDOWS, CommandError, System, read_json, write_json
from .ui import UI, setup_logging

INSTALLER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_URL = "https://github.com/TomasO8cz/JARVIS.git"

TORCH = {
    "cu118": (["torch==2.0.1", "torchvision==0.15.2", "torchaudio==2.0.2"], "https://download.pytorch.org/whl/cu118"),
    "cu128": (["torch==2.7.1", "torchvision==0.22.1", "torchaudio==2.7.1"], "https://download.pytorch.org/whl/cu128"),
    "cpu": (["torch==2.0.1", "torchvision==0.15.2", "torchaudio==2.0.2"], "https://download.pytorch.org/whl/cpu"),
}
EXTRA_PACKAGES = ["ruamel.yaml>=0.18", "pytest", "huggingface_hub>=0.34.0", "psutil>=5.9"]
OLLAMA_ENV = {"OLLAMA_CONTEXT_LENGTH": "8192", "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0",
              "OLLAMA_MAX_LOADED_MODELS": "1"}
WINDOWS_TZ = {"Central Europe Standard Time": "Europe/Prague", "Central European Standard Time": "Europe/Warsaw",
              "W. Europe Standard Time": "Europe/Berlin", "GMT Standard Time": "Europe/London",
              "Romance Standard Time": "Europe/Paris", "E. Europe Standard Time": "Europe/Bucharest",
              "FLE Standard Time": "Europe/Kyiv", "Russian Standard Time": "Europe/Moscow",
              "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
              "Mountain Standard Time": "America/Denver", "Pacific Standard Time": "America/Los_Angeles",
              "UTC": "UTC"}


class Context:
    """Paths and shared state of one installer run."""

    def __init__(self, root, args, log):
        self.root = os.path.abspath(root)
        self.args = args
        self.log = log
        self.server = os.path.join(self.root, "hugginggpt", "server")
        self.web = os.path.join(self.root, "hugginggpt", "web")
        self.remote = os.path.join(self.root, "hugginggpt", "remote")
        self.hub = os.path.join(self.root, "hugginggpt", "hub")
        self.venv = os.path.join(self.root, ".venv")
        self.python = os.path.join(self.venv, "Scripts", "python.exe") if IS_WINDOWS else os.path.join(self.venv, "bin", "python")
        self.pythonw = os.path.join(self.venv, "Scripts", "pythonw.exe") if IS_WINDOWS else self.python
        self.config = os.path.join(self.server, "configs", "config.user.yaml")
        self.base_config = os.path.join(self.server, "configs", "config.pc.yaml")
        self.data = os.path.join(self.server, "data", "installer")
        self.state_file = os.path.join(self.data, "state.json")
        self.scripts = os.path.join(self.root, "installer", "scripts")
        self.sys = System(log, dry_run=getattr(args, "dry_run", False))
        self.ui = UI(getattr(args, "yes", False), log)
        self.state = read_json(self.state_file, {}) or {}
        self.state.setdefault("done", [])
        self.problems = []

    def save(self):
        if not self.sys.dry_run:
            write_json(self.state_file, self.state)

    def done(self, step):
        return step in self.state["done"]

    def mark(self, step):
        if step not in self.state["done"]:
            self.state["done"].append(step)
        self.save()

    def uv(self):
        found = os.environ.get("ORION_UV") or shutil.which("uv")
        if not found:
            home = os.path.join(os.path.expanduser("~"), ".local", "bin", "uv.exe" if IS_WINDOWS else "uv")
            found = home if os.path.exists(home) else None
        if not found and not self.sys.dry_run:
            raise CommandError(t("Nenašel jsem uv (správce Pythonu). Spusť install.ps1 znovu.",
                                 "uv (the Python manager) was not found. Run install.ps1 again."))
        return found or "uv"

    def vpy(self, *args, check=True, interactive=False, timeout=None, cwd=None, env=None):
        """Runs ORION's Python (.venv) with the installer package importable."""
        environment = {"PYTHONPATH": INSTALLER_DIR, "PYTHONUTF8": "1", **(env or {})}
        return self.sys.run([self.python, *args], check=check, interactive=interactive, timeout=timeout,
                            cwd=cwd or self.server, env=environment)

    def jarvis_script(self, script, *args, check=False, interactive=True):
        return self.vpy(script, "--config", self.config, *args, check=check, interactive=interactive)


# ---------------------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------------------

def ask_answers(ctx, hw):
    a = ctx.args
    ui = ctx.ui
    saved = ctx.state.get("answers")
    if saved and not a.reconfigure:
        if ui.yes_no(t("Našel jsem rozdělanou instalaci. Pokračovat s dřívějším nastavením?",
                       "An unfinished install was found. Continue with the earlier settings?"), True):
            return saved
    answers = {"language": lang()}
    answers["name"] = a.name or ui.text(t("Jak se má asistent jmenovat?", "What should the assistant be called?"), "ORION")
    answers["claude"] = a.claude or ui.ask(
        t("Jaké máš předplatné Claude? (žádné není potřeba)", "Which Claude plan do you have? (none is needed)"),
        [("none", t("žádné", "none")),
         ("free", t("Claude Free (zdarma; Claude Code v něm není, ORION ho použít nemůže)", "Claude Free (no Claude Code, ORION cannot use it)")),
         ("pro", "Claude Pro"), ("max5", "Claude Max 5x"), ("max20", "Claude Max 20x"),
         ("api", t("API klíč z console.anthropic.com (platí se za použití)", "API key from console.anthropic.com (pay per use)"))],
        "none")
    answers["chatgpt"] = a.chatgpt or ui.ask(
        t("Jaké máš předplatné ChatGPT? (žádné není potřeba)", "Which ChatGPT plan do you have? (none is needed)"),
        [("none", t("žádné", "none")),
         ("free", t("ChatGPT Free (zkusí se; když Codex nepůjde, ORION ho vynechá)", "ChatGPT Free (tried; skipped if Codex is not available)")),
         ("go", t("ChatGPT Go (zkusí se)", "ChatGPT Go (tried)")), ("plus", "ChatGPT Plus"), ("pro", "ChatGPT Pro"),
         ("api", t("API klíč OpenAI (platí se za použití)", "OpenAI API key (pay per use)"))],
        "none")
    if answers["claude"] == "free":
        ui.info(t("  Claude Free neumí Claude Code, takže ORION bude bez Clauda (můžeš to kdykoli změnit v Hubu).",
                  "  Claude Free has no Claude Code, so ORION runs without Claude (change it any time in the Hub)."))
    answers["iphone"] = a.iphone if a.iphone is not None else ui.yes_no(
        t("Chceš ORIONa ovládat i z iPhonu přes internet? (nainstaluje Tailscale, zdarma)",
          "Control ORION from your iPhone over the internet? (installs Tailscale, free)"), False)
    answers["autostart"] = not a.no_autostart and ui.yes_no(
        t("Spouštět ORIONa automaticky po přihlášení do Windows?", "Start ORION automatically when you sign in to Windows?"), True)
    # Full PC control (services, drivers, registry) and the performance monitor need ORION to run as
    # administrator: a Task Scheduler task with the highest privileges, one UAC prompt now, none later.
    answers["admin"] = answers["autostart"] and not a.no_admin and ui.yes_no(
        t("Spouštět ORIONa jako správce? (plné ovládání PC: služby, ovladače, registr, hlídání výkonu; Windows se zeptá jen teď jednou)",
          "Start ORION as administrator? (full PC control: services, drivers, registry, performance monitor; Windows asks only once, now)"), True)
    vram = (hw.get("gpu") or {}).get("vram_gb", 0) if hw.get("cuda") else 0
    leads = plan_mod.primary_provider(answers["claude"], answers["chatgpt"]) != "local"
    if a.finetune is not None:
        answers["finetune"] = a.finetune and vram >= 6
    elif vram >= 6 and leads:
        answers["finetune"] = ui.yes_no(t(
            "Lokální model se učí z oprav Clauda/ChatGPT (trénuje se na tvém PC, když je nečinné, 30–60 min; data nikam neodchází; asi 15 GB navíc). Nechat zapnuté?",
            "The local model learns from Claude's/ChatGPT's corrections (trains on this PC while idle, 30-60 min; no data leaves it; about 15 GB more). Keep it on?"), True)
    else:
        answers["finetune"] = False
    tier_default = plan_mod.build(hw, {**answers, "tier": "auto"})["tier"]
    answers["tier"] = a.tier or ui.ask(
        t("Kolik expertních modelů (obrázky, řeč, zrak) stáhnout? Co chybí, běží online.",
          "How many expert models (images, speech, vision) to download? What is missing runs online."),
        [("full", t("všechny, ~30 GB (doporučeno od 16 GB RAM)", "all, ~30 GB (recommended with 16 GB RAM)")),
         ("standard", t("střední, ~15 GB", "standard, ~15 GB")), ("minimal", t("základní, ~9 GB (obrázky)", "minimal, ~9 GB (images)")),
         ("none", t("žádné, vše online", "none, everything online"))], tier_default)
    fast, slow = plan_mod.pick_drives(hw)
    disks = hw.get("disks", [])
    if len(disks) > 1 and not ctx.ui.assume_yes and not (a.fast_drive or a.slow_drive):
        ui.info(t(f"\nModely dám na {fast['letter']}: (rychlý disk)" + (f" a méně používané na {slow['letter']}: (HDD)." if slow else "."),
                  f"\nModels go to {fast['letter']}: (fast drive)" + (f" and the less used ones to {slow['letter']}: (HDD)." if slow else ".")))
        if not ui.yes_no(t("Souhlasí to?", "Is that right?"), True):
            options = [(d["letter"], f"{d['letter']}: {d['kind']}, " + t(f"volno {d['free_gb']:.0f} GB", f"{d['free_gb']:.0f} GB free")) for d in disks]
            answers["fast_drive"] = ui.ask(t("Disk pro často používané modely (nejlépe SSD):", "Drive for frequently used models (SSD is best):"), options, fast["letter"])
            answers["slow_drive"] = ui.ask(t("Disk pro méně používané modely:", "Drive for less used models:"),
                                           [("-", t("stejný disk", "the same drive"))] + options, slow["letter"] if slow else "-")
    else:
        answers["fast_drive"] = a.fast_drive or None
        answers["slow_drive"] = a.slow_drive or None
    answers["install_dir"] = ctx.root
    return answers


# ---------------------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------------------

def have(ctx, command):
    return bool(ctx.sys.which(command))


def step_tools(ctx, plan):
    """Ollama, Node.js (web client), FFmpeg (audio), Claude Code, Codex CLI, Tailscale."""
    s, ui = ctx.sys, ctx.ui
    s.refresh_path()

    def install(name, command, winget_id, fallback=None, required=False):
        if have(ctx, command) and not s.dry_run:
            ui.ok(t(f"{name} už je nainstalovaný", f"{name} is already installed"))
            return True
        ui.info(t(f"  Instaluji {name}...", f"  Installing {name}..."))
        errors = []
        for method in ([lambda: s.winget(winget_id)] if winget_id else []) + ([fallback] if fallback else []):
            try:
                method()
                s.refresh_path()
                if have(ctx, command) or s.dry_run:
                    ui.ok(name)
                    return True
            except Exception as e:
                errors.append(str(e).splitlines()[0])
        message = t(f"{name} se nepodařilo nainstalovat", f"{name} could not be installed") + f" ({'; '.join(errors) or '?'})"
        if required:
            raise CommandError(message)
        ui.warn(message)
        ctx.problems.append(message)
        return False

    def ollama_direct():
        exe = s.download("https://ollama.com/download/OllamaSetup.exe", os.path.join(ctx.data, "OllamaSetup.exe"))
        s.run([exe, "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], timeout=1800)

    install("Ollama", "ollama", "Ollama.Ollama", ollama_direct, required=True)
    install("Node.js", "npm", "OpenJS.NodeJS.LTS")
    install("FFmpeg", "ffmpeg", "Gyan.FFmpeg")
    if plan["install_claude_code"]:
        install("Claude Code", "claude", None,
                lambda: s.powershell("irm https://claude.ai/install.ps1 | iex", timeout=1800))
        if not have(ctx, "claude") and not s.dry_run:
            install("Claude Code (winget)", "claude", "Anthropic.ClaudeCode")
    if plan["install_codex"]:
        install("Codex CLI (ChatGPT)", "codex", None,
                lambda: s.powershell("irm https://chatgpt.com/codex/install.ps1 | iex", timeout=1800))
        if not have(ctx, "codex") and have(ctx, "npm") and not s.dry_run:
            install("Codex CLI (npm)", "codex", None, lambda: s.run(["npm", "install", "-g", "@openai/codex"], timeout=1800))
    if plan["iphone"]:
        install("Tailscale", "tailscale", "tailscale.tailscale")


def uv_pip(ctx, packages=(), requirements=None, index_url=None, extra=None):
    cmd = [ctx.uv(), "pip", "install", "--python", ctx.python]
    wheels = os.path.join(ctx.args.bundle, "wheels") if ctx.args.bundle else None
    if wheels and os.path.isdir(wheels):
        cmd += ["--find-links", wheels]
    if index_url:
        cmd += ["--index-url", index_url]
    if requirements:
        cmd += ["-r", requirements]
    cmd += list(packages) + list(extra or [])
    return ctx.sys.run(cmd, timeout=7200, env={"UV_HTTP_TIMEOUT": "300", "UV_LINK_MODE": "copy"})


def pip_fallback(ctx, requirements):
    """pip is more forgiving than uv with the 2023 version pins (warns instead of failing)."""
    ctx.sys.run([ctx.uv(), "pip", "install", "--python", ctx.python, "pip", "setuptools<70", "wheel"], timeout=1800)
    cmd = [ctx.python, "-m", "pip", "install", "-r", requirements]
    wheels = os.path.join(ctx.args.bundle, "wheels") if ctx.args.bundle else None
    if wheels and os.path.isdir(wheels):
        cmd += ["--find-links", wheels]
    return ctx.sys.run(cmd, timeout=7200, cwd=ctx.server)


def build_tools(ctx):
    ctx.ui.info(t("  Některé balíčky je potřeba přeložit: instaluji Microsoft C++ Build Tools (asi 3 GB, Windows se může zeptat na povolení)...",
                  "  Some packages must be compiled: installing Microsoft C++ Build Tools (about 3 GB, Windows may ask for permission)..."))
    ctx.sys.winget("Microsoft.VisualStudio.2022.BuildTools", ["--override",
                   "--wait --quiet --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"])


def torch_flavour(plan, hw):
    gpu = (hw.get("gpu") or {}).get("name", "")
    if plan["torch"] == "cpu":
        return "cpu"
    # RTX 50xx (Blackwell) needs CUDA 12.8 builds; older cards use the tested CUDA 11.8 set.
    return "cu128" if re.search(r"RTX\s*50\d\d", gpu, re.I) else "cu118"


def step_python(ctx, plan, hw):
    s, ui = ctx.sys, ctx.ui
    if not os.path.exists(ctx.python) or s.dry_run:
        ui.info(t("  Vytvářím prostředí Python 3.10 (.venv)...", "  Creating the Python 3.10 environment (.venv)..."))
        s.run([ctx.uv(), "venv", "--python", "3.10", "--seed", ctx.venv], timeout=1800)
    flavour = torch_flavour(plan, hw)
    packages, index = TORCH[flavour]
    ui.info(t(f"  PyTorch ({flavour}, asi 2,5 GB)...", f"  PyTorch ({flavour}, about 2.5 GB)..."))
    uv_pip(ctx, packages, index_url=index)
    uv_pip(ctx, EXTRA_PACKAGES)
    requirements = os.path.join(ctx.server, "requirements.txt")
    ui.info(t("  Knihovny ORIONa (může trvat 10–30 minut)...", "  ORION's libraries (may take 10-30 minutes)..."))
    try:
        uv_pip(ctx, requirements=requirements, extra=[f"{p}" for p in packages])
    except CommandError as first:
        ctx.log.debug(f"uv failed: {first}")
        try:
            pip_fallback(ctx, requirements)
        except CommandError as second:
            text = str(second).lower()
            if any(k in text for k in ["microsoft visual c++", "cl.exe", "build wheel", "failed building", "error: subprocess-exited"]):
                build_tools(ctx)
                pip_fallback(ctx, requirements)
            else:
                raise
    # torch again from its own index: a requirement may have replaced it with the CPU build from PyPI
    uv_pip(ctx, packages, index_url=index, extra=["--reinstall-package", "torch"] if plan["cuda"] else None)
    for extra_req, wanted in [(os.path.join(ctx.hub, "requirements.txt"), plan.get("hub", True)),
                              (os.path.join(ctx.remote, "requirements.txt"), plan["iphone"])]:
        if wanted and os.path.exists(extra_req):
            uv_pip(ctx, requirements=extra_req)
    if plan["cuda"] and not s.dry_run:
        out = s.run([ctx.python, "-c", "import torch; print(torch.cuda.is_available())"], check=False)
        if "True" not in (out.stdout or ""):
            ctx.problems.append(t("PyTorch nevidí grafiku (CUDA). Aktualizuj ovladač NVIDIA a spusť kontrolu znovu.",
                                  "PyTorch does not see the GPU (CUDA). Update the NVIDIA driver and run the check again."))


def windows_timezone(ctx):
    if not IS_WINDOWS or ctx.sys.dry_run:
        return "Europe/Prague"
    out = ctx.sys.powershell("[TimeZoneInfo]::Local.Id", check=False)
    return WINDOWS_TZ.get((out.stdout or "").strip(), "Europe/Prague")


def step_config(ctx, plan):
    plan_file = os.path.join(ctx.data, "plan.json")
    values = dict(plan, timezone=windows_timezone(ctx))
    if not ctx.sys.dry_run:
        write_json(plan_file, values)
    ctx.vpy("-m", "orion_setup.configgen", "--base", ctx.base_config, "--out", ctx.config, "--plan", plan_file)
    ctx.sys.set_user_env("PYTHONUTF8", "1")  # the server reads the config without an explicit encoding
    write_launch(ctx, plan)
    ctx.ui.ok(t(f"Nastavení: {ctx.config}", f"Settings: {ctx.config}"))


def write_launch(ctx, plan):
    """What the start/stop scripts need, so they stay simple PowerShell."""
    data = {"root": ctx.root, "server": ctx.server, "python": ctx.python, "pythonw": ctx.pythonw, "config": ctx.config,
            "web_dist": os.path.join(ctx.web, "dist-local"), "remote": ctx.remote, "iphone": plan["iphone"],
            "hub": os.path.join(ctx.hub, "hub.py"), "name": plan["name"], "language": plan["language"]}
    if not ctx.sys.dry_run:
        write_json(os.path.join(ctx.data, "launch.json"), data)


def ollama_running(ctx):
    return ctx.sys.dry_run or ctx.sys.http_ok("http://127.0.0.1:11434/api/version")


def restart_ollama(ctx):
    s = ctx.sys
    if IS_WINDOWS and not s.dry_run:
        s.run(["taskkill", "/F", "/IM", "ollama app.exe"], check=False)
        s.run(["taskkill", "/F", "/IM", "ollama.exe"], check=False)
        time.sleep(2)
    app = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama app.exe")
    if os.path.exists(app):
        s.start_detached([app])
    else:
        s.start_detached([shutil.which("ollama") or "ollama", "serve"])
    if not s.wait_http("http://127.0.0.1:11434/api/version", 60):
        s.start_detached([shutil.which("ollama") or "ollama", "serve"])
        s.wait_http("http://127.0.0.1:11434/api/version", 60)


def step_ollama(ctx, plan):
    s, ui = ctx.sys, ctx.ui
    for name, value in OLLAMA_ENV.items():
        s.set_user_env(name, value)
    if plan["ollama_dir"]:
        os.makedirs(plan["ollama_dir"], exist_ok=True) if not s.dry_run else None
        s.set_user_env("OLLAMA_MODELS", plan["ollama_dir"])
    restart_ollama(ctx)
    if ctx.args.bundle:
        src = os.path.join(ctx.args.bundle, "ollama")
        for model in plan["ollama_models"]:
            if not s.dry_run and bundle_mod.copy_ollama_model(model, src, bundle_mod.ollama_models_dir()):
                ui.ok(t(f"{model} zkopírován z USB", f"{model} copied from the USB drive"))
    for model in plan["ollama_models"]:
        ui.info(t(f"  Stahuji lokální model {model} (lze přerušit, pokračuje se)...", f"  Downloading the local model {model} (resumable)..."))
        for attempt in range(4):
            result = s.run(["ollama", "pull", model], check=False, interactive=True, timeout=7200)
            if result.returncode == 0:
                ui.ok(model)
                break
            time.sleep(10 * (attempt + 1))
        else:
            ctx.problems.append(t(f"Model {model} se nestáhl: spusť později `ollama pull {model}`.",
                                  f"Model {model} was not downloaded: run `ollama pull {model}` later."))


def step_models(ctx, plan):
    if plan["tier"] == "none":
        ctx.ui.ok(t("Expertní modely: žádné (poběží online)", "Expert models: none (they run online)"))
        return
    args = ["-m", "orion_setup.models", "--server", ctx.server, "--tier", plan["tier"], "--fast", plan["fast_dir"]]
    if plan["slow_dir"]:
        args += ["--slow", plan["slow_dir"]]
    if ctx.args.bundle:
        args += ["--bundle", ctx.args.bundle]
    result = ctx.vpy(*args, check=False, interactive=True, timeout=6 * 3600,
                     env={"HF_HUB_DISABLE_SYMLINKS_WARNING": "1", "HF_HUB_ENABLE_HF_TRANSFER": "0"})
    if result.returncode != 0:
        ctx.problems.append(t("Některé modely se nestáhly; dostáhnou se příkazem Aktualizovat (nebo běží online).",
                              "Some models did not download; Update fetches them later (meanwhile they run online)."))


def step_web(ctx, plan):
    s = ctx.sys
    if not have(ctx, "npm") and not s.dry_run:
        ctx.problems.append(t("Bez Node.js není webové okno; ORION jde používat přes Hub a iPhone.",
                              "No Node.js, so no web window; use ORION through the Hub or the iPhone."))
        return
    env_local = os.path.join(ctx.web, ".env.local")
    if not s.dry_run:
        with open(env_local, "w", encoding="utf-8") as f:
            f.write(f"VITE_ASSISTANT_NAME={plan['name']}\nVITE_LANGUAGE={plan['language']}\n"
                    f"VITE_CHAT_GPT_LLM={plan['local_model']}\n")
    npm = shutil.which("npm") or "npm"
    s.run([npm, "install", "--no-audit", "--no-fund"], cwd=ctx.web, timeout=3600)
    s.run([npm, "exec", "--", "vite", "build", "--outDir", "dist-local"], cwd=ctx.web, timeout=3600)
    if plan["iphone"]:
        s.run([npm, "run", "build:phone"], cwd=ctx.web, timeout=3600)


def step_shortcuts(ctx, plan):
    s = ctx.sys
    name = plan["name"]
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    icon = os.path.join(ctx.root, "installer", "orion.ico")
    icon = icon if os.path.exists(icon) else ""

    def ps_args(script, extra=""):
        return f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{os.path.join(ctx.scripts, script)}" {extra}'.strip()

    menu = os.path.join(s.special_folder("Programs"), name)
    items = [
        (os.path.join(s.special_folder("Desktop"), f"{name}.lnk"), ps_args("start-orion.ps1", "-Open"), t("Spustí a otevře", "Starts and opens") + f" {name}"),
        (os.path.join(menu, f"{name}.lnk"), ps_args("start-orion.ps1", "-Open"), ""),
        (os.path.join(menu, t(f"Zastavit {name}", f"Stop {name}") + ".lnk"), ps_args("stop-orion.ps1"), ""),
        (os.path.join(menu, t(f"Aktualizovat {name}", f"Update {name}") + ".lnk"),
         f'-NoProfile -ExecutionPolicy Bypass -File "{os.path.join(ctx.scripts, "update-orion.ps1")}"', ""),
        (os.path.join(menu, t(f"Zkontrolovat {name}", f"Check {name}") + ".lnk"),
         f'-NoProfile -ExecutionPolicy Bypass -File "{os.path.join(ctx.scripts, "check-orion.ps1")}"', ""),
        (os.path.join(menu, t("Přihlásit účty", "Sign in to accounts") + ".lnk"),
         f'-NoProfile -ExecutionPolicy Bypass -File "{os.path.join(ctx.scripts, "signin-orion.ps1")}"', ""),
    ]
    for path, arguments, description in items:
        s.shortcut(path, ps, arguments, ctx.root, icon, description)
    hub = os.path.join(ctx.hub, "hub.py")
    if os.path.exists(hub) or s.dry_run:
        for path in [os.path.join(menu, f"{name} Hub.lnk"), os.path.join(s.special_folder("Desktop"), f"{name} Hub.lnk")]:
            s.shortcut(path, ctx.pythonw, f'"{hub}" --config "{ctx.config}"', ctx.root, icon, t("Nastavení", "Settings") + f" {name}")
    startup = os.path.join(s.special_folder("Startup"), f"{name}.lnk")
    admin = plan["autostart"] and plan.get("admin") and set_admin_autostart(ctx, True)
    if plan["autostart"] and not admin:
        s.shortcut(startup, ps, ps_args("start-orion.ps1"), ctx.root, icon, f"{name} autostart", minimized=True)
    elif os.path.exists(startup) and not s.dry_run:
        os.remove(startup)  # the administrator task starts ORION instead; two starters would race
    if not plan.get("admin") and admin_task_exists(ctx):
        set_admin_autostart(ctx, False)
    ctx.ui.ok(t("Zástupci na ploše a v nabídce Start", "Shortcuts on the desktop and in the Start menu"))


ADMIN_TASK = "ORION (spravce)"  # the same task hugginggpt/server/start_as_admin.ps1 makes


def admin_task_exists(ctx):
    if ctx.sys.dry_run:
        return False
    return ctx.sys.run(["schtasks", "/Query", "/TN", ADMIN_TASK], check=False).returncode == 0


def set_admin_autostart(ctx, on):
    """Sets up (or removes) the Task Scheduler task that starts ORION as administrator at sign-in.
    The script asks for administrator once (UAC). Returns True when the task is there (on) or gone (off)."""
    s, ui = ctx.sys, ctx.ui
    script = os.path.join(ctx.scripts, "admin-autostart-orion.ps1")
    if on:
        ui.info(t("  Windows se zeptá na oprávnění správce (jednou), aby se ORION spouštěl jako správce.",
                  "  Windows asks for administrator rights (once) so ORION starts as administrator."))
    s.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-TaskName", ADMIN_TASK]
          + ([] if on else ["-Remove"]), check=False, timeout=600)
    if s.dry_run:
        return True
    there = admin_task_exists(ctx)
    if on and not there:
        ctx.problems.append(t("Spouštění jako správce se nenastavilo (oprávnění nepovoleno); ORION se spouští normálně. "
                              "Zapneš ho v ORION Hubu nebo installer\\scripts\\admin-autostart-orion.ps1.",
                              "Starting as administrator was not set up (rights not granted); ORION starts normally. "
                              "Turn it on in ORION Hub or with installer\\scripts\\admin-autostart-orion.ps1."))
    elif on:
        ui.ok(t(f"Po přihlášení se ORION spustí jako správce (úloha „{ADMIN_TASK}“ v Plánovači úloh)",
                f"ORION starts as administrator at sign-in (task \"{ADMIN_TASK}\" in Task Scheduler)"))
    return there == on


def step_iphone(ctx, plan):
    """Tailscale Funnel + the remote connector (hugginggpt/remote), like start_remote.ps1 does."""
    s, ui = ctx.sys, ctx.ui
    if not have(ctx, "tailscale") and not s.dry_run:
        ctx.problems.append(t("Tailscale chybí, ovládání z iPhonu se nenastavilo.", "Tailscale is missing; iPhone control was not set up."))
        return
    ui.info(t("  Přihlas se do Tailscale v prohlížeči (stejný účet pak použij v aplikaci Tailscale na iPhonu).",
              "  Sign in to Tailscale in the browser (use the same account in the Tailscale app on the iPhone)."))
    s.run(["tailscale", "up"], check=False, interactive=True, timeout=900)
    status = s.run(["tailscale", "status", "--json"], check=False)
    dns = ""
    try:
        dns = json.loads(status.stdout or "{}").get("Self", {}).get("DNSName", "").rstrip(".")
    except ValueError:
        pass
    example = os.path.join(ctx.remote, "config.example.yaml")
    target = os.path.join(ctx.remote, "config.yaml")
    if os.path.exists(example) and not os.path.exists(target) and not s.dry_run:
        text = open(example, encoding="utf-8").read()
        if dns:
            text = text.replace("https://REPLACE-ME.ts.net", f"https://{dns}")
        text = text.replace("../server/configs/config.pc.yaml", "../server/configs/config.user.yaml")
        text = re.sub(r"(?m)^language: \w+", f"language: {plan['language']}", text)
        with open(target, "w", encoding="utf-8") as f:
            f.write(text)
    if not os.path.exists(os.path.join(ctx.remote, "data", "oauth_state.json")):
        ui.info(t("  Zvol heslo pro přístup z iPhonu:", "  Choose the password for access from the iPhone:"))
        ctx.vpy(os.path.join(ctx.remote, "jarvis_mcp.py"), "--set-password", check=False, interactive=True, cwd=ctx.remote)
    if dns:
        s.run(["tailscale", "funnel", "--bg", "localhost:8010"], check=False, interactive=True)
        ui.ok(t(f"iPhone: https://{dns}/app/ (návod: hugginggpt/remote/README.cs.md)", f"iPhone: https://{dns}/app/ (guide: hugginggpt/remote/README.en.md)"))
    else:
        ctx.problems.append(t("Tailscale nemá adresu (nepřihlášeno?): spusť později Přihlášení.", "Tailscale has no address (not signed in?): run the sign-ins later."))


def claude_works(ctx):
    if ctx.sys.dry_run:
        return True
    r = ctx.sys.run(["claude", "-p", "Reply with just the word OK."], check=False, timeout=180)
    return r.returncode == 0 and "ok" in (r.stdout or "").lower()


def step_signin(ctx, plan):
    s, ui = ctx.sys, ctx.ui
    if ctx.args.skip_signin or ui.assume_yes:
        ui.info(t("  Přihlášení přeskočeno (spustíš ho později z nabídky Start nebo v Hubu).",
                  "  Sign-ins skipped (run them later from the Start menu or in the Hub)."))
        return
    # Claude
    if plan["claude"] == "api":
        key = ui.secret(t("Vlož Claude API klíč (sk-ant-..., Enter = přeskočit)", "Paste the Claude API key (sk-ant-..., Enter = skip)"))
        if key:
            s.set_user_env("ANTHROPIC_API_KEY", key)
    elif plan["install_claude_code"] and have(ctx, "claude"):
        if claude_works(ctx):
            ui.ok(t("Claude je přihlášený", "Claude is signed in"))
        elif ui.yes_no(t("Přihlásit Claude teď? (otevře se prohlížeč)", "Sign in to Claude now? (a browser opens)"), True):
            r = s.run(["claude", "auth", "login"], check=False, interactive=True, timeout=1800)
            if r.returncode != 0:
                ui.info(t("  Otevřu Claude: přihlas se a pak napiš /exit.", "  Opening Claude: sign in, then type /exit."))
                s.run(["claude"], check=False, interactive=True, cwd=ctx.server)
            ui.ok("Claude") if claude_works(ctx) else ctx.problems.append(t("Claude zatím neodpovídá (přihlášení?).", "Claude does not answer yet (signed in?)."))
    # ChatGPT
    if plan["install_codex"] and have(ctx, "codex"):
        status = s.run(["codex", "login", "status"], check=False)
        if status.returncode == 0 and "not logged" not in ((status.stdout or "") + (status.stderr or "")).lower():
            ui.ok(t("ChatGPT (Codex) je přihlášený", "ChatGPT (Codex) is signed in"))
        elif plan["chatgpt"] == "api":
            key = ui.secret(t("Vlož OpenAI API klíč (Enter = přeskočit)", "Paste the OpenAI API key (Enter = skip)"))
            if key:
                s.run(["codex", "login", "--with-api-key"], check=False, input_text=key)
        elif ui.yes_no(t("Přihlásit ChatGPT teď? (otevře se prohlížeč)", "Sign in to ChatGPT now? (a browser opens)"), True):
            s.run(["codex", "login"], check=False, interactive=True, timeout=1800)
    # iCloud, phone notifications, other apps
    if ui.yes_no(t("Propojit iCloud (kalendář, kontakty)? Potřebuješ heslo pro aplikace z appleid.apple.com.",
                   "Connect iCloud (calendar, contacts)? You need an app-specific password from appleid.apple.com."), False):
        r = ctx.jarvis_script("apps_setup.py", "login", "icloud")
        if r.returncode == 0:
            ctx.vpy("-m", "orion_setup.configgen", "--base", ctx.base_config, "--out", ctx.config,
                    "--set", "apps.icloud.enabled=true")
    if ui.yes_no(t("Posílat upozornění na telefon (aplikace ntfy, zdarma)?", "Send notifications to the phone (ntfy app, free)?"), False):
        ctx.jarvis_script("modes_setup.py", "phone")
    if os.path.exists(os.path.join(ctx.server, "comms_setup.py")) and ui.yes_no(
            t("Psát si s asistentem přes Telegram (vlastní bot, zdarma)?", "Chat with the assistant on Telegram (your own bot, free)?"), False):
        ctx.jarvis_script("comms_setup.py", "telegram")
        if plan.get("iphone") and ui.yes_no(t("Nastavit i hlasové volání v Safari na iPhonu (přes Tailscale)?",
                                              "Also set up voice calls in Safari on the iPhone (through Tailscale)?"), True):
            ctx.jarvis_script("comms_setup.py", "call")
    ui.info(t("  Google, Microsoft 365 a Spotify potřebují vlastní klíče aplikace: nastavíš je v Hubu nebo podle hugginggpt/APPS_NAVOD.md.",
              "  Google, Microsoft 365 and Spotify need your own app keys: set them up in the Hub or with hugginggpt/APPS_GUIDE.md."))
    for service, label in [("google", "Google"), ("microsoft", "Microsoft 365 / Outlook"), ("spotify", "Spotify")]:
        if ui.yes_no(t(f"Máš klíče připravené a chceš přihlásit {label} teď?", f"Keys ready and sign in to {label} now?"), False):
            ctx.jarvis_script("apps_setup.py", "login", service)


def hub_lora_task(hub_dir):
    """The name of the learning task, as ORION Hub manages it (hub/lora_schedule.py TASK)."""
    try:
        found = re.search(r'(?m)^TASK = "([^"]+)"', open(os.path.join(hub_dir, "lora_schedule.py"), encoding="utf-8").read())
        return found.group(1) if found else LORA_TASK
    except OSError:
        return LORA_TASK


LORA_TASK = "Jarvis LoRA"  # fallback; the Hub's own name wins (hub_lora_task)


def step_finetune(ctx, plan):
    """Learning (on by default where the GPU allows): an environment with Unsloth (its own PyTorch) and
    the weekly learning task ("Jarvis LoRA", named by the Hub), which trains only with enough new examples and never in game mode."""
    s, ui = ctx.sys, ctx.ui
    venv = os.path.join(ctx.root, ".venv-finetune")
    python = os.path.join(venv, "Scripts", "python.exe") if IS_WINDOWS else os.path.join(venv, "bin", "python")
    if not os.path.exists(python) or s.dry_run:
        s.run([ctx.uv(), "venv", "--python", "3.11", "--seed", venv], timeout=1800)
    ui.info(t("  Unsloth a PyTorch pro učení (asi 6 GB)...", "  Unsloth and PyTorch for training (about 6 GB)..."))
    packages, index = TORCH["cu128"]
    s.run([ctx.uv(), "pip", "install", "--python", python, "--index-url", index] + packages, timeout=7200)
    extra = ["unsloth", "pyyaml", "ruamel.yaml>=0.18"] + (["triton-windows"] if IS_WINDOWS or s.dry_run else [])
    s.run([ctx.uv(), "pip", "install", "--python", python] + extra + packages, timeout=7200,
          env={"UV_HTTP_TIMEOUT": "300", "UV_LINK_MODE": "copy"})
    ctx.vpy("-m", "orion_setup.configgen", "--base", ctx.base_config, "--out", ctx.config, "--set",
            'routing.learning.lora.schedule="weekly"', "routing.learning.lora.weekday=6", 'routing.learning.lora.time="03:00"')
    runner = os.path.join(ctx.hub, "lora_scheduled.py")
    if os.path.exists(runner) or s.dry_run:
        # Unsloth's environment runs the Hub's runner, so the training itself uses it too (sys.executable)
        s.run(["schtasks", "/Create", "/F", "/TN", hub_lora_task(ctx.hub), "/SC", "WEEKLY", "/D", "SUN", "/ST", "03:00",
               "/TR", f'"{python}" "{runner}" --config "{ctx.config}"'], check=False)
        ui.ok(t("Učení lokálního modelu: každou neděli ve 3:00, jen když je dost nových příkladů (log: logs/lora.log).",
                "Local model learning: every Sunday at 03:00, only with enough new examples (log: logs/lora.log)."))
    else:
        ctx.problems.append(t("Chybí hugginggpt/hub/lora_scheduled.py, učení se nenaplánovalo.", "hugginggpt/hub/lora_scheduled.py is missing; learning was not scheduled."))


def step_check(ctx, plan=None):
    """Tests the install and writes a report. Returns the number of failed checks."""
    s, ui = ctx.sys, ctx.ui
    plan = plan or ctx.state.get("plan") or {}
    results = []

    def check(name, fn):
        try:
            detail = fn()
            ok = detail is not False
            results.append((name, ok, "" if detail in (True, None) else str(detail)))
        except Exception as e:
            results.append((name, False, str(e).splitlines()[0][:300]))
        name_, ok, detail = results[-1]
        (ui.ok if ok else ui.warn)(f"{name_}" + (f": {detail}" if detail else ""))

    def py(code):
        r = s.run([ctx.python, "-c", code], check=False, cwd=ctx.server, env={"PYTHONUTF8": "1"})
        if r.returncode != 0:
            raise CommandError((r.stderr or r.stdout or "?").strip().splitlines()[-1])
        return (r.stdout or "").strip()

    check("Python 3.10 (.venv)", lambda: py("import sys; print(sys.version.split()[0])"))
    check("PyTorch", lambda: py("import torch; print(torch.__version__, 'CUDA' if torch.cuda.is_available() else 'CPU')"))
    check(t("Konfigurace", "Config"), lambda: py(f"import yaml; c = yaml.safe_load(open(r'{ctx.config}', encoding='utf-8')); print(c['assistant_name'], c.get('primary_provider'))"))
    def ollama():
        if not ollama_running(ctx):
            restart_ollama(ctx)
            if not ollama_running(ctx):
                raise CommandError(t("neběží (spusť Ollamu z nabídky Start)", "not running (start Ollama from the Start menu)"))
        return "http://127.0.0.1:11434"
    check("Ollama", ollama)

    def ollama_models():
        listed = s.run(["ollama", "list"], check=False).stdout or ""
        gone = [m for m in plan.get("ollama_models", []) if m not in listed and m + ":latest" not in listed]
        if gone and not s.dry_run:
            raise CommandError(t(f"chybí {', '.join(gone)} (ollama pull ...)", f"missing {', '.join(gone)} (ollama pull ...)"))
        return ", ".join(plan.get("ollama_models", []))
    check(t("Lokální modely", "Local models"), ollama_models)

    def local_answer():
        if s.dry_run:
            return True
        import urllib.request
        body = json.dumps({"model": plan.get("local_model"), "prompt": "Say OK.", "stream": False,
                           "options": {"num_predict": 20}}).encode()
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return (json.load(r).get("response") or "").strip()[:40] or False
    check(t("Lokální model odpovídá", "Local model answers"), local_answer)
    if plan.get("tier", "none") != "none":
        def models():
            args = ["-m", "orion_setup.models", "--server", ctx.server, "--tier", plan["tier"], "--fast", plan["fast_dir"], "--check"]
            if plan.get("slow_dir"):
                args += ["--slow", plan["slow_dir"]]
            r = ctx.vpy(*args, check=False)
            lines = (r.stdout or "").strip().splitlines()
            gone = json.loads(lines[-1]) if lines else []
            if gone:
                raise CommandError(t(f"chybí {len(gone)}: {', '.join(gone[:4])} (Aktualizovat je dostáhne)",
                                     f"{len(gone)} missing: {', '.join(gone[:4])} (Update fetches them)"))
            return t("vše staženo", "all downloaded")
        check(t("Expertní modely", "Expert models"), models)
    if plan.get("install_claude_code"):
        def claude():
            if not claude_works(ctx):
                raise CommandError(t("neodpovídá: přihlas se (nabídka Start > Přihlásit)", "no answer: sign in (Start menu > Sign in)"))
        check("Claude", claude)
    if plan.get("install_codex"):
        def codex():
            r = s.run(["codex", "login", "status"], check=False)
            if r.returncode != 0 or "not logged" in ((r.stdout or "") + (r.stderr or "")).lower():
                raise CommandError(t("nepřihlášený (codex login)", "not signed in (codex login)"))
        check("ChatGPT (Codex)", codex)

    def tests():
        r = s.run([ctx.python, "-m", "pytest", "-q", "-x", "tests"], check=False, cwd=ctx.server, timeout=900, env={"PYTHONUTF8": "1"})
        last = ((r.stdout or "").strip().splitlines() or [""])[-1]
        return last if r.returncode == 0 else False
    check(t("Testy ORIONa", "ORION tests"), tests)
    if IS_WINDOWS or s.dry_run:
        def selftest(script, *extra):
            r = s.run([ctx.python, script, *extra], check=False, cwd=ctx.server, timeout=300, env={"PYTHONUTF8": "1"})
            return ((r.stdout or "").strip().splitlines() or ["OK"])[-1][:120] if r.returncode == 0 else False
        if os.path.exists(os.path.join(ctx.server, "pc_selftest.py")) or s.dry_run:
            check(t("Ovládání PC (samotest)", "PC control (self-test)"), lambda: selftest("pc_selftest.py"))
        check(t("Propojené aplikace", "Connected apps"),
              lambda: selftest("apps_setup.py", "--config", ctx.config, "check") or t("zatím nic nepropojeno", "nothing connected yet"))
        if os.path.exists(os.path.join(ctx.server, "modes_setup.py")) or s.dry_run:
            check(t("Režimy", "Modes"), lambda: selftest("modes_setup.py", "--config", ctx.config, "status"))
    failed = [r for r in results if not r[1]]
    report = os.path.join(ctx.server, "logs", "install-check.txt")
    if not s.dry_run:
        os.makedirs(os.path.dirname(report), exist_ok=True)
        with open(report, "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M") + "\n")
            for name, ok, detail in results:
                f.write(f"{'OK   ' if ok else 'CHYBA'} {name}" + (f": {detail}" if detail else "") + "\n")
    ui.info(t(f"\nKontrola: {len(results) - len(failed)} v pořádku, {len(failed)} k vyřešení. Zpráva: {report}",
              f"\nCheck: {len(results) - len(failed)} OK, {len(failed)} to fix. Report: {report}"))
    return len(failed)


def step_finish(ctx, plan):
    s = ctx.sys
    ps = "powershell"
    s.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ctx.scripts, "start-orion.ps1"),
           "-Open"], check=False, timeout=900)
    hub = os.path.join(ctx.hub, "hub.py")
    if os.path.exists(hub):
        s.start_detached([ctx.pythonw, hub, "--config", ctx.config, "--first-run"], cwd=ctx.root)


# ---------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------

def get_hw(ctx):
    if ctx.args.fake_hw:
        with open(ctx.args.fake_hw, encoding="utf-8") as f:
            return json.load(f)
    return hardware.detect()


def run_steps(ctx, steps):
    total = len(steps)
    for i, (key, title, fn, always) in enumerate(steps, 1):
        if ctx.done(key) and not always and not ctx.args.redo:
            ctx.ui.step(i, total, title + t(" – hotovo dříve, přeskakuji", " - done before, skipping"))
            continue
        ctx.ui.step(i, total, title)
        fn()
        ctx.mark(key)


def cmd_install(ctx):
    ui = ctx.ui
    name = ctx.state.get("plan", {}).get("name") or ctx.args.name or "ORION"
    ui.title(t(f"Instalace asistenta {name}", f"Installing the assistant {name}"))
    hw = get_hw(ctx)
    ui.info(t("Tvůj počítač:", "Your PC:"))
    for line in hardware.describe(hw, t):
        ui.info("  " + line)
    if not ctx.args.bundle:
        auto = os.path.join(os.path.dirname(ctx.root), "ORIONBundle")
        ctx.args.bundle = auto if bundle_mod.is_bundle(auto) else None
    if ctx.args.bundle:
        ui.info(t(f"Offline balíček: {ctx.args.bundle} (modely se zkopírují místo stahování)",
                  f"Offline bundle: {ctx.args.bundle} (models are copied instead of downloaded)"))
    answers = ask_answers(ctx, hw)
    plan = plan_mod.build(hw, answers, plan_mod.load_tiers(ctx.server))
    ctx.state.update(answers=answers, plan=plan, hardware=hw)
    ctx.save()
    ui.info("\n" + t("Plán instalace:", "Install plan:"))
    for line in plan_mod.summary(plan, t):
        ui.info("  " + line)
    if not ui.yes_no(t("\nSpustit instalaci?", "\nStart the install?"), True):
        return 1
    steps = [
        ("tools", t("Programy: Ollama, Node.js, FFmpeg, Claude Code / Codex / Tailscale podle volby",
                    "Programs: Ollama, Node.js, FFmpeg, Claude Code / Codex / Tailscale as chosen"), lambda: step_tools(ctx, plan), False),
        ("python", t("Prostředí Python a knihovny", "Python environment and libraries"), lambda: step_python(ctx, plan, hw), False),
        ("config", t("Nastavení podle tvého PC a předplatného", "Settings for your PC and plans"), lambda: step_config(ctx, plan), True),
        ("ollama", t("Ollama a lokální model", "Ollama and the local model"), lambda: step_ollama(ctx, plan), False),
        ("models", t("Expertní modely", "Expert models"), lambda: step_models(ctx, plan), False),
        ("web", t("Webové okno", "Web window"), lambda: step_web(ctx, plan), False),
        ("shortcuts", t("Zástupci a automatické spuštění", "Shortcuts and autostart"), lambda: step_shortcuts(ctx, plan), True),
    ]
    if plan.get("finetune"):
        steps.append(("finetune", t("Učení lokálního modelu", "Local model learning"), lambda: step_finetune(ctx, plan), False))
    if plan["iphone"]:
        steps.append(("iphone", t("Ovládání z iPhonu (Tailscale)", "iPhone control (Tailscale)"), lambda: step_iphone(ctx, plan), False))
    steps += [
        ("signin", t("Přihlášení k účtům", "Sign-ins"), lambda: step_signin(ctx, plan), False),
        ("check", t("Kontrola, že vše funguje", "Checking that everything works"), lambda: step_check(ctx, plan), True),
    ]
    run_steps(ctx, steps)
    if ctx.problems:
        ui.info("\n" + t("K dořešení:", "Still to do:"))
        for p in ctx.problems:
            ui.warn(p)
    ui.title(t(f"{plan['name']} je nainstalovaný", f"{plan['name']} is installed"))
    ui.info(t(f"Spustíš ho ikonou „{plan['name']}“ na ploše. Nastavení je v „{plan['name']} Hub“, aktualizace v nabídce Start.",
              f"Start it with the “{plan['name']}” icon on the desktop. Settings are in “{plan['name']} Hub”, updates in the Start menu."))
    if not ctx.args.no_start:
        step_finish(ctx, plan)
    return 0


def cmd_update(ctx):
    s, ui = ctx.sys, ctx.ui
    plan = ctx.state.get("plan")
    if not plan:
        ui.warn(t("ORION tu není nainstalovaný: spouštím instalaci.", "ORION is not installed here: starting the install."))
        return cmd_install(ctx)
    hw = ctx.state.get("hardware") or get_hw(ctx)
    ui.title(t(f"Aktualizace: {plan['name']}", f"Updating {plan['name']}"))
    s.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ctx.scripts, "stop-orion.ps1")], check=False)
    before = s.run(["git", "-C", ctx.root, "rev-parse", "HEAD"], check=False).stdout
    if s.run(["git", "-C", ctx.root, "status", "--porcelain", "--untracked-files=no"], check=False).stdout:
        s.run(["git", "-C", ctx.root, "stash", "push", "-m", "orion-update"], check=False)
        ui.warn(t("Tvoje úpravy kódu jsem odložil (git stash).", "Your code changes were set aside (git stash)."))
    s.run(["git", "-C", ctx.root, "pull", "--ff-only"], timeout=1800)
    after = s.run(["git", "-C", ctx.root, "rev-parse", "HEAD"], check=False).stdout
    changed = s.run(["git", "-C", ctx.root, "diff", "--name-only", f"{(before or '').strip()}..{(after or '').strip()}"],
                    check=False).stdout or "" if before != after else ""
    ui.ok(t("Kód je aktuální", "Code is up to date"))
    if "requirements" in changed or ctx.args.redo or s.dry_run:
        step_python(ctx, plan, hw)
    # new config keys from config.pc.yaml; the user's values stay
    ctx.vpy("-m", "orion_setup.configgen", "--base", ctx.base_config, "--out", ctx.config)
    new_plan = plan_mod.build(hw, ctx.state["answers"], plan_mod.load_tiers(ctx.server))
    plan["ollama_models"] = new_plan["ollama_models"]
    plan["local_model"], plan["vision_model"] = new_plan["local_model"], new_plan["vision_model"]
    ctx.state["plan"] = plan
    ctx.save()
    for model in plan["ollama_models"]:
        s.run(["ollama", "pull", model], check=False, interactive=True, timeout=7200)
    step_models(ctx, plan)
    if "hugginggpt/web" in changed or s.dry_run:
        try:
            step_web(ctx, plan)
        except CommandError as e:
            ui.warn(str(e).splitlines()[0])
    if have(ctx, "claude") and not s.dry_run:
        s.run(["claude", "update"], check=False, timeout=600)
    write_launch(ctx, plan)
    failed = step_check(ctx, plan)
    s.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ctx.scripts, "start-orion.ps1")],
          check=False, timeout=900)
    return 0 if not failed else 3


def cmd_check(ctx):
    return 0 if step_check(ctx) == 0 else 3


def cmd_signin(ctx):
    plan = ctx.state.get("plan")
    if not plan:
        ctx.ui.warn(t("Nejdřív spusť instalaci.", "Run the install first."))
        return 1
    step_signin(ctx, plan)
    if plan.get("iphone"):
        step_iphone(ctx, plan)
    return 0


def cmd_uninstall(ctx):
    """Removes shortcuts, autostart and the learning task; the folder and models only if asked."""
    s, ui = ctx.sys, ctx.ui
    plan = ctx.state.get("plan") or {}
    name = plan.get("name") or "ORION"
    ui.title(t(f"Odinstalace: {name}", f"Uninstalling {name}"))
    if not ui.yes_no(t("Opravdu odinstalovat?", "Really uninstall?"), False):
        return 1
    s.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ctx.scripts, "stop-orion.ps1")], check=False)
    s.run(["schtasks", "/Delete", "/F", "/TN", hub_lora_task(ctx.hub)], check=False)
    if admin_task_exists(ctx) or s.dry_run:
        set_admin_autostart(ctx, False)
    for path in [os.path.join(s.special_folder("Desktop"), f"{name}.lnk"), os.path.join(s.special_folder("Desktop"), f"{name} Hub.lnk"),
                 os.path.join(s.special_folder("Startup"), f"{name}.lnk")]:
        if os.path.exists(path) and not s.dry_run:
            os.remove(path)
    menu = os.path.join(s.special_folder("Programs"), name)
    if os.path.isdir(menu) and not s.dry_run:
        shutil.rmtree(menu, ignore_errors=True)
    ui.ok(t("Zástupci, autostart a naplánované učení odstraněny", "Shortcuts, autostart and scheduled learning removed"))
    dirs = [d for d in plan.get("models_dirs", []) if os.path.isdir(d)]
    if dirs and ui.yes_no(t(f"Smazat i expertní modely ({', '.join(dirs)})?", f"Also delete the expert models ({', '.join(dirs)})?"), False):
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True) if not s.dry_run else None
    ui.info(t(f"Ollama, Claude Code a další programy zůstaly; odinstaluješ je v Nastavení > Aplikace. Složku {ctx.root} "
              "(nastavení, paměť, přihlášení) smaž ručně, až ji nebudeš potřebovat.",
              f"Ollama, Claude Code and the other programs stay; remove them in Settings > Apps. Delete the folder {ctx.root} "
              "(settings, memory, sign-ins) yourself when you no longer need it."))
    return 0


def cmd_bundle(ctx):
    """Offline bundle for a USB drive from this installed PC. Personal data is never copied."""
    s, ui = ctx.sys, ctx.ui
    plan = ctx.state.get("plan") or {}
    out = os.path.abspath(ctx.args.out)
    ui.title(t(f"Offline balíček do {out}", f"Offline bundle into {out}"))
    os.makedirs(out, exist_ok=True)
    branch = s.run(["git", "-C", ctx.root, "rev-parse", "--abbrev-ref", "HEAD"], check=False).stdout.strip() or "main"
    commit = s.run(["git", "-C", ctx.root, "rev-parse", "HEAD"], check=False).stdout.strip()
    s.run(["git", "-C", ctx.root, "bundle", "create", os.path.join(out, "repo.bundle"), branch], timeout=1800)
    ui.ok(t("Kód (bez osobních dat)", "Code (no personal data)"))
    shutil.copy2(os.path.join(ctx.root, "installer", "install.ps1"), os.path.join(out, "install.ps1"))
    with open(os.path.join(out, t("Instalovat ORIONa.cmd", "Install ORION.cmd")), "w", encoding="ascii", newline="\r\n") as f:
        f.write(bundle_mod.LAUNCHER)
    exe = next((p for p in [os.path.join(ctx.root, "installer", "dist", "ORIONSetup.exe"),
                            os.path.join(ctx.root, "installer", "ORIONSetup.exe")] if os.path.exists(p)), None)
    if exe:
        shutil.copy2(exe, os.path.join(out, "ORIONSetup.exe"))
    # expert models from every model folder
    from .models import copy_tree
    for d in plan.get("models_dirs", []):
        if os.path.isdir(d):
            ui.info(t(f"  Kopíruji modely z {d}...", f"  Copying models from {d}..."))
            copy_tree(d, os.path.join(out, "models"))
    hf_hub = os.path.join(os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface"), "hub")
    for repo in ["JorisCos/DCCRNet_Libri1Mix_enhsingle_16k", "espnet/kan-bayashi_ljspeech_vits"]:
        folder = os.path.join(hf_hub, "models--" + repo.replace("/", "--"))
        if os.path.isdir(folder):
            copy_tree(folder, os.path.join(out, "hf-cache", "hub", os.path.basename(folder)))
    # every local LLM this PC has, so a friend's PC with another GPU finds its size too
    copied = []
    listed = [line.split()[0] for line in (s.run(["ollama", "list"], check=False).stdout or "").splitlines()[1:] if line.split()]
    tiers = plan_mod.load_tiers(ctx.server)
    public = [m for table in ["LOCAL_MODELS", "LOCAL_MODELS_CPU", "VISION_MODELS"]
              for _, m in getattr(tiers, table, getattr(plan_mod, table))]
    for model in bundle_mod.shareable_models(listed, public):
        if bundle_mod.copy_ollama_model(model, bundle_mod.ollama_models_dir(), os.path.join(out, "ollama")):
            copied.append(model)
    skipped = [m for m in listed if m not in copied]
    if skipped:
        ui.info(t(f"  Nepřibaleno (soukromé nebo cizí modely): {', '.join(skipped)}", f"  Not bundled (private or other models): {', '.join(skipped)}"))
    ui.ok(t(f"Lokální modely: {', '.join(copied) or 'žádné'}", f"Local models: {', '.join(copied) or 'none'}"))
    if ctx.args.wheels:
        ui.info(t("  Python balíčky (wheels)...", "  Python packages (wheels)..."))
        s.run([ctx.uv(), "pip", "install", "--python", ctx.python, "pip"], check=False)
        s.run([ctx.python, "-m", "pip", "wheel", "-r", os.path.join(ctx.server, "requirements.txt"), "-w",
               os.path.join(out, "wheels")], check=False, timeout=7200, cwd=ctx.server)
    bundle_mod.write_info(out, branch=branch, commit=commit, ollama_models=copied, tier=plan.get("tier"),
                          wheels=bool(ctx.args.wheels))
    ui.title(t("Hotovo. Na druhém PC spusť z flashky „Instalovat ORIONa.cmd“ nebo ORIONSetup.exe.",
               "Done. On the other PC run “Install ORION.cmd” or ORIONSetup.exe from the USB drive."))
    return 0


def parse_args(argv):
    p = argparse.ArgumentParser(prog="orion_setup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", default="install", choices=["install", "update", "check", "signin", "bundle", "plan", "uninstall"])
    p.add_argument("--root", default=os.path.dirname(INSTALLER_DIR), help="the ORION repository (default: next to installer/)")
    p.add_argument("--lang", choices=["cs", "en"])
    p.add_argument("--yes", action="store_true", help="unattended: take every default")
    p.add_argument("--dry-run", action="store_true", help="only print what would run")
    p.add_argument("--fake-hw", help="hardware JSON instead of detection (tests)")
    p.add_argument("--bundle", help="offline bundle folder (USB drive)")
    p.add_argument("--name")
    p.add_argument("--claude", choices=plan_mod.CLAUDE_CHOICES)
    p.add_argument("--chatgpt", choices=plan_mod.CHATGPT_CHOICES)
    p.add_argument("--tier", choices=["full", "standard", "minimal", "none"])
    p.add_argument("--fast-drive")
    p.add_argument("--slow-drive")
    p.add_argument("--iphone", dest="iphone", action="store_true", default=None)
    p.add_argument("--no-iphone", dest="iphone", action="store_false")
    p.add_argument("--no-autostart", action="store_true")
    p.add_argument("--no-admin", action="store_true", help="do not start ORION as administrator (full PC control stays limited)")
    p.add_argument("--finetune", dest="finetune", action="store_true", default=None, help="local model learning (LoRA) while idle; on by default where the GPU allows")
    p.add_argument("--no-finetune", dest="finetune", action="store_false")
    p.add_argument("--skip-signin", action="store_true")
    p.add_argument("--no-start", action="store_true", help="do not start ORION and the Hub at the end")
    p.add_argument("--reconfigure", action="store_true", help="ask the questions again")
    p.add_argument("--redo", action="store_true", help="run every step again")
    p.add_argument("--out", help="bundle: target folder")
    p.add_argument("--wheels", action="store_true", help="bundle: also Python packages")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = os.path.abspath(args.root)
    state = read_json(os.path.join(root, "hugginggpt", "server", "data", "installer", "state.json"), {}) or {}
    set_lang(args.lang or (state.get("answers") or {}).get("language") or os.environ.get("ORION_LANG") or "cs")
    log = setup_logging(None if args.dry_run else os.path.join(root, "hugginggpt", "server", "logs", "install.log"), args.verbose)
    ctx = Context(root, args, log)
    if args.command == "plan":  # print the plan for this PC (no changes)
        hw = get_hw(ctx)
        plan = plan_mod.build(hw, {"claude": args.claude or "none", "chatgpt": args.chatgpt or "none",
                                   "tier": args.tier or "auto", "name": args.name}, plan_mod.load_tiers(ctx.server))
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    if args.command == "bundle" and not args.out:
        print(t("Zadej cíl: --out E:\\ORIONBundle", "Give a target: --out E:\\ORIONBundle"))
        return 2
    try:
        return {"install": cmd_install, "update": cmd_update, "check": cmd_check, "signin": cmd_signin,
                "bundle": cmd_bundle, "uninstall": cmd_uninstall}[args.command](ctx)
    except KeyboardInterrupt:
        ctx.ui.warn(t("Přerušeno. Spusť instalaci znovu a naváže tam, kde skončila.", "Interrupted. Run the install again to continue where it stopped."))
        return 130
    except CommandError as e:
        ctx.ui.warn(t("Instalace se zastavila: ", "The install stopped: ") + str(e))
        ctx.ui.info(t("Opakuj stejný příkaz, hotové kroky se přeskočí. Podrobnosti: hugginggpt/server/logs/install.log",
                      "Run the same command again; finished steps are skipped. Details: hugginggpt/server/logs/install.log"))
        return 1
