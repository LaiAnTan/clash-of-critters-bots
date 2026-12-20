# coc-artifact-bot

Auto-player for the **Artifact Adventure** event in *Clash of Critters* (Farlight), driven over adb from this Mac.
Owner: Laian. Phone: Android over USB (serial in `.serial`; an emulator is also often attached, so always pass `-s`).
Or no phone: the dedicated `CoC_Bot` emulator (found by AVD name on any port; the runner starts it on 5556, 1080×2400, 6 GB, Play Store). `emulator-5554` is the bulan dev emulator; the bot never uses it.

## Files
- `critters` (also `export-game` / `install-game`: the Play Store hides the game on the emulator, so it's installed from copied files) – the one runner (`./critters help`): picks the device (the only running one, else the CoC_Bot emulator; `--device ID`, `--phone`, `SERIAL=`); `setup` checks screen size, emulator RAM and speed, and the game, sets up `.venv`, wraps bots in `caffeinate -i`. Subcommands: `setup`, `fish`, `artifact`, `screenshot`, `stop`.
- `fish.py` – the Fishing Contest bot. Baits you hold show as a button above Rewards (bottom right) only while you have one; it's absent otherwise (seen 2026-12-12; the count under it is how held baits are read). `home()` gets to the Fishing Contest from the town, Pinball or a closed game; the town's grass fools the cast-button check, so it also requires blue sky. See README.md for usage, strategy and what isn't verified (bait dropping).
- `artifact.py` – the Artifact Adventure bot. `./critters artifact` (play), `--max-runs N`, `--check` (read current screen), `--offline` (run the screen reader over `shots/*.png`, no device).
- `team.py` / `member.py` / `team_test.py` – team bait drops over Tailscale (UDP, stdlib only); design in `docs/designs/2026-12-12-bait-coordination.md`. `./critters team test` runs the scenarios.
- `phone.py` – `Phone`: adb screenshots/taps/swipes, shared by both bots; device from `$SERIAL`.
- `ocr.py` – text recognition → `(text, x0, y0, x1, y1)` in pixels, origin top-left. Apple Vision via `ocrmac` (`fast=True` = quick pass on a half-size copy); tesseract fallback. PP-OCRv6 was tried and removed: slightly slower than Vision on this Mac.
- `artifact_log.csv` – one row per Zobo decision, find and adventure end. `fish_log.csv` – one row per cast.
- `shots/` – reference screenshots (1080×2412): start, advance, artifact, zobo, ended, backpack, collections. The bot also saves `popup_unread_*`, `zobo_unread_*`, `unknown_*` here when it stops.

## Game rules (read off the in-game Rules screen)
- Each advance costs torches = multiplier; silver = artifact value × multiplier; team score (codex) keeps each artifact's best **raw** value. So silver/torch is multiplier-independent and x1 maximises team score. Play x1.
- Loot stage = stage + (torch level − 1) × 2. Torch level comes from silver (live: L3 1.9M, L4 5M, L5 14M). Torch level raises rarity (more red/gold), not grade; grade odds are fixed (normal D/C/B/A/S 30/30/30/9/1, behind a Zobo 0/40/40/18/2).
- Zobo after 2–6 advances (25/37.5/26.25/9/2.25%). Win chance fixed by type (90, 80, 70, 55, 50, 45, 40, 30, 25 Shaman, 20 Pharaoh) + friend support +5/+8/+10. Retreat keeps everything and refunds that room; a lost fight ends the run and loses 1–3 artifacts.
- Buffs: Rule of Threes (next find ×3), Golden Touch (next find is S), Divine Protection (no Zobo for 3 advances).

## Strategy in artifact.py (from a Monte Carlo study)
- `FIGHT_BAR = 0`: always fight when no record is in the pack (2026-12-20 sim from the real codex: +0.1-0.4% vs 50). Shown chance already includes the friend bonus; the bot adds base + bonus when shown as "55% +8%".
- If the backpack holds any new team record (`MIN_GAIN` = 1) over the codex, only fight at ≥ `PROTECT_BAR` (90), else retreat. Was 500; a 2026-12-20 sweep from a 60,400 codex (ceiling 65,836 = sum of max values) gave +1–2.5% team score for 1.
- Backpack is tracked from artifact popups (name + value); codex read from Collections at start and every `CODEX_REFRESH_RUNS` (10) adventures (scrolls; needs all 20 types).
- Team at time of handoff: score 53,990, rank 16; rank 1 at 59,906. Gap is in reds: Tutankhamun Mask 7,727 (best seen 9,933), Gold Scarab 7,596 (9,781), Sacred Scepter 6,757 (9,028), plus Obsidian Cat Statue 3,995 (4,958).

## How the bot reads screens
- Classify by text: `in the way`/`win chance` → zobo; `ended`+`earnings` → ended; `tap anywhere` → popup; `records your team`/`total value` → collections; `adventure stage` → advance; `collections`+`start` → start. Zobo also detected by pixels (blue Fight button at (790,1960), white caption at (140,2050)).
- Tap points (1080×2412, scaled to real size): start (580,2130), collections (110,2130), advance (540,2060), retreat (270,1960), fight (790,1960), accept (540,2262), continue (540,1700), close (540,2340). "Claim now" (buff rooms inside an adventure) is tapped wherever it is found. On the rewards track only torch tiers are claimed.
- Must read before continuing: artifact popups are read until the same name+value is seen twice; unreadable popups or win chances stop the bot with a saved screenshot.
- Persistent bottom status line: team score start → now, split into "from this bot" vs "from teammates".

## Known gaps / next steps
- Gold/red artifact popups use a different layout (name near the top, value under the picture); reader is layout-agnostic but was not verified on a real gold popup.
- Friend-bonus win chance ("55% +8%") parsing not verified on a real screenshot (`./critters screenshot zobo_bonus`).
- Chest/buff popups are recognised by keywords only.
- Possible speed-up: recognise the Advance screen by pixels and skip text recognition there.
- No "Save and leave" to wait for offline teammates.
- Note: automating play may break the game's terms; the owner accepted that risk.
