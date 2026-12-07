"""Reading and writing Jarvis' YAML config safely.

- Comments and key order are kept (ruamel.yaml round trip), so the explanations in
  config.pc.yaml stay in config.user.yaml after every change.
- Before each write the old file is copied to configs/backups/ (the newest KEEP_BACKUPS stay).
- The new text is written to a temporary file, parsed again and only then moved over the
  old file (os.replace), so a crash or a full disk never leaves a half-written config.
"""
import datetime as dt
import io
import os
import shutil
import threading

from ruamel.yaml import YAML
import yaml as pyyaml
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

KEEP_BACKUPS = 30
_MISSING = object()


def _yaml():
    y = YAML()  # round trip
    y.preserve_quotes = True
    y.width = 4096  # never re-wrap the long prompt lines
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def split(path):
    return [p for p in str(path).split(".") if p]


def get_path(data, path, default=None):
    node = data
    for key in split(path):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def to_plain(value):
    """ruamel's CommentedMap/Seq -> plain dict/list (for JSON)."""
    if isinstance(value, dict):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(v) for v in value]
    if hasattr(value, "isoformat"):  # dates in except_dates, cycle_start
        return value.isoformat()
    if value is not None and type(value).__name__ in ("ScalarFloat",):
        return float(value)
    if value is not None and type(value).__name__ in ("ScalarInt",):
        return int(value)
    if value is not None and type(value).__name__ in ("ScalarBoolean",):
        return bool(value)
    if isinstance(value, str):
        return str(value)
    return value


def _scalar(value):
    """Quote strings that a YAML 1.1 reader (PyYAML, used by Jarvis) would read as something else:
    "08:00" would become 480 (base 60), "yes" True, "1.5" a float, "" None, "2026-09-01" stays a str here."""
    if not isinstance(value, str):
        return value
    if value == "":
        return value
    try:
        parsed = pyyaml.safe_load(value)
    except pyyaml.YAMLError:
        return DoubleQuotedScalarString(value)
    if not isinstance(parsed, str) or parsed != value:
        if _is_date(value):
            return value  # dates (cycle_start, except_dates) are meant to load as dates
        return DoubleQuotedScalarString(value)
    return value


def _is_date(value):
    try:
        dt.date.fromisoformat(value)
        return len(value) == 10
    except ValueError:
        return False


def _to_yaml(value, flow_lists=True):
    """Plain JSON value -> ruamel node; short lists of scalars stay on one line like in config.pc.yaml."""
    if isinstance(value, dict):
        m = CommentedMap()
        for k, v in value.items():
            m[k] = _to_yaml(v, flow_lists)
        if flow_lists and all(not isinstance(v, (dict, list)) for v in value.values()) and len(value) <= 6:
            m.fa.set_flow_style()
        return m
    if isinstance(value, list):
        s = CommentedSeq(_to_yaml(v, flow_lists) for v in value)
        if flow_lists and all(not isinstance(v, (dict, list)) for v in value):
            s.fa.set_flow_style()
        return s
    return _scalar(value)


def _assign(node, key, value):
    """Put a plain value under node[key], keeping the old node (and its comments) where possible."""
    old = node.get(key, _MISSING)
    if isinstance(old, dict) and isinstance(value, dict):
        for k in [k for k in old.keys() if k not in value]:
            del old[k]
        for k, v in value.items():
            _assign(old, k, v)
        return
    scalars = isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value)
    if isinstance(old, CommentedSeq) and scalars:
        flow = old.fa.flow_style() or len(old) == 0  # an empty list is written as []
        old[:] = [_scalar(v) for v in value]  # keeps the comment
        if flow:
            old.fa.set_flow_style()
        return
    if isinstance(old, CommentedSeq) and isinstance(value, list) and not old.fa.flow_style():
        old[:] = [_to_yaml(v) for v in value]  # e.g. close_apps rules: keeps the list's comments
        return
    if old is not _MISSING and old == value and type(old) is type(value):
        return  # unchanged: keep quoting and formatting
    node[key] = _to_yaml(value)


def set_path(data, path, value):
    """Set a dotted key, creating the parent maps; keeps the comment after the old value."""
    keys = split(path)
    node = data
    for key in keys[:-1]:
        nxt = node.get(key) if isinstance(node, dict) else None
        if not isinstance(nxt, dict):
            nxt = CommentedMap()
            node[key] = nxt
        node = nxt
    _assign(node, keys[-1], value)


def delete_path(data, path):
    keys = split(path)
    node = get_path(data, ".".join(keys[:-1])) if len(keys) > 1 else data
    if isinstance(node, dict) and keys[-1] in node:
        del node[keys[-1]]


class ConfigStore:
    """One YAML file (config.user.yaml or remote/config.yaml) with backups."""

    def __init__(self, path, template=None, backup_dir=None, backup_prefix=None):
        self.path = os.path.abspath(path)
        self.prefix = (backup_prefix or os.path.splitext(os.path.basename(self.path))[0]) + "."
        self.template = os.path.abspath(template) if template else None
        self.backup_dir = backup_dir or os.path.join(os.path.dirname(self.path), "backups")
        self.lock = threading.RLock()
        self.yaml = _yaml()

    # --- reading ---------------------------------------------------------------------
    def exists(self):
        return os.path.isfile(self.path)

    def ensure(self):
        """Create the file from the template when it is missing. Returns True if it was created."""
        with self.lock:
            if self.exists():
                return False
            if not self.template or not os.path.isfile(self.template):
                raise FileNotFoundError(self.path)
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            shutil.copyfile(self.template, self.path)
            return True

    def load(self):
        with self.lock:
            if not self.exists():
                if self.template and os.path.isfile(self.template):
                    with open(self.template, encoding="utf-8") as f:
                        return self.yaml.load(f) or CommentedMap()
                return CommentedMap()
            with open(self.path, encoding="utf-8") as f:
                data = self.yaml.load(f)
            return data if data is not None else CommentedMap()

    def plain(self):
        return to_plain(self.load())

    # --- writing ---------------------------------------------------------------------
    def dump(self, data):
        buf = io.StringIO()
        self.yaml.dump(data, buf)
        return buf.getvalue()

    def backup(self, reason="change"):
        if not self.exists():
            return None
        os.makedirs(self.backup_dir, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        target = os.path.join(self.backup_dir, f"{self.prefix}{stamp}.{reason}.yaml")
        shutil.copy2(self.path, target)
        self.prune_backups()
        return target

    def backups(self):
        if not os.path.isdir(self.backup_dir):
            return []
        out = []
        for name in os.listdir(self.backup_dir):
            rest = name[len(self.prefix):]
            if name.startswith(self.prefix) and name.endswith(".yaml") and rest[:1].isdigit():
                p = os.path.join(self.backup_dir, name)
                out.append({"name": name, "size": os.path.getsize(p),
                            "time": dt.datetime.fromtimestamp(os.path.getmtime(p)).isoformat(timespec="seconds")})
        return sorted(out, key=lambda b: b["name"], reverse=True)

    def prune_backups(self):
        for old in self.backups()[KEEP_BACKUPS:]:
            try:
                os.remove(os.path.join(self.backup_dir, old["name"]))
            except OSError:
                pass

    def write(self, data, reason="change"):
        """Back up, write atomically, verify. Returns the backup path."""
        with self.lock:
            text = self.dump(data)
            # parse the new text again: never save something Jarvis could not read
            check = _yaml().load(text)
            if not isinstance(check, dict):
                raise ValueError("config would not be a YAML map")
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            backup = self.backup(reason)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            return backup

    def update(self, changes, deletes=(), reason="change"):
        """changes: {dotted.path: value}. Applied to the round-trip document and written once."""
        with self.lock:
            data = self.load()
            for path, value in changes.items():
                set_path(data, path, value)
            for path in deletes:
                delete_path(data, path)
            return self.write(data, reason)

    def restore(self, name):
        with self.lock:
            safe = os.path.basename(name)
            src = os.path.join(self.backup_dir, safe)
            if not os.path.isfile(src) or safe != name:
                raise FileNotFoundError(name)
            with open(src, encoding="utf-8") as f:
                data = _yaml().load(f)
            if not isinstance(data, dict):
                raise ValueError("backup is not a YAML map")
            self.backup("before-restore")
            tmp = self.path + ".tmp"
            shutil.copyfile(src, tmp)
            os.replace(tmp, self.path)
