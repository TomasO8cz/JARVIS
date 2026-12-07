"""Hardware tiers: which local model fits this computer, and where expert models run.

Windows PCs are sized by the NVIDIA card's VRAM (the RAM is separate). Apple Silicon Macs have
unified memory: the GPU uses the same RAM as macOS and the apps, and by default Metal lets it
take only about two thirds of it (three quarters on 64 GB and more). So a Mac tier is chosen
from the total memory with room left for macOS, the browser and JARVIS itself.

`python -m jarvis_platform.hardware` prints what it found and what it recommends.
"""
import json
import os
import shutil
import sys

from . import apple_silicon, current, is_mac, run, CommandError

# (minimum memory in GB, Ollama model, context length, local_deployment for the expert models, note)
# Sizes are the Q4 downloads of `ollama pull`: qwen3:4b ~2.6 GB, llama3.1:8b ~4.9 GB, qwen3:14b ~9.3 GB,
# qwen3:32b ~20 GB, llama3.3:70b ~43 GB.
MAC_TIERS = [  # by unified memory
    (0, "qwen3:4b", 4096, "minimal", "8 GB Mac: small model, expert models online"),
    (12, "llama3.1:8b", 8192, "minimal", "16 GB Mac: like the PC, expert models online or one at a time"),
    (20, "qwen3:14b", 16384, "standard", "24-36 GB Mac"),
    (40, "qwen3:32b", 32768, "standard", "48-64 GB Mac"),
    (80, "llama3.3:70b", 32768, "full", "96 GB and more"),
]
INTEL_MAC_TIERS = [  # no Metal in Ollama on Intel Macs: the CPU does the work, so stay small
    (0, "qwen3:4b", 4096, "minimal", "Intel Mac, CPU only"),
    (24, "llama3.1:8b", 8192, "minimal", "Intel Mac with 32 GB, CPU only (slow)"),
]
NVIDIA_TIERS = [  # by VRAM
    (0, "qwen3:4b", 4096, "minimal", "under 6 GB VRAM"),
    (6, "llama3.1:8b", 8192, "standard", "8 GB VRAM (RTX 4060, 3070...)"),
    (11, "qwen3:14b", 16384, "standard", "12-16 GB VRAM"),
    (20, "qwen3:32b", 16384, "standard", "24 GB VRAM"),
]
CPU_TIERS = [(0, "qwen3:4b", 4096, "minimal", "no GPU"), (24, "llama3.1:8b", 8192, "minimal", "no GPU, 32 GB RAM")]


def _gb(n_bytes):
    return round(int(n_bytes) / 1024 ** 3, 1)


def total_memory_gb():
    try:
        import psutil
        return _gb(psutil.virtual_memory().total)
    except Exception:
        pass
    if sys.platform == "darwin":
        try:
            code, out = run(["sysctl", "-n", "hw.memsize"], timeout=5)
            if code == 0:
                return _gb(out.strip())
        except CommandError:
            pass
    return None


def mac_chip():
    try:
        code, out = run(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=5)
        return out.strip() if code == 0 else None
    except CommandError:
        return None


def nvidia_gpu():
    if not shutil.which("nvidia-smi"):
        return None
    try:
        code, out = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], timeout=10)
    except CommandError:
        return None
    if code != 0 or not out.strip():
        return None
    name, total = [p.strip() for p in out.strip().splitlines()[0].split(",")[:2]]
    return {"name": name, "vram_gb": round(int(total) / 1024, 1)}


def gpu_share(memory_gb):
    """The part of unified memory Metal gives the GPU by default."""
    return 0.75 if memory_gb >= 64 else 0.66


def detect():
    """What this computer has: {platform, memory_gb, kind, gpu, chip, gpu_memory_gb}."""
    info = {"platform": current(), "memory_gb": total_memory_gb(), "chip": None, "gpu": None, "gpu_memory_gb": None}
    if is_mac():
        info["chip"] = mac_chip()
        if apple_silicon() or (info["chip"] or "").startswith("Apple"):
            info["kind"] = "apple_silicon"
            info["gpu"] = "Apple GPU (Metal)"
            if info["memory_gb"]:
                info["gpu_memory_gb"] = round(info["memory_gb"] * gpu_share(info["memory_gb"]), 1)
        else:
            info["kind"] = "intel_mac"
        return info
    gpu = nvidia_gpu()
    if gpu:
        info.update(kind="nvidia", gpu=gpu["name"], gpu_memory_gb=gpu["vram_gb"])
    else:
        info["kind"] = "cpu"
    return info


def _pick(tiers, size):
    chosen = tiers[0]
    for tier in tiers:
        if size is not None and size >= tier[0]:
            chosen = tier
    return chosen


def recommend(info=None):
    """The tier for this computer: {model, context_length, local_deployment, device, note, ...}."""
    info = info or detect()
    kind = info.get("kind")
    if kind == "apple_silicon":
        tier, size, device = _pick(MAC_TIERS, info.get("memory_gb")), info.get("memory_gb"), "mps"
    elif kind == "intel_mac":
        tier, size, device = _pick(INTEL_MAC_TIERS, info.get("memory_gb")), info.get("memory_gb"), "cpu"
    elif kind == "nvidia":
        tier, size, device = _pick(NVIDIA_TIERS, info.get("gpu_memory_gb")), info.get("gpu_memory_gb"), "cuda:0"
    else:
        tier, size, device = _pick(CPU_TIERS, info.get("memory_gb")), info.get("memory_gb"), "cpu"
    _, model, context, deployment, note = tier
    return {"model": model, "context_length": context, "local_deployment": deployment, "device": device,
            "note": note, "sized_by_gb": size,
            # Unified memory: the LLM and the expert models share one pool, so never keep both.
            "free_memory_for_experts": kind in ("apple_silicon", "intel_mac", "nvidia")}


def resolve_local_model(configured, info=None):
    """`local.model: auto` -> the tier's model; any other value is kept."""
    if str(configured or "").strip().lower() in ("", "auto"):
        return recommend(info)["model"]
    return configured


# --- PyTorch (expert models in models_server.py) -------------------------------------------
def torch_device(configured="auto"):
    """cuda:0 on NVIDIA, mps on Apple Silicon, else cpu. A configured CUDA device that is not
    there (e.g. the PC config copied to a Mac) falls back the same way instead of crashing."""
    configured = str(configured or "auto")
    try:
        import torch
    except ImportError:
        return "cpu"
    cuda = torch.cuda.is_available()
    mps = getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available()
    if configured.startswith("cuda") and cuda:
        return configured
    if configured == "mps" and mps:
        return "mps"
    if configured == "cpu":
        return "cpu"
    if cuda:
        return "cuda:0"
    if mps:
        os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")  # ops missing on Metal run on the CPU
        return "mps"
    return "cpu"


def empty_cache():
    """Give the GPU memory back after an expert model ran (CUDA or Metal)."""
    try:
        import torch
    except ImportError:
        return
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        elif getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass


if __name__ == "__main__":
    found = detect()
    print(json.dumps({"detected": found, "recommended": recommend(found)}, indent=2, ensure_ascii=False))
