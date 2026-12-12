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

## Setup (Mac)

1. **Install Android Studio** from developer.android.com. It brings `adb` and the emulator. The scripts expect the Android SDK in `~/Library/Android/sdk`.
2. **Create the emulator.** In Android Studio → Device Manager, create a device named `CoC_Bot`: a phone profile at 1080×2400, a Google Play system image, and about 6 GB of RAM. The scripts start it on port 5556, so its id is `emulator-5556`.
   - Or use a real phone: turn on USB debugging, plug it in, and set `SERIAL=<id from adb devices>`.
3. **Install the game** from the Play Store on the emulator and log in to your own account by hand.
4. **Set up Python** (Python 3.10 or newer):
   ```bash
   ./critters setup
   ```
   This creates `.venv` with Pillow, numpy and `ocrmac` (the bridge to Apple's text recognition). The bots also run it on first use if it's missing.
5. **Check it can see the screen.** Open the event screen in the game, then run the `check` command for that bot (below). It prints what the bot reads.

## The runner

Everything goes through one script, `critters`:

```bash
./critters setup                    # create the Python environment
./critters fish check|bait N|plan   # Fishing Contest bot
./critters artifact [--check|--offline|--max-runs N]   # Artifact Adventure bot
./critters screenshot <name>        # save the screen to shots/<name>.png
./critters stop                     # stop a running bot after its current step
```

It starts the `CoC_Bot` emulator if it isn't running, keeps its screen on, and keeps the Mac awake while a bot plays. Put `--phone` first to use a USB phone instead (`./critters --phone fish plan`); its id is saved in `.serial`. Setting `SERIAL=<id>` picks any device.

## Fishing bot (`fish.py`)

Open Pinball → the fish icon in the right column, so the Fishing Contest screen is showing, then:

```bash
./critters fish check      # print what the bot reads: button, rods, luck, multiplier, baits held
./critters fish bait 4     # fish at x1 until 4 baits are caught, then stop
./critters fish plan       # play the team plan until rods run out
```

**The plan** (from a simulation of the event's published odds):
- Fish at x1. Hold baits until the team has 4, then drop all 4 together.
- While 4 baits are active (10 minutes), fish at x20 until the next rod upgrade: Purple under 2,500 rods, Gold from 2,500 to 4,000. With 3 active, x20 is still fine; with 1 or 2, use x1.
- Claim rod upgrades as soon as they unlock. With 1,000 rods or fewer, fish x1 the whole time.
- Luck = rod level + active baits. A bait is about 1 in 333 rods.

**What it does each cast:**
- Checks the multiplier coin matches the plan before casting, and refuses to cast if it can't confirm it.
- Taps when the fish bites. If the reel-in mini-game starts, it tracks the float (it bounces at a steady speed), predicts when it will be inside the yellow zone, and taps then. The zone moves after each hit, so it repeats until the fish is landed.
- Reads the catch popup: species and weight. At the start it reads the team's Collections (best weight per species and the total value), and logs every catch that beats a team record.
- Claims rewards when the red dot shows, pressing only green buttons labelled Claim, Confirm, OK and similar. Shop buttons with prices are never pressed.
- If it ends up on the Pinball screen, it goes back into the Fishing Contest.

**Files it writes:** `fish_log.csv` (one row per cast: time, cast and mini-game seconds, taps, multiplier, luck, rods, species, kg, record), `fish_state.json` (baits held), and screenshots in `shots/` when something can't be read.

**Tunable numbers** are at the top of `fish.py`: `PLAN` (multiplier and thresholds), mini-game timing (`FLOAT_SPEED`, `CAPTURE_LAG`, `TAP_LAG`), and tap positions.

**Not verified yet:** dropping baits (`drop_baits`). The bait button hasn't been seen on screen yet, so `plan` stops and asks you to drop by hand if it can't find it.

## Artifact Adventure bot (`artifact.py`)

Open the Artifact Adventure start screen, then:

```bash
./critters artifact --check        # print what the bot reads on the current screen
./critters artifact --max-runs 5   # play 5 adventures
./critters artifact                # play until torches run out
./critters artifact --offline      # test the screen reader on the screenshots in shots/ (no device)
```

**The strategy:**
- At a Zobo, fight if the shown win chance is at least `FIGHT_BAR` (50%), otherwise retreat. Retreating keeps everything and refunds the room.
- If the backpack holds a new team record worth at least `MIN_GAIN` (500) over the codex, only fight at `PROTECT_BAR` (90%) or higher.
- The codex (team records) is read from Collections at the start and every 10 adventures.

It logs every decision to `artifact_log.csv`.

## Files

| File | What it is |
|---|---|
| `critters` | The runner: picks the device, sets up Python, starts a bot |
| `fish.py` | Fishing Contest bot |
| `artifact.py` | Artifact Adventure bot |
| `phone.py` | The device over adb: screenshots, taps, swipes. Shared by both bots |
| `ocr.py` | Text recognition: returns `(text, x0, y0, x1, y1)` boxes. Apple Vision by default, tesseract as a fallback |
| `ref/` | Pictures of the fishing multiplier coin (x1 … x200), used to tell which multiplier is set |
| `shots/` | A few reference screenshots. Runtime screenshots land here too but aren't committed |

## Not done

- **Windows or Linux:** text recognition uses Apple Vision through `ocrmac`. Another OS would need a different engine in `ocr.py` (tesseract is already a fallback, but untested on these screens).
- **Coordinating baits between teammates' bots** (so the team drops 4 together) is planned, not built.
