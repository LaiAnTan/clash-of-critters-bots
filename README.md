# Clash of Critters bots

Two auto-players for event modes in *Clash of Critters*. They run on a Mac and control an Android phone or emulator over `adb`: they take screenshots, read them, and tap.

| Bot | Event | What it does |
|---|---|---|
| `fish.py` | Fishing Contest | Casts, plays the reel-in mini-game, claims rewards, follows the team bait plan |
| `artifact.py` | Artifact Adventure | Advances, decides fight or retreat at each Zobo, protects valuable finds |

Both bots play at x1 by default, because the team score counts each catch's raw value and x1 gives the most catches. They never buy anything or enter a password.

> Automating play may go against the game's terms. Use it at your own risk.

## How it works

```mermaid
flowchart LR
  S[Screenshot over adb] --> R[Read the screen<br/>text recognition + pixel checks]
  R --> D[Decide<br/>strategy rules]
  D --> T[Tap over adb]
  T --> S
```

- **Reading the screen.** Text is read with Apple's built-in text recognition (Vision), which is why the bots need a Mac. Things that text recognition can't read reliably are recognised by pixels instead: the colour of the cast button, the moving float in the mini-game, and the multiplier coin (compared against pictures in `ref/`).
- **Tap positions** are written for a 1080×2400 screen and scaled to the real screen size. Other aspect ratios may need new positions.
- **When it gets lost**, a bot saves a screenshot to `shots/` and stops rather than tapping blindly.

## Dependencies

| What | Version | Needed for | How to get it |
|---|---|---|---|
| macOS | any recent | both bots: text recognition uses Apple Vision, built into macOS | |
| Python | 3.10 or newer | everything | python.org, or `brew install python` |
| Android Studio (adb + emulator) | any recent | both bots | developer.android.com |
| Pillow | 13.0 | both bots: reading screenshots | `./critters setup` |
| numpy | 2.5 | both bots: pixel checks | `./critters setup` |
| ocrmac | 1.0 | both bots: Python access to Apple Vision (brings `pyobjc`) | `./critters setup` |
| Tailscale | any recent | team bait drops only: connects teammates' Macs | tailscale.com/download (see [Team setup](#team-setup-optional-for-team-bait-drops)) |

Team bait drops and the member app use only Python's standard library, so a teammate who fishes by hand needs just Python and Tailscale. Optional: `tesseract` and `pytesseract` as a fallback text reader (untested on these screens).

## Setup (Mac)

### Bot setup

Once per Mac (Apple Silicon, M1 or newer):

1. **Install Android Studio** from developer.android.com, and in its Device Manager create an emulator: a phone at **1080×2400** with a **Google Play** system image. Any name works; `CoC_Bot` is the default the runner looks for.
2. **Install the game.** The Play Store hides Clash of Critters on Google's emulator, so a teammate who has it sends you their copy:
   - They run `./critters export-game` and send you the `critters-game-<version>.zip` it makes (about 190 MB, privately, e.g. AirDrop).
   - You run `./critters install-game critters-game-<version>.zip`, open the game and switch to your own account in its account menu. If you play with Apple / Game Center on an iPhone, link another login there first; Apple's may not exist on Android.
   - The emulator never updates the game by itself: after a game update, repeat this with the new version.
3. **Run setup:**
   ```bash
   ./critters setup
   ```
   It installs the Python packages, finds (or starts) the emulator, and checks the screen size, the emulator's speed and that the game is installed. If the emulator has too little memory it offers to raise it (the emulator restarts).

Then, every time: **open the game on any screen and run `./critters fish`.** The bot opens the Fishing Contest itself (from the town, Pinball, or with the game closed) and closes shop offers on the way without buying anything.

> **Turn off Low Power Mode** (System Settings → Battery, both "on battery" and "on power adapter") and keep the Mac plugged in. Low Power Mode slows the emulator enough that the bot misses the reel-in mini-game: on an M4, screenshots went from about 0.4 s to 1 s each and the bot stopped tapping. To check: `time (for i in 1 2 3 4 5; do adb exec-out screencap -p >/dev/null; done)` with the game open should take about 2–2.5 s.

With one device running, the runner uses it. With several, pick one with `--device <id>` (ids from `adb devices`). A USB phone with USB debugging on works too: `./critters --phone fish`.

### Team setup (optional, for team bait drops)

Hand players only need this part plus Python 3.10 or newer; they can skip the bot setup above.

**1. Tailscale** connects the teammates' Macs as if they were on one network, wherever they are. It's free for small teams.

1. One person (the team owner) creates a Tailscale account at tailscale.com and installs the app: tailscale.com/download, or "Tailscale" in the Mac App Store.
2. The owner invites everyone else: Tailscale admin console → **Users** → **Invite users**, by email or invite link.
3. Each teammate installs the app and signs in through the invite, so all Macs join the owner's network (tailnet).
4. Each teammate notes their Mac's Tailscale name. It's in the Tailscale menu bar icon under **This device**, or on the admin console's **Machines** page (for example `jy-mac`).
5. Check two Macs can reach each other: `ping jy-mac` from another teammate's Mac. If the name doesn't resolve, turn on **MagicDNS** in the admin console under **DNS** (it's on by default for new accounts).
6. The first time a bot or member app runs, macOS may ask whether Python may accept incoming network connections. Click **Allow**, or teammates won't hear this Mac.

**2. The team file**

1. One person makes it, listing each teammate's name and their Mac's Tailscale name:
   ```bash
   ./critters team init laian=laians-macbook jy06=jy-mac lts=lts-imac
   ```
   Optionally set `"event_ends": "2026-12-13T22:00:00+08:00"` in `team.json` to turn on the last-hour rule.
2. They send `team.json` to each teammate privately. It holds the team key, so it's never committed.
3. Each teammate puts it in their copy of the repo. The bot works out which teammate it is from the Mac's name (Tailscale names a Mac after it). If it can't, or guesses wrong, set it with `./critters team me jy06`.
4. Check the logic works: `./critters team test` (no emulator or network needed).

## The runner

Everything goes through one script, `critters`:

```bash
./critters setup                    # one-time checks; fixes what it can
./critters fish                     # play the Fishing Contest (the team plan)
./critters fish bait N | check      # fish at x1 until N baits | print what the bot reads
./critters artifact [--check|--offline|--max-runs N]   # Artifact Adventure bot
./critters team init|me|test        # team bait drops (see below)
./critters member                   # join team bait drops while fishing by hand
./critters export-game              # zip the installed game's files for a teammate
./critters install-game <zip>       # install the game from that zip
./critters screenshot <name>        # save the screen to shots/<name>.png
./critters stop                     # stop a running bot after its current step
```

It uses the only running device, or starts the `CoC_Bot` emulator (another name: `AVD=<name>`), keeps its screen on, and keeps the Mac awake while a bot plays. Put `--phone` first to use a USB phone instead (`./critters --phone fish`); its id is saved in `.serial`. Put `--device <id>` first to use any device by its id from `adb devices` (`./critters --device emulator-5554 fish`); `SERIAL=<id>` does the same.

## Fishing bot (`fish.py`)

Open the game on any screen, then:

```bash
./critters fish            # play the team plan until rods run out (same as: fish plan)
./critters fish bait 4     # fish at x1 until 4 baits are caught, then stop
./critters fish check      # print what the bot reads on the current screen: button, rods, luck, multiplier, baits held
```

**The plan** (from a simulation of the event's published odds):
- Fish at x1. Hold baits until the team has 4, then drop all 4 together.
- While 4 baits are active (10 minutes), fish at x20 until the next rod upgrade: Purple under 2,500 rods, Gold from 2,500 to 4,000. With 3 active, x20 is still fine; with 1 or 2, use x1.
- `FISH_UNTIL=gold ./critters fish` keeps x20 during bait until the Gold rod whatever your rod count (or `purple`).
- Claim rod upgrades as soon as they unlock. With 1,000 rods or fewer, fish x1 the whole time.
- Luck = rod level + active baits. A bait is about 1 in 333 rods.

**What it does each cast:**
- Checks the multiplier coin matches the plan before casting, and refuses to cast if it can't confirm it.
- Taps when the fish bites. If the reel-in mini-game starts, it watches only the bar's rows (cut out on the device, about 15 frames a second instead of 3 for full screenshots), measures the float's speed, and taps just before the float reaches the middle of the yellow zone. The zone moves after each hit, so it repeats until the fish is landed. Each tap is logged to `minigame_log.csv` as a hit or miss (86% hits over the first 28 judged taps).
- Reads the catch popup: species and weight. At the start it reads the team's Collections (best weight per species and the total value), and logs every catch that beats a team record. A catch more than 5x the team record is treated as a misread: logged as IGNORED, with the popup saved to `shots/`.
- Closes catch popups by tapping the empty top of the screen, not the bottom, where the event's own X would take it back to Pinball.
- Claims rewards when the red dot shows, pressing only green buttons labelled Claim, Confirm, OK and similar. Shop buttons with prices are never pressed.
- Finds its way to the Fishing Contest at the start and whenever it ends up elsewhere, even mid-cast (it notices within a few seconds, without tapping anything on Pinball): opens the game if it's closed, goes town → Pinball → Fishing Contest (it finds the event's tile by its picture, since the tile moves up and down as other events come and go), and closes shop offers with their X. If the game says it's logged in on another device, it stops and tells you rather than pressing Restart (that would log your phone out). On a screen it doesn't recognise (another event), or if the tile isn't on Pinball, it stops without tapping and saves a screenshot.

**Files it writes:** `fish_log.csv` (one row per cast: time, cast and mini-game seconds, taps, multiplier, luck, rods, species, kg, record), and screenshots in `shots/` when something can't be read.

**Tunable numbers** are at the top of `fish.py`: `PLAN` (multiplier and thresholds), mini-game timing (`FRAME_AT`, `TAP_LAG`, `AIM`, `TAP_PAUSE`; tune them from `minigame_log.csv`), `SUSPECT_JUMP` (the misread guard), and tap positions.

**Baits held** are read from the number on the bait button above Rewards (it only shows while you hold one), so nothing is stored between runs.

**Not verified yet:** dropping baits (`drop_baits`). It taps the bait button and checks the count went down; this hasn't been tried with a real bait. If the count doesn't drop, it says so, saves a screenshot and reports what it dropped. Set `FISH_PRETEND_DROP=1` to test drops without tapping.

## Team bait drops

A bait gives the whole team +1 luck for 10 minutes, up to 4 at once, so it pays to drop 4 together. With `team.json` present, `./critters fish` coordinates with teammates' bots over the network: when the team holds 4 baits between them and none are active, they agree who drops what and drop at the same moment. In a simulation of 4 players with about 3,100 rods each, this gave 15% more full windows than each bot waiting for 4 of its own, and they started earlier.

```mermaid
sequenceDiagram
  participant A as Leader bot
  participant B as Bot
  participant C as Hand player (member app)
  A->>B: call: A drops 2, B 1, C 1, in 30 s
  A->>C: call
  B-->>A: ack
  C-->>A: ack (pressed Enter)
  A->>B: go
  A->>C: go
  Note over A,C: at the agreed time each drops its share
```

- **The leader** is whichever bot is online with the first name alphabetically. If that Mac goes offline, the next one takes over.
- **Plans use bots first.** A hand player is only asked when the bots can't reach 4, and gets 2 minutes' notice instead of 30 seconds.
- **Teammates outside the system can't break anything.** Someone who runs nothing is simply not counted. If someone drops baits on their own, the bots top them up to 4 when they can, and never push the team over 4.
- **If nobody answers for 5 minutes**, the bot goes back to waiting for 4 of its own.
- **In the last hour of the event** (set `event_ends` in `team.json`), the team drops whatever it holds.
- Every call is logged to `team_log.csv`.

Set it up with [Team setup](#team-setup-optional-for-team-bait-drops). Then bots run `./critters fish` as usual. Hand players run `./critters member`, type `+` each time they catch a bait, and press Enter when a drop call pops up.

To check the logic on one Mac without an emulator, run `./critters team test`. It plays out 22 situations with pretend teammates (pooling, an offline teammate, outsiders dropping, lost messages, two leaders at once, hand players who don't answer).

## Artifact Adventure bot (`artifact.py`)

Open the Artifact Adventure start screen, then:

```bash
./critters artifact --check        # print what the bot reads on the current screen
./critters artifact --max-runs 5   # play 5 adventures
./critters artifact                # play until torches run out
./critters artifact --offline      # test the screen reader on the screenshots in shots/ (no device)
```

**The strategy:**
- At a Zobo with no new record in the pack, always fight (`FIGHT_BAR` = 0): a loss costs the team score nothing, a win reaches rarer rooms. Retreating keeps everything and refunds the room.
- If the backpack holds any new team record (`MIN_GAIN` = 1 point over the codex), only fight at `PROTECT_BAR` (90%) or higher. Near the codex ceiling even a small record is worth keeping: in a simulation from a 60,400 codex this scored 1–2.5% more team score than protecting only records worth 500 or more.
- The codex (team records) is read from Collections at the start and every 10 adventures.

It logs every decision to `artifact_log.csv`.

## Files

| File | What it is |
|---|---|
| `critters` | The runner: picks the device, sets up Python, starts a bot |
| `fish.py` | Fishing Contest bot |
| `artifact.py` | Artifact Adventure bot |
| `phone.py` | The device over adb: screenshots, taps, swipes. Shared by both bots |
| `team.py` | Team bait drops: the network link between teammates, the leader and drop-plan rules, `team.json` |
| `member.py` | The terminal app for teammates who fish by hand |
| `team_test.py` | Pretend teammates on one Mac that check the team rules (`./critters team test`) |
| `ocr.py` | Text recognition: returns `(text, x0, y0, x1, y1)` boxes. Apple Vision by default, tesseract as a fallback |
| `sim/` | Artifact Adventure simulations behind the fight rules: the model, the sweeps and their results ([write-up](docs/artifact-simulation.md)) |
| `ref/` | Pictures of the fishing multiplier coin (x1 … x200), used to tell which multiplier is set |
| `shots/` | A few reference screenshots. Runtime screenshots land here too but aren't committed |

## Not done

- **Dropping baits on screen** isn't verified: the bait button hasn't been seen yet.
- **Team bait drops across real Macs** haven't been tried yet. The logic is tested on one Mac (`./critters team test`), not yet over Tailscale between teammates.
- **Windows or Linux:** text recognition uses Apple Vision through `ocrmac`. Another OS would need a different engine in `ocr.py` (tesseract is already a fallback, but untested on these screens).
