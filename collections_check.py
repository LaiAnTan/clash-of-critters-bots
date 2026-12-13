"""Collections check: tap every fish card in the team's Collections and record the team best (kg, value),
the server record (kg) and who holds the team record. Writes collections.csv.

    SERIAL=emulator-5556 .venv/bin/python collections_check.py

Start on the fishing screen with the bot stopped: this taps the cards, nothing else.
"""
import csv
import os
import re
import time

import ocr
from fish import Fisher, Phone, HERE, SWIPE_X

OUT = os.path.join(HERE, 'collections.csv')
KG = re.compile(r'(\d[\d,]*\.\d+)\s*kg')
NAME = re.compile(r"[A-Z][A-Za-z' ]{2,}")
CLOSE_AT = (40, 80)            # dark corner of the Total Value bar: closes a card's record box, on any scroll
CARD_UP = 200                  # tap this far above a card's name: on the fish picture
VISIBLE = (420, 2150)          # card names in this band can be tapped: their picture is clear of the header bar


def kg(text):
    m = KG.search(text.replace(' ', ''))
    return float(m.group(1).replace(',', '')) if m else None


def number(text):
    m = re.search(r'\d{1,3}(?:,\d{3})+|\d{3,}', text)
    return int(m.group().replace(',', '')) if m else None


def cards(lines):
    """{name: (x, y, value, kg)} for each card name on screen, with the value above it and the weight below"""
    out = {}
    for t, x0, y0, x1, y1 in lines:
        name = t.strip()
        if not NAME.fullmatch(name) or 'Total' in name or 'Record' in name or 'See your' in name:
            continue
        cx = (x0 + x1) / 2
        near = lambda dy0, dy1: [l for l in lines if dy0 < l[2] - y0 < dy1 and l[1] - 60 < cx < l[3] + 60]
        value = next((number(l[0]) for l in near(-110, -30) if number(l[0])), None)
        w = next((kg(l[0]) for l in near(40, 130) if kg(l[0])), None)
        out[name] = (cx, (y0 + y1) / 2, value, w)
    return out


def record_box(lines):
    server = next((kg(l[0]) for l in lines if 'server record' in l[0].lower()), None)
    mine = next((kg(l[0]) for l in lines if 'my record' in l[0].lower()), None)
    lvl = next((i for i, l in enumerate(lines) if re.search(r'l[vu][li1]\.?\s*\d', l[0].lower())), None)
    holder = lines[lvl - 1][0].strip() if lvl else ''
    return server, mine, holder


def main():
    f = Fisher(Phone())
    if f.home() is None:
        raise SystemExit('Start on the Fishing Contest screen.')
    f.tap('collections'); time.sleep(2.5)
    rows, total = {}, None
    for page in range(12):
        img = f.shot()
        lines = ocr.read(img)
        if page == 0:
            head = next((l[0] for l in lines if 'total value' in l[0].lower()), None)
            if head is None:
                raise SystemExit("Collections didn't open; stopping without tapping.")
            total = number(head)
        todo = {n: c for n, c in cards(lines).items() if n not in rows and VISIBLE[0] < c[1] < VISIBLE[1]}
        for name, (x, y, value, w) in todo.items():
            f.ph.tap_at(x, y - CARD_UP, 2); time.sleep(1.2)
            box = ocr.read(f.shot())
            server, mine, holder = record_box(box)
            rows[name] = dict(species=name, team_kg=w, team_value=value, server_kg=server, my_kg=mine, holder=holder)
            print(f'{name:16} team {w} kg ({value})  server {server} kg  mine {mine} kg  holder {holder}')
            f.ph.tap_at(*CLOSE_AT, 2); time.sleep(0.8)
        if not todo or any(l[0].strip() == '???' for l in lines):
            break
        w, h = img.size
        x = int(w * SWIPE_X)
        f.ph._run('shell', 'input', 'swipe', str(x), str(int(h * .78)), str(x), str(int(h * .40)), '900')
        time.sleep(1.5)
    f.close_panel()
    with open(OUT, 'w', newline='') as fh:
        wr = csv.DictWriter(fh, fieldnames=['species', 'team_kg', 'team_value', 'server_kg', 'my_kg', 'holder'])
        wr.writeheader(); wr.writerows(rows.values())
    print(f'Total value {total}; {len(rows)} species -> {OUT}')


if __name__ == '__main__':
    main()
