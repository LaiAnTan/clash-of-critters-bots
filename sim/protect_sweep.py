"""Sweep the protect rule (PROTECT bar x MIN_GAIN) from the current codex, normal bar 50%."""
import random, sys, os, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_bar as sb
TORCHES, REPS = int(sys.argv[1]), int(sys.argv[2])
sb.TORCHES = TORCHES
PROTECTS = [.70, .80, .90, .95, 1.01]       # 1.01 = never fight while holding one
GAINS = [1, 250, 500, 1000, 2000]
for label, lvl, friend in [('L3 +8', 3, 2), ('L4 +8', 4, 2), ('L5 +8', 5, 2), ('L4 no friends', 4, 0)]:
    print(f'\n{label}: mean team-score gain over {TORCHES} torches ({REPS} runs)')
    print('min gain ' + ''.join(f'{("never" if p > 1 else f"{int(p*100)}%"):>9}' for p in PROTECTS))
    res = {}
    for g in GAINS:
        row = []
        for p in PROTECTS:
            sb.PROTECT, sb.MIN_GAIN = p, g
            rng = random.Random(5)
            m = st.mean(sb.event(.50, lvl, friend, rng, sb.ZOBO_POOL_BASE) for _ in range(REPS))
            res[(g, p)] = m; row.append(m)
        print(f'{g:>8} ' + ''.join(f'{m:9.0f}' for m in row))
    b = max(res, key=res.get)
    print(f'best: need {"never" if b[1] > 1 else f"{int(b[1]*100)}%"} once a record is worth >= {b[0]}  ({res[b]:.0f}); current 90%/500: {res[(500, .90)]:.0f}')
