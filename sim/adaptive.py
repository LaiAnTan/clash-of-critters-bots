"""Protect rule whose stake scales with how much room the codex has left.
Fight iff win chance >= 50% AND p * C >= (1 - p) * expected record loss, with C = k x headroom,
headroom = sum over artifact types of (max possible value - team record).
Tested from three starting codexes: lower than now, now, higher than now."""
import random, sys, os, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_bar as sb
from graded import expected_loss, cutoff, BAR
TORCHES, REPS = int(sys.argv[1]), int(sys.argv[2])
sb.TORCHES = TORCHES
MAXV = sb.MAXV

def headroom(codex):
    return sum(max(0, MAXV[key] - v) for key, v in codex.items())

def adaptive(k):
    return lambda p, pack, codex, stage: p >= BAR and p * k * headroom(codex) >= (1 - p) * expected_loss(pack, codex, stage)

NOW = {r: list(v) for r, v in sb.CODEX_NOW.items()}
def codex_at(f):   # f > 0: move each record that fraction of the way to its max; f < 0: drop each record by that fraction
    return {r: [round(v + f * (MAXV[(r, i)] - v)) if f >= 0 else round(v * (1 + f)) for i, v in enumerate(vals)] for r, vals in NOW.items()}

RULES = [('no protect rule', cutoff(2, 10**9)), ('cut-off 90% / +500 (now)', cutoff(.90, 500))] + \
        [(f'scaled k={k}', adaptive(k)) for k in (0.002, 0.005, 0.01, 0.02, 0.05, 0.1)]
for label, f in [('codex 10% lower', -0.10), ('codex now', 0.0), ('codex halfway to the ceiling', 0.5)]:
    sb.CODEX_NOW = codex_at(f)
    start = {(r, i): v for r, vals in sb.CODEX_NOW.items() for i, v in enumerate(vals)}
    print(f'\n{label}: starts at {sum(start.values()):,}, headroom {headroom(start):,.0f}  (torch L4, friends +8, {TORCHES} torches, {REPS} runs)', flush=True)
    for name, rule in RULES:
        sb.DECIDE = rule; rng = random.Random(5)
        g = [sb.event(BAR, 4, 2, rng, sb.ZOBO_POOL_BASE) for _ in range(REPS)]
        print(f'  {name:26} {st.mean(g):7.0f} ± {st.stdev(g) / len(g) ** .5:3.0f}', flush=True)
