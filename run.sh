#!/bin/bash
# Run the bot. Examples:  ./run.sh --offline   ./run.sh --check   ./run.sh --max-runs 5   ./run.sh
# Add --emu (first) to play on the CoC_Bot emulator instead of the phone: ./run.sh --emu --check
# Keeps the Mac awake while it runs.
cd "$(dirname "$0")"
if [ "$1" = "--emu" ]; then
  shift; ./emu.sh || exit 1; export SERIAL=emulator-5556
fi
if ! .venv/bin/python -c "import PIL, numpy, ocrmac" 2>/dev/null; then
  echo "Setting up the Python environment first..."; ./setup.sh || exit 1
fi
exec caffeinate -i .venv/bin/python bot.py "$@"
