#!/bin/bash
# Saves one phone screenshot into ./shots. Usage: ./capture.sh <name>   e.g. ./capture.sh zobo
# Picks the phone automatically; override with: SERIAL=<id> ./capture.sh <name>
cd "$(dirname "$0")"
ADB=$(command -v adb || echo "$HOME/Library/Android/sdk/platform-tools/adb")
[ -x "$ADB" ] || { echo "adb not found"; exit 1; }
if [ -z "$SERIAL" ]; then
  [ -f .serial ] && SERIAL=$(cat .serial)
fi
if [ -z "$SERIAL" ]; then
  echo "Connected devices:"; "$ADB" devices -l | sed '1d;/^$/d'
  PHONES=$("$ADB" devices | awk 'NR>1 && $2=="device" && $1 !~ /^emulator-/ {print $1}')
  N=$(echo "$PHONES" | grep -c .)
  if [ "$N" = 1 ]; then SERIAL=$PHONES; echo "$SERIAL" > .serial; echo "Using phone $SERIAL"
  else echo "Found $N phones (not emulators). Re-run as: SERIAL=<id from the list above> ./capture.sh $1"; exit 1; fi
fi
NAME=${1:-shot_$(date +%H%M%S)}
"$ADB" -s "$SERIAL" exec-out screencap -p > "shots/$NAME.png" && echo "Saved shots/$NAME.png ($(wc -c < "shots/$NAME.png") bytes)"
