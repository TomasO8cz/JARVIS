"""Loading a JARVIS config, with `base:` so the Mac config only says what differs.

    # configs/config.mac.yaml
    base: config.pc.yaml   # relative to this file
    local:
      model: auto

Mappings are merged key by key; lists and values in the overlay replace the base's. A base
can have its own base. `base` itself is removed from the result.
"""
import os

import yaml


def deep_merge(base, overlay):
    out = dict(base or {})
    for key, value in (overlay or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def resolve_auto(config, info=None):
    """`local.model`, `local.context_length` and `local_deployment` set to "auto" become the values
    of this computer's hardware tier (jarvis_platform/hardware.py). Detection runs only if needed."""
    local = config.get("local") if isinstance(config.get("local"), dict) else {}
    wanted = [str(local.get("model")).lower() == "auto", str(local.get("context_length")).lower() == "auto",
              str(config.get("local_deployment")).lower() == "auto"]
    if not any(wanted):
        return config
    from .hardware import recommend
    tier = recommend(info)
    if wanted[0]:
        local["model"] = tier["model"]
    if wanted[1]:
        local["context_length"] = tier["context_length"]
    if wanted[2]:
        config["local_deployment"] = tier["local_deployment"]
    config["hardware_tier"] = tier
    return config


def load_config(path, _seen=None, resolve=True):
    path = os.path.abspath(path)
    seen = set(_seen or ())
    if path in seen:
        raise ValueError(f"config base loop at {path}")
    seen.add(path)
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    base = data.pop("base", None)
    if base:
        base_path = base if os.path.isabs(base) else os.path.join(os.path.dirname(path), base)
        data = deep_merge(load_config(base_path, seen, resolve=False), data)
    return resolve_auto(data) if resolve else data


def default_config_path(server_dir=None):
    """configs/config.mac.yaml on a Mac, configs/config.pc.yaml elsewhere."""
    from . import is_mac
    name = "config.mac.yaml" if is_mac() else "config.pc.yaml"
    return os.path.join(server_dir, "configs", name) if server_dir else os.path.join("configs", name)
