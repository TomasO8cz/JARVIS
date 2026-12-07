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

# The local model itself is chosen by tiers.py (one table for the PC and the Mac, qwen3 family);
# this module adds what else depends on the memory: context length, expert models, torch device.
# (minimum GB, context length, local_deployment) by unified memory on Apple Silicon:
MAC_EXTRAS = [(0, 4096, "minimal"), (12, 8192, "minimal"), (24, 16384, "standard"), (48, 32768, "standard"),
              (96, 32768, "full")]
OTHER_EXTRAS = [(0, 4096, "minimal"), (6, 8192, "standard"), (11, 16384, "standard")]  # by VRAM (NVIDIA)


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


def _extras(table, size):
    chosen = table[0]
    for row in table:
        if size is not None and size >= row[0]:
            chosen = row
    return chosen[1], chosen[2]


def recommend(info=None):
    """The tier for this computer: {model, vision_model, context_length, local_deployment, device, ...}."""
    import tiers
    info = info or detect()
    kind, memory, vram = info.get("kind"), info.get("memory_gb") or 0, info.get("gpu_memory_gb") or 0
    if kind == "apple_silicon":
        model, vision = tiers.local_models(0, memory, unified=True)
        (context, deployment), device, note = _extras(MAC_EXTRAS, memory), "mps", f"{memory:.0f} GB unified memory"
    elif kind == "nvidia":
        model, vision = tiers.local_models(vram, memory, unified=False)
        (context, deployment), device, note = _extras(OTHER_EXTRAS, vram), "cuda:0", f"{vram:.0f} GB VRAM"
    else:  # Intel Mac (no Metal in Ollama) or no GPU: the CPU does the work
        model, vision = tiers.local_models(0, memory, unified=False)
        context, deployment, device = (8192 if memory >= 32 else 4096), "minimal", "cpu"
        note = f"{memory:.0f} GB RAM, CPU only"
    return {"model": model, "vision_model": vision, "context_length": context, "local_deployment": deployment,
            "device": device, "note": note,
            # Unified memory (and 8 GB cards): never keep the LLM and an expert model loaded together.
            "free_memory_for_experts": kind != "cpu"}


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
