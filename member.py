#!/usr/bin/env python3
"""Member app: lets a teammate who fishes by hand join the team's bait drops.

  ./critters member

Type + when you catch a bait, - if you used one, or a number to set how many you hold.
When the team calls a drop that includes you, press Enter to say yes (or type n), then drop
when told. Mac notifications pop up so you don't have to watch the terminal.
"""
import queue, subprocess, sys, threading, time
from team import Link, load_team


def notify(msg):
    print('\a' + msg, flush=True)
    subprocess.run(['osascript', '-e', f'display notification "{msg}" with title "Fishing team"'],
                   capture_output=True)


def main():
    team = load_team()
    if team is None:
        sys.exit('No team.json here. Ask your team for it (see README).')
    link = Link(team, 'member', log=print)
    link.start()
    held = int(input('How many baits are you holding right now? ').strip() or 0)
    link.report(held, 0)
    print(__doc__.split('\n\n', 2)[2])
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(l.strip()) for l in sys.stdin], daemon=True).start()
    asked, order, dropping, last = None, None, False, ''
    while True:
        c = link.incoming()
        if c:
            asked = c
            notify(f'Team drop: you would drop {c.plan[team.me]} bait(s). Press Enter in the terminal to agree.')
        order = order or link.order()
        if order:
            left = order.drop_at - time.monotonic()
            if left <= 0 and not dropping:
                notify(f'DROP {order.count} BAIT(S) NOW')
                print(f'Dropped? Enter = {order.count}, or type how many you dropped')
                dropping = True
            elif not dropping and int(left) % 30 == 0:
                print(f'Drop {order.count} in {int(left)} s')
        try:
            cmd = lines.get(timeout=1)
        except queue.Empty:
            cmd = None
        if cmd is not None:
            if dropping:
                n = int(cmd) if cmd.isdigit() else order.count
                held = max(0, held - n)
                link.done(order.call_id, n)
                order, dropping = None, False
            elif asked and cmd in ('', 'y', 'n'):
                link.answer(asked.id, cmd != 'n')
                print('Agreed. Wait for the drop time.' if cmd != 'n' else 'Said no.')
                asked = None
            elif cmd == '+':
                held += 1
            elif cmd == '-':
                held = max(0, held - 1)
            elif cmd.isdigit():
                held = int(cmd)
            elif cmd == 'q':
                return
            link.report(held, 0)
        line = link.team_line()
        if line != last:
            print('TEAM', line, f'| you hold {held}'); last = line


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
