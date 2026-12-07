"""Claude reviews the local model and the local model learns from Claude.

While the local model is not yet reliable for a stage, Claude checks every local answer
for that stage. Each check is counted, so the local model's approval rate per stage is
known. Once a stage has at least `min_reviews` checks and an approval rate of at least
`target_accuracy`, Claude only spot-checks a share (`spot_check_rate`) of its answers.

Every answer Claude writes or corrects, and every local answer Claude approves, is saved
as a training example in the chat format that fine-tuning tools for local models
(Unsloth, Axolotl, LLaMA-Factory and others) read:
    {"messages": [..., {"role": "assistant", "content": "<answer>"}], "stage": ..., "source": ...}
"""
import json
import os
import random
import threading
import time


class LearningStore:
    def __init__(self, settings, logger):
        settings = settings or {}
        self.enabled = settings.get("enabled", True)
        self.target_accuracy = settings.get("target_accuracy", 0.95)
        self.min_reviews = settings.get("min_reviews", 50)
        self.spot_check_rate = settings.get("spot_check_rate", 0.1)
        # Share of local answers Claude checks while a stage is not yet reliable. Below 1.0
        # it saves Claude usage (e.g. on a Claude Pro plan) at the cost of slower learning.
        self.review_rate = settings.get("review_rate", 1.0)
        self.window = settings.get("window", 200)  # approval rate over the latest N checks
        self.dataset_dir = settings.get("dataset_dir", "data/distill")
        self.stats_file = settings.get("stats_file", "data/distill/local_stats.json")
        self.logger = logger
        self.lock = threading.Lock()
        self.stats = self._load_stats()

    def _load_stats(self):
        if os.path.exists(self.stats_file):
            try:
                with open(self.stats_file, "r") as f:
                    return json.load(f)
            except (OSError, ValueError):
                self.logger.warning(f"Cannot read {self.stats_file}, starting the local model statistics again.")
        return {}

    def _save_stats(self):
        os.makedirs(os.path.dirname(self.stats_file) or ".", exist_ok=True)
        tmp = self.stats_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.stats, f, indent=2)
        os.replace(tmp, self.stats_file)

    def accuracy(self, stage):
        recent = self.stats.get(stage, {}).get("recent", [])
        return (sum(recent) / len(recent)) if recent else 0.0

    def is_trusted(self, stage):
        stage_stats = self.stats.get(stage, {})
        return stage_stats.get("reviewed", 0) >= self.min_reviews and self.accuracy(stage) >= self.target_accuracy

    def should_review(self, stage):
        if not self.enabled:
            return False
        with self.lock:
            if self.is_trusted(stage):
                return random.random() < self.spot_check_rate
            return random.random() < self.review_rate

    def record_review(self, stage, approved):
        with self.lock:
            stage_stats = self.stats.setdefault(stage, {"reviewed": 0, "approved": 0, "recent": []})
            stage_stats["reviewed"] += 1
            stage_stats["approved"] += int(approved)
            stage_stats["recent"] = (stage_stats["recent"] + [int(approved)])[-self.window:]
            stage_stats["accuracy"] = round(self.accuracy(stage), 3)
            stage_stats["trusted"] = self.is_trusted(stage)
            self._save_stats()
            self.logger.info(f"local model on {stage}: {stage_stats['accuracy']:.0%} approved by Claude over the last {len(stage_stats['recent'])} checks")

    def save_example(self, stage, messages, answer, source):
        """source: claude (Claude answered), claude_correction (Claude fixed an answer),
        local_approved or chatgpt_approved (Claude approved that backend's answer)."""
        if not self.enabled:
            return
        example = {
            "messages": list(messages) + [{"role": "assistant", "content": answer}],
            "stage": stage,
            "source": source,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with self.lock:
            os.makedirs(self.dataset_dir, exist_ok=True)
            with open(os.path.join(self.dataset_dir, f"{stage}.jsonl"), "a") as f:
                f.write(json.dumps(example, ensure_ascii=False) + "\n")
