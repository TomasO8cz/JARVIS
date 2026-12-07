"""Writes hugginggpt/server/configs/config.user.yaml: config.pc.yaml with this PC's and this user's settings.

Comments are kept (ruamel.yaml), so the file stays readable and Jarvis Hub can edit it.
On an update the new config.pc.yaml is the base and every value the user had set is kept.

Runs in Jarvis' Python environment (.venv), where ruamel.yaml is installed:
    python -m jarvis_setup.configgen --base configs/config.pc.yaml --out configs/config.user.yaml --plan plan.json
"""
import argparse
import json
import os
import shutil
import sys
import time

# Keys the installer always sets from the plan (and on every re-install), as paths.
PLAN_KEYS = {
    ("assistant_name",): "name",
    ("language",): "language",
    ("subscriptions", "claude"): "claude",
    ("subscriptions", "chatgpt"): "chatgpt",
    ("local_deployment",): "deployment",
    ("models_dirs",): "models_dirs",
    ("device",): "device",
    ("lazy_loading", "max_ram_gb"): "lazy_ram_gb",
    ("apps", "timezone"): "timezone",
}
# Set to `auto` on a new install, so the server picks them from subscriptions and hardware (tiers.py).
AUTO_KEYS = [("primary_provider",), ("anthropic", "backend"), ("local", "model"), ("local", "vision_model"),
             ("routing", "stages"), ("routing", "budget", "weekly_budget_usd")]
# Values that are personal to whoever wrote config.pc.yaml and must not be copied to another user.
PERSONAL_DEFAULTS = {
    ("apps", "email_to_calendar", "watch", "allowed_senders"): [],
    ("apps", "email_to_calendar", "watch", "enabled"): False,
    ("apps", "icloud", "apple_id"): None,
    ("apps", "icloud", "enabled"): False,
    ("apps", "iphone", "contacts"): {},
    ("apps", "launcher", "aliases"): {},
    ("modes", "game", "games"): [],
    ("modes", "phone", "topic"): None,
    ("huggingface", "token"): "",
    ("comms", "owner_name"): None,
    ("comms", "calls", "public_url"): None,
    ("comms", "calls", "phone", "enabled"): False,
    ("comms", "calls", "phone", "account_sid"): None,
    ("comms", "calls", "phone", "auth_token"): None,
    ("comms", "calls", "phone", "from_number"): None,
    ("comms", "calls", "phone", "to_number"): None,
    ("comms", "proactive", "email", "vip"): [],
    ("comms", "proactive", "email", "urgent_senders"): [],
    ("comms", "proactive", "calendar", "call_keywords"): [],
}


def yaml():
    from ruamel.yaml import YAML
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml().load(f)


def dump(doc, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        yaml().dump(doc, f)
    os.replace(tmp, path)


def get(doc, path, default=None):
    node = doc
    for key in path:
        if not hasattr(node, "get") or key not in node:
            return default
        node = node[key]
    return node


def put(doc, path, value):
    from ruamel.yaml.comments import CommentedMap, CommentedSeq
    node = doc
    for key in path[:-1]:
        if key not in node or not hasattr(node[key], "get"):
            node[key] = CommentedMap()
        node = node[key]
    if isinstance(value, list):
        seq = CommentedSeq(value)
        if all(not isinstance(v, (dict, list)) for v in value) and len(str(value)) < 80:
            seq.fa.set_flow_style()
        value = seq
    elif isinstance(value, dict):
        value = CommentedMap(value)
    node[path[-1]] = value


def overlay(base, old, path=()):
    """Copies every value of the old user config onto the new base (user changes win)."""
    for key, value in old.items():
        if hasattr(value, "items") and hasattr(base.get(key), "items"):
            overlay(base[key], value, path + (key,))
        else:
            base[key] = value
    return base


def apply_plan(doc, plan, new_install):
    values = dict(plan)
    values["deployment"] = plan["tier"] if plan["tier"] in ("minimal", "standard", "full") else "minimal"
    for path, key in PLAN_KEYS.items():
        if values.get(key) is not None and (get(doc, path[:-1]) is not None or len(path) == 1):
            put(doc, path, values[key])
    if new_install:
        for path in AUTO_KEYS:
            parent = doc if len(path) == 1 else get(doc, path[:-1])
            if hasattr(parent, "get"):
                put(doc, path, "auto")
        for path, value in PERSONAL_DEFAULTS.items():
            parent = get(doc, path[:-1])
            if hasattr(parent, "get") and path[-1] in parent:
                put(doc, path, value)
    # Without a local expert model for a task, it runs online (free services only unless allowed).
    if plan["tier"] == "none":
        put(doc, ("online", "enabled"), True)
    return doc


def generate(base_path, out_path, plan):
    new_install = not os.path.exists(out_path)
    doc = load(base_path)
    if not new_install:
        old = load(out_path)
        backups = os.path.join(os.path.dirname(out_path), "backups")
        os.makedirs(backups, exist_ok=True)
        shutil.copy2(out_path, os.path.join(backups, f"config.user.{time.strftime('%Y%m%d-%H%M%S')}.yaml"))
        doc = overlay(doc, old)
    if plan:
        apply_plan(doc, plan, new_install)
    dump(doc, out_path)
    return doc


def set_values(out_path, pairs):
    """Small changes after sign-in, e.g. apps.icloud.enabled=true."""
    doc = load(out_path)
    for dotted, value in pairs:
        put(doc, tuple(dotted.split(".")), value)
    dump(doc, out_path)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--base", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--plan", help="plan.json from the installer; without it only an update merge")
    p.add_argument("--set", nargs="*", default=[], help="key.path=json-value")
    a = p.parse_args(argv)
    if a.set:
        set_values(a.out, [(kv.split("=", 1)[0], json.loads(kv.split("=", 1)[1])) for kv in a.set])
        return 0
    plan = None
    if a.plan:
        with open(a.plan, encoding="utf-8") as f:
            plan = json.load(f)
    generate(a.base, a.out, plan)
    print(f"config: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
