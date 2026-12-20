import os, json, random, statistics as st, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import *

rng = random.Random(42)
OUT = {}

def silver_per_room(policy, lvl, fr, pool, n=40000):
    tot_v = tot_rooms = 0.0
    stages = []; ends = defaultdict(int)
    for _ in range(n):
        r = run_adventure(lvl, fr, policy, rng, pool)
        v = sum(a[3] for a in r['pack'])
        tot_v += v; tot_rooms += r['rooms'] - r['ct']
        stages.append(r['stage']); ends[r['end']] += 1
    return tot_v / tot_rooms, st.mean(stages), ends['lose'] / n

# ---- A. threshold sweep ----
ths = [0.0, .2, .25, .3, .4, .45, .5, .55, .6, .7, .8, .9, 1.01]
A = {}
for poolname, pool in [('base', ZOBO_POOL_BASE), ('hard', ZOBO_POOL_HARD)]:
    for lvl in [1, 3, 5]:
        for fr in [0, 3]:
            row = []
            for t in ths:
                s, ms, pl = silver_per_room(Policy(thr=t), lvl, fr, pool, n=20000)
                row.append(dict(thr=t, spr=round(s, 1), stage=round(ms, 2), lose=round(pl, 3)))
            A[f'{poolname}|L{lvl}|F{fr}'] = row
            best = max(row, key=lambda x: x['spr'])
            print(poolname, lvl, fr, 'best thr', best['thr'], best['spr'], ' x>=0.5:',
                  [x['spr'] for x in row if x['thr'] == .5][0], ' never:', row[-1]['spr'])
OUT['sweep'] = A

# ---- A2. two-level policy: tougher threshold when backpack is loaded ----
A2 = []
for lvl in [1, 5]:
    for loaded in [3000, 6000, 10000, 20000]:
        for tl in [.5, .55, .7, .8]:
            s, ms, pl = silver_per_room(Policy(thr=.25, thr_loaded=tl, loaded_value=loaded), lvl, 3, ZOBO_POOL_BASE, n=20000)
            A2.append(dict(lvl=lvl, loaded=loaded, thr_loaded=tl, spr=round(s, 1)))
best2 = {}
for lvl in [1, 5]:
    b = max([x for x in A2 if x['lvl'] == lvl], key=lambda x: x['spr'])
    best2[lvl] = b; print('two-level best', b)
OUT['twolevel'] = A2
json.dump(OUT, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', 'out_A.json'), 'w'))
