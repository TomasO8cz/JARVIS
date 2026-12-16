"""Undo Jarvis' last PC change while Jarvis is not running (the Hub calls this; run in hugginggpt/server).

    python ../hub/pc_undo.py --config configs/config.user.yaml
"""
import argparse
import logging
import os
import sys

import yaml


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/config.user.yaml")
    args = parser.parse_args()
    server = os.getcwd()
    sys.path.insert(0, server)
    with open(args.config, encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    import pc_control
    settings = {"language": config.get("language", "cs"), **(config.get("pc_control") or {})}
    pc = pc_control.PCControl(settings, logging.getLogger("hub-undo"), server)
    print(pc.undo_last())


if __name__ == "__main__":
    main()
