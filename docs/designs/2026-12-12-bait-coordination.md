# Bait coordination between teammates: design

Status: architecture ✅ · program design ✅ · slices ✅ (one PR, by request) · done ⏳

Started: 2026-12-12 · Last updated: 2026-12-12

## Why

A bait gives the whole team +1 luck for 10 minutes, up to 4 at once. The team plan holds baits until the team has 4, drops them together, and fishes x20 in that window. Without talking to each other, every bot can only wait for 4 of its own. A simulation of 20,000 events (4 players, about 3,100 rods each) shows what pooling buys:

| | Each bot uses its own 4 | Team pools its baits |
|---|---|---|
| Full 4-bait windows | 7.8 | 8.9 (+15%) |
| Baits wasted at the end | 6.1 | 1.5 |
| Second window starts at rod | ~1,041 | ~757 |

Some teammates run the fishing bot; others play by hand. All are on Macs, joined on one Tailscale network.

## Architecture

**Terms:**
- **Bot**: `fish.py`, the fishing bot, running on a teammate's Mac against their emulator.
- **Member app**: `./critters member`, a small terminal program for a teammate who fishes by hand. They type when they catch a bait; it tells them when to drop.
- **Peer**: a bot or a member app. Each teammate runs exactly one.
- **Team file**: `team.json`, the same on every Mac: each teammate's name, Tailscale address, and the shared team key.
- **Held**: baits a teammate has caught but not dropped.
- **Active**: baits currently running for the team (0–4). A bot reads it as luck minus rod level.
- **Window**: the 10 minutes after the team drops 4 baits together.
- **Leader**: the peer allowed to propose a drop: the first bot, by name, that's currently online.
- **Drop call**: one attempt to start a window. It has an id, says who drops how many, and when.

### Today

```mermaid
flowchart LR
  B[fish.py] -- screenshots, taps --> E[Emulator + game]
```

Each bot knows only its own held baits. Teammates agree on drops in the game's chat.

### After

```mermaid
flowchart LR
  subgraph Mac A
    BA[Bot A] --- LA[Peer link]
  end
  subgraph Mac B
    BB[Bot B] --- LB[Peer link]
  end
  subgraph Mac C
    MC[Member app C] --- LC[Peer link]
  end
  LA <-- UDP over Tailscale --> LB
  LA <-- UDP over Tailscale --> LC
  LB <-- UDP over Tailscale --> LC
```

Every peer talks to every other peer directly. There's no server. The same peer link code runs inside the bot and the member app.

| Component | Owns | Talks to |
|---|---|---|
| Bot | its screen readings, its held count (read from the bait button), carrying out its part of a drop | its peer link, the game |
| Member app | the held count its player types in, showing drop calls, Mac notifications | its peer link, the player |
| Peer link | sending and receiving messages, the team view (who's online, what each holds), and, when it is the leader, running drop calls | the other peer links |
| Team file | who is on the team and the team key | read by every peer at start |

### Contracts

All messages are small JSON datagrams over UDP on one port (47474). Each carries `from`, `kind`, `sent` (sender's clock) and `mac`, a signature made with the team key. A peer drops any message whose signature is wrong, which comes from a stranger, or which is more than 60 seconds old.

| Message | Sent by | When | Body |
|---|---|---|---|
| `hello` | every peer | every 15 s, and right away when its held or active count changes | `held`, `active`, `role` (bot or member), `busy` (a drop is in progress) |
| `call` | leader | team holds 4 or more and active is 0 | `id`, `plan` (name → baits to drop), `in_s` (seconds from now) |
| `ack` / `nack` | each peer in the plan | on receiving a call | `id`, `reason` for nack |
| `go` / `cancel` | leader | all acked / any nack or timeout | `id` |
| `done` | each dropper | after dropping | `id`, `dropped` |

`call`, `go` and `cancel` are resent every 2 s until acknowledged or timed out. A peer that sees the same id twice acts once.

`in_s` is relative ("drop in 30 s") rather than a clock time, so clocks that disagree by a few seconds don't matter.

### A drop call

```mermaid
sequenceDiagram
  participant L as Leader (bot)
  participant P as Bot B
  participant H as Member C (hand)
  L->>P: call id=7, plan {A:2, B:1, C:1}, in 120 s
  L->>H: call id=7 ...
  P-->>L: ack 7
  H-->>L: ack 7 (player pressed Enter)
  L->>P: go 7
  L->>H: go 7
  Note over L,H: at the agreed time, each drops its share
  P-->>L: done 7, dropped 1
  H-->>L: done 7, dropped 1
  Note over L,H: every bot reads active = 4 from luck and fishes x20
```

How the leader builds the plan:
- It uses only peers it has heard from in the last 45 s.
- It prefers bots, because they respond in seconds. Among bots, it takes baits from whoever holds the most.
- It adds hand players only if bots alone can't make 4.
- Lead time is 30 s if only bots drop, 120 s if a hand player drops, so a person has time to look up.
- The ack timeout is 10 s for bots and 90 s for hand players.

### Data

Nothing new is stored. Bots read their held count from the bait button on screen and in memory for the member app (the player types the current number when it starts). The team view is in memory and rebuilt from `hello` messages within 15 s of a restart.

`team.json`:
```json
{ "key": "long random string", "port": 47474,
  "members": [ { "name": "laian", "host": "laian-mac" }, { "name": "jy06", "host": "jy-macbook" } ] }
```

### Jobs

- **Hello loop** (every peer, every 15 s): send `hello` to all. Running it twice only sends an extra hello, which does no harm.
- **Leader check** (every bot, after every cast): if it's the leader and no call is open, start a call when the team holds 4 or more and active is 0, or a top-up call when an outsider's baits made active rise in the last 2 minutes and the team holds enough to reach 4.

### Invariants

| Rule | Enforced by |
|---|---|
| At most one drop call is open across the team | Only the leader calls. If two bots briefly both think they lead, the one whose name sorts first wins, and the other cancels its call. |
| Never push active above 4 | Each bot checks its luck reading right before dropping, and skips its share (`done` with 0) if active plus the call's total would go over 4. |
| A peer never drops more than it holds | The bot checks its own held count. The member app only asks the player for what they reported. |
| A call never plans more than 4 baits | Leader |
| Only teammates can make a bot drop | Team key signature on every message, plus Tailscale's own encryption and device list |

### Failures

| What goes wrong | What happens | Recovery |
|---|---|---|
| A peer goes offline | No `hello` for 45 s, so it's left out of plans | Comes back on its next `hello` |
| The leader goes offline | The next bot by name becomes leader after 45 s | The new leader waits until any call it heard about has passed its drop time plus 30 s before calling again |
| A peer acked but never got `go` or `cancel` | It holds its baits until the drop time plus 20 s, then reads luck. If active went up by at least the call's total minus its own share, the others dropped, so it drops too. Otherwise it releases. | The game's luck reading settles it |
| A hand player misses the call | No ack within 90 s, so `cancel`, and that player is left out of plans for 5 minutes | The next call uses whoever answers |
| A drop fails on screen | That bot sends `done` with 0 and stops for a person to look | The window runs with 3 baits; it's logged |
| No peers reachable for 5 minutes | The bot goes back to solo rules: wait for 4 of its own | Rejoins when peers return |
| Tailscale is down | Same as no peers | Same |

### Teammates outside the system

Some teammates won't run anything, or will run the member app and forget to type `+`. The bots can't see their held baits, only the baits they drop, as a jump in luck. The rule is that **nothing they do can stop or break the bots**. At worst a window is smaller than it could have been.

| What an outsider does | What the bots do |
|---|---|
| Runs nothing | They're simply not in the team view. Plans use only the peers that are online. |
| Holds baits and never drops them | Nothing to do. Those baits are invisible and never counted. |
| Drops 1–3 baits on their own | Bots see active go up without a call. If it went up in the last 2 minutes and the team holds enough to reach 4, the leader calls a **top-up**: a call for just the missing baits (4 minus active), so the team gets a full window. Otherwise bots wait until active is back to 0. During that time they fish by the usual rule: x20 with 3 or more active, otherwise x1. |
| Drops baits during a drop call | Each bot checks active right before dropping. If active plus the call's total would go over 4, it skips its share (reports `done` with 0) so baits aren't wasted above the cap. Otherwise it drops. |
| Runs the member app with a wrong count | Too low: fewer calls, nothing breaks. Too high: they ack and then drop nothing, and the window runs with fewer baits. The leader sees `done` with 0, logs it, and leaves that player out of plans for 5 minutes. |

Two rules change because of outsiders:
- **The missed-go check** (acked, then heard nothing) can't just ask "did luck go up?", because an outsider might be why. A bot drops only if active went up by at least the call's total minus its own share.
- **The leader never waits on anyone outside the view.** A call only ever includes peers that have sent a hello in the last 45 s.

### Constraints

- Python's standard library only (`socket`, `json`, `hmac`, `threading`). No server, no outside service.
- Tailscale on every Mac, logged in to the same network (tailnet).
- Messages are under 1 KB, and a few per minute per peer.
- Timing is loose: windows last 10 minutes, so a few seconds of delay doesn't matter.

### Decisions

1. **UDP with our own acks, not TCP.** With 4 peers talking to each other, UDP means no connections to open, keep alive or reconnect. Lost messages are covered by resending until acked. TCP would need 6 connections and reconnect logic for little gain at this size.
2. **The leader is the first online bot by name.** It's an automatic hub that moves when that Mac goes offline. It gives one decision maker most of the time, and the name tie-break covers the moments when two bots disagree about who's online. Letting anyone propose at any time would need a real agreement protocol.
3. **Bots before hand players** in a plan: bots answer in seconds and never miss a notification.
4. **Hand players use a terminal member app** with Mac notifications (the built-in `osascript`, so nothing to install). It's the smallest thing that lets a person report baits and get told when to drop.
5. **Relative drop times** (`in_s`) so clock differences don't matter.
6. **The luck reading is the final judge** of whether a drop happened. It's the one thing every bot sees the same way.

### Settled questions (approved 2026-12-12)

1. **Round 1 too.** The system handles the first round as well; the drop arranged in chat goes away.
2. **End-of-event rule.** In the last hour, drop whatever the team holds whenever nothing is active. Built as its own later slice.
3. **Hand players type `+` per bait.** The member app shows their count so they can fix mistakes.
4. **Coordination first, with a pretend drop.** The real on-screen drop is wired in once the bot has caught a bait and the button has been seen.
5. **`./critters team init`** creates `team.json` and the key on your Mac; you send the file to teammates privately. It is never committed.

### Review notes

- **Decided in two places?** The x20-during-window rule stays only in `fish.py`. The peer link just reports active and held counts.
- **Two workers grabbing the same thing?** Two leaders, covered by the name tie-break. A duplicate `go`, covered because each id is acted on once.
- **Guesses to measure:** the 45 s offline timeout, the 30 s and 120 s lead times, and how quickly a hand player responds. All are logged per call, so they can be tuned from real data.
- **Smallest first release:** bots only, no member app, no end-of-event rule.
- **Depends on others:** each teammate installing Tailscale, joining your tailnet and running the bot; and seeing the bait button once.

## Program design

### Reused, new, changed

```mermaid
flowchart LR
  subgraph new
    T[team.py<br/>peer link, plans, signing]
    M[member.py<br/>hand player app]
    X[team_test.py<br/>4 peers on one Mac]
  end
  subgraph changed
    F[fish.py<br/>run_plan asks the link]
    C[critters<br/>team init, member]
  end
  subgraph reused
    P[phone.py]
    O[ocr.py]
  end
  F --> T
  M --> T
  X --> T
  F --> P
  F --> O
```

### What happens, step by step (a bot in plan mode)

1. After every cast, the bot tells its link what it holds and how many baits are active.
2. If the link is the leader, the team holds 4 or more and none are active, it sends a drop call.
3. A bot's link answers a call by itself: ack if it holds what's asked and isn't busy, nack otherwise. A member app shows the call and the person presses Enter to ack.
4. When all acks are in, the leader sends go. Each link turns that into an order for its own program: "drop N baits at time T".
5. The bot waits until T (it finishes the current cast first), drops, and reports how many it dropped.
6. From the next cast on, the bot reads active = 4 and fishes x20, as the plan already says.

If the link has heard from no one for 5 minutes, the bot uses the solo rule it has today.

```mermaid
sequenceDiagram
  participant F as fish.py (run_plan)
  participant L as team.Link (its thread)
  participant O as Other links
  loop every cast
    F->>L: report(held, active)
    L-->>O: hello (on change, and every 15 s)
    F->>L: order()
  end
  Note over L,O: leader: team holds 4, none active
  L->>O: call 7 {A:2, B:1, C:1} in 30 s
  O-->>L: ack 7
  L->>O: go 7
  F->>L: order()
  L-->>F: Order(call 7, count 2, at T)
  F->>F: wait until T, drop_baits(2)
  F->>L: done(7, dropped=2)
  L-->>O: done 7
```

### Errors, in plain words

- **No `team.json`:** the bot says so once and plays solo, exactly as today.
- **Port already in use** (another copy running): the program stops with that message.
- **A teammate's Mac can't be reached:** nothing visible; their entry just goes stale and they're left out of plans. Shown in the team line the bot prints.
- **A message with a bad signature or too old:** dropped and counted; the bot prints a warning at most once a minute, because it usually means a wrong or old `team.json`.
- **A teammate outside the system drops baits:** the bot prints `outsider dropped N` and either tops up or waits; it never stops for it.
- **Anything unexpected inside the link** (a malformed message, a socket error): caught in the link's thread, logged, and the link carries on. If the thread dies, `alone()` turns true and the bot plays solo. The fishing loop never crashes because of the link.
- **A drop fails on screen:** the bot reports 0 dropped and stops with a screenshot, as it does today for anything it can't read.
- **Every call** (plan, who acked and how fast, who dropped) is written to `team_log.csv`, so the timeouts can be tuned from real data.

### File layout

| File | Job |
|---|---|
| `team.py` (new) | `Link`: the UDP socket, signing, hello loop, team view, leader rule, drop calls. Pure helpers `leader_of` and `plan_drop` so the rules can be tested without a network. `load_team` / `init_team` for the team file. |
| `member.py` (new) | Terminal app for a hand player: `+` / `-` / a number to set held baits, Enter to ack a call, a Mac notification and countdown when it's time to drop. |
| `team_test.py` (new) | Starts several links on one Mac (different ports, `127.0.0.1`) with pretend players, and checks the agreed behaviour: one call per window, the name tie-break, a lost go, a peer going offline, an outsider dropping baits before and during a call. |
| `fish.py` (changed) | `run_plan` takes an optional `Link` and asks it before dropping. `drop_baits` gains a pretend mode. The solo rule stays as the fallback. |
| `critters` (changed) | `team init <name=host>...`, `member <name>`; `fish plan` starts a link when `team.json` exists. |
| `.gitignore` (changed) | adds `team.json` and `team_log.csv` |

### Types

```python
@dataclass
class Member:
    name: str
    host: str                    # Tailscale name or IP
    port: int = 47474            # tests run several peers on one Mac

@dataclass
class Team:
    key: bytes
    members: list[Member]
    me: str                      # which member this program is

@dataclass
class PeerState:                 # what we last heard from one peer
    name: str
    role: str                    # 'bot' | 'member'
    held: int
    active: int
    busy: bool                   # in a call right now
    seen: float                  # time.monotonic() of the last hello
    benched_until: float = 0.0   # missed a call: left out of plans until then

@dataclass
class Call:
    id: str                      # '<leader>-<counter>'
    leader: str
    plan: dict[str, int]         # name -> baits to drop
    drop_at: float               # local monotonic time
    acks: set[str]
    state: str                   # 'open' | 'go' | 'cancelled' | 'done'

@dataclass
class Order:                     # what the link asks its own program to do
    call_id: str
    count: int
    drop_at: float
    only_if_risen: int = 0       # missed-go case: drop only if active rose by at least this...
    base_active: int = 0         # ...from the active count when the call arrived
```

### Key functions

```python
# team.py
def load_team(path: str, me: str) -> Team | None        # None if the file is missing
def init_team(path: str, members: list[Member]) -> None # writes a new random key
def leader_of(view: dict[str, PeerState], now: float) -> str | None   # first online bot by name
def plan_drop(view: dict[str, PeerState], now: float, need: int) -> dict[str, int] | None
                                                        # bots first, most held first; None if the team can't reach `need`

class Link:
    def __init__(self, team: Team, role: str, log: Callable[[str], None]): ...
    def start(self) -> None                             # opens the socket, starts the thread
    def report(self, held: int, active: int) -> None    # our counts; sends hello if they changed.
                                                        # A rise in active with no call open is noted as an outsider drop (time, size)
    def order(self) -> Order | None                     # a drop to carry out now or soon
    def done(self, call_id: str, dropped: int) -> None
    def holding(self) -> bool                           # in a call: don't drop solo, don't start x20
    def alone(self) -> bool                             # no peer heard for SOLO_AFTER
    def incoming(self) -> Call | None                   # member app: a call waiting for the person
    def answer(self, call_id: str, ok: bool) -> None    # member app: ack or nack it
    def team_line(self) -> str                          # 'laian 2 · jy06 1 · LTS ? (offline)'
    def stop(self) -> None

# fish.py
def run_plan(f: Fisher, link: Link | None) -> None
def drop_baits(f: Fisher, n: int, pretend: bool = False) -> int   # returns baits actually dropped
```

### Config (top of `team.py`, one place)

| Name | Value | Meaning |
|---|---|---|
| `PORT` | 47474 | UDP port |
| `HELLO_EVERY` | 15 s | hello interval |
| `OFFLINE_AFTER` | 45 s | no hello for this long: left out of plans, can't lead |
| `SOLO_AFTER` | 300 s | no peers at all for this long: solo rules |
| `RESEND_EVERY` | 2 s | resend call / go / cancel until answered |
| `ACK_TIMEOUT` | bot 10 s, member 90 s | then cancel |
| `LEAD_TIME` | bots only 30 s, with a member 120 s | time between go and the drop |
| `MISSED_GO_GRACE` | 20 s | acked, no go or cancel: check luck this long after the drop time |
| `BENCH_AFTER_MISS` | 300 s | a peer that didn't answer is left out for this long |
| `MAX_AGE` | 60 s | older messages are ignored |
| `TOPUP_WITHIN` | 120 s | an outsider's drop this recent can be topped up to a full window |

The window size (4) comes from `fish.py`'s `PLAN['hold']`, so it isn't decided in two places. Pretend drops are switched on with `FISH_PRETEND_DROP=1`.

### Deleted

Nothing. The solo rule in `run_plan` stays as the fallback. The README's "agree round 1 in chat" step goes away.

## Slices

Built as one PR at the user's request.

- [x] 1. Peer link and rules (`team.py`), checked by `team_test.py`: 22 scenarios on one Mac.
- [x] 2. `fish.py` plan mode asks the link; pretend drops (`FISH_PRETEND_DROP=1`).
- [x] 3. Member app (`member.py`), checked end to end against a bot link on one Mac.
- [x] 4. End-of-event rule (`event_ends` in `team.json`).
- [x] 5. `critters team init|me|test`, `critters member`; README.
- [ ] 6. Real on-screen bait drop: waits for the first caught bait.
- [ ] 7. First run across teammates' Macs over Tailscale.

## Change log
- 2026-12-12: architecture drafted. Any bot can lead, some teammates play by hand, all on Macs.
- 2026-12-12: architecture approved with all recommendations. Program design drafted.
- 2026-12-12: program design approved; built in one PR. Changes found while building: the leader waits 2 hellos after starting before calling (so it has heard everyone); the end-of-event rule tops up to 4 rather than needing 0 active; the drop amount is one shared rule (`drop_count`) used by the bot and the tests; `team.json` gains `event_ends`; `.me` stores which teammate a Mac is.
- 2026-12-12: added teammates outside the system (no app, or forgetting `+`): top-up calls, a cap check before dropping, a stricter missed-go check, and a guarantee that the link can't crash the bot.
- 2026-12-12: held baits are read from the bait button above Rewards (catch popups never say "bait", so two baits were missed); `fish_state.json` removed. Drop taps that button.
