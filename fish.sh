#!/bin/bash
# Fishing bot on the CoC_Bot emulator. Examples:  ./fish.sh check   ./fish.sh bait 4   ./fish.sh plan
# Keeps the Mac awake while it runs. Stop after the current cast with: touch STOP
cd "$(dirname "$0")"
./emu.sh || exit 1
export SERIAL=${SERIAL:-emulator-5556}
exec caffeinate -i .venv/bin/python fish.py "$@"
