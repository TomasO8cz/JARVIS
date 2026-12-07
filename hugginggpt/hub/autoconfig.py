"""Settings picked from this PC's hardware, used at install and by the Hub's
"Nastavit automaticky" button. Values the core resolves at run time (local.model, budget,
backend, stages, primary_provider) are left on `auto`, so they follow the subscriptions.

    python hub.py --auto-config         # apply to config.user.yaml and print what changed
"""
import locale
import os

import status


def detect():
    g = status.gpus()
    vram = max((x["vram_total_gb"] for x in g), default=0.0)
    return {"ram_gb": status.ram_total_gb() or 16.0, "vram_gb": vram, "gpu": g[0]["name"] if g else None,
            "language": ui_language()}


def ui_language():
    try:
        if os.name == "nt":
            import ctypes
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            name = locale.windows_locale.get(lcid, "")
        else:
            name = locale.getlocale()[0] or os.environ.get("LANG", "")
    except Exception:
        name = ""
    return "cs" if str(name).lower().startswith(("cs", "sk", "czech", "slovak")) else "en"


def recommend(hw):
    ram, vram = float(hw["ram_gb"]), float(hw["vram_gb"])
    if ram <= 9:
        max_ram = 2
    elif ram <= 17:
        max_ram = 6
    elif ram <= 33:
        max_ram = 14
    else:
        max_ram = int(ram * 0.5)
    if vram >= 12:
        ctx = 16384
    elif vram >= 6 or ram >= 32:
        ctx = 8192
    else:
        ctx = 4096
    rec = {
        "local.model": "auto",
        "local.vision_model": "auto",
        "local.context_length": ctx,
        "local.free_vram_for_experts": vram < 16,
        "device": "cuda:0" if vram >= 2 else "cpu",
        "local_deployment": "full",  # loaded on demand, so it fits any RAM
        "lazy_loading.enabled": True,
        "lazy_loading.max_ram_gb": max_ram,
        "lazy_loading.min_free_ram_gb": 1.5 if ram <= 17 else 3,
        "num_candidate_models": 3 if ctx <= 8192 else 5,
        "modes.game.unload_local_llm": vram <= 12,
        "http_listen.host": "127.0.0.1",
        # learning and memory are on from the start
        "profile.enabled": True,
        "profile.memory": True,
        "profile.lessons": True,
        "routing.learning.enabled": True,
        "routing.learning.recall_examples": 2,
        # LoRA training needs an NVIDIA GPU with at least 6 GB: weekly, Sunday 03:00, only with enough new examples
        "routing.learning.lora.schedule": "weekly" if vram >= 6 else "off",
        "routing.learning.lora.weekday": 6,
        "routing.learning.lora.time": "03:00",
    }
    return rec


def diff(current, rec, get):
    """Only what would change: [{key, old, new}]. A model the user picked stays (no change back to auto)."""
    out = []
    for key, value in rec.items():
        old = get(current, key)
        if value == "auto" and old not in (None, "", "auto"):
            continue
        if old != value:
            out.append({"key": key, "old": old, "new": value})
    return out
