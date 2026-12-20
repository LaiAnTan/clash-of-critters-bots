import os, json, random, statistics as st, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os, sim
from sim import *

rng = random.Random(99)
OUT = {}

# 1) Calibration vs Ry's test-server run: x5, ended at stage 13 after a loss, raw kept 7,519
vals = []
for _ in range(200000):
    r = run_adventure(1, 0, Policy(thr=.2), rng)
    if r['end'] == 'lose' and 12 <= r['stage'] <= 14:
        vals.append(sum(a[3] for a in r['pack']))
vals.sort()
OUT['calib'] = dict(n=len(vals), mean=round(st.mean(vals)), p25=vals[len(vals)//4], p75=vals[3*len(vals)//4], observed=7519)
print('calib', OUT['calib'])

# 2) Multiplier invariance of silver per torch (L3, friends 3, best policy)
inv = []
for m in [1, 5, 20, 50]:
    per = []
    for _ in range(400):   # 400 sessions of 1000 torches
        t = 1000.0; s = 0.0
        while t >= m:
            r = run_adventure(3, 3, Policy(thr=.55), rng, ZOBO_POOL_BASE, m)
            c = r['rooms'] * m
            if c > t: s += sum(a[3] for a in r['pack']) * m * t / c; t = 0; break
            t -= c - r['ct'] * m; s += sum(a[3] for a in r['pack']) * m
        per.append(s / 1000)
    inv.append(dict(mult=m, silver_per_torch=round(st.mean(per)), sd_per_1000_torches=round(st.pstdev(per) * 1000)))
    print(inv[-1])
OUT['invariance'] = inv

# 3) Sensitivity of best threshold to unknowns
def best_thr(lvl, n=12000):
    res = {}
    for t in [.3, .4, .45, .5, .55, .6, .7, .8]:
        tv = tr = 0
        for _ in range(n):
            r = run_adventure(lvl, 3, Policy(thr=t), rng)
            tv += sum(a[3] for a in r['pack']); tr += r['rooms'] - r['ct']
        res[t] = tv / tr
    b = max(res, key=res.get)
    return b, round(res[b]), round(res[.5])

sens = []
base_vals = dict(sim.RARITY_D)
for name, mod in [('baseline', {}), ('red x1.5', {'red': base_vals['red'] * 1.5}),
                  ('red x0.6', {'red': base_vals['red'] * .6}), ('gold+red x1.4', {'gold': base_vals['gold'] * 1.4, 'red': base_vals['red'] * 1.4})]:
    sim.RARITY_D.update(base_vals); sim.RARITY_D.update(mod)
    for lvl in [1, 5]:
        b = best_thr(lvl)
        sens.append(dict(case=name, lvl=lvl, best_thr=b[0], spr_best=b[1], spr_at_50=b[2])); print(sens[-1])
sim.RARITY_D.update(base_vals)
# lose-count harsher
orig = sim.lose_count
sim.lose_count = lambda stage, rng: rng.choice([2, 3, 3])
for lvl in [1, 5]:
    b = best_thr(lvl); sens.append(dict(case='lose 2-3', lvl=lvl, best_thr=b[0], spr_best=b[1], spr_at_50=b[2])); print(sens[-1])
sim.lose_count = orig
OUT['sensitivity'] = sens
json.dump(OUT, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', 'out_C.json'), 'w'))
