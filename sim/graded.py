"""Risk-weighted protect rule vs the 90%/500 cut-off, from the current codex.
Fight iff win chance >= 50% AND p * C >= (1 - p) * expected record loss,
expected record loss = sum over new records in the pack of (gain x chance that item is among the 1-3 lost)."""
import random, sys, os, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_bar as sb
BAR = .50

def expected_loss(pack, codex, stage):
    if not pack: return 0.0
    k = 5 / 3 if stage < 10 else 7 / 3                 # mean of lose_count (1,2,2 / 2,2,3)
    best = {}
    for rar, t, v in pack:
        if v > codex[(rar, t)] and v > best.get((rar, t), 0): best[(rar, t)] = v
    return sum(v - codex[key] for key, v in best.items()) * min(1, k / len(pack))

def graded(C):
    return lambda p, pack, codex, stage: p >= BAR and p * C >= (1 - p) * expected_loss(pack, codex, stage)

def cutoff(protect, gain_min):
    return lambda p, pack, codex, stage: p >= (protect if sb.gain(pack, codex) >= gain_min else BAR)

if __name__ == '__main__':
    TORCHES, REPS = int(sys.argv[1]), int(sys.argv[2]); sb.TORCHES = TORCHES
    RULES = [('no protect rule (50% always)', cutoff(2, 10**9)), ('cut-off 90% / +500 (now)', cutoff(.90, 500))] + \
            [(f'risk-weighted C={C}', graded(C)) for C in (10, 25, 50, 100, 200, 400, 800)]
    for label, lvl, friend in [('L3 +8', 3, 2), ('L4 +8', 4, 2), ('L5 +8', 5, 2), ('L4 no friends', 4, 0)]:
        print(f'\n{label}: mean team-score gain over {TORCHES} torches ({REPS} runs, same random seed per rule)', flush=True)
        for name, rule in RULES:
            sb.DECIDE = rule; rng = random.Random(5)
            g = [sb.event(BAR, lvl, friend, rng, sb.ZOBO_POOL_BASE) for _ in range(REPS)]
            print(f'  {name:30} {st.mean(g):7.0f} ± {st.stdev(g) / len(g) ** .5:3.0f}', flush=True)
