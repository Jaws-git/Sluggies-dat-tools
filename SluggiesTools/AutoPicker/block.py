"""The auto team picker's parameter block: what the tool writes into the running game and the hooks read.

The block sits in front of the hook code (``code.py``), in the DOL hammerspace text section. In ``main.dol`` it
is the magic and zeros, so nothing is armed at boot. No Dear PyGui, no Dolphin access here: only the layout and
the bytes.

Layout (big-endian; "hooks" = written by the resident code)::

  +0x00  MAGIC          8 bytes
  +0x08  ARMED          u8   1: pick. The hooks act only while ARMED and COMPLETE are both 1 and clear both
  +0x09  COMPLETE       u8   1: the body below is whole
  +0x0A  STATUS         u8   hooks: the last stage passed (``STAGES``). After a pick's end (``FINAL``) only
                             ``MATCH_STARTED`` follows: "Begin" was confirmed
  +0x0B  CPU_PENDING    u8   hooks: controllers 1-4 go to the CPU when "Begin" is confirmed
  +0x0C  CPU            u8   1: CPU vs CPU (controller 1 keeps a team until "Begin": a Begin Screen without a
                             controller on a team cannot be operated)
  +0x0D  STOP_ROSTER    u8   1: fill the roster screen and stop there (a team with Miis)
  +0x0E  MII_PHASE      u8   hooks: 1 = the Miis are in their slots, the roster screen waits MII_WAIT frames
  +0x0F  MII_N          u8   Mii slots named below (0: the roster hook loads no Mii)
  +0x10  MII_WAIT       u16  frames between the Miis going into their slots and the roster's finish
  +0x12  COUNTER        u16  hooks: frames left of that wait
  +0x14  STADIUM        u8   0..8
  +0x15  NIGHT          u8
  +0x16  STOP_ORDER     u8   1: set batting order and positions and stop on that screen, unconfirmed (0: go
                             on to the Begin Screen)
  +0x17  BEEP           u8   1: play the game's "refused" sound once on the main menu (a start the tool
                             refused); the mode hook clears it. Zero in every sent body
  +0x18  RULES          5 bytes -> match settings +8..+0xC: first bat, mercy, innings, stars, items
  +0x20  LEVEL          u32  -> match settings +0x10 (3 Rookie .. 0 All-Star, 4 the custom CPU level)
  +0x24  PLAYERS        8 bytes -> match settings +0x14..+0x1B: captain index x 2, leading controller x 2,
                             team of controllers 1-4 (0xFF = CPU / not playing)
  +0x2C  BENCH_N        u8   bench entries written per team (0: none; needs the bench players)
  +0x30  BENCH_PTR      2 x u32: each team's bench pick entries in RAM (``Bench/layout.Layout.fake``)
  +0x38  DHSEL_PTR      u32: the bench's DHSEL pair in RAM (0: left alone)
  +0x3C  DHSEL          2 x s16
  +0x40  team 0, +0x90 team 1 (``TEAM_SIZE`` each):
           +0x00  ROSTER  8 x s16: roster slots 1..8 (slot 0 is the captain); -1 = a Mii slot (MII, or left
                          empty for the user)
           +0x10  LINEUP  9 x {s16 character, u8 fielding position 0..8, u8 star}: the batting order. A Mii
                          the hooks load is ``MII_ROW`` + its roster slot (0..7): two Miis can share a type id
           +0x34  BENCH   7 x {s16 character, u8 star, u8 0}
           +0x50  MII     15 x u8: the Mii for roster slots 1..8, then for the 7 bench entries, as its slot in
                          the console's Mii database (``RFL_DB.dat``, 0..99); 0xFF = none
           +0x60  MII_ID  hooks, 8 x s16: the registry id each loaded roster Mii got (the order hook finds the
                          Mii's entry by it)

Write order (``header_reset``, ``body``, then COMPLETE, then ARMED, each as one write): a block written halfway
never starts a pick.
"""

import struct
from dataclasses import dataclass, field

MAGIC = b'SLGPICK\x04'
ARMED, COMPLETE, STATUS, CPU_PENDING = 0x08, 0x09, 0x0A, 0x0B
BODY = 0x0C
CPU, STOP_ROSTER, MII_PHASE, MII_N, MII_WAIT, COUNTER = 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x12
STADIUM, NIGHT, STOP_ORDER, BEEP = 0x14, 0x15, 0x16, 0x17
RULES, LEVEL, PLAYERS = 0x18, 0x20, 0x24
BENCH_N, BENCH_PTR, DHSEL_PTR, DHSEL = 0x2C, 0x30, 0x38, 0x3C
TEAMS, TEAM_SIZE = 0x40, 0x70
T_ROSTER, T_LINEUP, T_BENCH, T_MII, T_MII_ID = 0x00, 0x10, 0x34, 0x50, 0x60
SIZE = TEAMS + 2 * TEAM_SIZE
GO = 0x0101                              # ARMED and COMPLETE read as one u16

ROSTER_SLOTS, LINEUP_ROWS, MAX_BENCH = 8, 9, 7
MII_ENTRIES = ROSTER_SLOTS + MAX_BENCH   # T_MII: the roster slots, then the bench
EMPTY = -1                               # a roster slot the picker leaves to the user
NO_MII = 0xFF
MII_ROW = 0x4000                         # lineup row: the Mii of roster slot (value - MII_ROW)
MII_SLOTS = 100                          # the console's Mii database
MII_WAIT_FRAMES = 30
STADIUMS = 9
LEVELS = (0, 1, 2, 3, 4)
INNINGS = (1, 3, 5, 7, 9)

# STATUS values
(IDLE, MODE_DONE, STADIUM_DONE, EXPLANATION_DONE, CAPTAINS_DONE, ROSTER_DONE, ORDER_DONE, BEGIN_SCREEN,
 ROSTER_STOP, MII_FAILED, ORDER_STOP, MATCH_STARTED) = range(12)
STAGES = {IDLE: 'waiting for the main menu', MODE_DONE: 'Exhibition chosen', STADIUM_DONE: 'stadium set',
          EXPLANATION_DONE: 'explanation screen passed', CAPTAINS_DONE: 'captains and controllers set',
          ROSTER_DONE: 'rosters filled', ORDER_DONE: 'batting order and positions set',
          BEGIN_SCREEN: 'stopped on the Begin Screen', ROSTER_STOP: 'stopped on the roster screen',
          MII_FAILED: 'a Mii could not be loaded: stopped on the roster screen',
          ORDER_STOP: 'stopped on the batting order screen',
          MATCH_STARTED: '"Begin" confirmed: the match starts'}
FINAL = (BEGIN_SCREEN, ROSTER_STOP, MII_FAILED, ORDER_STOP)

# controller mode -> (leading controller per team, team of controllers 1-4, CPU flag). Player 1 is controller 1,
# player 2 controller 2. "cpu": controller 1 holds team 0 until "Begin" is confirmed.
MODES = {'cpu': ((0, 0xFF), (0, 0xFF, 0xFF, 0xFF), True),
         'p1away': ((0, 0xFF), (0, 0xFF, 0xFF, 0xFF), False),
         'p1home': ((0xFF, 0), (1, 0xFF, 0xFF, 0xFF), False),
         'pvp': ((0, 1), (0, 1, 0xFF, 0xFF), False)}


class BlockError(ValueError):
    pass


@dataclass
class Team:
    captain: int                                     # index into the game's captain table, not a character id
    roster: list                                     # 8 character ids for slots 1..8; None = a Mii slot
    lineup: list                                     # 9 x (character id, fielding position, star) in batting
                                                     # order; a loaded Mii's id is MII_ROW + its roster slot
    bench: list = field(default_factory=list)        # up to MAX_BENCH x (character id, star)
    miis: list = field(default_factory=list)         # empty, or 8 x (Mii database slot or None) for slots 1..8
    bench_miis: list = field(default_factory=list)   # empty, or per bench player a Mii database slot or None


@dataclass
class Matchup:
    teams: tuple                                     # (Team, Team): away, home
    mode: str = 'cpu'
    stadium: int = 0
    night: bool = False
    first_bat: int = 0
    mercy: bool = True
    innings: int = 9
    stars: bool = True
    items: bool = True
    level: int = 2
    stop_roster: bool = False
    stop_order: bool = False                         # stop on the batting order / positions screen
    bench_n: int = 0                                 # the running game's bench size (0: no bench written)
    bench_ptrs: tuple = (0, 0)
    dhsel_ptr: int = 0
    dhsel: tuple = (-1, -1)
    mii_wait: int = MII_WAIT_FRAMES                  # frames the roster screen waits for the Miis' models


def _team(team: Team, bench_n: int) -> bytes:
    if len(team.roster) != ROSTER_SLOTS or len(team.lineup) != LINEUP_ROWS:
        raise BlockError(f'a team is {ROSTER_SLOTS} roster slots and {LINEUP_ROWS} lineup rows')
    if not 0 <= team.captain <= 0xFF:
        raise BlockError(f'captain index {team.captain!r}')
    if len(team.bench) > min(bench_n, MAX_BENCH):
        raise BlockError(f'{len(team.bench)} bench players, the game has room for {bench_n}')
    if sorted(row[1] for row in team.lineup) != list(range(LINEUP_ROWS)):
        raise BlockError('the lineup needs each fielding position 0..8 once')
    miis = list(team.miis) or [None] * ROSTER_SLOTS
    if len(miis) != ROSTER_SLOTS:
        raise BlockError(f'a team is {ROSTER_SLOTS} Mii entries or none')
    for slot, (cid, mii) in enumerate(zip(team.roster, miis)):
        if mii is not None and (cid is not None or not 0 <= mii < MII_SLOTS):
            raise BlockError(f'Mii {mii!r} in roster slot {slot + 1}')
    rows = sorted(cid - MII_ROW for cid, _p, _s in team.lineup if cid >= MII_ROW)
    if rows != [slot for slot, mii in enumerate(miis) if mii is not None]:
        raise BlockError('the lineup\'s Mii rows are not the team\'s Mii slots')
    bench_miis = list(team.bench_miis) or [None] * len(team.bench)
    if len(bench_miis) != len(team.bench) or any(mii is not None and not 0 <= mii < MII_SLOTS for mii in bench_miis):
        raise BlockError('the bench\'s Mii entries are one per bench player, each a database slot or none')
    out = bytearray(TEAM_SIZE)
    out[T_MII:T_MII + MII_ENTRIES] = b'\xff' * MII_ENTRIES
    for k, mii in enumerate(miis + bench_miis):
        out[T_MII + k] = NO_MII if mii is None else mii
    try:
        struct.pack_into(f'>{ROSTER_SLOTS}h', out, T_ROSTER, *(EMPTY if cid is None else cid for cid in team.roster))
        for row, (cid, position, star) in enumerate(team.lineup):
            struct.pack_into('>hBB', out, T_LINEUP + 4 * row, cid, position, int(bool(star)))
        bench = list(team.bench) + [(EMPTY, 0)] * (MAX_BENCH - len(team.bench))
        for k, (cid, star) in enumerate(bench):
            struct.pack_into('>hBB', out, T_BENCH + 4 * k, cid, int(bool(star)), 0)
    except struct.error as exc:
        raise BlockError(f'a team value does not fit its field ({exc})') from exc
    return bytes(out)


def body(m: Matchup) -> bytes:
    """The block's bytes from ``BODY`` to its end for ``m``. Checks shapes and ranges only: whether the running
    game has these characters, captains and bench slots is the caller's start check."""
    if m.mode not in MODES:
        raise BlockError(f'controller mode {m.mode!r} (known: {", ".join(MODES)})')
    if not 0 <= m.stadium < STADIUMS:
        raise BlockError(f'stadium {m.stadium!r}')
    if m.level not in LEVELS or m.innings not in INNINGS or m.first_bat not in (0, 1):
        raise BlockError(f'level {m.level!r} / innings {m.innings!r} / first bat {m.first_bat!r}')
    if len(m.teams) != 2 or not 0 <= m.bench_n <= MAX_BENCH:
        raise BlockError('a matchup is two teams and a bench size of 0..%d' % MAX_BENCH)
    if m.bench_n and not all(m.bench_ptrs):
        raise BlockError('bench entries without their addresses')
    leads, pads, cpu = MODES[m.mode]
    out = bytearray(SIZE)
    out[CPU], out[STOP_ROSTER] = int(cpu), int(bool(m.stop_roster))
    out[STADIUM], out[NIGHT], out[STOP_ORDER] = m.stadium, int(bool(m.night)), int(bool(m.stop_order))
    out[RULES:RULES + 5] = bytes((m.first_bat, int(bool(m.mercy)), m.innings, int(bool(m.stars)), int(bool(m.items))))
    struct.pack_into('>I', out, LEVEL, m.level)
    out[PLAYERS:PLAYERS + 8] = bytes((m.teams[0].captain, m.teams[1].captain, *leads, *pads))
    out[BENCH_N] = m.bench_n
    out[MII_N] = sum(1 for team in m.teams for mii in list(team.miis) + list(team.bench_miis) if mii is not None)
    if not 0 <= m.mii_wait <= 0xFFFF:
        raise BlockError(f'Mii wait {m.mii_wait!r}')
    struct.pack_into('>H', out, MII_WAIT, m.mii_wait)
    struct.pack_into('>3I2h', out, BENCH_PTR, *m.bench_ptrs, m.dhsel_ptr, *m.dhsel)
    for t, team in enumerate(m.teams):
        out[TEAMS + t * TEAM_SIZE:TEAMS + (t + 1) * TEAM_SIZE] = _team(team, m.bench_n)
    return bytes(out[BODY:])


def empty() -> bytes:
    """The block as ``main.dol`` holds it."""
    return MAGIC + bytes(SIZE - len(MAGIC))


def writes(m: Matchup) -> list:
    """``[(offset, bytes)]`` in the order they must reach the game's block: disarm, the body, COMPLETE, ARMED.

    CPU_PENDING is the hooks' own and stays: a pick armed on the Begin Screen of a CPU vs CPU pick must not turn
    that match into player 1 vs CPU."""
    return [(ARMED, bytes(CPU_PENDING - ARMED)), (BODY, body(m)), (COMPLETE, b'\x01'), (ARMED, b'\x01')]
