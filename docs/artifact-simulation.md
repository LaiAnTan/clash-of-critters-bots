# Artifact Adventure: simulating the fight strategy

This page explains how the Artifact Adventure bot decides when to fight, and the simulations behind those rules. The goal throughout is the **team score**: the sum of the team's best value for each of the 20 artifacts.

## The decision the bot makes

The bot walks deeper into the ruins one room at a time. Every few rooms a Zobo blocks the way and the game shows a win chance. The bot can retreat or fight:

- **Retreat** ends the run safely. Everything in the backpack is kept and the torch for that room is refunded.
- **Fight and win**: the room behind the Zobo holds a better artifact, and the run goes on deeper, where reds become likely.
- **Fight and lose**: the run ends and one to three artifacts from the backpack are lost.

```mermaid
flowchart LR
    Z[Zobo shows a win chance] --> Q{New team record<br>in the backpack?}
    Q -- no --> F[Fight]
    Q -- yes --> B{Win chance ≥ 90%?}
    B -- yes --> F
    B -- no --> R
```

So there are two rules. With nothing worth protecting, always fight: losing costs the team score nothing, and winning reaches rarer rooms. With a new team record in the backpack, only fight at 90% or more.

## The rules the model uses

The model plays the game by its published rules. Rarity odds rise with the draw stage (the room number plus two per torch level above 1), grades come from fixed odds, and Zobos arrive after two to six rooms. The full tables are in the rules file next to the simulation code.

The **ceiling** is the best possible team score: every artifact at the top of its value range. That adds up to **65,836**. The team's bests in the bot's log add up to about **60,400**, so only about 5,400 points of room are left. This late in the event, a new record of even 100 points is a real gain.

Two things are not published and had to be assumed:

- **Which Zobos appear at which stage.** Easy ones early, hard ones deep, fitted to encounters seen on screen.
- **What a defeat takes.** One or two artifacts before stage 10, two or three after.

## What changed from the first model

The first model came from an earlier study and let artifact values go past their real ranges: reds reached about 12,000 when the real top is 10,000. That made the codex look like it had about 17,500 points of room instead of 5,400, which hid how valuable small records have become. The model now places every artifact inside its real range. The grade still decides where in the range it lands.

## What was tuned

Every experiment starts from the team's current codex and plays 1,000 torches at x1, 2,000 times per setting. Each result has a noise of about ±0.7%.

1. **The normal fight bar**, from always fighting to 70%.
2. **A grid search over the protect rule**: the win chance needed to fight while carrying a record (70%, 80%, 90%, 95%, never) against how big a record must be to count (any size, +250, +500, +1,000, +2,000).
3. **A risk-weighing rule**: fight only if the win chance outweighs the expected record loss compared with a constant C, where expected record loss is each record's gain times the chance it's among the artifacts lost.
4. **The same rule scaled by the room left in the codex**: C = k × room left, tested from three starting codexes, so the bot grows more careful as the team nears the ceiling.

## Results

**Rerun on 2026-12-20 from the real team records** (49,620, 2,073 torches, friend support on, 3,000 runs each, ±16):

| Policy | Torch Lv1 | Torch Lv2 |
|---|---|---|
| Fight at 50%+, protect records at 90% | 12,395 | 12,532 |
| **Always fight, protect records at 90%** (chosen) | **12,441** | **12,545** |
| Fight at 40%+, protect at 90% | 12,431 | 12,519 |
| Fight at 50%+, never protect | 12,203 | 12,309 |
| Always fight, never protect | 12,014 | 12,129 |

Fighting with nothing to protect is a small gain and never a loss. Giving up the protection costs 1.5–3%.


**The normal fight bar doesn't matter much.** Any bar from 40% to 55% scores about the same; 60% and 70% lose 1.5–4%. A later rerun (below) moved it to "always fight".

**Protecting every record beats protecting only big ones.** Team score change against the old rule (90% bar, records of +500 or more):

| Situation | Any record, 90% bar | Best cell in the grid |
|---|---|---|
| Torch L3, friends online | +2.5% | +2.9% |
| Torch L4, friends online | +1.0% | +1.0% |
| Torch L5, friends online | +1.2% | +1.4% |
| Torch L4, no friends | +1.9% | +1.9% |

Raising the size threshold to +1,000 or +2,000 costs 1–3%. Which records trigger protection matters far more than the exact bar: 90%, 95% and never fighting are all close.

**The risk-weighing rules agree, but don't beat the simple rule.** Both work best at their most careful settings, which amounts to protecting any record. Scaling by the codex's room left behaves the same way at every starting codex, about +1.3% over the old rule at 60,400 and +3% at 63,100. The closer the team is to the ceiling, the more protecting small records pays.

**Decision:** the protect rule now counts a record of any size (`MIN_GAIN` = 1) and keeps the 90% bar.

## Earlier findings that still hold

From the first study, using the same rules:

- **Play at x1.** The multiplier doesn't change silver per torch, and x1 gives twenty times more chances at a record than x20 for the same torches.
- **Don't push torch level at a high multiplier first.** It reaches each level no sooner and costs team score on the way.
- **Torch level raises rarity, not grade.** Red A and S finds go from 7.0 per 1,000 torches at level 3 to 15.9 at level 5.

## What the simulation can't tell you

- The Zobo-by-stage pool and the defeat losses are fitted guesses. A different pool shifts the best fight bar slightly; the "protect any record" result held in every scenario tried, including tougher Zobos.
- The codex comes from this bot's log, so a record a teammate set without this bot seeing it is missing. One logged value, a Heart Pendant at 12,727, is outside its range and was read as 2,727.
- The bot carries out the rule only as well as it reads the screen. A misread artifact value can make it protect a record that isn't one, or miss one that is.

## How to rerun it

From the `sim` folder, each script takes the number of torches and the number of runs per setting:

```bash
python3 score_bar.py 1000 2000
python3 protect_sweep.py 1000 2000
python3 graded.py 1000 2000
python3 adaptive.py 1000 2000
```

To start from a newer codex, update the team bests at the top of the core sweep script. The charts page in the results folder shows the numbers from the 2026-12-20 run.

## Where in the code

- Game rules and the first study's results: `sim/RULES_AND_RESULTS.md`
- Core model (rooms, Zobos, buffs, chests, torch levels): `sim/sim.py`
- Real artifact ranges, current codex and the fight-bar sweep: `sim/score_bar.py`
- Protect-rule grid search: `sim/protect_sweep.py`
- Risk-weighing rule, fixed and scaled: `sim/graded.py`, `sim/adaptive.py`
- First study's scripts (thresholds, multipliers, torch-level pushes): `sim/analyze.py`, `sim/progress.py`, `sim/push.py`, `sim/verify.py`, `sim/record.py`
- Raw outputs and the charts page: `sim/results/`
- The rule in the bot: `FIGHT_BAR`, `PROTECT_BAR` and `MIN_GAIN` at the top of `artifact.py`
