"""Peer link: teammates' bots (and hand players' member apps) agree when to drop baits together.

Design: docs/designs/2026-12-12-bait-coordination.md. Standard library only.

  ./critters team init NAME=HOST [NAME=HOST ...]   write team.json with a new key
  ./critters team me NAME                          say which teammate this Mac is
  ./critters team test                             run team_test.py
"""
import csv, hashlib, hmac, json, os, secrets, socket, subprocess, sys, threading, time
from dataclasses import dataclass, field
from datetime import datetime

# ----------------------------------------------------------------- settings
PORT = 47474
HELLO_EVERY = 15          # s between hellos
OFFLINE_AFTER = 45        # s without a hello: left out of plans, can't lead
SOLO_AFTER = 300          # s without any peer: the bot plays solo
RESEND_EVERY = 2          # s between resends of call / go / cancel
ACK_TIMEOUT = {'bot': 10, 'member': 90}       # s to answer a call
LEAD_TIME = {'bot': 30, 'member': 120}        # s from the call to the drop (member: if any member drops)
MISSED_GO_GRACE = 20      # s after the drop time before an acked peer that heard nothing checks luck
BENCH_AFTER_MISS = 300    # s a peer that didn't answer (or dropped nothing) is left out of plans
MAX_AGE = 60              # s; older messages are ignored
TOPUP_WITHIN = 120        # s; an outsider's drop this recent is topped up to a full window
ENDGAME = 3600            # s before the event ends: drop whatever the team holds
COOLDOWN = 60             # s after a call closes before the next one
TICK = 0.25               # s between checks in the link's thread

HERE = os.path.dirname(os.path.abspath(__file__))
TEAM_FILE = os.path.join(HERE, 'team.json')
ME_FILE = os.path.join(HERE, '.me')
LOG_FILE = os.path.join(HERE, 'team_log.csv')


@dataclass
class Member:
    name: str
    host: str                    # Tailscale name or IP
    port: int = PORT             # tests run several peers on one Mac


@dataclass
class Team:
    key: bytes
    members: list
    me: str
    event_ends: float = 0.0      # unix time; 0 = unknown (no end-of-event rule)


@dataclass
class PeerState:
    name: str
    role: str = 'bot'            # 'bot' | 'member'
    held: int = 0
    active: int = 0
    busy: bool = False
    seen: float = 0.0            # time.monotonic() of the last hello
    benched_until: float = 0.0


@dataclass
class Call:
    id: str
    leader: str
    plan: dict                   # name -> baits to drop
    drop_at: float               # local monotonic time
    acks: set = field(default_factory=set)
    state: str = 'open'          # 'open' | 'go' | 'cancelled' | 'done'
    started: float = 0.0
    base_active: int = 0         # active when the call arrived (missed-go check)
    last_send: float = 0.0


@dataclass
class Order:
    call_id: str
    count: int
    drop_at: float
    only_if_risen: int = 0       # missed-go case: drop only if active rose by at least this...
    base_active: int = 0         # ...from this


# ----------------------------------------------------------------- team file
def load_team(me=None, path=TEAM_FILE):
    if not os.path.exists(path):
        return None
    d = json.load(open(path))
    me = me or (open(ME_FILE).read().strip() if os.path.exists(ME_FILE) else '')
    members = [Member(m['name'], m['host'], m.get('port', d.get('port', PORT))) for m in d['members']]
    if not me:
        me = guess_me(members)
        if me:
            open(ME_FILE, 'w').write(me + '\n')
            print(f'This Mac looks like "{me}" in team.json (by its name). Wrong? ./critters team me <name>')
    if me not in [m.name for m in members]:
        sys.exit((f'"{me}" is not in team.json.' if me else "Couldn't tell which teammate this Mac is.")
                 + ' Set your name with: ./critters team me <name>')
    ends = datetime.fromisoformat(d['event_ends']).timestamp() if d.get('event_ends') else 0.0
    return Team(d['key'].encode(), members, me, ends)


def guess_me(members):
    """the teammate whose Tailscale host is this Mac: Tailscale names a Mac after its own computer name"""
    names = {socket.gethostname().split('.')[0].lower()}
    try:
        names.add(subprocess.run(['scutil', '--get', 'LocalHostName'], capture_output=True, text=True).stdout.strip().lower())
    except OSError:
        pass
    hits = [m.name for m in members if m.host.split('.')[0].lower() in names]
    return hits[0] if len(hits) == 1 else ''


def init_team(members, path=TEAM_FILE):
    json.dump({'key': secrets.token_hex(32), 'port': PORT, 'event_ends': '',
               'members': [{'name': m.name, 'host': m.host} for m in members]}, open(path, 'w'), indent=2)


# ----------------------------------------------------------------- rules (no network)
def online(p, now):
    return now - p.seen < OFFLINE_AFTER


def leader_of(view, now):
    """the first online bot by name"""
    bots = sorted(n for n, p in view.items() if p.role == 'bot' and online(p, now))
    return bots[0] if bots else None


def plan_drop(view, now, need):
    """who drops how many: bots first, then whoever holds most. None if the team can't reach `need`."""
    can = [p for p in view.values() if online(p, now) and p.held > 0 and not p.busy and p.benched_until <= now]
    can.sort(key=lambda p: (p.role != 'bot', -p.held, p.name))
    plan, left = {}, need
    for p in can:
        if left <= 0:
            break
        k = min(p.held, left)
        plan[p.name] = k
        left -= k
    return plan if left == 0 else None


def drop_count(order, active, held, cap):
    """how many baits to drop for an order, given what the screen shows now"""
    if order.only_if_risen and active - order.base_active < order.only_if_risen:
        return 0                     # the others didn't drop: keep ours
    return max(0, min(order.count, cap - active, held))


# ----------------------------------------------------------------- the link
class Link:
    def __init__(self, team, role='bot', log=print, cap=4):
        self.team, self.role, self.say, self.cap = team, role, log, cap
        self.me = team.me
        self.peers = {m.name: m for m in team.members}
        self.view = {m.name: PeerState(m.name) for m in team.members}
        self.view[self.me].role = role
        self.lock = threading.RLock()
        self.call = None             # the call I lead
        self.joined = None           # the call I'm in (mine included)
        self.orders = []
        self.waiting = None          # member app: a call waiting for the person
        self.seen_ids = set()
        self.quiet_until = 0.0       # no new call before this (another call's drop time + 30 s, cooldown)
        self.outsider = None         # (time, size) of the last active rise nobody called
        self.expect_until = 0.0      # a called drop happens before this: a rise in active is ours
        self.last_active = 0
        self.counter = 0
        self.bad = 0
        self.last_warn = 0.0
        self.last_hello = 0.0
        self.alive = False
        self.started = 0.0
        self.ignore_from = set()     # tests: pretend messages from these peers are lost
        self.block_kinds = set()     # tests: pretend these kinds never arrive here

    # ---- public
    def start(self):
        me = self.peers[self.me]
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(('0.0.0.0', me.port))
        except OSError:
            sys.exit(f'Port {me.port} is in use: is another bot or member app already running?')
        self.sock.settimeout(TICK)
        self.alive = True
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self._hello()

    def stop(self):
        self.alive = False
        if hasattr(self, 'thread'):
            self.thread.join(2)
            self.sock.close()

    def report(self, held, active):
        with self.lock:
            now = time.monotonic()
            me = self.view[self.me]
            changed = (held, active) != (me.held, me.active)
            if active > self.last_active and now > self.expect_until:
                self.outsider = (now, active - self.last_active)
                self.say(f'TEAM: outsider dropped {active - self.last_active} bait(s)')
                self._log('outsider', '', active - self.last_active)
            self.last_active = active
            me.held, me.active, me.seen = held, active, now
        if changed:
            self._hello()

    def order(self):
        with self.lock:
            return self.orders.pop(0) if self.orders else None

    def done(self, call_id, dropped):
        with self.lock:
            if self.joined and self.joined.id == call_id:
                self.joined.state = 'done'
                self.joined = None
        self._send_all({'kind': 'done', 'id': call_id, 'dropped': dropped})
        self._on_done(self.me, call_id, dropped)

    def holding(self):
        with self.lock:
            return self.joined is not None or bool(self.orders)

    def alone(self):
        if not self.alive or not self.thread.is_alive():
            return True
        now = time.monotonic()
        return all(now - p.seen > SOLO_AFTER for n, p in self.view.items() if n != self.me)

    def incoming(self):
        with self.lock:
            c, self.waiting = self.waiting, None
            return c

    def answer(self, call_id, ok):
        with self.lock:
            c = self.joined
            if not c or c.id != call_id:
                return
            if not ok:
                self.joined = None
        self._send_to(c.leader, {'kind': 'ack' if ok else 'nack', 'id': call_id})

    def team_line(self):
        now = time.monotonic()
        with self.lock:
            parts = [f'{p.name} {p.held}' if (online(p, now) or p.name == self.me) else f'{p.name} ? (offline)'
                     for p in self.view.values()]
        lead = leader_of(self.view, now)
        return ' · '.join(parts) + (f'  [leader {lead}]' if lead else '')

    # ---- messages
    def _sign(self, body):
        raw = json.dumps(body, sort_keys=True).encode()
        return hmac.new(self.team.key, raw, hashlib.sha256).hexdigest()

    def _packet(self, body):
        body = dict(body, **{'from': self.me, 'sent': time.time(), 'n': secrets.token_hex(4)})
        return json.dumps({'body': body, 'mac': self._sign(body)}).encode()

    def _send_to(self, name, body):
        if name == self.me:
            self._handle(json.loads(self._packet(body))['body'])
            return
        m = self.peers[name]
        try:
            self.sock.sendto(self._packet(body), (m.host, m.port))
        except OSError:
            pass                         # unreachable: they go stale and are left out of plans

    def _send_all(self, body, include_me=False):
        for n in self.peers:
            if n != self.me or include_me:
                self._send_to(n, body)

    def _hello(self):
        me = self.view[self.me]
        self.last_hello = time.monotonic()
        self._send_all({'kind': 'hello', 'held': me.held, 'active': me.active, 'role': self.role,
                        'busy': self.joined is not None})

    def _receive(self):
        try:
            data, _ = self.sock.recvfrom(4096)
        except (socket.timeout, OSError):
            return
        try:
            pkt = json.loads(data)
            body, mac = pkt['body'], pkt['mac']
            ok = hmac.compare_digest(mac, self._sign(body)) and body['from'] in self.peers \
                and body['from'] != self.me and abs(time.time() - body['sent']) < MAX_AGE
        except (ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            self.bad += 1
            if time.monotonic() - self.last_warn > 60:
                self.last_warn = time.monotonic()
                self.say(f'TEAM: ignored {self.bad} message(s) with a bad signature or too old '
                         '(is everyone on the same team.json?)')
            return
        if body['from'] in self.ignore_from or body['kind'] in self.block_kinds:
            return
        self._handle(body)

    def _handle(self, b):
        with self.lock:
            k, frm, now = b['kind'], b['from'], time.monotonic()
            p = self.view[frm]
            if k == 'hello':
                p.held, p.active, p.role, p.busy, p.seen = b['held'], b['active'], b['role'], b['busy'], now
            elif k == 'call':
                self._on_call(b, now)
            elif k in ('ack', 'nack'):
                c = self.call
                if c and c.id == b['id'] and c.state == 'open':
                    if k == 'ack':
                        c.acks.add(frm)
                    else:
                        self._cancel(c, f'{frm} said no')
            elif k == 'go':
                drop_at = now + b['in_s'] - (time.time() - b['sent'])
                self.expect_until = max(self.expect_until, drop_at + 60)
                self.quiet_until = max(self.quiet_until, drop_at + 30)
                c = self.joined
                if c and c.id == b['id'] and c.state == 'open':
                    c.state = 'go'
                    self.orders.append(Order(c.id, c.plan[self.me], c.drop_at))
            elif k == 'cancel':
                c = self.joined
                if c and c.id == b['id']:
                    self.joined = None
                    self.say(f'TEAM: call {c.id} cancelled')
            elif k == 'done':
                self._on_done(frm, b['id'], b['dropped'])

    def _on_call(self, b, now):
        cid, frm = b['id'], b['from']
        drop_at = now + b['in_s'] - (time.time() - b['sent'])
        self.quiet_until = max(self.quiet_until, drop_at + 30)
        if self.call and self.call.state == 'open' and frm < self.me:
            self._cancel(self.call, f'{frm} called at the same time')   # name tie-break
        if cid in self.seen_ids:
            if self.joined and self.joined.id == cid and self.role == 'bot':
                self._send_to(frm, {'kind': 'ack', 'id': cid})          # our ack may have been lost
            return
        self.seen_ids.add(cid)
        share = b['plan'].get(self.me, 0)
        if not share:
            return
        if self.joined is not None:
            self._send_to(frm, {'kind': 'nack', 'id': cid, 'reason': 'in another call'})
            return
        c = Call(cid, frm, b['plan'], drop_at, started=now, base_active=self.view[self.me].active)
        if self.role == 'bot' and self.view[self.me].held < share:
            self._send_to(frm, {'kind': 'nack', 'id': cid, 'reason': 'not holding enough'})
            return
        self.joined = c
        if self.role == 'bot':
            self._send_to(frm, {'kind': 'ack', 'id': cid})
        else:
            self.waiting = c

    def _on_done(self, frm, cid, dropped):
        c = self.call
        if c and c.id == cid:
            self._log('done', cid, f'{frm} dropped {dropped} of {c.plan.get(frm, 0)}')
            if dropped < c.plan.get(frm, 0):
                self.view[frm].benched_until = time.monotonic() + BENCH_AFTER_MISS

    # ---- leading
    def _cancel(self, c, why):
        c.state = 'cancelled'
        self.say(f'TEAM: cancelled call {c.id} ({why})')
        self._log('cancel', c.id, why)
        for n in c.plan:
            if n not in c.acks and n != self.me:
                self.view[n].benched_until = time.monotonic() + BENCH_AFTER_MISS
        self._send_all({'kind': 'cancel', 'id': c.id}, include_me=True)
        self.quiet_until = max(self.quiet_until, time.monotonic() + COOLDOWN)

    def _need(self, now):
        me = self.view[self.me]
        held = sum(p.held for p in self.view.values() if online(p, now) and p.benched_until <= now)
        active = me.active
        if active == 0 and held >= self.cap:
            return self.cap, 'window'
        if 0 < active < self.cap and self.outsider and now - self.outsider[0] < TOPUP_WITHIN:
            return self.cap - active, 'top-up'
        ends = self.team.event_ends
        if ends and 0 < ends - time.time() < ENDGAME and active < self.cap and held > 0:
            return min(held, self.cap - active), 'end of event'
        return 0, ''

    def _maybe_call(self, now):
        if self.role != 'bot' or self.joined or now < self.quiet_until or now - self.started < 2 * HELLO_EVERY:
            return                       # (just started: wait to hear everyone's hello first)
        if self.call and self.call.state in ('open', 'go'):
            return
        if leader_of(self.view, now) != self.me:
            return
        need, why = self._need(now)
        if not need:
            return
        plan = plan_drop(self.view, now, need)
        if not plan:
            return
        roles = {self.view[n].role for n in plan}
        lead = LEAD_TIME['member' if 'member' in roles else 'bot']
        self.counter += 1
        c = Call(f'{self.me}-{int(time.time())}-{self.counter}', self.me, plan, now + lead, started=now)
        self.call = c
        self.say(f'TEAM: calling a {why} drop {plan} in {lead}s')
        self._log('call', c.id, f'{why} {plan}')
        self._send_call(c, now)

    def _send_call(self, c, now):
        c.last_send = now
        body = {'kind': 'call', 'id': c.id, 'plan': c.plan, 'in_s': c.drop_at - now}
        for n in c.plan:
            if n not in c.acks:
                self._send_to(n, body)

    def _drive_call(self, now):
        c = self.call
        if not c or c.state in ('cancelled', 'done'):
            return
        if c.state == 'open':
            if set(c.plan) <= c.acks:
                c.state = 'go'
                self._log('go', c.id, f'acked in {now - c.started:.1f}s')
                self._send_all({'kind': 'go', 'id': c.id, 'in_s': c.drop_at - now}, include_me=True)
                c.last_send = now
                return
            roles = {self.view[n].role for n in c.plan if n not in c.acks}
            if now - c.started > ACK_TIMEOUT['member' if 'member' in roles else 'bot']:
                self._cancel(c, 'no answer from ' + ', '.join(n for n in c.plan if n not in c.acks))
            elif now - c.last_send > RESEND_EVERY:
                self._send_call(c, now)
        elif c.state == 'go':
            if now < c.drop_at and now - c.last_send > RESEND_EVERY:
                c.last_send = now
                self._send_all({'kind': 'go', 'id': c.id, 'in_s': c.drop_at - now})
            elif now > c.drop_at + 60:
                c.state = 'done'
                self.quiet_until = max(self.quiet_until, now + COOLDOWN)

    def _check_missed_go(self, now):
        c = self.joined
        if c and c.state == 'open' and now > c.drop_at + MISSED_GO_GRACE:
            share = c.plan[self.me]
            self.joined = None
            self.say(f'TEAM: heard nothing more about call {c.id}; checking luck')
            self._log('missed-go', c.id, '')
            self.orders.append(Order(c.id, share, now, only_if_risen=sum(c.plan.values()) - share,
                                     base_active=c.base_active))

    def _loop(self):
        while self.alive:
            try:
                self._receive()
                now = time.monotonic()
                with self.lock:
                    self._drive_call(now)
                    self._check_missed_go(now)
                    self._maybe_call(now)
                if now - self.last_hello > HELLO_EVERY:
                    self._hello()
            except Exception as e:                  # never let the link take the bot down
                self.say(f'TEAM: error in the link (carrying on): {e!r}')
                time.sleep(1)

    def _log(self, event, cid, detail):
        try:
            new = not os.path.exists(LOG_FILE)
            with open(LOG_FILE, 'a', newline='') as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(['time', 'me', 'event', 'call', 'detail'])
                w.writerow([datetime.now().isoformat(timespec='seconds'), self.me, event, cid, detail])
        except OSError:
            pass


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == 'init' and all('=' in x for x in a[1:]):
        if os.path.exists(TEAM_FILE):
            sys.exit('team.json already exists; delete it first to make a new key')
        init_team([Member(*x.split('=', 1)) for x in a[1:]])
        print('Wrote team.json. Send it privately to each teammate (it holds the team key).')
        print("Each teammate's bot works out who it is from the Mac's name; if it can't: ./critters team me <name>")
    elif a == ['test']:
        os.execv(sys.executable, [sys.executable, os.path.join(HERE, 'team_test.py')])
    elif len(a) == 2 and a[0] == 'me':
        load_team(a[1])
        open(ME_FILE, 'w').write(a[1])
        print(f'This Mac is "{a[1]}".')
    else:
        sys.exit(__doc__)
