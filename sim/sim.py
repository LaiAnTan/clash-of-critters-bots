"""Artifact Adventure (Clash of Critters 0.51) Monte Carlo simulator.

Rules transcribed from the in-game Rules screen shown in Artiar's videos
(eSHHYZc0ASI @5:36-6:05) and the live reward track (54BKEjCBG5U @0:36-1:10, 2:18).
Everything marked ASSUMPTION is not published and is varied in sensitivity runs.
"""
import random
from collections import defaultdict

# ---------- published rules ----------
# Zobo appears on the k-th advance since last Zobo
ZOBO_GAP = {2: .25, 3: .375, 4: .2625, 5: .09, 6: .0225}
# Advance results by (effective) stage: blue, purple, gold, red, buff, chest
STAGE_TABLE = {
 1:(79.89,20,.10,.01,0,0), 2:(76.48,20,.5,.02,3,0), 3:(70.95,20,1,.05,3,5),
 4:(66.40,20,2.5,.10,6,5), 5:(58.8,25,5,.2,6,5), 6:(53.5,28,7,.5,6,5),
 7:(49,30,9,1,6,5), 8:(44.5,32,11,1.5,6,5), 9:(40,34,13,2,6,5),
 10:(36,35,15,3,6,5), 11:(32,35,17,5,6,5), 12:(27,35,20,7,6,5),
 13:(25,32,23,9,6,5), 14:(22,30,25,12,6,5), 15:(20,27,27,15,6,5),
 16:(16,27,28,18,6,5), 17:(15,26,28,20,6,5), 18:(14,25,28,22,6,5),
 19:(12,22,30,25,6,5), 20:(10,20,32,27,6,5), 21:(9,18,32,30,6,5),
 22:(8,16,33,32,6,5), 23:(7,14,33,35,6,5), 24:(7,12,30,40,6,5),
 25:(7,10,30,42,6,5), 26:(7,7,30,45,6,5), 27:(7,7,27,48,6,5), 28:(7,7,25,50,6,5),
}
# effective stage = stage + (torch level - 1) * 2
GRADE_NORMAL = {'D': .30, 'C': .30, 'B': .30, 'A': .09, 'S': .01}
GRADE_ZOBO = {'D': 0, 'C': .40, 'B': .40, 'A': .18, 'S': .02}
FRIEND_BONUS = [0, .05, .08, .10]
# Chest, listed per 100x multiplier, scaled by mult/100
CHEST = [(('pinball', 300), .20), (('pinball', 500), .05), (('pinball', 100), .20),
         (('torch', 200), .15), (('torch', 300), .15), (('torch', 500), .05),
         (('other', 0), .20)]
# Live personal-track torch upgrades (silver needed). 1.9M and 14M seen on the live
# track, 5M stated by Ry. L2 threshold not shown -> ASSUMPTION 0.6M.
TORCH_LEVELS = [(0, 1), (0.6e6, 2), (1.9e6, 3), (5e6, 4), (14e6, 5)]
# Live pinball rewards on the personal track seen on screen (silver -> pinballs).
# Tiers below 12M not fully visible; the visible ones:
TRACK_PINBALLS = [(1.9e6, 360), (2.1e6, 120), (12e6, 240), (13e6, 240), (14e6, 1000),
                  (16e6, 320), (17e6, 320), (20e6, 1500), (21.5e6, 480), (23e6, 480),
                  (24.5e6, 480), (28e6, 2000)]

# ---------- ASSUMPTIONS (fit to on-screen data) ----------
# Base win chance pool by ACTUAL stage, fit to observed encounters:
# st3 90, st5 90, st7 70, st10 50/55, st13 25 (Shaman), st14 30; live 70,50,45 (+8).
ZOBO_POOL_BASE = [  # (max_stage, [win chances])
    (5, [.90, .80]), (8, [.80, .70, .55]), (11, [.55, .50, .45]),
    (14, [.40, .30, .25]), (99, [.30, .25, .20])]
ZOBO_POOL_HARD = [  # pessimistic: Zobos one band tougher
    (4, [.90, .80]), (7, [.70, .55, .50]), (10, [.50, .45, .40]),
    (13, [.30, .25, .20]), (99, [.25, .20])]
# Artifact values: value(D) per rarity * grade multiplier * per-item jitter.
# Fit to 18 values read off the codex / end screens (see README in page).
RARITY_D = {'blue': 360, 'purple': 1270, 'gold': 2320, 'red': 5200}
GRADE_MULT = {'D': 1.0, 'C': 1.15, 'B': 1.4, 'A': 1.6, 'S': 2.0}
JITTER = (0.85, 1.15)
TYPES_PER_RARITY = 6          # codex slots per rarity (>=6 seen for blue/purple)
TORCH_PER_HIT = 1             # torches per x1 torch-slot hit (fishing: 1 rod per x1 hit)
P_TORCH_HIT = 0.22            # user-supplied


def pick(d, rng):
    r, acc = rng.random(), 0.0
    for k, p in d.items():
        acc += p
        if r < acc:
            return k
    return k


def zobo_p(stage, rng, pool):
    for mx, opts in pool:
        if stage <= mx:
            return rng.choice(opts)


def make_artifact(rarity, grade, rng):
    typ = rng.randrange(TYPES_PER_RARITY)
    v = RARITY_D[rarity] * GRADE_MULT[grade] * rng.uniform(*JITTER)
    return (rarity, typ, grade, round(v))


def roll_room(eff_stage, rng):
    t = STAGE_TABLE[min(28, max(1, eff_stage))]
    keys = ['blue', 'purple', 'gold', 'red', 'buff', 'chest']
    r, acc = rng.random() * sum(t), 0
    for k, p in zip(keys, t):
        acc += p
        if r < acc:
            return k
    return 'blue'


def lose_count(stage, rng):
    # ASSUMPTION from "lose 1-3 depending on depth"; observed 2,2,3
    if stage < 10:
        return rng.choice([1, 2, 2])
    return rng.choice([2, 2, 3])


class Policy:
    """fight if win chance >= threshold(backpack)."""
    def __init__(self, thr=.5, thr_loaded=None, loaded_value=None, max_stage=None):
        self.thr, self.thr_loaded, self.loaded_value, self.max_stage = thr, thr_loaded, loaded_value, max_stage

    def fight(self, p, pack_value, stage):
        if self.max_stage and stage >= self.max_stage:
            return False
        if self.thr_loaded is not None and pack_value >= self.loaded_value:
            return p >= self.thr_loaded
        return p >= self.thr


def run_adventure(torch_level, friend_lvl, policy, rng, pool=ZOBO_POOL_BASE, mult=1):
    """One adventure until it ends (retreat / defeat). Returns dict.
    Torches counted in rooms (each room costs `mult`); refund on retreat."""
    stage, pack = 0, []
    rooms_paid = 0
    gap = pick(ZOBO_GAP, rng); since = 0
    protect = 0; rule3 = False; golden = False
    chest_torch = chest_pin = 0.0
    while True:
        stage += 1; rooms_paid += 1
        eff = stage + (torch_level - 1) * 2
        if protect > 0:
            protect -= 1
            is_zobo = False
        else:
            since += 1
            is_zobo = since >= gap
        if is_zobo:
            p = min(1.0, zobo_p(stage, rng, pool) + FRIEND_BONUS[friend_lvl])
            val = sum(a[3] for a in pack)
            if not policy.fight(p, val, stage):
                rooms_paid -= 1  # refund
                return dict(pack=pack, rooms=rooms_paid, stage=stage, end='retreat',
                            ct=chest_torch, cp=chest_pin)
            if rng.random() < p:
                # guarded artifact: rarity from stage table (artifacts only), zobo grades
                t = STAGE_TABLE[min(28, eff)][:4]
                rar = pick(dict(zip(['blue', 'purple', 'gold', 'red'], [x / sum(t) for x in t])), rng)
                pack.append(make_artifact(rar, pick(GRADE_ZOBO, rng), rng))
                since = 0; gap = pick(ZOBO_GAP, rng)
                continue
            k = lose_count(stage, rng)
            rng.shuffle(pack)
            pack = pack[k:]
            return dict(pack=pack, rooms=rooms_paid, stage=stage, end='lose',
                        ct=chest_torch, cp=chest_pin)
        res = roll_room(eff, rng)
        if res == 'buff':
            b = rng.randrange(3)
            if b == 0: rule3 = True
            elif b == 1: golden = True
            else: protect = 3
        elif res == 'chest':
            (kind, amt) = pick({c[0]: c[1] for c in CHEST}, rng)
            if kind == 'torch': chest_torch += amt / 100   # in rooms (x mult/100 / mult)
            if kind == 'pinball': chest_pin += amt / 100 * mult
        else:
            n = 3 if rule3 else 1; rule3 = False
            for _ in range(n):
                g = 'S' if golden else pick(GRADE_NORMAL, rng)
                pack.append(make_artifact(res, g, rng))
            golden = False


def level_for(silver):
    lvl = 1
    for thr, l in TORCH_LEVELS:
        if silver >= thr:
            lvl = l
    return lvl
