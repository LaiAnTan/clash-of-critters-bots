#!/bin/bash
# Starts the CoC_Bot emulator (emulator-5556) if it isn't running and waits until it has booted.
SDK="$HOME/Library/Android/sdk"; ADB="$SDK/platform-tools/adb"; S=emulator-5556
if [ "$("$ADB" -s $S shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != 1 ]; then
  echo "Starting the CoC_Bot emulator..."
  nohup "$SDK/emulator/emulator" -avd CoC_Bot -port 5556 -no-boot-anim >/dev/null 2>&1 &
  for _ in $(seq 1 60); do
    [ "$("$ADB" -s $S shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break; sleep 3
  done
  [ "$("$ADB" -s $S shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] || { echo "Emulator did not boot"; exit 1; }
fi
"$ADB" -s $S shell svc power stayon true   # screen stays on while the bot plays
