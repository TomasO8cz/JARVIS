"""On-demand loading of the local expert models.

Every model is registered with a loader, but it is loaded only when a task needs it.
Loaded models stay in RAM while there is room (max_ram_gb), the least recently used one
is unloaded when a new one needs space, and models idle for idle_unload_minutes are
unloaded. A model is moved to the GPU only for the request itself (see models_server.py).

Model folders can be split over several drives (models_dirs): put the models you use
most on an SSD and the rest on an HDD. Each model is looked up in the folders in order.
"""
import gc
import os
import threading
import time
from collections import OrderedDict

try:
    import psutil
except ImportError:  # optional: only used to avoid running out of RAM
    psutil = None


def free_gpu_memory():
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


class ModelDirs:
    """Finds a model folder in one of several model directories (fast drive first)."""

    def __init__(self, dirs):
        self.dirs = [d for d in (dirs or ["models"]) if d]

    def find(self, name):
        for d in self.dirs:
            path = os.path.join(d, name)
            if os.path.exists(path):
                return path
        return os.path.join(self.dirs[0], name)

    def exists(self, name):
        return any(os.path.exists(os.path.join(d, name)) for d in self.dirs)


class ModelRegistry:
    """Model id -> loader, estimated RAM size and the files it needs."""

    def __init__(self):
        self.loaders = {}
        self.shared_loaders = {}

    def add(self, model_id, loader, size_gb=1.0, files=(), shared=()):
        self.loaders[model_id] = {"loader": loader, "size_gb": size_gb, "files": tuple(files), "shared": tuple(shared)}

    def add_shared(self, key, loader, size_gb=1.0):
        """A part used by several models (e.g. Stable Diffusion weights), loaded once."""
        self.shared_loaders[key] = {"loader": loader, "size_gb": size_gb}


class ModelCache:
    def __init__(self, registry, model_dirs, max_ram_gb=6.0, idle_unload_minutes=10, min_free_ram_gb=1.5, logger=None):
        self.registry = registry
        self.model_dirs = model_dirs
        self.max_ram_gb = max_ram_gb
        self.idle_seconds = (idle_unload_minutes or 0) * 60
        self.min_free_ram_gb = min_free_ram_gb
        self.logger = logger
        self.loaded = OrderedDict()   # model_id -> entry, least recently used first
        self.shared = {}              # key -> object
        self.last_used = {}
        self.lock = threading.RLock()
        self.load_locks = {}

    def log(self, message):
        if self.logger:
            self.logger.info(message)
        else:
            print(message)

    # --- availability ---------------------------------------------------------------
    def available(self, model_id):
        """Registered and downloaded (it does not need to be loaded)."""
        spec = self.registry.loaders.get(model_id)
        return bool(spec) and all(self.model_dirs.exists(f) for f in spec["files"])

    # --- memory accounting ---------------------------------------------------------
    def used_gb(self):
        own = sum(self.registry.loaders[m]["size_gb"] for m in self.loaded)
        shared = sum(self.registry.shared_loaders[k]["size_gb"] for k in self.shared)
        return own + shared

    def needed_gb(self, model_id):
        spec = self.registry.loaders[model_id]
        new_shared = [k for k in spec["shared"] if k not in self.shared]
        return spec["size_gb"] + sum(self.registry.shared_loaders[k]["size_gb"] for k in new_shared)

    def low_on_ram(self, need_gb):
        if psutil is None:
            return False
        return psutil.virtual_memory().available / 2**30 < need_gb + self.min_free_ram_gb

    def evictable(self, keep):
        return [m for m in self.loaded if m != keep and not self.loaded[m].get("using")]

    def make_room(self, model_id):
        need = self.needed_gb(model_id)
        while True:
            candidates = self.evictable(model_id)
            if not candidates:
                return
            if self.used_gb() + need <= self.max_ram_gb and not self.low_on_ram(need):
                return
            self.unload(candidates[0], "to make room")
            need = self.needed_gb(model_id)

    # --- loading and unloading -----------------------------------------------------
    def get_shared(self, key):
        with self.lock:
            if key not in self.shared:
                self.log(f"[ load shared {key} ]")
                self.shared[key] = self.registry.shared_loaders[key]["loader"]()
            return self.shared[key]

    def get(self, model_id, mark_using=False):
        """The loaded model entry; mark_using=True protects it from unloading until entry['using'] is False."""
        if model_id not in self.registry.loaders:
            raise KeyError(model_id)
        with self.lock:
            lock = self.load_locks.setdefault(model_id, threading.Lock())
        with lock:  # one load per model at a time; other models can load meanwhile
            with self.lock:
                if model_id in self.loaded:
                    self.loaded.move_to_end(model_id)
                    self.last_used[model_id] = time.time()
                    if mark_using:
                        self.loaded[model_id]["using"] = True
                    return self.loaded[model_id]
                self.make_room(model_id)
            start = time.time()
            self.log(f"[ load {model_id} ]")
            entry = self.registry.loaders[model_id]["loader"]()
            if mark_using:
                entry["using"] = True
            with self.lock:
                self.loaded[model_id] = entry
                self.last_used[model_id] = time.time()
                self.log(f"[ loaded {model_id} ] {time.time() - start:.1f}s, about {self.used_gb():.1f} GB of {self.max_ram_gb} GB in use")
                return entry

    def done(self, model_id):
        with self.lock:
            entry = self.loaded.get(model_id)
            if entry is not None:
                entry["using"] = False
                self.last_used[model_id] = time.time()

    def unload(self, model_id, reason=""):
        with self.lock:
            entry = self.loaded.pop(model_id, None)
            self.last_used.pop(model_id, None)
            if entry is None:
                return
            entry.clear()
            del entry
            still_needed = {k for m in self.loaded for k in self.registry.loaders[m]["shared"]}
            for key in [k for k in self.shared if k not in still_needed]:
                del self.shared[key]
            self.log(f"[ unload {model_id} ] {reason}")
        free_gpu_memory()

    def unload_idle(self):
        if not self.idle_seconds:
            return
        now = time.time()
        with self.lock:
            idle = [m for m in self.loaded if not self.loaded[m].get("using") and now - self.last_used.get(m, now) > self.idle_seconds]
        for model_id in idle:
            self.unload(model_id, "idle")

    def start_idle_watcher(self, every_seconds=60):
        def watch():
            while True:
                time.sleep(every_seconds)
                try:
                    self.unload_idle()
                except Exception as e:  # never let the watcher die
                    self.log(f"[ idle watcher ] {e}")
        threading.Thread(target=watch, daemon=True).start()

    def status(self):
        with self.lock:
            return {"loaded": list(self.loaded), "shared": list(self.shared), "used_gb": round(self.used_gb(), 1), "max_ram_gb": self.max_ram_gb}
