"""Team-score (gold) policies: does 'retreat whenever the backpack holds a new team record'
beat the plain fight-threshold policy?  4 players share one codex; runs interleave."""
import os, random, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim
from sim import *


def base_thr(lvl):
    return {1: .5, 2: .5, 3: .55, 4: .55, 5: .6}[lvl]


def record_gain(pack, codex):
    best = {}
    for (rar, typ, g, v) in pack:
        k = (rar, typ)
        if v > codex.get(k, 0) and v > best.get(k, 0):
            best[k] = v
    return sum(v - codex.get(k, 0) for k, v in best.items())


def run(lvl, friend, decide, rng, codex):
    """copy of sim.run_adventure that lets the decision see the pack and the codex"""
    stage, pack, rooms = 0, [], 0
    gap = pick(ZOBO_GAP, rng); since = 0; protect = 0; rule3 = golden = False; ct = cp = 0.0
    while True:
        stage += 1; rooms += 1
        eff = stage + (lvl - 1) * 2
        if protect > 0: protect -= 1; z = False
        else: since += 1; z = since >= gap
        if z:
            p = min(1.0, zobo_p(stage, rng, ZOBO_POOL_BASE) + FRIEND_BONUS[friend])
            if not decide(p, pack, stage, lvl, codex):
                return pack, rooms - 1, ct, cp
            if rng.random() < p:
                t = STAGE_TABLE[min(28, eff)][:4]
                rar = pick(dict(zip(['blue', 'purple', 'gold', 'red'], [x / sum(t) for x in t])), rng)
                pack.append(make_artifact(rar, pick(GRADE_ZOBO, rng), rng))
                since = 0; gap = pick(ZOBO_GAP, rng); continue
            k = lose_count(stage, rng); rng.shuffle(pack)
            return pack[k:], rooms, ct, cp
        res = roll_room(eff, rng)
        if res == 'buff':
            b = rng.randrange(3)
            if b == 0: rule3 = True
            elif b == 1: golden = True
            else: protect = 3
        elif res == 'chest':
            kind, amt = pick({c[0]: c[1] for c in CHEST}, rng)
            if kind == 'torch': ct += amt / 100
            if kind == 'pinball': cp += amt / 100
        else:
            for _ in range(3 if rule3 else 1):
                pack.append(make_artifact(res, 'S' if golden else pick(GRADE_NORMAL, rng), rng))
            rule3 = golden = False


# ---- policies ----
def P_baseline(p, pack, stage, lvl, codex):
    return p >= base_thr(lvl)

def P_bank_any_record(p, pack, stage, lvl, codex):          # the user's idea
    return False if record_gain(pack, codex) > 0 else p >= base_thr(lvl)

def make_risk_aware(thr_hi, min_gain):
    """fight at the normal bar, but demand thr_hi once the pack holds >= min_gain of record value"""
    def f(p, pack, stage, lvl, codex):
        g = record_gain(pack, codex)
        return p >= (thr_hi if g >= min_gain else base_thr(lvl))
    return f


def team_event(torches, decide, rng, friend=3, n=4):
    codex = {}; silver = [0.0] * n; t = [float(torches)] * n; pins = [0.0] * n
    claimed = [set() for _ in range(n)]
    active = True
    while active:
        active = False
        for i in range(n):
            if t[i] < 1: continue
            active = True
            lvl = level_for(silver[i])
            pack, rooms, ct, cp = run(lvl, friend, decide, rng, codex)
            if rooms > t[i]:
                pack = pack[:int(len(pack) * t[i] / max(rooms, 1))]; t[i] = 0
            else:
                t[i] += ct - rooms
            silver[i] += sum(a[3] for a in pack)
            for (rar, typ, g, v) in pack:
                if v > codex.get((rar, typ), 0): codex[(rar, typ)] = v
            pins[i] += cp
            for thr, pb in TRACK_PINBALLS:
                if silver[i] >= thr and thr not in claimed[i]:
                    claimed[i].add(thr); pins[i] += pb
            t[i] += pins[i] * P_TORCH_HIT; pins[i] = 0
    return sum(codex.values()), sum(silver) / n


if __name__ == '__main__':
    rng = random.Random(11)
    policies = [('Fight at 50-60% (baseline)', P_baseline),
                ('Bank any new record (never fight with one)', P_bank_any_record)]
    for thr in (.7, .8):
        for mg in (500, 2000, 5000):
            policies.append((f'Need {int(thr*100)}% once record gain >= {mg}', make_risk_aware(thr, mg)))
    OUT = []
    for P in (2000, 5000, 10000, 40000):
        torches = P * P_TORCH_HIT
        reps = {2000: 120, 5000: 80, 10000: 40, 40000: 12}[P]
        for name, f in policies:
            gs, ss = [], []
            for _ in range(reps):
                g, s = team_event(torches, f, rng); gs.append(g); ss.append(s)
            m = sum(gs) / len(gs); se = (sum((x - m) ** 2 for x in gs) / len(gs)) ** .5 / len(gs) ** .5
            OUT.append(dict(pinballs=P, policy=name, gold=round(m), se=round(se), silver=round(sum(ss) / len(ss))))
            print(OUT[-1], flush=True)
    json.dump(OUT, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', 'out_record.json'), 'w'))
