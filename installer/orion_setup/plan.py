"""Decisions from the hardware and the user's answers: which models, where they go, what to install.

Pure functions (no system calls), so they are tested on any OS.
"""
import os

# Local LLMs: the same tables as hugginggpt/server/tiers.py (local.model: auto); tiers.py wins when present.
LOCAL_MODELS = [(20, "qwen3:32b"), (12, "qwen3:14b"), (7, "qwen3:8b"), (5, "qwen3:4b"), (0, "qwen3:1.7b")]
LOCAL_MODELS_CPU = [(32, "qwen3:8b"), (16, "qwen3:4b"), (0, "qwen3:1.7b")]
VISION_MODELS = [(12, "qwen2.5vl:7b"), (7, "gemma3:4b"), (0, "gemma3:4b")]

# Download sizes in GB (Ollama Q4 models; expert model tiers as fetched by models/download.py).
OLLAMA_SIZES = {"qwen3:32b": 20.2, "qwen3:14b": 9.3, "qwen3:8b": 5.2, "qwen3:4b": 2.6, "qwen3:1.7b": 1.4,
                "gemma3:4b": 3.3, "qwen2.5vl:7b": 6.0}
TIER_SIZES = {"none": 0, "minimal": 9, "standard": 15, "full": 30}
PYTHON_ENV_GB = 12  # .venv with PyTorch (CUDA) and the 2023 model libraries, plus pip cache

CLAUDE_CHOICES = ["none", "free", "pro", "max5", "max20", "api"]
CHATGPT_CHOICES = ["none", "free", "go", "plus", "pro", "api"]
CLAUDE_USABLE = {"pro", "max5", "max20", "api"}  # Claude Free has no Claude Code
CHATGPT_CLI = {"free", "go", "plus", "pro", "api"}  # Free/Go are tried; ORION sets ChatGPT aside if the plan cannot use Codex


def pick(table, value):
    for minimum, model in table:
        if value >= minimum:
            return model
    return table[-1][1]


def load_tiers(server_dir):
    """Use the server's own tables (tiers.py) so the installer pulls what ORION will ask for."""
    import importlib.util
    path = os.path.join(server_dir, "tiers.py")
    if not os.path.exists(path):
        return None
    spec = importlib.util.spec_from_file_location("orion_tiers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_models(hw, tiers=None):
    """(text model, vision model or None) that `local.model: auto` resolves to on this PC."""
    text_table = getattr(tiers, "LOCAL_MODELS", LOCAL_MODELS)
    cpu_table = getattr(tiers, "LOCAL_MODELS_CPU", LOCAL_MODELS_CPU)
    vision_table = getattr(tiers, "VISION_MODELS", VISION_MODELS)
    gpu = hw.get("gpu") or {}
    vram = gpu.get("vram_gb", 0) if hw.get("cuda") else 0
    ram = hw.get("ram_gb", 0)
    if vram >= 4:
        return pick(text_table, vram), pick(vision_table, vram)
    return pick(cpu_table, ram), ("gemma3:4b" if ram >= 16 else None)


def primary_provider(claude, chatgpt):
    c, g = claude in CLAUDE_USABLE, chatgpt in CHATGPT_CLI
    return "both" if c and g else "claude" if c else "chatgpt" if g else "local"


def expert_tier(hw, free_gb):
    """How many local expert models: by RAM (lazy loading keeps a few in memory) and disk space."""
    ram = hw.get("ram_gb", 0)
    if not hw.get("cuda"):
        tier = "minimal" if ram >= 12 else "none"  # without CUDA, image models are slow: the rest runs online
    elif ram >= 15:
        tier = "full"
    elif ram >= 11:
        tier = "standard"
    else:
        tier = "minimal"
    order = ["none", "minimal", "standard", "full"]
    while tier != "none" and TIER_SIZES[tier] + 5 > free_gb:
        tier = order[order.index(tier) - 1]
    return tier


def lazy_ram_gb(hw):
    """RAM for loaded expert models: about 3/8 of the RAM (6 GB on 16 GB), at least 2."""
    return max(2, min(24, round(hw.get("ram_gb", 8) * 3 / 8)))


def pick_drives(hw):
    """(fast drive, slow drive or None): the SSD with most room, and an HDD for what is used less."""
    disks = [d for d in hw.get("disks", []) if d.get("letter")]
    # an SSD with room for the models first (NVMe before SATA), then the one with most space
    ssds = sorted([d for d in disks if d["kind"] == "SSD"], key=lambda d: (d["free_gb"] < 40, not d.get("nvme"), -d["free_gb"]))
    hdds = sorted([d for d in disks if d["kind"] != "SSD"], key=lambda d: -d["free_gb"])
    fast = ssds[0] if ssds else (hdds[0] if hdds else None)
    slow = hdds[0] if hdds and ssds else None
    if fast and slow and slow["letter"] == fast["letter"]:
        slow = None
    return fast, slow


def install_dir_default(hw):
    """The code and the Python environment: the system drive if it has room, else the fast drive."""
    system = next((d for d in hw.get("disks", []) if d["letter"] == hw.get("system_drive", "C")), None)
    if system is None or system["free_gb"] >= PYTHON_ENV_GB + 8:
        return f"{hw.get('system_drive', 'C')}:\\ORION"
    roomy = max(hw.get("disks", []), key=lambda d: (d["kind"] == "SSD", d["free_gb"]), default=None)
    return f"{roomy['letter']}:\\ORION" if roomy else f"{hw.get('system_drive', 'C')}:\\ORION"


def build(hw, answers, tiers=None):
    """Everything the install does, from the hardware and the answers.

    answers: name, language, claude, chatgpt, iphone (bool), autostart (bool), tier ("auto" or a tier),
             fast_drive / slow_drive (letters, optional), install_dir (optional), hub (bool)
    """
    claude = answers.get("claude", "none")
    chatgpt = answers.get("chatgpt", "none")
    assert claude in CLAUDE_CHOICES and chatgpt in CHATGPT_CHOICES
    text_model, vision_model = local_models(hw, tiers)
    disks = {d["letter"]: d for d in hw.get("disks", [])}
    fast, slow = pick_drives(hw)
    if answers.get("fast_drive") in disks:
        fast = disks[answers["fast_drive"]]
    if answers.get("slow_drive") == "-":
        slow = None
    elif answers.get("slow_drive") in disks and answers["slow_drive"] != (fast or {}).get("letter"):
        slow = disks[answers["slow_drive"]]
    install_dir = answers.get("install_dir") or install_dir_default(hw)
    room = (fast["free_gb"] if fast else 0) + (slow["free_gb"] if slow else 0)
    tier = answers.get("tier") or "auto"
    if tier == "auto":
        tier = expert_tier(hw, room)
    fast_dir = f"{fast['letter']}:\\ORION\\models" if fast else os.path.join(install_dir, "models")
    slow_dir = f"{slow['letter']}:\\ORION\\models" if slow else None
    # Ollama's models on the fast drive; Windows' own default (user folder) if that is the system drive.
    system = hw.get("system_drive", "C")
    ollama_dir = None if not fast or fast["letter"] == system else f"{fast['letter']}:\\ORION\\ollama"
    ollama_models = [m for m in [text_model, vision_model] if m]
    needs_build_tools = True  # espnet/asteroid may compile; installed only if pip fails without them
    return {
        "name": answers.get("name") or "ORION",
        "language": answers.get("language", "cs"),
        "claude": claude, "chatgpt": chatgpt,
        "primary_provider": primary_provider(claude, chatgpt),
        "install_claude_code": claude in CLAUDE_USABLE,
        "install_codex": chatgpt in CHATGPT_CLI,
        "iphone": bool(answers.get("iphone")),
        "autostart": answers.get("autostart", True),
        # start as administrator at sign-in (Task Scheduler, highest privileges): on unless opted out
        "admin": bool(answers.get("autostart", True) and answers.get("admin", True)),
        "hub": answers.get("hub", True),
        "finetune": bool(answers.get("finetune")) and bool(hw.get("cuda")),
        "cuda": bool(hw.get("cuda")),
        "device": "cuda:0" if hw.get("cuda") else "cpu",
        "torch": "cu118" if hw.get("cuda") else "cpu",
        "local_model": text_model, "vision_model": vision_model, "ollama_models": ollama_models,
        "ollama_dir": ollama_dir,
        "tier": tier,
        "install_dir": install_dir,
        "fast_dir": fast_dir, "slow_dir": slow_dir,
        "models_dirs": [p for p in [fast_dir, slow_dir] if p],
        "lazy_ram_gb": lazy_ram_gb(hw),
        "needs_build_tools": needs_build_tools,
        "space_gb": {"models": TIER_SIZES[tier], "ollama": round(sum(OLLAMA_SIZES.get(m, 5) for m in ollama_models), 1),
                     "python": PYTHON_ENV_GB},
    }


def summary(plan, t):
    provider = {"both": t("Claude i ChatGPT (Claude vede)", "Claude and ChatGPT (Claude leads)"),
                "claude": "Claude", "chatgpt": "ChatGPT",
                "local": t("jen lokální model (bez předplatného)", "local model only (no subscription)")}[plan["primary_provider"]]
    tiers = {"none": t("žádné (vše online)", "none (all online)"), "minimal": t("základní (obrázky)", "minimal (images)"),
             "standard": t("střední", "standard"), "full": t("všechny", "all")}
    lines = [
        t("Jméno asistenta", "Assistant name") + f": {plan['name']}",
        t("Kdo řídí", "Who leads") + f": {provider}",
        t("Lokální model", "Local model") + f": {plan['local_model']}" + (f" + {plan['vision_model']}" if plan["vision_model"] else ""),
        t("Expertní modely", "Expert models") + f": {tiers[plan['tier']]} (~{plan['space_gb']['models']} GB)",
        t("Složka ORIONa", "ORION folder") + f": {plan['install_dir']}",
        t("Modely (rychlý disk)", "Models (fast drive)") + f": {plan['fast_dir']}",
    ]
    if plan["slow_dir"]:
        lines.append(t("Méně používané modely (HDD)", "Less used models (HDD)") + f": {plan['slow_dir']}")
    if plan["ollama_dir"]:
        lines.append(t("Modely Ollamy", "Ollama models") + f": {plan['ollama_dir']}")
    lines.append(t("Výpočty na", "Runs on") + ": " + ("GPU (CUDA)" if plan["cuda"] else t("procesoru (bez NVIDIA grafiky)", "the CPU (no NVIDIA GPU)")))
    if plan.get("autostart"):
        lines.append(t("Automatické spuštění", "Autostart") + ": " + (t("jako správce (plné ovládání PC)", "as administrator (full PC control)")
                                                                    if plan.get("admin") else t("ano, bez práv správce", "yes, without administrator rights")))
    lines.append(t("Učení lokálního modelu", "Local model learning") + ": " + (t("zapnuté (při nečinnosti PC)", "on (while the PC is idle)") if plan.get("finetune") else t("vypnuté", "off")))
    total = sum(plan["space_gb"].values())
    lines.append(t(f"Místo na disku celkem: asi {total:.0f} GB", f"Disk space in total: about {total:.0f} GB"))
    return lines
