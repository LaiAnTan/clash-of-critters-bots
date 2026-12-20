"""Team score gain from the current codex: which fight bar to use when the backpack holds no valuable record.
Model = sim.py from the handoff (published rules + its fitted assumptions), with the real codex
(3 red, 4 gold, 6 purple, 7 blue types) starting at the team's current bests.
Both policies keep the protect rule: holding a new record worth >= 500 -> fight only at >= 90%."""
import random, sys, os, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim
from sim import pick, zobo_p, roll_room, lose_count, STAGE_TABLE, ZOBO_GAP, GRADE_NORMAL, GRADE_ZOBO, FRIEND_BONUS, CHEST, ZOBO_POOL_BASE, ZOBO_POOL_HARD

# Real artifacts and value ranges (Tatari Companion guide); the max values sum to the 65,836 ceiling.
ARTS = {
    'red': [('Tutankhamun Mask', 5555, 10000), ('Sacred Scepter', 6000, 9100), ('Gold Scarab', 5000, 9961)],
    'gold': [('Obsidian Cat Statue', 2000, 5000), ('Heart Pendant', 2600, 4200), ('Serpent Bracelet', 2300, 4100), ('Eye of Horus', 2000, 4100)],
    'purple': [('Lavish Robes', 1200, 2500), ('Mummeow', 1200, 2600), ('Marked Tablet', 1500, 2200), ('Canopic Jar', 1000, 2800),
               ('Royal Perfume', 900, 2100), ('Majestic Bird', 1500, 2400)],
    'blue': [('Choco Coins', 300, 667), ('Mystic Herbs', 300, 750), ('Spectral Fesikh', 150, 610), ('Papyrus Tapestry', 400, 620),
             ('Djedya See Me', 200, 700), ('Clay Bowl', 260, 650), ('Feline Hourglass', 300, 778)]}
TYPES = {r: len(v) for r, v in ARTS.items()}
MAXV = {(r, i): hi for r, v in ARTS.items() for i, (_, _, hi) in enumerate(v)}
# Team bests from artifact_log.csv; Heart Pendant read 12,727 (out of range) = 2,727 with the icon read as a leading 1.
BEST = {'Gold Scarab': 9052, 'Sacred Scepter': 8570, 'Tutankhamun Mask': 8382, 'Obsidian Cat Statue': 4542, 'Heart Pendant': 2727,
        'Serpent Bracelet': 4071, 'Eye of Horus': 3936, 'Canopic Jar': 2776, 'Mummeow': 2558, 'Lavish Robes': 2494, 'Majestic Bird': 2313,
        'Marked Tablet': 2196, 'Royal Perfume': 2092, 'Feline Hourglass': 770, 'Mystic Herbs': 728, 'Choco Coins': 664, 'Djedya See Me': 659,
        'Clay Bowl': 647, 'Papyrus Tapestry': 617, 'Spectral Fesikh': 606}
CODEX_NOW = {r: [BEST[n] for n, _, _ in v] for r, v in ARTS.items()}
PROTECT, MIN_GAIN = .90, 500
DECIDE = None   # optional decide(p, pack, codex, stage) -> fight?; replaces the bar + protect rule
BARS = [0, .40, .45, .50, .55, .60, .70]
TORCHES = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
REPS = int(sys.argv[2]) if len(sys.argv) > 2 else 300

def artifact(rar, grade, rng):
    """the handoff's grade model (D 1.0 ... S 2.0, jitter 0.85-1.15) placed inside the artifact's real range"""
    i = rng.randrange(TYPES[rar]); _, lo, hi = ARTS[rar][i]
    x = (sim.GRADE_MULT[grade] * rng.uniform(*sim.JITTER) - 0.85) / (2.0 * 1.15 - 0.85)
    return (rar, i, round(lo + (hi - lo) * x))

def gain(pack, codex):
    best = {}
    for rar, t, v in pack:
        if v > codex[(rar, t)] and v > best.get((rar, t), 0): best[(rar, t)] = v
    return sum(v - codex[k] for k, v in best.items())

def adventure(lvl, friend, bar, rng, codex, pool):
    stage, pack, rooms = 0, [], 0
    gap = pick(ZOBO_GAP, rng); since = protect = 0; rule3 = golden = False; ct = 0.0
    while True:
        stage += 1; rooms += 1
        eff = stage + (lvl - 1) * 2
        if protect: protect -= 1; z = False
        else: since += 1; z = since >= gap
        if z:
            p = min(1.0, zobo_p(stage, rng, pool) + FRIEND_BONUS[friend])
            if DECIDE: fight = DECIDE(p, pack, codex, stage)
            else: fight = p >= (PROTECT if gain(pack, codex) >= MIN_GAIN else bar)
            if not fight: return pack, rooms - 1, ct                      # retreat: keep all, refund
            if rng.random() < p:
                t = STAGE_TABLE[min(28, eff)][:4]
                rar = pick(dict(zip(TYPES, [x / sum(t) for x in t])), rng)
                pack.append(artifact(rar, pick(GRADE_ZOBO, rng), rng))
                since = 0; gap = pick(ZOBO_GAP, rng); continue
            rng.shuffle(pack); return pack[lose_count(stage, rng):], rooms, ct
        res = roll_room(eff, rng)
        if res == 'buff':
            b = rng.randrange(3)
            if b == 0: rule3 = True
            elif b == 1: golden = True
            else: protect = 3
        elif res == 'chest':
            kind, amt = pick({c[0]: c[1] for c in CHEST}, rng)
            if kind == 'torch': ct += amt / 100
        else:
            for _ in range(3 if rule3 else 1):
                pack.append(artifact(res, 'S' if golden else pick(GRADE_NORMAL, rng), rng))
            rule3 = golden = False

def event(bar, lvl, friend, rng, pool):
    codex = {(r, i): CODEX_NOW[r][i] for r in TYPES for i in range(TYPES[r])}
    start = sum(codex.values()); t = float(TORCHES)
    while t >= 1:
        pack, rooms, ct = adventure(lvl, friend, bar, rng, codex, pool)
        if rooms > t: pack = pack[:int(len(pack) * t / rooms)]
        t += ct - rooms
        for rar, i, v in pack:
            if v > codex[(rar, i)]: codex[(rar, i)] = v
    return sum(codex.values()) - start

if __name__ == '__main__':
    print(f'{TORCHES} torches at x1, {REPS} runs each; codex starts at {sum(map(sum, CODEX_NOW.values())):,}\n')
    for label, lvl, friend, pool in [('torch L3, friends +8', 3, 2, ZOBO_POOL_BASE), ('torch L4, friends +8', 4, 2, ZOBO_POOL_BASE),
                                     ('torch L5, friends +8', 5, 2, ZOBO_POOL_BASE), ('torch L4, no friends', 4, 0, ZOBO_POOL_BASE),
                                     ('torch L4, friends +8, tougher Zobos', 4, 2, ZOBO_POOL_HARD)]:
        rng = random.Random(3)
        res = {}
        for bar in BARS:
            g = [event(bar, lvl, friend, rng, pool) for _ in range(REPS)]
            res[bar] = (st.mean(g), st.stdev(g) / len(g) ** .5)
        best = max(res, key=lambda b: res[b][0])
        cells = '  '.join(f'{"always" if b == 0 else f"{int(b*100)}%":>6}: {m:5.0f}±{se:3.0f}{"*" if b == best else " "}' for b, (m, se) in res.items())
        print(f'{label:36} {cells}')
