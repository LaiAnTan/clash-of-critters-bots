"""Q: for a starting pinball budget, which torch level should you push to (at a high
multiplier) before dropping to x1, to maximise team gold coins?"""
import os, json, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import *
from progress import best_policy, codex_value


def phased(torches, push_mult, target_lvl, friend, rng):
    silver = 0.0; bank = []; pins = 0.0; t = float(torches); claimed = set(); taps = 0
    while True:
        lvl = level_for(silver)
        m = push_mult if lvl < target_lvl else 1
        if t < m:
            m = 1
            if t < 1: break
        r = run_adventure(lvl, friend, best_policy(lvl), rng, ZOBO_POOL_BASE, m)
        cost = r['rooms'] * m
        if cost > t:
            frac = t / cost
            silver += sum(a[3] for a in r['pack']) * m * frac
            bank += r['pack'][:int(len(r['pack']) * frac)]
            taps += t / m
            break
        t -= cost; t += r['ct'] * m; taps += r['rooms']
        silver += sum(a[3] for a in r['pack']) * m
        bank += r['pack']; pins += r['cp']
        for thr, pb in TRACK_PINBALLS:
            if silver >= thr and thr not in claimed:
                claimed.add(thr); pins += pb
        if pins >= 1:
            t += pins * P_TORCH_HIT * TORCH_PER_HIT; pins = 0
    return silver, bank, taps


from multiprocessing import Pool
rng = random.Random(2026)
budgets = [2000, 5000, 10000, 20000, 40000, 70000]   # pinballs per player
plans = [('x1 all the way', 1, 1)] + [(f'x20 to L{L}, then x1', 20, L) for L in (2, 3, 4, 5)] + [('x5 to L5, then x1', 5, 5), ('x20 all the way', 20, 99)]
OUT = []
for P in budgets:
    torches = P * P_TORCH_HIT * TORCH_PER_HIT
    reps = 24 if P <= 10000 else 8
    for name, m, L in plans:
        golds, silv, taps = [], [], []
        for _ in range(reps):
            team = [phased(torches, m, L, 3, rng) for _ in range(4)]
            golds.append(codex_value([b for _, b, _ in team]))
            silv.append(sum(s for s, _, _ in team) / 4)
            taps.append(sum(x for _, _, x in team) / 4)
        g = sorted(golds)
        OUT.append(dict(pinballs=P, plan=name, mult=m, lvl=L,
                        gold=round(sum(g) / len(g)), gold_se=round((sum((x - sum(g)/len(g))**2 for x in g) / len(g))**.5 / len(g)**.5),
                        silver=round(sum(silv) / len(silv)), taps=round(sum(taps) / len(taps))))
        print(OUT[-1], flush=True)
json.dump(OUT, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', 'out_push.json'), 'w'))
