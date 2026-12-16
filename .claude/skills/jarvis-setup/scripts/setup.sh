#!/bin/bash
set -e
if [ -d JARVIS ]; then
  cd JARVIS
  # EasyTool: Python 3.13 venv
  if [ -f easytool/requirements.txt ]; then
    uv venv -q --allow-existing --python 3.13 easytool/.venv
    uv pip install -q --python easytool/.venv/bin/python -r easytool/requirements.txt
  fi
  # TaskBench: old pins (pandas 1.2.4) need Python 3.9; datasets 2.14 needs pyarrow<15
  if [ -f taskbench/requirements.txt ]; then
    uv venv -q --allow-existing --python 3.9 taskbench/.venv
    uv pip install -q --python taskbench/.venv/bin/python -r taskbench/requirements.txt "pyarrow<15"
  fi
  # HuggingGPT web client (Vue/Vite)
  if [ -f hugginggpt/web/package.json ]; then
    (cd hugginggpt/web && npm install --no-audit --no-fund --loglevel=error)
  fi
fi
