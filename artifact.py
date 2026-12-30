#!/usr/bin/env python3
"""Artifact Adventure auto-player (Clash of Critters) over adb.

Strategy (from the simulation write-up):
  * play at x1 (set it in game before starting)
  * at a Zobo: fight if the shown win chance >= FIGHT_BAR (0 = always, when no record is in the pack)
  * if the backpack holds a new team record worth >= MIN_GAIN over the codex,
    only fight at >= PROTECT_BAR, else retreat (keeps everything, refunds the room)

Usage:
  ./critters artifact --check          read the current screen once and print what the bot sees
  ./critters artifact --offline        run the screen reader over shots/*.png (no phone needed)
  ./critters artifact                  play until torches run out (Ctrl+C to stop)
  ./critters artifact --max-runs 20    stop after 20 adventures
"""
import argparse, csv, difflib, os, random, re, sys, threading, time
from collections import Counter
from datetime import datetime
import numpy as np
from PIL import Image, ImageOps
import ocr
from phone import Phone

# ----------------------------------------------------------------- settings
FIGHT_BAR = 0         # no record in the pack: always fight (a loss costs the team score nothing; a win reaches rarer rooms)
PROTECT_BAR = 90      # bar while carrying a valuable new record
MIN_GAIN = 1          # protect any new team record: near the codex ceiling even small gains are worth keeping (sim: +1-2.5% team score vs 500)
STOP_TORCHES = 1      # stop when torches fall below this
PACE = (1.2, 2.2)     # seconds between actions (raise to slow it down further)
CODEX_REFRESH_RUNS = 10   # re-read Collections every N adventures (teammates add records)
TORCH_AT = {1: 900_000, 2: 1_900_000, 3: 5_000_000, 4: 14_000_000}   # silver for the next torch level, by current level (rewards-track tiers with a torch)
SILVER_JUMP_MAX = 100_000  # a bigger rise in one read is a misread (one adventure earns up to ~20K)
HANG_SECONDS = 180        # no step finished for this long (Apple Vision text recognition can hang) -> restart the bot
TORCH_RETRY_RUNS = 5      # adventures to wait before looking again when the torch tier had no Claim button

# tap points on a 1080x2412 screen; scaled to the real screen size
REF_W, REF_H = 1080, 2412
P = dict(start=(580, 2130), collections=(110, 2130), advance=(540, 2060),
         retreat=(270, 1960), fight=(790, 1960), accept=(540, 2262),
         cont=(540, 1700), close=(540, 2340), track=(930, 330))

NAMES = {  # codex names by rarity, as seen in Collections
    'red': ['Tutankhamun Mask', 'Gold Scarab', 'Sacred Scepter'],
    'gold': ['Obsidian Cat Statue', 'Heart Pendant', 'Eye of Horus', 'Serpent Bracelet'],
    'purple': ['Mummeow', 'Lavish Robes', 'Canopic Jar', 'Marked Tablet', 'Majestic Bird', 'Royal Perfume'],
    'blue': ['Mystic Herbs', 'Choco Coins', 'Djedya See Me', 'Feline Hourglass', 'Clay Bowl',
             'Papyrus Tapestry', 'Spectral Fesikh'],
}
ALL_NAMES = [n for v in NAMES.values() for n in v]
VALUES = {  # value range of each artifact (Tatari Companion guide); reads far outside it are misreads
    'Tutankhamun Mask': (5555, 10000), 'Sacred Scepter': (6000, 9100), 'Gold Scarab': (5000, 9961),
    'Obsidian Cat Statue': (2000, 5000), 'Heart Pendant': (2600, 4200), 'Serpent Bracelet': (2300, 4100),
    'Eye of Horus': (2000, 4100), 'Lavish Robes': (1200, 2500), 'Mummeow': (1200, 2600), 'Marked Tablet': (1500, 2200),
    'Canopic Jar': (1000, 2800), 'Royal Perfume': (900, 2100), 'Majestic Bird': (1500, 2400), 'Choco Coins': (300, 667),
    'Mystic Herbs': (300, 750), 'Spectral Fesikh': (150, 610), 'Papyrus Tapestry': (400, 620),
    'Djedya See Me': (200, 700), 'Clay Bowl': (260, 650), 'Feline Hourglass': (300, 778)}
VALUE_SLACK = (0.7, 1.3)  # allowed below the low / above the high end (buffs like Golden Touch can push a value up)


def plausible(name, v):
    lo, hi = VALUES.get(name, (0, 10**9))
    return lo * VALUE_SLACK[0] <= v <= hi * VALUE_SLACK[1]
DISMISS = ('confirm', 'got it', 'okay', 'ok', 'close', 'continue', 'open another', 'open all', 'skip')  # buttons on reward screens (never Claim/Collect: rewards are left for the player)
UNKNOWN_LIMIT = 8       # unrecognised screens in a row before trying to recover
MAX_RECOVERIES = 6      # recoveries in a row (back / relaunch) before giving up
HERE = os.path.dirname(os.path.abspath(__file__))


# ----------------------------------------------------------------- reading the screen
def norm(s):
    return re.sub(r'\s+', ' ', s).strip()


def match_name(text, cutoff=0.72):
    """best codex name contained in a text line (fuzzy), or None"""
    t = re.sub(r'^[^A-Za-z]*[A-Z]?\s*(?=[A-Z][a-z])', '', norm(text))  # drop grade letter / icon junk
    best = difflib.get_close_matches(t, ALL_NAMES, n=1, cutoff=cutoff)
    if best:
        return best[0]
    for n in ALL_NAMES:                       # partial (e.g. 'Obsidian Cat Statu')
        if difflib.SequenceMatcher(None, n.lower(), t.lower()).ratio() > cutoff:
            return n
    return None


def num(s):
    s = s.replace('O', '0').replace('o', '0').replace(',', '').replace('.', '')
    m = re.findall(r'\d{2,6}', s)
    return int(m[-1]) if m else None


def classify(lines):
    T = ' | '.join(t for t, *_ in lines).lower()
    if 'in the way' in T or 'win chance' in T.replace(' ', '') or 'winchance' in T.replace(' ', ''):
        return 'zobo'
    if 'ended' in T and 'earnings' in T:
        return 'ended'
    if 'tap anywhere' in T:
        return 'popup'
    if 'records your team' in T or 'total value' in T:
        return 'collections'
    if 'adventure stage' in T or ('advance' in T and 'backpack' in T):
        return 'advance'
    if 'collections' in T and ('adventure!' in T or 'start' in T):
        return 'start'
    return 'unknown'


def looks_like_zobo(img):
    """pixel check: blue Fight button + white button captions (no text recognition needed)"""
    w, h = img.size
    px = lambda x, y: img.getpixel((int(x * w / REF_W), int(y * h / REF_H)))
    r, g, b = px(790, 1960)
    wr, wg, wb = px(140, 2050)
    return b > r + 60 and b > 100 and min(wr, wg, wb) > 220


def crop_ocr(img, box, invert=False, scale=2):
    """OCR a region (ref coords) after upscaling; helps the tesseract fallback a lot"""
    w, h = img.size
    x0, y0, x1, y1 = box
    c = img.crop((int(x0 * w / REF_W), int(y0 * h / REF_H), int(x1 * w / REF_W), int(y1 * h / REF_H)))
    c = c.resize((c.width * scale, c.height * scale))
    g = ImageOps.grayscale(c)
    if invert:
        g = ImageOps.invert(g)
    return ocr.read(g.convert('RGB'))


def yellow_number(img, box):
    """Gold/red popups print the value in yellow next to a lavender silver icon, which OCR can glue on
    as a leading '1'. Re-read the value from its yellow pixels only (dark digits on white)."""
    x0, y0, x1, y1 = box
    pad = (y1 - y0) * 0.6
    c = img.crop((int(max(0, x0 - pad)), int(max(0, y0 - pad / 2)), int(x1 + pad), int(y1 + pad / 2)))
    a = np.asarray(c).astype(int)
    yellow = (a[..., 0] > 170) & (a[..., 1] > 140) & (a[..., 2] < 110)
    if yellow.sum() < 30:
        return None
    m = Image.fromarray(np.where(yellow, 0, 255).astype('uint8'))
    m = m.resize((m.width * 2, m.height * 2)).convert('RGB')
    vals = [num(t) for t, *_ in ocr.read(m)]
    vals = [v for v in vals if v is not None and v >= 50]
    return vals[0] if len(vals) == 1 else None


def voted_number(img, box, first, name):
    """The full-screen read can flip 6/8/9 in the yellow value (6686 -> 9899), the same way every time.
    Read an enlarged crop two more ways plus the yellow pixels; return the plausible value most reads agree on."""
    x0, y0, x1, y1 = box
    c = img.convert('RGB').crop((int(x0 - 8), int(y0 - 15), int(x1 + 15), int(y1 + 15)))
    c = c.resize((c.width * 4, c.height * 4), Image.LANCZOS)
    green = ImageOps.invert(ImageOps.autocontrast(c.getchannel('G'))).convert('RGB')
    votes = Counter([first, yellow_number(img, box)])
    for im in (c, green):
        vals = [v for v in (num(t) for t, *_ in ocr.read(im)) if v]
        votes[vals[0] if len(vals) == 1 else None] += 1
    top = [(v, n) for v, n in votes.most_common() if v and plausible(name, v)]
    if not top or top[0][1] < 2 or (len(top) > 1 and top[1][1] == top[0][1]):
        return None
    return top[0][0]


def _chance_numbers(text):
    """'Win chance 55% +8%' / '55+8%' / '55 % + 8 %' -> [55, 8]"""
    t = text.lower().replace('o', '0').replace(' ', '')
    t = t[t.find('chance') + 6:] if 'chance' in t else t
    return [int(x) for x in re.findall(r'\d{1,3}', t)][:2]


def _total(nums):
    if not nums or not 0 < nums[0] <= 100:
        return None
    base = nums[0]
    bonus = nums[1] if len(nums) > 1 and nums[1] in (5, 8, 10) else 0   # friend support +5/+8/+10
    return min(100, base + bonus)


def read_win_chance(img, lines):
    """total win chance = base + friend-support bonus (shown as e.g. '55% +8%')"""
    H = img.size[1]
    for t, x0, y0, x1, y1 in lines:
        if 'chance' in t.lower().replace(' ', ''):
            nums = _chance_numbers(t)
            # bonus may come out as its own text box next to the base number
            if len(nums) == 1:
                for u, ux0, uy0, ux1, uy1 in lines:
                    if u is not t and abs(uy0 - y0) < 80 * H / REF_H and re.fullmatch(r'\+\s*\d{1,2}\s*%?', u.strip()):
                        nums.append(int(re.search(r'\d+', u).group()))
            v = _total(nums)
            if v:
                return v
    for t, *_ in crop_ocr(img, (560, 2110, 1040, 2205), invert=True):
        v = _total(_chance_numbers(t))
        if v:
            return v
    return None


def read_stage(lines):
    for t, *_ in lines:
        m = re.search(r'stage\s*(\d{1,2})', t.lower())
        if m:
            return int(m.group(1))
    return None


def read_torches(img):
    # under Advance / top-left on start (phone, below the notch) / top-left on start (emulator, no notch)
    for box in ((440, 2185, 660, 2245), (20, 160, 260, 225), (20, 40, 260, 110)):
        for t, *_ in crop_ocr(img, box, invert=True):
            n = num(t)
            if n is not None:
                return n
    return None


def read_points(lines):
    """personal points from the start screen's rewards bar, e.g. '43.2K/100K' -> 43200"""
    for t, *_ in lines:
        t = t.replace(',', '.').upper().replace('К', 'K').replace('М', 'M')   # OCR sometimes gives Cyrillic K/M
        m = re.search(r'(\d+(?:\.\d+)?)\s*([KM])\s*[/I|]\s*([\dIO]+(?:\.\d+)?)\s*([KM])', t)
        if m:
            unit = lambda u: 1_000 if u == 'K' else 1_000_000
            goal = round(float(m.group(3).replace('I', '1').replace('O', '0')) * unit(m.group(4)))
            num = m.group(1)
            for n in (num, num[1:] if num.startswith('1') else ''):   # the silver icon can read as a leading '1'
                if n and n[0] != '.' and round(float(n) * unit(m.group(2))) <= goal:
                    return round(float(n) * unit(m.group(2)))
    return None


def read_tier(t):
    """rewards-track label 'Reach 1.9M' (OCR: 'Reach l.9M', 'Reach SM', 'Reach IOOK') -> 1900000"""
    m = re.match(r'\s*reach\s+([0-9IlOoS.,]+)\s*([KM])', t, re.I)
    if not m:
        return None
    n = m.group(1).translate(str.maketrans('IlOoS,', '11005.')).rstrip('.')
    try:
        return round(float(n) * (1_000 if m.group(2).upper() == 'K' else 1_000_000))
    except ValueError:
        return None


def read_popup(img, lines):
    """artifact found popup -> (name, value) or None (chest/buff popups give None).
    Works for blue/purple (name mid-screen) and gold/red (name near the top, value under the picture)."""
    W, H = img.size
    named = [(match_name(t), x0, y0, x1, y1) for t, x0, y0, x1, y1 in lines if y0 > 230 * H / REF_H]
    named = [n for n in named if n[0]]
    if not named:
        return None
    name, nx0, ny0, nx1, ny1 = named[0]
    best = None
    for t, x0, y0, x1, y1 in lines:
        v = num(t)
        if v is None or v < 50 or not re.fullmatch(r'[^A-Za-z]*\d[\d,. ]*[^A-Za-z]*', t.strip()):
            continue
        cx = (x0 + x1) / 2
        if y0 >= ny0 and y0 - ny1 < 1200 * H / REF_H and abs(cx - W / 2) < 300 * W / REF_W \
                and 'stage' not in t.lower():
            d = y0 - ny1
            if best is None or d < best[0]:
                best = (d, v, (x0, y0, x1, y1))
    if best and rarity(name) in ('gold', 'red'):
        v = voted_number(img, best[2], best[1], name)
        return (name, v) if v else None
    if best is None:   # fall back to OCR of the band under the name
        for t, *_ in crop_ocr(img, (240, ny1 * REF_H / H, 840, min(REF_H - 300, ny1 * REF_H / H + 1100)), invert=True):
            v = num(t)
            if v and v >= 50:
                best = (0, v); break
    return (name, best[1]) if best else None


def read_codex_page(img, lines):
    """collections grid -> {name: value}. Values are the 3-5 digit numbers; the name sits just above."""
    out = {}
    H = img.size[1]
    nums = [(num(t), x0, y0, x1, y1) for t, x0, y0, x1, y1 in lines
            if re.fullmatch(r'[\W_]*[0-9oO,]{3,6}[\W_]*', t.strip())]
    names = [(match_name(t, 0.6), x0, y0, x1, y1) for t, x0, y0, x1, y1 in lines]
    names = [n for n in names if n[0]]
    for v, x0, y0, x1, y1 in nums:
        if v is None or y0 < 250 * H / REF_H:
            continue
        cx = (x0 + x1) / 2
        cands = [(n, abs((nx0 + nx1) / 2 - cx) + abs(y0 - ny1)) for n, nx0, ny0, nx1, ny1 in names
                 if 0 < y0 - ny1 < 140 * H / REF_H and abs((nx0 + nx1) / 2 - cx) < 150]
        if not cands:   # fall back to OCR of the name strip above this number
            col_x0 = cx - 125
            for t, *_ in crop_ocr(img, (col_x0 * REF_W / img.size[0], (y0 - 95) * REF_H / H,
                                        (col_x0 + 250) * REF_W / img.size[0], (y0 - 20) * REF_H / H)):
                n = match_name(t, 0.6)
                if n:
                    cands = [(n, 0)]
        if cands:
            n = min(cands, key=lambda c: c[1])[0]
            out[n] = max(out.get(n, 0), v)
    return out


def rarity(name):
    for r, ns in NAMES.items():
        if name in ns:
            return r
    return '?'


# ----------------------------------------------------------------- bot
class Bot:
    def __init__(self, phone, args):
        self.ph, self.a = phone, args
        self.codex, self.pack = {}, []
        self.runs = 0
        self.codex_at = -1
        self.last = None
        self.unread = 0
        self.codex_start = None
        self.bot_gain = 0
        self.mate_gain = 0
        self.torches = None
        self.points = None
        self.torch_level = None   # set from the first silver read: earlier torch tiers are taken as claimed
        self.torch_retry_at = 0
        self.points_seen = None
        self.unread_find = False
        self.unknown = 0
        self.recoveries = 0
        self.log = open(os.path.join(HERE, 'artifact_log.csv'), 'a', newline='')
        self.w = csv.writer(self.log)

    def status(self):
        if self.codex_start is None:
            return 'Team score: reading Collections...'
        now = sum(self.codex.values())
        return (f'Team score {self.codex_start:,} -> {now:,}  (+{now - self.codex_start:,}: '
                f'+{self.bot_gain:,} from this bot, +{self.mate_gain:,} from teammates)  '
                f'| adventures {self.runs} | torches {self.torches if self.torches is not None else "?"}'
                f' | silver {f"{self.points:,}" if self.points is not None else "?"} | torch Lv{self.torch_level or "?"}')

    def say(self, *m):
        sys.stdout.write('\r\033[K')            # clear the status line
        print(datetime.now().strftime('%H:%M:%S'), *m)
        sys.stdout.write('\033[1;7m ' + self.status() + ' \033[0m')   # redraw it, highlighted
        sys.stdout.flush()

    def sleep(self, a=None, b=None):
        a, b = (a, b) if a is not None else PACE
        time.sleep(random.uniform(a, b))
        if random.random() < 0.02:            # occasional longer pause
            time.sleep(random.uniform(3, 8))

    def look(self, need_detail=True):
        img = self.ph.shot()
        lines = ocr.read(img, fast=True)
        scr = classify(lines)
        if scr in ('advance', 'unknown') and looks_like_zobo(img):
            scr = 'zobo'
        if need_detail and scr in ('popup', 'zobo', 'ended', 'collections', 'unknown'):
            lines = ocr.read(img)              # accurate pass only for screens it must read closely
            scr = classify(lines) if scr == 'unknown' else scr
        return img, lines, scr

    def read_codex(self):
        self.say('reading Collections...')
        merged = {}
        for _ in range(2):                  # a second pass if text recognition missed an artifact
            self.ph.tap('collections'); time.sleep(1.5)
            last = None
            for _ in range(4):
                img, lines, scr = self.look()
                page = read_codex_page(img, lines)
                merged.update({k: max(v, merged.get(k, 0)) for k, v in page.items() if plausible(k, v)})
                if page == last:
                    break
                last = page
                self.ph.swipe_up(); time.sleep(1.0)
            self.ph.tap('close'); time.sleep(1.2)
            if all(n in merged for n in ALL_NAMES):
                break
        before = sum(self.codex.values())
        self.codex.update(merged)           # Collections is the truth: also undoes an earlier misread find
        if self.codex_start is None:
            self.codex_start = sum(self.codex.values())
        else:
            self.mate_gain += sum(self.codex.values()) - before
        missing = [n for n in ALL_NAMES if n not in self.codex]
        self.say(f'codex: {len(self.codex)} artifacts, total {sum(self.codex.values())}'
                 + (f' | not read: {", ".join(missing)}' if missing else ''))

    NON_ARTIFACT = ('chest', 'pinball', 'torch', 'buff', 'rule of', 'golden touch', 'divine', 'protection',
                    'candy', 'capsule', 'bento', 'wishbox', 'glitter', 'obtained', 'reward')

    def read_popup_sure(self, img, lines):
        """Read an artifact popup until the same name+value is read twice in a row (values can animate).
        Returns ((name, value) | None, kind-of-other-popup | None, last image)."""
        prev = None
        for _ in range(8):
            got = read_popup(img, lines)
            if got and not plausible(*got):
                self.say(f'ignoring misread {got[0]} {got[1]} (outside its value range)')
                got = None
            if got and got == prev:
                return got, None, img
            if not got:
                text = ' '.join(t for t, *_ in lines).lower()
                kind = next((k for k in self.NON_ARTIFACT if k in text), None)
                if kind and not any(match_name(t) for t, *_ in lines):
                    return None, kind, img
            prev = got
            time.sleep(0.6)
            img, lines, scr = self.look()
            if scr != 'popup' and not any(match_name(t) for t, *_ in lines):   # caption can misread: stay while a name shows
                break
        return (prev, None, img) if prev else (None, None, img)

    def wait_result(self, stage, timeout=6):
        """after Advance, wait until the room's result (popup / Zobo / next stage) is on screen"""
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(0.4)
            img, lines, scr = self.look(need_detail=False)
            if scr in ('popup', 'zobo', 'ended') or (scr == 'advance' and read_stage(lines) != stage):
                return

    def record_gain(self):
        if self.codex_start is None:     # restarted mid-adventure: backpack and records unknown -> play it safe
            return {'unknown backpack (resumed run)': 1}
        if self.unread_find:             # a find this adventure couldn't be read: it may be a record
            return {'unread find': 1}
        best = {}
        for n, v in self.pack:
            if v > self.codex.get(n, 0) and v > best.get(n, 0):
                best[n] = v
        return {n: v - self.codex.get(n, 0) for n, v in best.items()}

    def decide(self, p, stage):
        gains = self.record_gain()
        big = {n: g for n, g in gains.items() if g >= MIN_GAIN}
        bar = PROTECT_BAR if big else FIGHT_BAR
        fight = p >= bar
        why = (f'protecting {", ".join(f"{n} +{g}" for n, g in big.items())}' if big else 'no valuable record in pack')
        return fight, bar, why

    def claim_torch(self, need):
        """open the rewards track, find the tier worth `need` silver and press Claim inside that card only;
        every other reward is left alone"""
        self.say(f'silver {self.points:,} reached the torch Lv{self.torch_level + 1} tier ({need:,}) -> opening the rewards track')
        self.ph.tap('track'); time.sleep(3)
        claimed = centred = got = False
        for _ in range(40):
            img = self.ph.shot(); lines = ocr.read(img)
            tiers = [(read_tier(t), y0) for t, x0, y0, x1, y1 in lines if read_tier(t)]
            if not tiers:
                break
            card = next((y for v, y in tiers if v == need), None)
            if card is None:
                hi = max(v for v, _ in tiers)
                if min(v for v, _ in tiers) < need < hi:
                    break       # the tier should be on screen but its label wasn't read
                a, b = ('600', '1800') if need > hi else ('1800', '600')   # higher tiers are further up
                self.ph._run('shell', 'input', 'swipe', '540', a, '540', b, '900')
                time.sleep(1.5); continue
            if not 300 < card < 1500 and not centred:     # bring the whole card into view, clear of the X bar
                centred = True
                self.ph._run('shell', 'input', 'swipe', '540', '1300', '540', str(1300 - (card - 900)), '1200')
                time.sleep(1.5); continue
            img.save(os.path.join(HERE, 'shots', f'torch_tier_{int(time.time())}.png'))
            btn = [l for l in lines if l[0].strip(' !.').lower().startswith('claim') and card - 20 < l[2] < card + 340]
            sx, sy = img.width / REF_W, img.height / REF_H
            if max(img.getpixel((int(1000 * sx), int((card + 150) * sy)))[:3]) < 120:
                got = True      # greyed out with ticks: the game already gave this tier when it was reached
                break
            if btn:
                _, x0, y0, x1, y1 = btn[0]
                self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2, 6); time.sleep(2.5)
                claimed = True
                self.dismiss_reward()
            break
        if got:
            self.torch_level += 1
            self.say(f'the {need:,} tier was already received (the game gives tiers automatically) -> torch Lv{self.torch_level}')
        elif claimed:
            self.torch_level += 1
            self.say(f'claimed the torch tier ({need:,}) -> torch Lv{self.torch_level}')
            self.w.writerow([time.strftime('%F %T'), 'torch', self.torch_level, need, self.points]); self.log.flush()
        else:
            self.torch_retry_at = self.runs + TORCH_RETRY_RUNS
            self.say(f'no Claim button on the {need:,} tier (screenshot in shots/); trying again in {TORCH_RETRY_RUNS} adventures')
        for _ in range(3):
            self.ph.tap('close'); time.sleep(2.5)
            if not any(read_tier(t) for t, *_ in ocr.read(self.ph.shot(), fast=True)):
                break

    def dismiss_reward(self):
        """after a claim: press OK/Confirm-type buttons on the reward pop-up until the track is back"""
        for _ in range(5):
            lines = ocr.read(self.ph.shot())
            if any(read_tier(t) for t, *_ in lines):
                return
            b = [l for l in lines if norm(l[0]).lower().strip(' !.') in DISMISS and 'claim' not in l[0].lower()]
            if b:
                _, x0, y0, x1, y1 = b[0]; self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2, 6)
            else:
                self.ph.tap_at(540, 1500, 20)   # tap empty space to close a 'you got' pop-up
            time.sleep(2)

    def step(self):
        img, lines, scr = self.look()
        for t, x0, y0, x1, y1 in lines:
            if 'claim now' in t.lower().replace('  ', ' '):    # buff rooms inside an adventure (e.g. Golden Touch)
                self.say('"Claim now" (buff room) -> tapping it')
                self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2)
                time.sleep(1.5)
                return True
        if any('tatari party' in t.lower() or t.strip().lower() == 'mall' for t, *_ in lines):
            self.say('on the Pinball screen -> opening Artifact Adventure')
            # the tile moves up when another event above it ends: use the lowest time label ("Ends in 1d" / "08:32:52") on the right side
            k = REF_H / img.size[1]
            tiles = [((x0 + x1) / 2 * k, y0 * k) for t, x0, y0, x1, y1 in lines
                     if re.search(r'ends in|\d\d:\d\d:\d\d', t.lower()) and x0 * k > 850 and 450 < y0 * k < 1000]
            x, y = max(tiles, key=lambda c: c[1]) if tiles else (980, 860)
            self.ph.tap_at(x, y - 60, 5); time.sleep(4)
            return True
        if scr == 'unknown':
            for t, x0, y0, x1, y1 in lines:
                if norm(t).lower().strip(' !.') in DISMISS:
                    img.save(os.path.join(HERE, 'shots', f'dismiss_{int(time.time())}.png'))
                    self.say(f'"{norm(t)}" on an unrecognised screen -> tapping it (screenshot saved)')
                    self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2)
                    time.sleep(1.5)
                    return True
            self.unknown += 1
            if self.unknown >= UNKNOWN_LIMIT:
                fn = os.path.join(HERE, 'shots', f'unknown_{int(time.time())}.png'); img.save(fn)
                self.unknown = 0
                self.recoveries += 1
                if self.recoveries > MAX_RECOVERIES:
                    self.say(f'Stopped: could not get back to the event after {MAX_RECOVERIES} tries (saved {fn})')
                    return False
                if not self.ph.game_in_front():
                    self.say(f'game not in front -> relaunching it (saved {os.path.basename(fn)})')
                    self.ph.launch_game(); time.sleep(20)
                else:
                    self.say(f'screen not recognised -> pressing back (saved {os.path.basename(fn)})')
                    self.ph.back(); time.sleep(2)
                return True
            time.sleep(1.2); return True
        self.unknown = 0
        self.recoveries = 0

        if scr == 'start':
            t = read_torches(img); self.torches = t
            pts = read_points(crop_ocr(img, (790, 400, 1080, 455)))   # silver bar under Obtain
            seen, self.points_seen = self.points_seen, pts
            if pts is not None and (self.points is None or 0 <= pts - self.points <= SILVER_JUMP_MAX
                                    or pts == seen):   # the same odd reading twice in a row is believed
                self.points = pts
                if self.torch_level is None:
                    self.torch_level = 1 + sum(pts >= v for v in TORCH_AT.values())
                need = TORCH_AT.get(self.torch_level)
                if need and pts >= need and self.runs >= self.torch_retry_at:
                    self.claim_torch(need); return True
            if t is not None and t < STOP_TORCHES:
                self.say(f'Stopped: {t} torches left'); return False
            if self.a.max_runs and self.runs >= self.a.max_runs:
                self.say(f'Stopped after {self.runs} adventures'); return False
            if self.codex_at < 0 or self.runs - self.codex_at >= CODEX_REFRESH_RUNS:
                self.read_codex(); self.codex_at = self.runs; return True
            self.pack = []; self.unread_find = False
            self.say(f'start adventure #{self.runs + 1} (torches {t})')
            self.ph.tap('start')
        elif scr == 'advance':
            t = read_torches(img); self.torches = t if t is not None else self.torches
            if t is not None and t < STOP_TORCHES:
                self.say(f'Stopped: {t} torches left'); return False
            self.ph.tap('advance')
            self.wait_result(read_stage(lines))
        elif scr == 'popup':
            got, kind, img = self.read_popup_sure(img, lines)
            if got:
                n, v = got
                if rarity(n) == 'red' or v > self.codex.get(n, 0):   # keep evidence for reds and records
                    img.save(os.path.join(HERE, 'shots', f'{rarity(n)}_{n.replace(" ", "_")}_{v}_{int(time.time())}.png'))
                self.pack.append(got)
                rec = v - self.codex.get(n, 0)
                self.say(f'found {n} ({rarity(n)}) {v}' + (f'  ** record +{rec}' if self.codex and rec > 0 else ''))
                self.w.writerow([datetime.now().isoformat(), 'found', '', n, rarity(n), v, rec if rec > 0 else 0]); self.log.flush()
            elif kind:
                self.say(f'{kind} popup')
            else:
                fn = os.path.join(HERE, 'shots', f'popup_unread_{int(time.time())}.png'); img.save(fn)
                self.say(f'could not read this popup (saved {os.path.basename(fn)}) -> skipping it; '
                         'playing this adventure safe in case it was a record')
                self.unread_find = True
            self.ph.tap('cont')
            time.sleep(0.8)
        elif scr == 'zobo':
            p = read_win_chance(img, lines)
            for _ in range(5):
                if p is not None: break
                time.sleep(0.8); img, lines, _s = self.look(); p = read_win_chance(img, lines)
            stage = read_stage(lines)
            if p is None:
                fn = os.path.join(HERE, 'shots', f'zobo_unread_{int(time.time())}.png'); img.save(fn)
                self.say(f'Stopped: could not read the win chance (saved {os.path.basename(fn)}). Decide this one yourself.')
                return False
            fight, bar, why = self.decide(p, stage)
            self.say(f'stage {stage} Zobo {p}% (bar {bar}) -> {"FIGHT" if fight else "RETREAT"} [{why}]')
            self.w.writerow([datetime.now().isoformat(), 'zobo', stage, p, bar, 'fight' if fight else 'retreat', why]); self.log.flush()
            self.last = 'fight' if fight else 'retreat'
            self.ph.tap(self.last)
        elif scr == 'ended':
            if self.last == 'retreat':          # retreat keeps everything
                banked = list(self.pack)
            else:                                # lost a fight: keep only values still shown
                kept = {num(t) for t, *_ in lines + crop_ocr(img, (0, 680, 1080, 1500), invert=True)}
                banked = [(n, v) for n, v in self.pack if v in kept]
            for n, v in banked if self.codex_start is not None else []:
                if v > self.codex.get(n, 0):
                    self.bot_gain += v - self.codex.get(n, 0)
                    self.say(f'NEW TEAM RECORD banked: {n} {self.codex.get(n, 0)} -> {v} (+{v - self.codex.get(n, 0)})')
                    self.codex[n] = v
            m = re.search(r'earnings\D*(\d[\d,]*)', ' '.join(t for t, *_ in lines).lower())
            self.runs += 1
            self.say(f'adventure #{self.runs} ended, silver {m.group(1) if m else "?"}; codex total now {sum(self.codex.values())}')
            self.w.writerow([datetime.now().isoformat(), 'ended', '', '', '', m.group(1) if m else '', len(banked)]); self.log.flush()
            self.pack = []; self.unread_find = False
            self.ph.tap('accept')
        elif scr == 'collections':
            self.ph.tap('close')
        self.sleep()
        return True


def offline():
    d = os.path.join(HERE, 'shots')
    for f in sorted(os.listdir(d)):
        if not f.endswith('.png'): continue
        img = Image.open(os.path.join(d, f)).convert('RGB')
        lines = ocr.read(img); scr = classify(lines)
        extra = ''
        if scr == 'zobo': extra = f'win {read_win_chance(img, lines)}%, stage {read_stage(lines)}'
        if scr == 'popup': extra = str(read_popup(img, lines))
        if scr in ('advance', 'start'): extra = f'torches {read_torches(img)}'
        if scr == 'collections': extra = str(read_codex_page(img, lines))
        print(f'{f:22s} -> {scr:12s} {extra}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--max-runs', type=int, default=0)
    a = ap.parse_args()
    if a.offline:
        offline(); sys.exit()
    ph = Phone(P, (REF_W, REF_H))
    if a.check:
        img, lines = ph.shot(), None
        lines = ocr.read(img); print('screen:', classify(lines))
        sys.exit()
    bot = Bot(ph, a)
    print('Make sure the event screen is open and the multiplier is set to 1x. Ctrl+C to stop.')
    last_step = [time.time()]

    def watchdog():
        while True:
            time.sleep(15)
            if time.time() - last_step[0] > HANG_SECONDS:
                bot.say(f'no progress for {HANG_SECONDS}s (text recognition hung) -> restarting the bot')
                bot.log.flush()
                os.execv(sys.executable, [sys.executable] + sys.argv)
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        stop = os.path.join(HERE, 'STOP')     # ./critters stop
        while bot.step():
            last_step[0] = time.time()
            if os.path.exists(stop):
                os.remove(stop); bot.say('Stopped by ./critters stop.'); break
    except KeyboardInterrupt:
        bot.say('Stopped by you.')
    print()
