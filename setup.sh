#!/bin/bash
# One-time setup: a private Python environment with Pillow, numpy and Apple's built-in text recognition.
cd "$(dirname "$0")"
python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q pillow numpy ocrmac \
 && echo "Setup done. Next: ./run.sh --offline   (checks it can read your screenshots)"
