"""The phone or emulator, over adb: screenshots, taps, swipes. Shared by both bots.

The device is $SERIAL (the `critters` runner sets it)."""
import io, os, random, shutil, struct, subprocess, sys
from PIL import Image

GAME_PKG = 'com.farlightgames.pgame.gp'


def find_adb():
    a = shutil.which('adb') or os.path.expanduser('~/Library/Android/sdk/platform-tools/adb')
    if not os.path.exists(a):
        sys.exit('adb not found: install Android Studio (see README)')
    return a


class Phone:
    def __init__(self, points=None, ref=(1080, 2400)):
        """points: named tap positions on a screen of size `ref`, scaled to the real screen"""
        self.adb = find_adb()
        self.serial = os.environ.get('SERIAL')
        if not self.serial:
            sys.exit('No device chosen: start the bot with ./critters (see README)')
        self.points, self.ref = points or {}, ref
        self.size = None
        self.hdr = None             # raw screenshot header size, learnt from the first screenshot

    def _run(self, *args, **kw):
        return subprocess.run([self.adb, '-s', self.serial, *args], capture_output=True, timeout=20, **kw)

    def shot(self):
        r = self._run('exec-out', 'screencap')
        data = r.stdout
        try:
            w, h = struct.unpack('<II', data[:8])
            hdr = len(data) - w * h * 4            # 12 or 16 bytes depending on Android version
            if not (0 < w < 5000 and 0 < h < 5000 and hdr in (12, 16)):
                raise ValueError
            img = Image.frombuffer('RGBA', (w, h), data[hdr:], 'raw', 'RGBA', 0, 1).convert('RGB')
            self.hdr = hdr
        except Exception:                           # fall back to PNG
            r = self._run('exec-out', 'screencap', '-p')
            img = Image.open(io.BytesIO(r.stdout)).convert('RGB')
        self.size = img.size
        return img

    def rows(self, y0, y1):
        """only screen rows y0..y1, cut out on the device: about 6x faster than a full screenshot, since
        copying the whole 10 MB frame off the device is most of a screenshot's time. None if unavailable."""
        if not getattr(self, 'hdr', None):
            self.shot()
        if not getattr(self, 'hdr', None):
            return None
        w = self.size[0]
        r = self._run('exec-out', f'screencap | tail -c +{self.hdr + y0 * w * 4 + 1} | head -c {(y1 - y0) * w * 4}')
        if len(r.stdout) != (y1 - y0) * w * 4:
            return None
        return Image.frombuffer('RGBA', (w, y1 - y0), r.stdout, 'raw', 'RGBA', 0, 1).convert('RGB')

    def _xy(self, key, jitter=14):
        x, y = self.points[key]
        (w, h), (rw, rh) = self.size or self.ref, self.ref
        x = x * w / rw + random.uniform(-jitter, jitter)
        y = y * h / rh + random.uniform(-jitter, jitter)
        return int(x), int(y)

    def tap(self, key):
        x, y = self._xy(key)
        self._run('shell', 'input', 'tap', str(x), str(y))

    def tap_at(self, x, y, jitter=10):
        self._run('shell', 'input', 'tap', str(int(x + random.uniform(-jitter, jitter))),
                  str(int(y + random.uniform(-jitter, jitter))))

    def swipe_up(self):
        w, h = self.size or self.ref
        self._run('shell', 'input', 'swipe', str(w // 2), str(int(h * .75)), str(w // 2), str(int(h * .30)), '700')

    def back(self):
        self._run('shell', 'input', 'keyevent', 'KEYCODE_BACK')

    def game_in_front(self):
        out = self._run('shell', 'dumpsys', 'window').stdout.decode(errors='ignore')
        return any(GAME_PKG in l for l in out.splitlines() if 'mCurrentFocus' in l)

    def launch_game(self):
        self._run('shell', 'monkey', '-p', GAME_PKG, '-c', 'android.intent.category.LAUNCHER', '1')
