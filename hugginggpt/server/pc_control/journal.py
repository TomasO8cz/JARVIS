"""The log of every PC action, the undo history and JARVIS' own trash for deleted files."""
import datetime as dt
import json
import os
import shutil
import threading
import time
import uuid


class Journal:
    def __init__(self, data_dir, keep_undo=50, trash_days=30):
        self.dir = os.path.abspath(data_dir)
        os.makedirs(self.dir, exist_ok=True)
        self.log_path = os.path.join(self.dir, "actions.jsonl")
        self.undo_path = os.path.join(self.dir, "undo.json")
        self.trash_dir = os.path.join(self.dir, "trash")
        self.keep_undo = keep_undo
        self.lock = threading.Lock()
        try:
            with open(self.undo_path, encoding="utf-8") as f:
                self.undo = json.load(f)
        except (OSError, ValueError):
            self.undo = []
        self.purge_trash(trash_days)

    @staticmethod
    def new_id():
        return dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]

    # Full log: one JSON line per step, also refused and cancelled ones -------------------
    def log(self, **entry):
        entry = {"time": dt.datetime.now().isoformat(timespec="seconds"), **entry}
        with self.lock, open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def recent(self, count=10):
        try:
            with open(self.log_path, encoding="utf-8") as f:
                lines = f.readlines()[-count:]
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    # Undo ------------------------------------------------------------------------------
    def push_undo(self, batch_id, request, items):
        if not items:
            return
        with self.lock:
            self.undo.append({"batch": batch_id, "time": dt.datetime.now().isoformat(timespec="seconds"),
                              "request": request, "items": items})
            self.undo = self.undo[-self.keep_undo:]
            self._save_undo()

    def pop_undo(self):
        with self.lock:
            if not self.undo:
                return None
            batch = self.undo.pop()
            self._save_undo()
            return batch

    def _save_undo(self):
        tmp = self.undo_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.undo, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.undo_path)

    # Trash: deleted files are moved here so that "vrať to" can bring them back -----------
    def trash_path(self, batch_id, path):
        folder = os.path.join(self.trash_dir, batch_id)
        os.makedirs(folder, exist_ok=True)
        base = os.path.basename(os.path.normpath(path)) or "item"
        target = os.path.join(folder, base)
        n = 1
        while os.path.exists(target):
            target = os.path.join(folder, f"{n}_{base}")
            n += 1
        return target

    def purge_trash(self, days):
        if not os.path.isdir(self.trash_dir) or not days:
            return
        limit = time.time() - days * 86400
        for name in os.listdir(self.trash_dir):
            path = os.path.join(self.trash_dir, name)
            try:
                if os.path.getmtime(path) < limit:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                continue
