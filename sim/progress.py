import os, json, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import *

POL = Policy(thr=.25, thr_loaded=.55, loaded_value=6000)   # replaced below by tuned policy per level


def best_policy(lvl):
    # from sweep: fight >= 50% at L1-2, >= 55% at L3-4, >= 60% at L5 (incl. friend bonus)
    return Policy(thr={1: .5, 2: .5, 3: .55, 4: .55, 5: .6}[lvl])


def player_event(torches, mult, friend, rng, pool=ZOBO_POOL_BASE, recycle=True):
    """Spend a torch budget at a fixed multiplier. Returns silver, banked artifacts, rooms,
    pinballs earned (chests + track). Torch level rises with silver between runs."""
    silver = 0.0; bank = []; rooms_total = 0; pins = 0.0; t = float(torches)
    claimed = set()
    while t >= mult:
        lvl = level_for(silver)
        # run until end, but stop entering rooms when out of torches
        r = run_adventure(lvl, friend, best_policy(lvl), rng, pool, mult)
        cost = r['rooms'] * mult
        if cost > t:   # out of torches mid-run: truncate (approx: scale value)
            frac = t / cost
            v = sum(a[3] for a in r['pack']) * frac
            silver += v * mult; rooms_total += t / mult; t = 0
            bank += r['pack'][:int(len(r['pack']) * frac)]
            break
        t -= cost; t += r['ct'] * mult
        rooms_total += r['rooms']
        silver += sum(a[3] for a in r['pack']) * mult
        bank += r['pack']
        pins += r['cp']
        for thr, pb in TRACK_PINBALLS:
            if silver >= thr and thr not in claimed:
                claimed.add(thr); pins += pb
        if recycle and pins >= 1:
            t += pins * P_TORCH_HIT * TORCH_PER_HIT; pins = 0
    return dict(silver=silver, bank=bank, rooms=rooms_total, lvl=level_for(silver))


def codex_value(banks):
    best = {}
    for b in banks:
        for (rar, typ, g, v) in b:
            k = (rar, typ)
            if v > best.get(k, 0):
                best[k] = v
    return sum(best.values())


if __name__ == '__main__':
    rng = random.Random(7)
    OUT = {}
    # --- silver vs torches (level-up dynamics), x1 vs x20, friends 3
    budgets = [250, 500, 1000, 2000, 3000, 5000, 8000, 12000]
    prog = []
    for B in budgets:
        for m in [1, 20]:
            for fr in [0, 3]:
                sims = [player_event(B, m, fr, rng) for _ in range(60 if B <= 3000 else 25)]
                s = sorted(x['silver'] for x in sims)
                prog.append(dict(torches=B, mult=m, friend=fr, silver_mean=round(sum(s) / len(s)),
                                 p10=round(s[len(s) // 10]), p90=round(s[9 * len(s) // 10]),
                                 rooms=round(sum(x['rooms'] for x in sims) / len(sims)),
                                 lvl=round(sum(x['lvl'] for x in sims) / len(sims), 2)))
                print(prog[-1])
    OUT['prog'] = prog

    # --- team codex (gold coins) vs multiplier, 4 players same budget
    codex = []
    for B in [200, 500, 1000, 2000, 4000]:
        for m in [1, 5, 20, 50]:
            if B < m * 5: continue
            vals = []
            for _ in range(30):
                banks = [player_event(B, m, 3, rng)['bank'] for _ in range(4)]
                vals.append(codex_value(banks))
            codex.append(dict(torches_each=B, mult=m, gold=round(sum(vals) / len(vals))))
            print(codex[-1])
    OUT['codex'] = codex
    json.dump(OUT, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', 'out_B.json'), 'w'))
