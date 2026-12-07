#!/bin/bash
# Downloads only the files Jarvis loads (about 30 GB for the full tier).
# Usage: bash download.sh [--tier full|standard|minimal] [--dir /path/to/models]
cd "$(dirname "$0")" && python download.py "$@"
