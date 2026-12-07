"""Offline bundle for a USB drive: everything big, so a friend's PC does not download 30+ GB again.

    ORIONBundle/
      bundle.json            what is inside (made by, commit, models, Ollama models)
      Instalovat ORIONa.cmd starts the installer from the USB drive (also ORIONSetup.exe next to it)
      install.ps1            the installer bootstrap
      repo.bundle            the ORION code (git bundle), no personal data
      models/...             expert models (both drives merged)
      hf-cache/hub/...       models loaded through the Hugging Face cache
      ollama/manifests, ollama/blobs   the local LLMs
      wheels/ (optional)     Python packages, for PCs with slow internet

Never copied: configs/config.user.yaml, data/ (sign-ins, tokens, the profile data/profile.json, the
learning data data/distill and data/finetune), logs/, remote/config.yaml, and the fine-tuned Ollama model
orion-local. The code goes in as a git bundle of committed files only, so nothing ignored can slip in.
"""
import json
import os
import shutil
import time

OLLAMA_REGISTRY = "registry.ollama.ai"


def ollama_models_dir():
    return os.environ.get("OLLAMA_MODELS") or os.path.join(os.path.expanduser("~"), ".ollama", "models")


def manifest_path(models_dir, model):
    """qwen3:8b -> manifests/registry.ollama.ai/library/qwen3/8b; user/model:tag works too."""
    name, _, tag = model.partition(":")
    tag = tag or "latest"
    namespace, _, repo = name.rpartition("/")
    return os.path.join(models_dir, "manifests", OLLAMA_REGISTRY, namespace or "library", repo, tag)


def blobs_of(manifest_file):
    with open(manifest_file, encoding="utf-8") as f:
        manifest = json.load(f)
    digests = [manifest.get("config", {}).get("digest")] + [layer.get("digest") for layer in manifest.get("layers", [])]
    return [d.replace(":", "-") for d in digests if d]


def copy_file(src, dst):
    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
        return 0
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst + ".part")
    os.replace(dst + ".part", dst)
    return os.path.getsize(dst)


def copy_ollama_model(model, src_dir, dst_dir):
    """Copies one Ollama model (manifest + its blobs) between two Ollama model folders. Returns False if missing."""
    manifest = manifest_path(src_dir, model)
    if not os.path.exists(manifest):
        return False
    blobs = blobs_of(manifest)
    for blob in blobs:
        if not os.path.exists(os.path.join(src_dir, "blobs", blob)):
            return False
    for blob in blobs:
        copy_file(os.path.join(src_dir, "blobs", blob), os.path.join(dst_dir, "blobs", blob))
    copy_file(manifest, manifest_path(dst_dir, model))
    return True


# Never bundled: ORION's own fine-tuned model (trained on the owner's conversations) and any
# other model that is not one of the public base models ORION picks for a PC.
PRIVATE_MODELS = ("orion-local", "jarvis-local")  # jarvis-local: the name before the rename


def shareable_models(listed, public):
    """Ollama models from `ollama list` that may go on a USB drive: public base models only."""
    allowed = {m if ":" in m else m + ":latest" for m in public}
    out = []
    for model in listed:
        full = model if ":" in model else model + ":latest"
        if full.split(":")[0] in PRIVATE_MODELS or full not in allowed:
            continue
        out.append(model)
    return out


def bundled_ollama_models(bundle_dir):
    info = read_info(bundle_dir)
    return info.get("ollama_models", []) if info else []


def read_info(bundle_dir):
    try:
        with open(os.path.join(bundle_dir, "bundle.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def is_bundle(path):
    return bool(path) and os.path.isfile(os.path.join(path, "bundle.json"))


def write_info(bundle_dir, **info):
    info.setdefault("created", time.strftime("%Y-%m-%d %H:%M"))
    with open(os.path.join(bundle_dir, "bundle.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)


LAUNCHER = """@echo off
rem Starts the ORION installer from this USB drive (models are copied from here, not downloaded).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Bundle "%~dp0."
pause
"""
