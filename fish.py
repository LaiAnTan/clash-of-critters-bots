#!/usr/bin/env python3
"""Fishing Contest auto-player (Clash of Critters) over adb.

  ./critters fish            play the team plan (see PLAN below) until rods run out
  ./critters fish bait 4     fish at x1 until 4 baits have been caught, then stop
  ./critters fish check      read the current screen once and print what the bot sees

It opens the game and the Fishing Contest by itself (from Pinball, the town, or with the game closed).
"""
import csv, difflib, os, re, sys, time
from datetime import datetime
import numpy as np
from PIL import Image, ImageOps
import ocr
from phone import Phone
from team import Link, drop_count, load_team

# ----------------------------------------------------------------- settings
REF_W, REF_H = 1080, 2400          # tap points and boxes below are on this screen size
PT = dict(dismiss=(540, 230), pinball_tab=(970, 2300), offer_close=(1003, 338), event_close=(540, 2350), collections=(110, 2130), cast=(540, 2050), mult=(735, 1965), luck=(110, 1940), rewards=(960, 2130), close=(540, 2300),
          bait=(965, 1950))     # bait button above Rewards; only there while holding baits
BOX = dict(rods=(495, 2165, 650, 2245), mult=(680, 1910, 800, 2020), luck=(50, 1880, 175, 2000),
           button=(420, 1940, 660, 2170), sky=(0, 300, 1080, 700),
           bait=(890, 1965, 1040, 2035))   # the count under the bait button
CONFIRM_WORDS = ('claim', 'confirm', 'ok', 'okay', 'collect', 'got it', 'continue', 'receive')  # green buttons it may press
REWARD_DOT = (1035, 2065)          # red dot on the Rewards button when something can be claimed
MULTS = [1, 2, 3, 5, 10, 20, 50, 100, 200]   # order the multiplier button cycles through
ROD_AT = {1: 800_000, 2: 2_200_000, 3: 5_600_000}   # points that unlock the next rod, by current rod level
LUCK_RECHECK = 90         # s between Luck panel reads, to notice a teammate's scatter in time
POINTS_RECHECK = 150      # casts between Rewards-panel reads of the points total, to correct the running estimate
ROD_DROP_CASTS = 3         # a read may drop by at most this many casts' worth of rods since the last one; more is a misread
CLAIM_RETRIES = 3           # extra Rewards checks when a claim did not bring the next rod
ROD_LEVEL = {'basic': 1, 'purple': 2, 'gold': 3}   # for FISH_UNTIL; the Luck panel shows the rod's level as +N

# the plan, from the "Fishing Contest: Team Plan" doc
PLAN = dict(
    big_mult=20,          # multiplier while baits are up
    min_active=3,         # use big_mult when at least this many baits are active (team luck from bait)
    hold=4,               # drop our own baits only once we hold this many, all at once
    use_up_at=50,         # rods left when every bait still held is dropped, so none are left when the rods run out
    x1_only_below=1000,   # with this many rods or fewer at the start, never leave x1
    gold_rod_from=2500,   # with this many rods or more, keep big_mult until the Gold rod, else Purple
)
# mini-game: a float slides along a bar; tap while it is inside the yellow zone
BAR_Y = (1760, 1790)      # rows of the bar
BAR_X = (280, 830)        # columns of the bar
FLOAT_RANGE = (312, 796)   # the float's centre bounces between these x values
FLOAT_SPEED = 355         # px/s the float moves when there's no measurement yet; each mini-game measures its own
FRAME_AT = 0.03           # s after asking for the bar's rows that the frame is captured (the request takes ~0.06 s)
TAP_LAG = 0.04            # s between sending a tap and the game seeing it (input tap takes ~0.047 s)
AIM = 0.15                # tap when the float will be within this share of the zone's width from its middle
TAP_PAUSE = 0.3           # s after a tap before aiming again (the zone jumps after a hit)
BAR_GONE = 1.0            # s without the bar before the mini-game counts as over (it blinks after a tap)
MG_LOG = 'minigame_log.csv'   # one row per mini-game tap: hit or miss, for tuning the numbers above
MINIGAME_TIMEOUT = 35     # the mini-game's own timer is 30 s
REEL_TIMEOUT = 40         # seconds to wait for a bite
SWIPE_X = 0.12            # Collections scroll line, as a share of the width (a swipe that doesn't move = a tap)
TILE_COLUMN = (860, 1080, 120, 1700)   # Pinball's right-hand column of event tiles (x0, x1, y0, y1)
TILE_MATCH = 0.7          # picture match needed to call it the Fishing Contest tile (it scores 0.95, others <0.4)
TILE_TAP = (75, 80)       # from the matched fish picture's corner to the middle of the tile
START_TRIES = 80          # home() steps allowed at start-up (game launch and loading take a minute or two)
SUSPECT_JUMP = 5          # a catch this many times the team record is treated as a misread
DROP_PREP = 15            # s before a team drop: stop casting and wait for the agreed time
PRETEND_DROP = os.environ.get('FISH_PRETEND_DROP') == '1'   # pretend to drop without tapping (testing)
STOP_FILE = 'STOP'        # create this file in the project folder to stop after the current cast
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'fish_log.csv')


# ----------------------------------------------------------------- reading the screen
def box(img, k):
    sx, sy = img.width / REF_W, img.height / REF_H
    x0, y0, x1, y1 = BOX[k]
    return img.crop((int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)))


def white_text(crop, scale=3):
    """white game text with a dark outline -> black on white, upscaled, for OCR"""
    a = np.asarray(crop.convert('RGB')).astype(int)
    m = (a.min(axis=2) > 200)
    out = Image.fromarray(np.where(m, 0, 255).astype('uint8'))
    return ImageOps.expand(out.resize((out.width * scale, out.height * scale)), 20, fill=255)


def read_int(img, k):
    crop = white_text(box(img, k))
    for c in (crop, ImageOps.expand(crop, border=40, fill=crop.getpixel((0, 0)))):   # a lone "1" reads only with margin
        txt = ' '.join(l[0] for l in ocr.read(c)).replace('O', '0').replace('o', '0')
        nums = re.findall(r'\d[\d,]*', txt)          # the last number: an icon on the left can read as a digit
        if nums:
            n = nums[-1]
            if len(n) >= 4 and ',' not in n:         # the game writes 1,000 and up with a comma: a 4th digit
                n = n[1:]                            # without one is the icon joined on ("3229" for 229)
            return int(n.replace(',', ''))
    return None


def kg_of(img, line):
    """weight in kg from an OCR line like '[icon] 145.76 kg'. The icon is cut off by finding where the
    first bright blob (the icon) ends, then the rest is read again. A bright blob at the very left of the
    scan can be the popup's background or the icon itself, so both are tried, background first."""
    for skip_edge in (True, False):
        v = _kg_read(img, line, skip_edge)
        if v is not None:
            return v
    m = re.search(r'(?:^|[^\d.])\s(\d[\d,]*\.\d\d)\s*k', line[0])  # first read, when clearly separated
    return float(m.group(1).replace(',', '')) if m else None


def _kg_read(img, line, skip_edge):
    t, x0, y0, x1, y1 = line
    left = max(0, int(x0 - 60))
    strip = np.asarray(img.crop((left, int(y0), int(x1 + 10), int(y1))).convert('RGB')).astype(int)
    bright = (strip.max(axis=2) > 150).sum(axis=0)
    runs, start = [], None
    for i, c in enumerate(list(bright > 2) + [False]):
        if c and start is None: start = i
        if not c and start is not None: runs.append((start, i)); start = None
    if skip_edge and runs and runs[0][0] == 0:
        runs = runs[1:]
    cut = int(x0)
    h = y1 - y0                                   # the icon is about 0.6 x the line height wide
    if runs and 0.3 * h <= runs[0][1] - runs[0][0] <= 1.1 * h and len(runs) > 1:
        cut = left + runs[1][0] - 4
    elif runs and runs[0][1] - runs[0][0] > 1.1 * h:         # icon touching the first digit: cut at the
        a, b = runs[0][0] + int(0.5 * h), runs[0][0] + int(0.85 * h)  # narrowest column just after it
        cut = left + a + int(np.argmin(bright[a:b]))
    crop = img.crop((cut, int(y0 - 4), int(x1 + 10), int(y1 + 4)))
    txt = ' '.join(l[0] for l in ocr.read(ImageOps.expand(crop.resize((crop.width * 2, crop.height * 2)), 20)))
    m = re.search(r'(\d[\d,]*\.\d\d)', txt)
    return float(m.group(1).replace(',', '')) if m else None


def sig(img, k=None):
    """small black/white thumbnail of a box's light text, to recognise it again without OCR"""
    a = np.asarray((box(img, k) if k else img).convert('RGB')).astype(int)
    m = (a[..., 0] > 215) & (a[..., 1] > 215)          # white (multiplier) or pale yellow (luck) text
    return np.asarray(Image.fromarray((m * 255).astype('uint8')).resize((24, 24))) > 127


def same(s1, s2):
    return s1 is not None and s2 is not None and (s1 != s2).mean() < 0.06


def read_bar(img):
    """(float x, yellow zone start, yellow zone end) in REF pixels, or None if no mini-game bar"""
    sx, sy = img.width / REF_W, img.height / REF_H
    return bar_in(img.crop((int(BAR_X[0] * sx), int(BAR_Y[0] * sy), int(BAR_X[1] * sx), int(BAR_Y[1] * sy))), sx)


def bar_in(crop, sx):
    """the float and yellow zone in a crop of the bar's rows and columns"""
    a = np.asarray(crop.convert('RGB')).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = np.where(((r > 180) & (g < 90) & (b < 90)).any(axis=0))[0]
    yel = np.where(((r > 220) & (g > 200) & (b < 80)).sum(axis=0) >= 3)[0]
    if len(red) == 0 or len(yel) < 10:
        return None
    to_x = lambda i: BAR_X[0] + i / sx
    return to_x(red.mean()), to_x(yel.min()), to_x(yel.max())


def float_at(x0, d, dt, lo, hi, speed=FLOAT_SPEED):
    """where a float at x0 moving in direction d (+1/-1) is after dt seconds, bouncing between lo and hi"""
    span = hi - lo
    p = (x0 - lo) + d * speed * dt
    p %= 2 * span
    return lo + (p if p <= span else 2 * span - p)


def float_motion(seen):
    """(direction +1/-1, speed px/s) from recent (time, x) readings, or (None, None) right after a bounce"""
    if len(seen) < 2 or abs(seen[-1][1] - seen[-2][1]) < 2:
        return None, None
    d = 1 if seen[-1][1] > seen[-2][1] else -1
    run = [seen[-1]]                                 # readings since the last bounce, newest first
    for s in reversed(seen[:-1]):
        if (run[-1][1] - s[1]) * d <= 0:
            break
        run.append(s)
    if len(run) >= 3 and run[0][0] - run[-1][0] > 0.1:
        return d, abs(run[0][1] - run[-1][1]) / (run[0][0] - run[-1][0])
    return d, FLOAT_SPEED


def button_state(img):
    """'ready' (green cast button), 'wait' (grey, line in the water), 'reel' (purple), or None"""
    a = np.asarray(box(img, 'button').convert('RGB')).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    n = r.size
    purple = ((r > 120) & (b > 200) & (g < 120)).sum() / n
    green = ((g > 170) & (r < 170) & (b < 140)).sum() / n
    grey = ((abs(r - g) < 12) & (abs(g - b) < 12) & (r > 150) & (r < 245)).sum() / n
    best = max((purple, 'reel'), (green, 'ready'), (grey, 'wait'))
    return best[1] if best[0] > 0.12 else None


def green_behind(img, line):
    """True if a text line sits on a green button"""
    t, x0, y0, x1, y1 = line
    a = np.asarray(img.crop((int(x0) - 15, int(y0) - 12, int(x1) + 15, int(y1) + 12)).convert('RGB')).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return ((g > 170) & (r < 180) & (b < 110)).mean() > 0.35


def dimmed(img):
    """a popup darkens the whole screen behind it"""
    return np.asarray(box(img, 'sky').convert('L')).mean() < 90


def tabs_bright(img):
    """the bottom tabs' white labels (town, Pinball) at full brightness: no popup is covering the screen,
    even when the town is dark because it's evening there"""
    a = np.asarray(img.convert('RGB').resize((REF_W, REF_H))).max(-1)[2320:2375]
    return all(np.percentile(a[:, x0:x1], 98) > 230 for x0, x1 in ((40, 190), (890, 1050)))


def sky_blue(img):
    """the fishing screen has open sky at the top; the town (whose grass passes for the cast button) doesn't"""
    a = np.asarray(box(img, 'sky').convert('RGB')).astype(int)
    return ((a[..., 2] > 200) & (a[..., 2] > a[..., 0] + 40)).mean() > 0.25


def left_event(img):
    """out on the Pinball screen or the town (tabs or Pinball's PUSH button showing)"""
    t = ocr_text(img)
    return any(w in t for w in ('push', 'mall', 'pinball', 'goldrush'))


def ocr_text(img):
    return ' '.join(l[0].lower() for l in ocr.read(img, fast=True))


def reward_ready(img):
    sx, sy = img.width / REF_W, img.height / REF_H
    r, g, b = img.getpixel((int(REWARD_DOT[0] * sx), int(REWARD_DOT[1] * sy)))[:3]
    return r > 200 and g < 90 and b < 90


def on_fishing_screen(img):
    return not dimmed(img) and button_state(img) == 'ready'


def text_mask(crop):
    a = np.asarray(crop.convert('RGB')).astype(int)
    return (a[..., 0] > 215) & (a[..., 1] > 215) & (a[..., 2] > 215)


MULT_REFS = {v: text_mask(Image.open(os.path.join(HERE, 'ref', f'mult_{v}.png'))) for v in MULTS}
TILE_REF = np.asarray(Image.open(os.path.join(HERE, 'ref', 'fishing_tile.png')).convert('L')).astype(float)
TILE_REF = (TILE_REF - TILE_REF.mean()) / TILE_REF.std()


def fishing_tile(img):
    """where the Fishing Contest tile is on the Pinball screen, as (x, y) in REF coordinates, or None.
    The tile moves up and down the right-hand column as other events come and go, so it's found by its
    picture (the fish), searched over the whole column."""
    g = np.asarray(img.convert('L').resize((REF_W, REF_H))).astype(float)
    x0, x1, y0, y1 = TILE_COLUMN
    h, w = TILE_REF.shape
    win = np.lib.stride_tricks.sliding_window_view(g[y0:y1, x0:x1], (h, w))[::3, ::3]
    mean = win.mean(axis=(2, 3), keepdims=True)
    std = win.std(axis=(2, 3), keepdims=True) + 1e-6
    score = (((win - mean) / std) * TILE_REF).mean(axis=(2, 3))
    iy, ix = np.unravel_index(score.argmax(), score.shape)
    if score[iy, ix] < TILE_MATCH:
        return None
    return x0 + ix * 3 + TILE_TAP[0], y0 + iy * 3 + TILE_TAP[1]


# ----------------------------------------------------------------- the player
class Fisher:
    def __init__(self, ph):
        self.ph = ph
        self.baits = 0             # baits held, read from the bait button on every status()
        self.pretend_dropped = 0
        self.points = None         # estimated points total: read off the Rewards panel, plus each catch since
        self.points_age = 0        # casts since the points were last read
        self.rod = None            # rod level, once read
        self.casts = 0
        self.best, self.start_best, self.gains, self.team_start = {}, {}, {}, None
        self.rods = None
        self.rod_rejected, self.last_mult = None, 1
        self.luck = None           # luck level from the last Luck panel read
        self.luck_until = 0.0      # when to read the Luck panel again
        self.claim_retry = 0       # claims made that didn't bring the next rod: check Rewards again without waiting for the red dot
        new = not os.path.exists(LOG)
        self.log = open(LOG, 'a', newline='')
        self.w = csv.writer(self.log)
        if new:
            self.w.writerow(['time', 'cast_s', 'minigame_s', 'taps', 'mult', 'luck', 'rods', 'species', 'kg', 'popup', 'record'])

    def say(self, msg):
        print(f'{datetime.now():%H:%M:%S} {msg}', flush=True)

    def tap(self, k, jitter=12):
        sx, sy = (self.ph.size[0] / REF_W, self.ph.size[1] / REF_H) if self.ph.size else (1, 1)
        x, y = PT[k]
        self.ph.tap_at(x * sx, y * sy, jitter)

    def shot(self):
        return self.ph.shot()

    def wait_for(self, test, timeout, every=0.25):
        t = time.time()
        while time.time() - t < timeout:
            img = self.shot()
            if test(img):
                return img
            time.sleep(every)
        return None

    def home(self, tries=10):
        """get back to the plain fishing screen; None if it can't. Opens the game if it isn't in front,
        and the Fishing Contest from the town or Pinball. Never presses Back or the bottom X blindly:
        on the fishing screen both leave the event. On a screen it doesn't know (another event), it stops
        rather than tapping around."""
        if not self.ph.game_in_front():
            tries = max(tries, START_TRIES)  # the game closed or crashed: opening and loading it takes a minute or two
        known, unknown = False, 0           # unknown screens only count once the game has finished loading
        for i in range(tries):
            if not self.ph.game_in_front():
                self.say('opening the game'); self.ph.launch_game(); time.sleep(10); continue
            img = self.shot()
            if on_fishing_screen(img) and (sky_blue(img) or 'collections' in ocr_text(img)):
                return img
            if dimmed(img) and not tabs_bright(img):
                text = ocr_text(img)
                if 'another device' in text:
                    self.say('The game is logged in on another device. Close it there, then press Restart here.')
                    return None
                if 'purchase' in text or 'only buy' in text:
                    self.tap('offer_close')                     # shop offer: its X is top right; never buy
                elif (ok := [l for l in ocr.read(img) if l[0].strip(' !.').lower() in ('confirm', 'ok')]):
                    _, x0, y0, x1, y1 = ok[0]                   # a notice (event results, items returned)
                    self.say(f'pressing "{ok[0][0]}" on a notice')
                    self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2, 4); time.sleep(2)
                else:
                    self.dismiss()
                unknown = 0
            else:
                lines = [l[0].lower() for l in ocr.read(img, fast=True)]
                if any('battle' in l and 'repor' in l or 'contin' in l or 'contlnue' in l for l in lines):  # Battle Report: tap to continue
                    self.say('closing a report ("Tap to continue")')
                    self.tap('event_close'); time.sleep(3)
                elif (any('nvasion' in l for l in lines) and not any(l.strip() == 'pinball' for l in lines)) \
                        or any('kill rank' in l for l in lines) or (any('maze' in l for l in lines) and any('ranking' in l for l in lines)):  # Horde Invasion / its Kill Rankings / Sandy Maze pages (not the town, whose banner also says 'Horde Invasion'): X at the bottom
                    self.say('closing an event page')
                    self.tap('event_close'); time.sleep(3)
                elif any('push' in l or 'mall' in l for l in lines):  # the Pinball screen
                    known, unknown = True, 0
                    spot = fishing_tile(img)
                    if spot is None:
                        return self.lost(img, "On Pinball but can't find the Fishing Contest tile; stopping.")
                    self.say('on the Pinball screen: going back to the Fishing Contest')
                    self.ph.tap_at(spot[0] * img.width / REF_W, spot[1] * img.height / REF_H, 4); time.sleep(3)
                elif any(l.strip() == 'pinball' for l in lines):     # the town: Pinball is a bottom tab
                    known, unknown = True, 0
                    self.tap('pinball_tab'); time.sleep(3)
                elif any('reach' in l for l in lines) or any('total value' in l for l in lines):
                    known, unknown = True, 0
                    self.tap('close', jitter=6)                 # Rewards / Collections panel
                elif known:
                    unknown += 1
                    if unknown >= 4:
                        return self.lost(img, "On a screen I don't recognise (another event?); stopping without "
                                              "tapping. Open Pinball or the Fishing Contest and start me again.")
            time.sleep(1.5)
        return self.lost(self.shot(), "Couldn't reach the Fishing Contest screen; stopping.")

    def lost(self, img, why):
        p = os.path.join(HERE, 'shots', f'fish_lost_{int(time.time())}.png')
        img.save(p); self.say(f'{why} (screenshot: shots/{os.path.basename(p)})')
        return None

    def mult(self, img):
        """the multiplier shown, matched against the reference pictures in ref/ (None if no match)"""
        m = text_mask(box(img, 'mult'))
        if any(r.shape != m.shape for r in MULT_REFS.values()):
            return None
        d = sorted(((r != m).mean(), v) for v, r in MULT_REFS.items())
        (best, v), (second, _) = d[0], d[1]
        return v if best < 0.006 and second - best > 0.006 else None

    def set_mult(self, want):
        for _ in range(len(MULTS) + 3):
            img = self.shot()
            if self.mult(img) == want:
                return True
            self.tap('mult', jitter=6)
            time.sleep(0.9)
        self.say(f'could not set the multiplier to x{want}')
        return False

    def luck_level(self, img):
        """the luck level, read off the Luck panel. The clover's digit can't be read reliably (OCR fails on it,
        and 4 and 6 look alike as thumbnails), so the panel is read again every LUCK_RECHECK seconds, just
        after the next bait's timer runs out, and after our own scatters (they set luck_until to 0)."""
        if self.luck is not None and time.time() < self.luck_until:
            return self.luck
        self.luck, _ = self.luck_panel()
        return self.luck

    def dismiss(self, attempts=3):
        """close a popup by tapping the dim area at the top, never the bottom: the event's own X sits there,
        so if the popup closes by itself just before a tap, a bottom tap would leave for Pinball.
        Top of the fishing screen is empty sky. The bottom X only if the popup is still up on a fresh look."""
        for _ in range(attempts):
            self.tap('dismiss', jitter=10); time.sleep(0.8)
            if not dimmed(self.shot()):
                return
        if dimmed(self.shot()):
            self.tap('close', jitter=6)

    def luck_panel(self):
        """(luck level, rod level) read off the Luck panel"""
        self.tap('luck'); time.sleep(2)
        boxes = ocr.read(self.shot())
        self.tap('close'); time.sleep(1.5)
        lvl = rod = None
        plus = [(int(m.group(1)), (b[2] + b[4]) / 2) for b in boxes if (m := re.fullmatch(r'\s*\+\s*(\d)\s*', b[0]))]
        baits, left = 0, []
        for t, x0, y0, x1, y1 in boxes:
            if (m := re.search(r'(\d{1,2}):(\d{2})', t)):   # a bait's time left
                left.append(int(m.group(1)) * 60 + int(m.group(2)))
            t = t.lower()
            m = re.search(r'lv\w*\.?\s*(\d)', t)
            if 'luck' in t and m:
                lvl = int(m.group(1))
            if 'bait' in t and 'scatter' in t:
                baits += 1
            elif 'rod' in t:                                 # "+2 | Use Premium Rod": the +N on the same row
                row = [n for n, y in plus if abs(y - (y0 + y1) / 2) < 40]
                rod = row[0] if row else rod
        if rod is None and lvl is not None:
            rod = lvl - baits                                # every other row is a scattered bait (+1 each)
        self.luck, self.luck_until = lvl, time.time() + min([LUCK_RECHECK] + [t + 3 for t in left])
        return lvl, rod

    def claim_rewards(self):
        self.tap('rewards'); time.sleep(2)
        claimed = reopened = 0
        for _ in range(10):
            img = self.shot()
            lines = ocr.read(img)
            hits = [l for l in lines if l[0].strip().lower().startswith('claim')]
            if not hits:
                if on_fishing_screen(img) or not any(l[0].lower().startswith('reach') for l in lines):
                    if claimed and reopened < 2:        # a claim's pop-up closed the panel: look for the rest
                        reopened += 1
                        if self.status() is None:
                            break
                        self.tap("rewards"); time.sleep(3)
                        continue
                break
            img.save(os.path.join(HERE, 'shots', f'fish_claim_{int(time.time())}.png'))
            t, x0, y0, x1, y1 = hits[0]
            self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2, 6)
            claimed += 1
            time.sleep(2.5)
            self.confirm_popups()
        self.close_panel()
        if claimed:
            self.say(f'claimed {claimed} reward(s)')
        return claimed

    def claim_rod(self, rod):
        """claim Rewards and return the rod level after. If the points were enough but the rod didn't change
        (another tier was claimed first, or the panel closed early), check again next cast instead of waiting
        for the red dot, which the game doesn't always show for a tier still unclaimed."""
        self.claim_rewards()
        new = self.rod_level() or rod
        self.points = None                 # read again for the next rod
        if new > rod:
            self.claim_retry = 0
        elif self.claim_retry < CLAIM_RETRIES:
            self.claim_retry += 1
            self.say(f'still rod level {rod} after claiming; checking Rewards again ({self.claim_retry}/{CLAIM_RETRIES})')
        else:
            self.claim_retry = 0
            self.say(f'still rod level {rod} after {CLAIM_RETRIES} claims; claim the rod by hand (screenshots in shots/)')
        return new

    def confirm_popups(self):
        """after a claim: press the green button on any reward pop-up (Claim/Confirm/OK...), else close it,
        until the Rewards list is back"""
        for _ in range(6):
            img = self.shot()
            lines = ocr.read(img)
            if any(l[0].lower().startswith('reach') for l in lines) and not dimmed(img):
                return
            green = [l for l in lines if l[0].strip(' !.').lower() in CONFIRM_WORDS and green_behind(img, l)]
            if green:
                _, x0, y0, x1, y1 = green[0]
                self.say(f'pressing "{green[0][0]}"')
                self.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2, 6)
            else:
                img.save(os.path.join(HERE, 'shots', f'fish_reward_{int(time.time())}.png'))
                self.tap('close', jitter=6)
            time.sleep(2)

    def rod_reward_due(self, rod):
        """True when the points have reached the next rod, so Rewards should be claimed. Other rewards are left
        for the player. Reads the points total at the top of the Rewards panel only when the running estimate
        says the rod may be due (or now and then, to correct it)."""
        need = ROD_AT.get(rod)
        if need is None:
            return False
        if self.points is not None and self.points < need and self.points_age < POINTS_RECHECK:
            return False
        self.tap('rewards')
        for _ in range(5):                               # the panel fades in from black
            time.sleep(1.5)
            img = self.shot()
            tops = [l for l in ocr.read(img) if l[2] < 130 and 350 < (l[1] + l[3]) / 2 < 800]
            nums = [int(m.group().replace(',', '')) for l in tops if (m := re.search(r'\d{1,3}(?:,\d{3})+', l[0]))]
            if nums:
                break
        self.close_panel()
        self.points_age = 0
        if not nums:
            img.save(os.path.join(HERE, 'shots', f'fish_points_{int(time.time())}.png'))
            self.say("couldn't read the points on the Rewards panel; claiming so the rod isn't missed")
            return True
        self.points = nums[0]
        self.say(f'points {self.points:,}: next rod at {need:,}' + (' -> claiming' if self.points >= need else ''))
        return self.points >= need

    def close_panel(self):
        for _ in range(5):
            self.tap('close', jitter=6); time.sleep(1.5)
            if on_fishing_screen(self.shot()):
                return True
        return False

    def read_collections(self):
        """{species: best kg} and the Total Value, read off the team's Collections (scrolls through it)"""
        self.tap('collections'); time.sleep(2.5)
        best, total = {}, None
        for i in range(10):
            img = self.shot()
            lines = ocr.read(img)
            if i == 0 and not any('total value' in l[0].lower() for l in lines):
                self.say("Collections didn't open; skipping it")    # never swipe over a screen we don't know
                self.home(); return best, total
            for l in lines:
                if total is None and 'total value' in l[0].lower():
                    m = re.search(r'([\d,]{3,})', l[0]); total = int(m.group(1).replace(',', '')) if m else None
            new = 0
            for l in lines:
                name = l[0].strip()
                if not re.fullmatch(r"[A-Z][A-Za-z' ]{2,}", name) or name in best or 'Total' in name:
                    continue
                cx = (l[1] + l[3]) / 2
                under = [k for k in lines if 'kg' in k[0] and 40 < k[2] - l[2] < 130 and k[1] - 40 < cx < k[3] + 40]
                if under:
                    w = kg_of(img, under[0])
                    if w is not None:
                        best[name] = w; new += 1
            if not new or any(l[0].strip() == '???' for l in lines):
                break
            w, h = img.size                  # swipe down the middle of the first column's cards: every card has
            x = int(w * SWIPE_X)             # the catcher's avatar over the gaps; a swipe that doesn't scroll taps it
            self.ph._run('shell', 'input', 'swipe', str(x), str(int(h * .78)), str(x), str(int(h * .30)), '900')
            time.sleep(1.5)
        self.close_panel()
        return best, total

    def track(self, img, lines):
        """compare a catch with the team's best for that species; returns a short note"""
        names = list(self.best)
        name = None
        for l in lines:
            m = difflib.get_close_matches(l[0].strip(), names, n=1, cutoff=0.75)
            if m:
                name = m[0]; break
        kl = next((l for l in lines if 'kg' in l[0]), None)
        kg = kg_of(img, kl) if kl else None
        if kl and kg is None:
            img.save(os.path.join(HERE, 'shots', f'fish_kg_unread_{int(time.time())}.png'))
        if name is None and not any('rewards' in l[0].lower() for l in lines):
            img.save(os.path.join(HERE, 'shots', f'fish_noname_{int(time.time())}.png'))
        if name is None or kg is None:
            return name or '', kg, ''
        old = self.best.get(name, 0)
        if old >= 1 and kg > old * SUSPECT_JUMP:     # e.g. the weight icon read as a leading digit
            img.save(os.path.join(HERE, 'shots', f'fish_kg_suspect_{int(time.time())}.png'))
            return name, kg, f'IGNORED {name} {kg:g} kg: more than {SUSPECT_JUMP}x the record ({old:g} kg), probably misread'
        if kg > old:
            self.best[name] = kg
            self.gains[name] = (self.start_best.get(name, 0), kg)
            return name, kg, f'IMPROVED {name}: {old:g} -> {kg:g} kg'
        return name, kg, ''

    def summary(self):
        if not self.gains:
            return 'no team records improved yet'
        parts = [f'{n} {a:g}->{b:g}kg' for n, (a, b) in self.gains.items()]
        return f'{len(self.gains)} species improved: ' + ', '.join(parts)

    def snapshot(self):
        self.best, self.team_start = self.read_collections()
        self.start_best = dict(self.best)
        self.say(f'Collections: {len(self.best)} species, total value {self.team_start}')

    def finish(self):
        _, total = self.read_collections()
        if total is not None and self.team_start is not None:
            self.say(f'Collections total value {self.team_start:,} -> {total:,} ({total - self.team_start:+,})')
        self.say(self.summary())

    def rod_level(self):
        self.rod = self.luck_panel()[1]
        return self.rod

    def cast(self, mult, luck, rods, img=None):
        """one cast: tap, wait for the bite, reel, play the mini-game, read the catch.
        img: a screenshot just taken by status(); when it already shows the fishing screen at this multiplier,
        the two checks below are skipped (each screenshot costs ~0.75 s).
        Returns the catch text, 'escaped', or None if nothing happened."""
        ready = img is not None and on_fishing_screen(img) and self.mult(img) == mult
        if not ready and not on_fishing_screen(self.shot()):
            return None                  # the caller's status() walks back to the fishing screen
        if not ready and not self.wait_for(lambda i: self.mult(i) == mult, 3, every=0.5):
            if not on_fishing_screen(self.shot()):
                return None
            sys.exit(f'Stopped: the multiplier button does not show x{mult}; not casting.')
        self.tap('cast')
        t0 = self.t_cast = time.time()
        self.mg_start = None
        taps = 0
        unknown_since = None             # how long the screen has looked like neither fishing nor a popup
        while time.time() - t0 < REEL_TIMEOUT + MINIGAME_TIMEOUT:
            img = self.shot()
            if dimmed(img):
                return self.read_catch(img, mult, luck, rods, taps)
            if read_bar(img):
                self.mg_start = self.mg_start or time.time()
                taps += self.play_minigame()
                continue
            st = button_state(img)
            if st == 'reel':
                self.tap('cast', jitter=8)
                time.sleep(0.3)
            elif st == 'ready' and time.time() - t0 > 4:
                self.say('the fish got away'); self.casts += 1
                self.record(t0, taps, mult, luck, rods, '', '', 'ESCAPED', '')
                return 'escaped'
            else:
                if st is None:
                    unknown_since = unknown_since or time.time()
                    if time.time() - unknown_since > 3 and left_event(img):
                        self.say('left the Fishing Contest mid-cast: going back')
                        self.home(); return None
                else:
                    unknown_since = None
                time.sleep(0.15)
        return None

    def bar_frame(self):
        """(time the frame was captured, bar reading or None), from the bar's rows only"""
        w, h = self.ph.size or (REF_W, REF_H)
        sx, sy = w / REF_W, h / REF_H
        t = time.time()
        rows = self.ph.rows(int(BAR_Y[0] * sy), int(BAR_Y[1] * sy))
        if rows is None:                     # e.g. a phone without tail/head: use a full screenshot
            img = self.shot(); return time.time() - 0.3, read_bar(img)
        return t + FRAME_AT, bar_in(rows.crop((int(BAR_X[0] * sx), 0, int(BAR_X[1] * sx), rows.height)), sx)

    def play_minigame(self):
        """watch the bar at ~15 frames a second and tap when the float is about to reach the middle of
        the yellow zone; returns the number of taps once the bar has gone (fish landed or lost)"""
        a, b = FLOAT_RANGE
        seen, taps, gone_since, last_tap, pending = [], 0, None, 0.0, None
        start = time.time()
        while time.time() - start < MINIGAME_TIMEOUT:
            t, bar = self.bar_frame()
            if bar is None:                                  # also briefly after each tap
                gone_since = gone_since or time.time()
                if time.time() - gone_since > BAR_GONE:
                    break
                continue
            gone_since = None
            x, lo, hi = bar
            mid = (lo + hi) / 2
            if pending and t - pending[0] > TAP_PAUSE:      # a hit moves the zone; a miss leaves it
                self.log_tap(*pending[1:], abs(mid - pending[4]) > 10); pending = None
            seen = [s for s in seen if t - s[0] < 0.5] + [(t, x)]
            d, speed = float_motion(seen)
            if d is None or time.time() - last_tap < TAP_PAUSE:
                continue
            now = time.time()
            for ms in range(0, 120, 5):                      # the next ~2 frames: is this the moment?
                dt = now - t + ms / 1000 + TAP_LAG
                p = float_at(x, d, dt, a, b, speed)
                if abs(p - mid) < (hi - lo) * AIM:
                    time.sleep(ms / 1000)
                    self.tap('cast', jitter=6)
                    last_tap = time.time(); taps += 1
                    pending = (last_tap, speed, p, lo, mid)
                    break
        if pending:
            self.log_tap(*pending[1:], None)                 # the fish was landed (or lost) on this tap
        return taps

    def log_tap(self, speed, aimed, lo, mid, hit):
        new = not os.path.exists(os.path.join(HERE, MG_LOG))
        with open(os.path.join(HERE, MG_LOG), 'a', newline='') as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(['time', 'speed', 'aimed_x', 'zone_lo', 'zone_mid', 'hit'])
            w.writerow([datetime.now().isoformat(timespec='seconds'), round(speed), round(aimed), round(lo),
                        round(mid), '' if hit is None else int(hit)])

    def record(self, t0, taps, mult, luck, rods, name, kg, catch, rec):
        now = time.time()
        mg = round(now - self.mg_start, 1) if self.mg_start else ''
        self.w.writerow([datetime.now().isoformat(timespec='seconds'), round(now - t0, 1), mg, taps,
                         mult, luck, rods, name, kg, catch, rec])
        self.log.flush()

    def read_catch(self, img, mult, luck, rods, taps):
        lines = ocr.read(img)
        for _ in range(3):                   # the weight animates in after the name
            if any('kg' in l[0] for l in lines) or 'rewards' in ' '.join(l[0] for l in lines).lower():
                break
            time.sleep(0.5)
            nxt = self.shot()
            if not dimmed(nxt):
                break
            img, lines = nxt, ocr.read(nxt)
        catch = ' | '.join(l[0] for l in lines)
        name, kg, note = self.track(img, lines)
        if note:
            self.say(note + '   (' + self.summary() + ')')
        low = catch.lower()
        rec = 'personal' if 'personal' in low else ('team' if 'record' in low else '')
        self.record(self.t_cast, taps, mult, luck, rods, name, kg, catch[:120], rec)
        vals = [int(t.replace(',', '')) for t in re.findall(r'(?<![\d.,])\d{1,3}(?:,\d{3})*(?![\d.,%])', catch)]
        if self.points is not None:
            self.points += max(vals, default=0) * mult   # the largest plain number: overestimating only costs a look
        self.points_age += 1
        for _ in range(12):                  # small catches close by themselves; records wait for a tap
            img = self.shot()
            if on_fishing_screen(img):
                break
            if dimmed(img):
                self.dismiss()
            time.sleep(0.5)
        self.casts += 1
        return catch

    def status(self):
        img = self.home()
        if img is None:
            return None
        rods = read_int(img, 'rods')
        if self.rods is not None:
            drop = ROD_DROP_CASTS * max(self.mult(img) or 1, self.last_mult)
            ok = lambda n: self.rods - drop <= n <= self.rods
            if rods is not None and len(str(rods)) > 1 and not ok(rods) and ok(int(str(rods)[1:])):
                rods = int(str(rods)[1:])    # the rod icon read as a leading digit, joined on ("3633" for 633)
            if rods is None or not ok(rods):
                prev, self.rod_rejected = self.rod_rejected, rods
                if rods is None or prev is None or not 0 <= prev - rods <= drop:
                    rods = self.rods         # misread (a popup over the counter): keep the last good value
                # two rejected reads that agree: the last good value was the misread, so take the new one
            else:
                self.rod_rejected = None
        self.last_mult = self.mult(img) or 1
        self.rods = rods
        self.baits = (read_int(img, 'bait') or 0) - self.pretend_dropped
        return img, rods, self.luck_level(img), self.mult(img)

    def stop_requested(self):
        p = os.path.join(HERE, STOP_FILE)
        if os.path.exists(p):
            os.remove(p); return True
        return False


# ----------------------------------------------------------------- programs
def run_bait(f, n):
    """fish at x1 until n more baits are held than at the start"""
    if not f.set_mult(1):
        return
    f.snapshot()
    start = None
    while True:
        s = f.status()
        if s is None:
            f.say('Stopped: not on the fishing screen (screenshot saved in shots/)'); return
        img, rods, luck, mult = s
        if start is None:
            start = held = f.baits
            f.say(f'Fishing at x1 until {n} bait(s) are caught. Holding {held} now.')
        if f.baits > held:
            f.say(f'BAIT caught! holding {f.baits}')
            img.save(os.path.join(HERE, 'shots', f'fish_bait_{int(time.time())}.png'))
        held = f.baits
        if held - start >= n:
            break
        if rods is not None and rods < 1:
            f.finish(); f.say('Out of rods.'); return
        if mult != 1 and not f.set_mult(1):
            return
        if (reward_ready(img) or f.claim_retry) and f.rod_reward_due(f.rod or f.rod_level()):
            f.claim_rod(f.rod)
            continue
        catch = f.cast(1, luck, rods, img if mult == 1 else None)
        f.say(f'#{f.casts} rods {rods} luck {luck}: {catch or "(nothing read)"}')
        if f.stop_requested():
            f.say('Stopped by STOP file.'); return
    f.finish()
    f.say(f'Done: caught {held - start} bait(s), holding {held}.')


def run_plan(f, link=None):
    """link: a team.Link when team.json exists; without one (or when no teammate answers) the solo rule applies"""
    s = f.status()
    if s is None:
        f.say('Start on the Fishing Contest screen.'); return
    _, start_rods, _, _ = s
    rod = f.rod_level()
    if not rod:
        f.say("Stopped: couldn't read the rod level from the Luck panel."); return
    target = 3 if (start_rods or 0) >= PLAN['gold_rod_from'] else 2
    if os.environ.get('FISH_UNTIL'):                  # e.g. FISH_UNTIL=gold: override the plan's target rod
        target = ROD_LEVEL[os.environ['FISH_UNTIL'].lower()]
    big_ok = (start_rods or 0) > PLAN['x1_only_below']
    f.say(f'Plan: {start_rods} rods, rod level {rod}, x{PLAN["big_mult"]} during bait until rod level {target}'
          if big_ok else f'Plan: {start_rods} rods, x1 only')
    f.snapshot()
    order, last_line, used_up = None, '', False
    while True:
        s = f.status()
        if s is None:
            f.say('Stopped: not on the fishing screen (screenshot saved in shots/)'); return
        img, rods, luck, mult = s
        if rods is not None and rods < 1:
            f.finish(); f.say('Out of rods.'); return
        if (reward_ready(img) or f.claim_retry) and f.rod_reward_due(rod):
            rod = f.claim_rod(rod)
            continue
        active = max(0, (luck or rod) - rod)
        if link:
            link.report(f.baits, active)
            order = order or link.order()
            line = link.team_line()
            if line != last_line:
                f.say('TEAM ' + line); last_line = line
        if order and time.monotonic() >= order.drop_at - DROP_PREP:
            dropped = carry_out(f, order, rod)
            link.done(order.call_id, dropped)
            order = None
            continue
        if not used_up and rods is not None and rods <= PLAN['use_up_at'] and f.baits > 0:
            used_up = True                   # once: near the end, a held bait is worth more dropped than kept
            n = f.baits
            f.say(f'{rods} rods left: dropping all {n} held bait(s) so none go unused')
            if drop_baits(f, n) < n:
                f.say("couldn't drop every bait; fishing on")
            continue
        solo = link is None or (link.alone() and not link.holding())
        if solo and f.baits >= PLAN['hold'] and active == 0:
            f.say(f'holding {f.baits} baits: dropping {PLAN["hold"]} now (solo)')
            if drop_baits(f, PLAN['hold']) < PLAN['hold']:
                f.say('Stopped: the drop did not go through. Drop the baits by hand, then start again.'); return
            continue
        want = 1
        if big_ok and rod < target and active >= PLAN['min_active'] and (rods or 0) >= PLAN['big_mult']:
            want = PLAN['big_mult']
        if mult != want and not f.set_mult(want):
            return
        catch = f.cast(want, luck, rods, img if mult == want else None)
        f.say(f'#{f.casts} x{want} rods {rods} luck {luck} (bait {active}): {catch or "(nothing read)"}')
        if f.stop_requested():
            f.say('Stopped by STOP file.'); return


def carry_out(f, order, rod):
    """a team drop: wait for the agreed time, re-read luck, drop without going over the cap. Returns baits dropped."""
    time.sleep(max(0, order.drop_at - time.monotonic()))
    s = f.status()
    active = max(0, ((s[2] if s else None) or rod) - rod)
    n = drop_count(order, active, f.baits, PLAN['hold'])
    if n < order.count:
        f.say(f'TEAM: call {order.call_id}: {active} active now, dropping {n} of {order.count}')
    return drop_baits(f, n) if n > 0 else 0


def drop_baits(f, n):
    """Drop n baits by tapping the bait button above Rewards; returns how many were dropped (checked by the
    count going down). FISH_PRETEND_DROP=1 only pretends. Presses "Scatter Bait" (not "Notify Team") on the confirmation screen.
    NOT VERIFIED: a drop hasn't been tried yet."""
    if PRETEND_DROP:
        f.pretend_dropped += n; f.baits -= n
        f.say(f'PRETEND drop of {n} bait(s); holding {f.baits}')
        return n
    start = f.baits
    f.luck_until = 0                                     # luck changes: read the panel again next time
    for i in range(n):
        before = start - i
        for attempt in range(3):                         # right after a scatter the first tap can be ignored
            f.tap('bait', jitter=6); time.sleep(2)
            img = f.shot()
            lines = ocr.read(img)
            if any(w in l[0].lower() for l in lines for w in ('buy', 'purchase', 'gem')):
                lines = []                               # never press anything on a shop screen
            ok = sorted((l for l in lines if l[0].strip().lower().startswith('scatter')), key=lambda l: l[2])
            if ok or not on_fishing_screen(img):
                break
        if not ok:
            img.save(os.path.join(HERE, 'shots', f'fish_nodrop_{int(time.time())}.png'))
            sys.exit('Stopped: no "Scatter Bait" button after tapping the bait button (screenshot saved).')
        _, x0, y0, x1, y1 = ok[0]                        # "Scatter Bait" sits above "Notify Team"
        f.say(f'bait {i + 1}/{n}: pressing "{ok[0][0]}"')
        f.ph.tap_at((x0 + x1) / 2, (y0 + y1) / 2, 6)
        # after scattering, only look (no taps) until the fishing screen is back with one bait fewer:
        # walking "home" from whatever shows up here once ended on the Friends screen
        for k in range(10):
            time.sleep(1)
            img = f.shot()
            img.save(os.path.join(HERE, 'shots', f'fish_scatter_{int(time.time())}_{k}.png'))
            held = (read_int(img, 'bait') or 0) if on_fishing_screen(img) else None   # the button goes at 0
            if held is not None and held < before:
                f.baits = before - 1      # the button can vanish for a moment right after a scatter: count down
                break
        else:
            sys.exit(f'Stopped after scattering bait {i + 1}: not back on the fishing screen with fewer baits '
                     '(screenshots in shots/fish_scatter_*). Finish by hand.')
    return n


def check(f):
    img = f.shot()
    print('button:', button_state(img), '| dimmed:', dimmed(img), '| reward dot:', reward_ready(img))
    if not on_fishing_screen(img):
        print('(not idle on the fishing screen: rods, luck and multiplier are hidden mid-cast or behind a popup)')
    print('rods:', read_int(img, 'rods'), '| luck:', f.luck_level(img), '| mult (OCR):', read_int(img, 'mult'))
    print('baits held:', read_int(img, 'bait') or 0)


if __name__ == '__main__':
    args = sys.argv[1:]
    args = args or ['plan']
    if args[0] not in ('bait', 'plan', 'check'):
        sys.exit(__doc__)
    f = Fisher(Phone())
    try:
        if args[0] != 'check' and f.home(START_TRIES) is None:
            sys.exit('Could not reach the Fishing Contest screen (screenshot saved in shots/).')
        if args[0] == 'bait':
            run_bait(f, int(args[1]) if len(args) > 1 else PLAN['hold'])
        elif args[0] == 'plan':
            team = load_team()
            link = None
            if team is None:
                f.say('No team.json: playing solo.')
            else:
                link = Link(team, 'bot', log=f.say, cap=PLAN['hold']); link.start()
                f.say(f'Team: I am {team.me}; {len(team.members)} teammates in team.json')
            run_plan(f, link)
        else:
            check(f)
    except KeyboardInterrupt:
        f.say('Stopped by you.')
