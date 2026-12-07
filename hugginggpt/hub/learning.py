"""What Jarvis learned about the user (data/profile.json) and how far the local model has learned.

Profile: the facts and habits of server/user_profile.py. The Hub shows them, lets the user
edit, add and forget facts and clear habits; the old file is backed up next to it first.
Learning: per-stage approval rates (data/distill/local_stats.json), saved examples
(data/distill/*.jsonl) and the LoRA state (data/distill/finetuned.json) of finetune/train_lora.py.
"""
import datetime as dt
import glob
import json
import os
import shutil
import time

from config_store import get_path

MAX_FACT = 300
# keep equal to finetune/train_lora.py
SOURCES = {"claude", "chatgpt", "claude_correction", "chatgpt_correction", "local_approved"}
LORA_MIN_NEW = 300


def _abs(server_dir, path):
    return path if os.path.isabs(path) else os.path.join(server_dir, path)


def profile_path(server_dir, cfg):
    return _abs(server_dir, get_path(cfg, "profile.file") or "data/profile.json")


def _load_profile(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_profile(server_dir, cfg):
    path = profile_path(server_dir, cfg)
    data = _load_profile(path)
    facts = [f for f in data.get("facts") or [] if isinstance(f, dict) and f.get("text")]
    lessons = [f for f in data.get("lessons") or [] if isinstance(f, dict) and f.get("text")]
    habits = data.get("habits") or {}
    min_count = int(get_path(cfg, "profile.min_habit_count") or 3)
    habit_rows = []
    for slot, counts in sorted(habits.items()):
        if isinstance(counts, dict):
            for topic, n in sorted(counts.items(), key=lambda x: -x[1]):
                habit_rows.append({"slot": slot, "topic": topic, "count": n, "habit": n >= min_count})
    return {"path": path, "exists": os.path.isfile(path), "facts": facts, "lessons": lessons, "habits": habit_rows,
            "enabled": bool(get_path(cfg, "profile.enabled", True)),
            "max_facts": int(get_path(cfg, "profile.max_facts") or 300), "max_lessons": int(get_path(cfg, "profile.max_lessons") or 40)}


def _clean_list(items, old_entries):
    if not isinstance(items, list):
        raise ValueError("list expected")
    old = {(f.get("text") or "").strip().lower(): f for f in old_entries or [] if isinstance(f, dict)}
    new, seen = [], set()
    for text in items:
        text = " ".join(str(text or "").split())
        if not text:
            continue
        if len(text) > MAX_FACT:
            raise ValueError(f"longer than {MAX_FACT} characters")
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        new.append({"text": text, "time": (old.get(key) or {}).get("time") or time.strftime("%Y-%m-%dT%H:%M:%S")})
    return new


def write_profile(server_dir, cfg, facts=None, clear_habits=False, lessons=None):
    """facts / lessons: the full new list of texts (edited, added, forgotten); kept entries keep their time."""
    path = profile_path(server_dir, cfg)
    data = _load_profile(path) or {"facts": [], "habits": {}}
    if facts is not None:
        data["facts"] = _clean_list(facts, data.get("facts"))
    if lessons is not None:
        data["lessons"] = _clean_list(lessons, data.get("lessons"))
    if clear_habits:
        data["habits"] = {}
    _write_json(path, data)
    return read_profile(server_dir, cfg)


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isfile(path):
        shutil.copy2(path, path + ".bak")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# --- long-term memory of conversations (data/memory.jsonl, one JSON line per conversation) ---------
def memory_path(server_dir, cfg):
    return _abs(server_dir, get_path(cfg, "profile.memory_file") or "data/memory.jsonl")


def _memory_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def read_memory(server_dir, cfg, query="", offset=0, limit=50):
    """Newest first; `query` matches question or answer (case-insensitive, every word)."""
    path = memory_path(server_dir, cfg)
    words = [w for w in str(query or "").lower().split() if w]
    out = []
    lines = _memory_lines(path)
    for i in range(len(lines) - 1, -1, -1):
        try:
            m = json.loads(lines[i])
        except ValueError:
            continue
        if not isinstance(m, dict):
            continue
        hay = (str(m.get("question", "")) + " " + str(m.get("answer", ""))).lower()
        if all(w in hay for w in words):
            out.append({"i": i, "time": m.get("time"), "question": m.get("question", ""), "answer": m.get("answer", "")})
    offset, limit = max(0, int(offset)), max(1, min(200, int(limit)))
    return {"path": path, "total": len(lines), "matches": len(out), "items": out[offset:offset + limit]}


def delete_memory(server_dir, cfg, items=None, everything=False):
    """items: [{"i": line, "time": ...}] from read_memory; a line is removed only if its time still matches."""
    path = memory_path(server_dir, cfg)
    lines = _memory_lines(path)
    if everything:
        keep = []
    else:
        drop = set()
        for it in items or []:
            i = int(it.get("i", -1))
            if 0 <= i < len(lines):
                try:
                    if json.loads(lines[i]).get("time") == it.get("time"):
                        drop.add(i)
                except ValueError:
                    drop.add(i)
        keep = [line for n, line in enumerate(lines) if n not in drop]
    removed = len(lines) - len(keep)
    if removed:
        if os.path.isfile(path):
            shutil.copy2(path, path + ".bak")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("".join(line + "\n" for line in keep))
        os.replace(tmp, path)
    return {"removed": removed}


def learning_status(server_dir, cfg):
    dataset = _abs(server_dir, get_path(cfg, "routing.learning.dataset_dir") or "data/distill")
    stats_file = _abs(server_dir, get_path(cfg, "routing.learning.stats_file") or os.path.join(dataset, "local_stats.json"))
    target = float(get_path(cfg, "routing.learning.target_accuracy") or 0.95)
    min_reviews = int(get_path(cfg, "routing.learning.min_reviews") or 50)
    try:
        with open(stats_file, encoding="utf-8") as f:
            stats = json.load(f)
    except (OSError, ValueError):
        stats = {}
    stages = []
    for stage, s in sorted(stats.items()):
        if not isinstance(s, dict):
            continue
        recent = s.get("recent") or []
        acc = sum(recent) / len(recent) if recent else 0.0
        stages.append({"stage": stage, "reviewed": s.get("reviewed", 0), "approved": s.get("approved", 0),
                       "accuracy": round(acc, 3), "trusted": s.get("reviewed", 0) >= min_reviews and acc >= target})
    try:
        with open(os.path.join(dataset, "finetuned.json"), encoding="utf-8") as f:
            lora = json.load(f)
    except (OSError, ValueError):
        lora = None
    since = (lora or {}).get("trained_until", "")
    total = new = 0
    per_source = {}
    for path in glob.glob(os.path.join(dataset, "*.jsonl")):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if e.get("source") not in SOURCES:
                        continue
                    total += 1
                    per_source[e["source"]] = per_source.get(e["source"], 0) + 1
                    if str(e.get("time", "")) > since:
                        new += 1
        except OSError:
            continue
    script = os.path.join(server_dir, "finetune", "train_lora.py")
    return {"stages": stages, "target": target, "min_reviews": min_reviews, "examples": total, "new_examples": new,
            "per_source": per_source, "lora": lora, "lora_min_new": LORA_MIN_NEW, "lora_ready": new >= LORA_MIN_NEW,
            "lora_available": os.path.isfile(script),
            "checked": dt.datetime.now().isoformat(timespec="seconds")}
