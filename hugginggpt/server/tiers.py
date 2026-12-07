"""Presets for what the user has: subscriptions and hardware. No subscription is required.

`subscriptions` in the config says what the user pays for:
    claude:  none, free, pro, max5, max20 or api
    chatgpt: none, free, go, plus, pro or api
From it this module sets primary_provider (when it is `auto` or missing), the Claude
backend, the weekly Claude budget and which stages the leading model handles. Values set
explicitly in the config win over the presets.

`local.model: auto` (and `local.vision_model: auto`) picks the local model for the PC's
GPU memory and RAM.
"""
import shutil
import subprocess

# Claude: Claude Code (and so the subscription backend) needs Pro or Max; Free has no Claude Code.
CLAUDE_TIERS = {
    "none": None,
    "free": None,
    "pro": {"backend": "claude_code", "weekly_budget_usd": 25},
    "max5": {"backend": "claude_code", "weekly_budget_usd": 125},
    "max20": {"backend": "claude_code", "weekly_budget_usd": 500},
    "api": {"backend": "api", "weekly_budget_usd": 10},  # pay per token: a spending cap per week
}
# ChatGPT through the Codex CLI. Plus and Pro include the Codex CLI; Free and Go are tried,
# and set aside automatically if the plan cannot use it.
CHATGPT_TIERS = {"none": None, "free": "try", "go": "try", "plus": "yes", "pro": "yes", "api": "yes"}

# Which stages the leading model takes; the rest runs on the local model.
STAGES_SAVING = {"parse_task": "claude", "choose_model": "local", "response_results": "claude", "chitchat": "local"}
STAGES_MORE = {"parse_task": "claude", "choose_model": "local", "response_results": "claude", "chitchat": "claude"}
STAGES_ALL = {"parse_task": "claude", "choose_model": "claude", "response_results": "claude", "chitchat": "claude"}
STAGES_LIGHT = {"parse_task": "claude", "choose_model": "local", "response_results": "local", "chitchat": "local"}

# Local LLM by GPU memory (GB, at least) -> Ollama model. Multilingual models, Czech included.
LOCAL_MODELS = [(20, "qwen3:32b"), (12, "qwen3:14b"), (7, "qwen3:8b"), (5, "qwen3:4b"), (0, "qwen3:1.7b")]
LOCAL_MODELS_CPU = [(32, "qwen3:8b"), (16, "qwen3:4b"), (0, "qwen3:1.7b")]  # no GPU: by RAM
VISION_MODELS = [(12, "qwen2.5vl:7b"), (7, "gemma3:4b"), (0, "gemma3:4b")]


def gpu_memory_gb():
    smi = shutil.which("nvidia-smi")
    if not smi:
        return 0.0
    try:
        out = subprocess.run([smi, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        # Cards report a little under their size (a 12 GB card: 12282 MiB), so round to whole GB.
        return float(round(max(float(line) for line in out.split() if line.strip()) / 1024))
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def ram_gb():
    try:
        import psutil
        return psutil.virtual_memory().total / 2**30
    except ImportError:
        return 16.0


def pick(table, value):
    for minimum, model in table:
        if value >= minimum:
            return model
    return table[-1][1]


def is_auto(value):
    return value is None or str(value).lower() == "auto"


def apply(config, log=print):
    local = config.get("local")
    if local is not None:
        vram, ram = None, None
        if is_auto(local.get("model")) or is_auto(local.get("vision_model", "none")):
            vram, ram = gpu_memory_gb(), ram_gb()
        if is_auto(local.get("model")):
            local["model"] = pick(LOCAL_MODELS, vram) if vram >= 4 else pick(LOCAL_MODELS_CPU, ram)
            log(f"local model for {vram:.0f} GB GPU / {ram:.0f} GB RAM: {local['model']} (run `ollama pull {local['model']}`)")
        if is_auto(local.get("vision_model", "none")):
            local["vision_model"] = pick(VISION_MODELS, vram) if vram >= 4 else ("gemma3:4b" if ram >= 16 else None)
            if local["vision_model"]:
                log(f"local vision model: {local['vision_model']} (run `ollama pull {local['vision_model']}`)")

    subs = config.get("subscriptions")
    if not subs:
        return config
    claude_tier = str(subs.get("claude") or "none").lower()
    chatgpt_tier = str(subs.get("chatgpt") or "none").lower()
    assert claude_tier in CLAUDE_TIERS, f"subscriptions.claude must be one of {list(CLAUDE_TIERS)}"
    assert chatgpt_tier in CHATGPT_TIERS, f"subscriptions.chatgpt must be one of {list(CHATGPT_TIERS)}"
    claude = CLAUDE_TIERS[claude_tier]
    chatgpt = CHATGPT_TIERS[chatgpt_tier]

    if is_auto(config.get("primary_provider")):
        if claude and chatgpt:
            config["primary_provider"] = "both"
        elif claude:
            config["primary_provider"] = "claude"
        elif chatgpt:
            config["primary_provider"] = "chatgpt"
        else:
            config["primary_provider"] = "local"
    primary = config["primary_provider"]

    if "anthropic" in config and is_auto(config["anthropic"].get("backend")):
        config["anthropic"]["backend"] = claude["backend"] if claude else "claude_code"
    config.setdefault("chatgpt", {})["enabled"] = bool(chatgpt)

    routing = config.get("routing")
    if routing is not None:
        budget = routing.get("budget")
        if budget is not None and is_auto(budget.get("weekly_budget_usd")):
            budget["weekly_budget_usd"] = claude["weekly_budget_usd"] if claude else 0
        if is_auto(routing.get("stages")):
            if primary == "local":
                stages = None
            elif primary in ["claude", "both"]:
                stages = {"pro": STAGES_SAVING, "api": STAGES_SAVING, "max5": STAGES_MORE, "max20": STAGES_ALL}[claude_tier]
                if primary == "both":
                    # ChatGPT (even Go) takes the simple stages and backs Claude up; if the plan
                    # refuses the Codex CLI, the local model takes them instead.
                    stages = {k: ("chatgpt" if v == "local" else v) for k, v in stages.items()}
            else:  # ChatGPT leads
                stages = {"plus": STAGES_SAVING, "pro": STAGES_ALL, "api": STAGES_SAVING}.get(chatgpt_tier, STAGES_LIGHT)
            routing["stages"] = stages

    log(f"subscriptions: Claude {claude_tier}, ChatGPT {chatgpt_tier} -> primary_provider {primary}")
    return config
