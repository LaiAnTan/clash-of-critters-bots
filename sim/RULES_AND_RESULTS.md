# Artifact Adventure (Clash of Critters) — rules and simulation results

Handoff for building/tuning a bot. Everything below was used by the simulation in this folder.
Full write-up with charts and proofs: the "Artifact Adventure" Claude Doc in the original chat.

## Files
| File | What it does |
| --- | --- |
| `sim.py` | Core model: one adventure (rooms, Zobos, buffs, chests), artifact values, torch levels, fight policy |
| `analyze.py` | Fight-threshold sweep (silver per torch by threshold, torch level, friends online, Zobo curve) |
| `progress.py` | Whole-event player: torch budget → silver/torch level over time; team codex (gold) by multiplier |
| `verify.py` | Calibration vs a real run, multiplier invariance, sensitivity to unknowns |
| `push.py` | "Push torch level at x20 to L2–L5, then x1" vs "x1 from the start", 2k–70k pinballs |
| `record.py` | Team score policies with a shared codex: bank-every-record vs higher fight bar while holding one |

Run any of them with `python3 <file>`; they import `sim.py` from the same folder (edit the `sys.path.insert` line if moved).

## Rules (read frame-by-frame off the in-game Rules screen, Artiar's videos)
Sources: test-server guide https://www.youtube.com/watch?v=eSHHYZc0ASI (Rules 5:36–6:05),
live guide https://youtu.be/54BKEjCBG5U (reward track 0:36–1:10, 2:18).

- **Torches** come from the pinball bottom mid-left slot (22% of balls), 1 torch per x1 hit.
- **Multiplier**: chosen before a run and fixed for it. Each advance costs torches = multiplier.
- **Silver** (personal) = sum of kept artifact values × multiplier. Verified: Ry's x5 run kept 7,519 raw → 37,595 silver.
- **Gold / team score** = sum over the team codex of the best **raw** (unmultiplied) value per artifact type. Royal Perfume 1,461 on the end screen = 1,461 in the codex.
- **Zobo timing**: Zobo on the 2nd/3rd/4th/5th/6th advance since the last one: 25 / 37.5 / 26.25 / 9 / 2.25%. Divine Protection pauses the count.
- **Loot stage** = current stage + (torch level − 1) × 2.
- **Room odds** (blue / purple / gold / red / buff / chest %), by loot stage:
  1: 79.89/20/0.10/0.01/0/0 · 2: 76.48/20/0.5/0.02/3/0 · 3: 70.95/20/1/0.05/3/5 · 4: 66.40/20/2.5/0.10/6/5 ·
  5: 58.8/25/5/0.2/6/5 · 6: 53.5/28/7/0.5/6/5 · 7: 49/30/9/1/6/5 · 8: 44.5/32/11/1.5/6/5 · 9: 40/34/13/2/6/5 ·
  10: 36/35/15/3/6/5 · 11: 32/35/17/5/6/5 · 12: 27/35/20/7/6/5 · 13: 25/32/23/9/6/5 · 14: 22/30/25/12/6/5 ·
  15: 20/27/27/15/6/5 · 16: 16/27/28/18/6/5 · 17: 15/26/28/20/6/5 · 18: 14/25/28/22/6/5 · 19: 12/22/30/25/6/5 ·
  20: 10/20/32/27/6/5 · 21: 9/18/32/30/6/5 · 22: 8/16/33/32/6/5 · 23: 7/14/33/35/6/5 · 24: 7/12/30/40/6/5 ·
  25: 7/10/30/42/6/5 · 26: 7/7/30/45/6/5 · 27: 7/7/27/48/6/5 · 28+: 7/7/25/50/6/5
- **Grades** D/C/B/A/S: normal find 30/30/30/9/1%; behind a Zobo 0/40/40/18/2%. Golden Touch → next find is S.
- **Buffs**: Rule of Threes (next artifact find ×3), Golden Touch (next find S), Divine Protection (no Zobo for 3 advances).
- **Zobo win chance** fixed by type: Two-Headed 90, Goonch 80, Pop Star 70, Road Bully 55, Tipsy 50, Clown 45, Sailor 40, Climber 30, Shaman 25, Pharaoh 20 (%). Friend support level 1/2/3: +5/+8/+10%. Unchanged on live.
- **Retreat**: ends the run, keeps every artifact, refunds that room's torches. **Defeat**: ends the run, loses some artifacts.
- **Chest** (per 100x, scaled by multiplier/100): Pinball 300 20%, 500 5%, 100+Candy 20%, Torch 200 15%, 300 15%, 500 5%, Tatari Capsule 10%, Bento 9%, Wishbox 0.8%, Glitter Fruit 0.2%.
- **Live torch upgrades** (personal silver): L3 at 1.9M, L4 at 5M, L5 (max) at 14M. Reward track caps at 28M (test server: 40M).
- **Live track pinballs** seen: 1.9M 360, 2.1M 120, 12M 240, 13M 240, 14M 1,000, 16M 320, 17M 320, 20M 1,500, 21.5M 480, 23M 480, 24.5M 480, 28M 2,000.

## Assumptions (not published; varied in verify.py)
- Zobo type by **actual** stage (fit to observed encounters: st3/5 90%, st7 70%, st10 50/55%, st13 Shaman 25%, st14 Climber 30%):
  ≤5 {90,80} · ≤8 {80,70,55} · ≤11 {55,50,45} · ≤14 {40,30,25} · 15+ {30,25,20}.
- Artifact value = D-base × grade × jitter(0.85–1.15). D-base: blue 360, purple 1,270, gold 2,320, red 5,200; grade D 1.0, C 1.15, B 1.4, A 1.6, S 2.0 (fit to 18 on-screen values, e.g. red D Gold Scarab 5,610).
- Defeat loses 1–2 artifacts before stage 10, 2–3 after (observed 2, 2, 3).
- 6 artifact types per rarity; torch L2 at 0.6M; 1 torch per x1 hit.

## Results
1. **Multiplier doesn't change silver per torch** (cost and payout both scale): 1,392 / 1,385 / 1,378 / 1,379 silver per torch at x1/x5/x20/x50 (torch L3). Only variance grows (SD per 1,000 torches 66k at x1 → 431k at x50).
2. **x1 maximises team gold** (m× more codex rolls per torch): at 500 torches each, x1 ≈ 2.8× the team gold of x20 (96.5k vs 34.6k).
3. **Fight threshold**: fight if shown win chance (friend bonus included) ≥ 50% at torch L1–3, ≥ 60% at L4–5. 45–60% all within 1–2% of best. Never fighting costs 26–29% of silver; fighting everything 3–9%. With no friends: best bar 40% (L1), 70% (L5).
4. **Torch level** roughly doubles silver/torch: ~947 (L1), 1,407 (L3), 1,985 (L5) with 3 friends. Friend support L3 ≈ +14% silver.
5. **Torches to milestones** (x1, friends online): ~1,650 → 1.9M (L3), ~3,750 → 5M (L4), ~8,850 → 14M (L5), ~15,000 → 28M. ×(1/0.22) for pinballs. May be optimistic by up to ~1/3 (calibration: Ry's run 7,519 vs sim median-band 7,647–12,458).
6. **Don't push torch level at a high multiplier first**: every push plan reaches each level after the same pinballs (silver ends within ~±9% of x1, noise), and costs up to 68% of team gold (2k pinballs) before converging when the codex fills (~125k cap under the 6-types assumption).
7. **Protecting records**: whole-event, banking every new record changes team score <1%. Mid-event when records are rare, demanding ≥90% to fight while carrying a new record worth ≥500 adds ~7–13% of the score gained from then on; no benefit near the cap.
8. **Torch level raises rarity, not grade**: red A/S kept per 1,000 torches: L1 2.4, L3 7.0, L5 15.9.

## Bot rules used (artifact bot)
- Play x1. At a Zobo: fight if shown chance ≥ FIGHT_BAR (50; 60 at torch L4+). If the backpack holds a new team record worth ≥ 500 over the codex, require ≥ 90 (PROTECT_BAR), else retreat.
- Track the backpack from artifact popups (name + value); read Collections at start and every 10 adventures.
- Win chance shown as "55% +8%" → add base + bonus (bonus only 5/8/10).
