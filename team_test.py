#!/usr/bin/env python3
"""Runs several team links on this Mac (localhost, sped-up timings) with pretend players and a pretend
game, and checks the agreed behaviour. No emulator needed.  ./critters team test"""
import os, sys, tempfile, threading, time
import team
from team import Link, Member, Order, PeerState, Team, drop_count, leader_of, plan_drop

team.HELLO_EVERY, team.OFFLINE_AFTER, team.SOLO_AFTER = 0.3, 1.5, 5
team.RESEND_EVERY, team.MISSED_GO_GRACE, team.BENCH_AFTER_MISS = 0.2, 0.6, 5
team.ACK_TIMEOUT, team.LEAD_TIME = {'bot': 1, 'member': 2}, {'bot': 1, 'member': 2.5}
team.TOPUP_WITHIN, team.COOLDOWN, team.TICK = 3, 1, 0.05
team.LOG_FILE = os.path.join(tempfile.mkdtemp(), 'team_log.csv')
CAP = 4
KEY = b'test-key'
quiet = lambda msg: None


class Game:
    """the team's active baits; each lasts `life` seconds"""
    def __init__(self, life=60):
        self.ends, self.life, self.peak, self.lock = [], life, 0, threading.Lock()

    def active(self):
        now = time.monotonic()
        with self.lock:
            self.ends = [e for e in self.ends if e > now]
            return len(self.ends)

    def drop(self, n):
        with self.lock:
            self.ends += [time.monotonic() + self.life] * n
            self.peak = max(self.peak, len(self.ends))      # baits over the cap would be wasted


class Player:
    def __init__(self, name, link, held, game, role='bot'):
        self.name, self.link, self.held, self.game, self.role = name, link, held, game, role
        self.alive = True
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        order = None
        while self.alive:
            active = self.game.active()
            self.link.report(self.held, active if self.role == 'bot' else 0)
            if self.role == 'member':
                c = self.link.incoming()
                if c:
                    self.link.answer(c.id, True)              # the person presses Enter
            order = order or self.link.order()
            if order and time.monotonic() >= order.drop_at:
                n = drop_count(order, self.game.active(), self.held, CAP) if self.role == 'bot' \
                    else min(order.count, self.held)
                n = min(n, CAP - self.game.active()) if self.role == 'member' else n
                self.game.drop(n); self.held -= n
                self.link.done(order.call_id, n)
                order = None
            time.sleep(0.05)


ports = iter(range(47600, 47999))


def make(names, roles=None, start=None, event_ends=0.0):
    roles = roles or {}
    members = [Member(n, '127.0.0.1', next(ports)) for n in names]
    links = {}
    for n in names:
        if start is None or n in start:
            links[n] = Link(Team(KEY, members, n, event_ends), roles.get(n, 'bot'), log=quiet, cap=CAP)
            links[n].start()
    return members, links


def run_team(holds, roles=None, start=None, event_ends=0.0, game=None, setup=None):
    game = game or Game()
    members, links = make(list(holds), roles, start, event_ends)
    if setup:
        setup(links, game)
    players = [Player(n, l, holds[n], game, (roles or {}).get(n, 'bot')) for n, l in links.items()]
    return game, links, players


def stop(links, players):
    for p in players:
        p.alive = False
    for l in links.values():
        l.stop()


def wait(cond, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


results = []


def check(name, ok, detail=''):
    results.append(ok)
    print(f'{"PASS" if ok else "FAIL"}  {name}' + (f'  ({detail})' if detail else ''))


# ---------------------------------------------------------------- rules without a network
def rules():
    now = 100.0
    v = {n: PeerState(n, 'bot', h, 0, False, now) for n, h in (('a', 2), ('b', 1), ('c', 3))}
    v['m'] = PeerState('m', 'member', 4, 0, False, now)
    v['old'] = PeerState('old', 'bot', 9, 0, False, now - 100)
    check('leader is the first online bot by name', leader_of(v, now) == 'a')
    check('plan takes bots first, most held first', plan_drop(v, now, 4) == {'c': 3, 'a': 1})
    check('plan adds a hand player only when bots fall short', plan_drop(v, now, 7) == {'c': 3, 'a': 2, 'b': 1, 'm': 1})
    check('offline peers are never planned', 'old' not in (plan_drop(v, now, 10) or {}))
    check('no plan when the team can\'t reach the target', plan_drop(v, now, 11) is None)
    o = Order('x', 2, 0)
    check('drop never pushes active over 4', drop_count(o, 3, 5, 4) == 1)
    check('missed go: keep baits if luck did not rise', drop_count(Order('x', 1, 0, 3, 0), 0, 1, 4) == 0)
    check('missed go: drop if the others did', drop_count(Order('x', 1, 0, 3, 0), 3, 1, 4) == 1)


# ---------------------------------------------------------------- whole team over UDP
def pooled():
    game, links, players = run_team({'a': 2, 'b': 1, 'c': 1, 'd': 0})
    ok = wait(lambda: game.active() == 4, 6)
    held = {p.name: p.held for p in players}
    stop(links, players)
    check('team pools 2+1+1 into one full window', ok and game.peak == 4 and held == {'a': 0, 'b': 0, 'c': 0, 'd': 0}, held)


def round_one():
    game, links, players = run_team({'a': 1, 'b': 1, 'c': 1, 'd': 1})
    ok = wait(lambda: game.active() == 4, 6)
    stop(links, players)
    check('round 1 (one bait each) happens without chat', ok and game.peak == 4)


def not_enough():
    game, links, players = run_team({'a': 1, 'b': 1, 'c': 1, 'd': 0})
    time.sleep(4)
    stop(links, players)
    check('3 baits held: nobody drops', game.peak == 0)


def offline_peer():
    game, links, players = run_team({'a': 1, 'b': 1, 'c': 1, 'd': 5}, start={'a', 'b', 'c'})
    time.sleep(4)
    stop(links, players)
    check('a teammate who is offline is never counted', game.peak == 0)


def outsider_before():
    game = Game()
    game.drop(2)                                           # someone outside the system drops 2
    game2, links, players = run_team({'a': 1, 'b': 1, 'c': 0}, game=game)
    ok = wait(lambda: game.active() == 4, 6)
    stop(links, players)
    check('an outsider drops 2: bots top up to a full window', ok and game.peak == 4)


def outsider_during():
    game, links, players = run_team({'a': 2, 'b': 1, 'c': 1})
    wait(lambda: links['a'].call is not None and links['a'].call.state == 'go', 6)
    game.drop(2)                                           # outsider drops right after the go
    wait(lambda: all(not l.holding() for l in links.values()) and links['a'].call.state != 'go', 8)
    time.sleep(0.5)
    held = sum(p.held for p in players)
    stop(links, players)
    check('an outsider drops during a call: never over 4, unused baits kept', game.peak == 4 and held == 2,
          f'peak {game.peak}, kept {held}')


def lost_go():
    def setup(links, game):
        links['c'].block_kinds = {'go'}
    game, links, players = run_team({'a': 2, 'b': 1, 'c': 1}, setup=setup)
    ok = wait(lambda: game.active() == 4, 8)
    stop(links, players)
    check('a peer that never hears go still drops (luck rose)', ok and game.peak == 4)


def tie_break():
    def setup(links, game):
        links['b'].ignore_from = {'a'}                      # b briefly can't hear a, so both think they lead
        threading.Timer(0.6, lambda: setattr(links['b'], 'ignore_from', set())).start()
    game, links, players = run_team({'a': 2, 'b': 2, 'c': 0}, setup=setup)
    ok = wait(lambda: game.active() == 4, 10)
    time.sleep(2)
    stop(links, players)
    check('two bots call at once: exactly one window', ok and game.peak == 4, f'peak {game.peak}')


def member_joins():
    game, links, players = run_team({'a': 1, 'b': 1, 'm': 2}, roles={'m': 'member'})
    ok = wait(lambda: game.active() == 4, 8)
    stop(links, players)
    check('a hand player is included when bots are short', ok and game.peak == 4)


def member_ignores():
    def setup(links, game):
        links['m'].incoming = lambda: None                  # the person never answers
    game, links, players = run_team({'a': 1, 'b': 1, 'c': 1, 'm': 2}, roles={'m': 'member'}, setup=setup)
    time.sleep(4)
    benched = links['a'].view['m'].benched_until > time.monotonic()
    stop(links, players)
    check('a hand player who never answers: call cancelled, bots unharmed, player benched',
          game.peak == 0 and benched and all(p.held == h for p, h in zip(players, (1, 1, 1, 2))))


def end_of_event():
    game, links, players = run_team({'a': 1, 'b': 1, 'c': 0}, event_ends=time.time() + 600)
    ok = wait(lambda: game.active() == 2, 6)
    stop(links, players)
    check('last hour: whatever the team holds is dropped', ok and game.peak == 2)


def bad_signature():
    members, links = make(['a', 'b'])
    stranger = Link(Team(b'wrong', members, 'b'), 'bot', log=quiet)
    stranger.sock = __import__('socket').socket(2, 2)
    stranger._send_to('a', {'kind': 'hello', 'held': 9, 'active': 0, 'role': 'bot', 'busy': False})
    time.sleep(0.5)
    ok = links['a'].bad > 0 and links['a'].view['b'].held != 9
    stranger.sock.close()
    stop(links, [])
    check('messages signed with the wrong key are ignored', ok)


def solo_fallback():
    members, links = make(['a', 'b'], start={'a'})
    team.SOLO_AFTER = 1
    time.sleep(1.5)
    ok = links['a'].alone()
    team.SOLO_AFTER = 5
    stop(links, [])
    check('no teammate reachable: the bot knows to play solo', ok)


def survives_errors():
    members, links = make(['a', 'b'])
    a = links['a']
    real = a._drive_call
    boom = {'n': 3}
    def flaky(now):
        if boom['n']:
            boom['n'] -= 1
            raise RuntimeError('pretend bug')
        real(now)
    a._drive_call = flaky
    time.sleep(4.5)
    ok = a.thread.is_alive() and not boom['n']
    stop(links, [])
    check('an error inside the link is logged and the link keeps going', ok)


if __name__ == '__main__':
    for t in (rules, pooled, round_one, not_enough, offline_peer, outsider_before, outsider_during,
              lost_go, tie_break, member_joins, member_ignores, end_of_event, bad_signature,
              solo_fallback, survives_errors):
        try:
            t()
        except Exception as e:
            check(t.__name__, False, repr(e))
    print(f'\n{sum(results)}/{len(results)} passed')
    sys.exit(0 if all(results) else 1)
