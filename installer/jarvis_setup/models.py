"""Expert models: download (resumable) or copy from an offline bundle, split between a fast and a slow drive.

The model lists and the file selection come from hugginggpt/server/models/download.py, so the
installer fetches exactly what Jarvis loads. Models in the `standard` tier (Stable Diffusion,
ControlNet, Whisper, detection...) are the ones used most and go to the fast drive (SSD); the
rest of `full` goes to the slow drive (HDD) when there is one. Jarvis finds them through
`models_dirs` in the config.

Runs in Jarvis' Python environment (.venv, needs huggingface_hub):
    python -m jarvis_setup.models --server <server dir> --tier full --fast D:/Jarvis/models --slow E:/Jarvis/models
    python -m jarvis_setup.models ... --bundle F:/JarvisBundle      # copy from a USB drive, download what is missing
"""
import argparse
import importlib.util
import json
import os
import shutil
import sys
import time


def load_download(server_dir):
    path = os.path.join(server_dir, "models", "download.py")
    spec = importlib.util.spec_from_file_location("jarvis_download", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def split(dl, tier):
    """(models for the fast drive, models for the slow drive) of a tier."""
    if tier not in dl.TIERS:
        return [], []
    names = dl.TIERS[tier]
    frequent = set(dl.TIERS.get("standard", []))
    return [n for n in names if n in frequent], [n for n in names if n not in frequent]


def where(name, dirs):
    """The folder that already holds a model, if any (so a moved model is not fetched twice)."""
    for d in dirs:
        path = os.path.join(d, name)
        if os.path.isdir(path) and any(files for _, _, files in os.walk(path)):
            return d
    return None


def copy_tree(src, dst, log=print):
    """Copies only files that are missing or differ in size; safe to run again after an interruption."""
    copied = 0
    for root, _, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target, exist_ok=True)
        for name in files:
            s, d = os.path.join(root, name), os.path.join(target, name)
            if os.path.exists(d) and os.path.getsize(d) == os.path.getsize(s):
                continue
            shutil.copyfile(s, d + ".part")
            os.replace(d + ".part", d)
            copied += os.path.getsize(d)
    return copied


def with_retries(fn, what, log, attempts=4):
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:  # network errors: huggingface_hub resumes the partial files
            if attempt == attempts:
                raise
            wait = 10 * attempt
            log(f"  {what}: {e} - retry in {wait} s ({attempt}/{attempts - 1})")
            time.sleep(wait)


def fetch(dl, name, target, log):
    from huggingface_hub import HfApi, snapshot_download
    repo = dl.SOURCES.get(name, name)
    info = HfApi().model_info(repo, files_metadata=True)
    sizes = {s.rfilename: (s.size or 0) for s in info.siblings}
    wanted = dl.files_to_get(name, list(sizes))
    log(f"  {name}: {sum(sizes[f] for f in wanted) / 2**30:.2f} GB -> {target}")
    snapshot_download(repo, local_dir=os.path.join(target, name), allow_patterns=wanted)


def install(server_dir, tier, fast, slow=None, bundle=None, log=print, download=True):
    dl = load_download(server_dir)
    first, second = split(dl, tier)
    dirs = [d for d in [fast, slow] if d]
    for d in dirs:
        os.makedirs(d, exist_ok=True)
    plan = [(n, fast) for n in first] + [(n, slow or fast) for n in second]
    failed = []
    bundle_models = os.path.join(bundle, "models") if bundle else None
    for name, target in plan:
        have = where(name, dirs)
        if bundle_models and os.path.isdir(os.path.join(bundle_models, name)):
            log(f"  {name}: " + ("USB -> " + (have or target)))
            copy_tree(os.path.join(bundle_models, name), os.path.join(have or target, name))
            continue
        if not download:
            continue
        try:
            with_retries(lambda: fetch(dl, name, have or target, log), name, log)
        except Exception as e:
            failed.append(name)
            log(f"  {name}: FAILED {e}")
    # Datasets next to the models; models loaded by their Hugging Face id go to the HF cache.
    for dataset in getattr(dl, "DATASETS", {}).get(tier, []):
        target = slow or fast
        src = os.path.join(bundle_models, dataset) if bundle_models else None
        if src and os.path.isdir(src):
            copy_tree(src, os.path.join(target, dataset))
        elif download:
            from huggingface_hub import snapshot_download
            try:
                with_retries(lambda: snapshot_download(dataset, repo_type="dataset", local_dir=os.path.join(target, dataset)), dataset, log)
            except Exception as e:
                failed.append(dataset)
                log(f"  {dataset}: FAILED {e}")
    hub_cache = getattr(dl, "HUB_CACHE", {}).get(tier, [])
    if hub_cache:
        bundle_cache = os.path.join(bundle, "hf-cache", "hub") if bundle else None
        if bundle_cache and os.path.isdir(bundle_cache):
            from huggingface_hub.constants import HF_HUB_CACHE
            copy_tree(bundle_cache, HF_HUB_CACHE)
        if download:
            from huggingface_hub import snapshot_download
            for repo in hub_cache:
                try:
                    with_retries(lambda: snapshot_download(repo), repo, log)
                except Exception as e:
                    failed.append(repo)
                    log(f"  {repo}: FAILED {e}")
    return failed


def missing(server_dir, tier, dirs):
    dl = load_download(server_dir)
    first, second = split(dl, tier)
    return [n for n in first + second if not where(n, dirs)]


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--server", required=True)
    p.add_argument("--tier", default="full")
    p.add_argument("--fast", required=True)
    p.add_argument("--slow")
    p.add_argument("--bundle")
    p.add_argument("--no-download", action="store_true")
    p.add_argument("--check", action="store_true", help="only list models that are not on disk")
    a = p.parse_args(argv)
    if a.check:
        gone = missing(a.server, a.tier, [d for d in [a.fast, a.slow] if d])
        print(json.dumps(gone))
        return 1 if gone else 0
    failed = install(a.server, a.tier, a.fast, a.slow, a.bundle, download=not a.no_download)
    if failed:
        print("FAILED: " + ", ".join(failed))
        return 2
    print("models OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
