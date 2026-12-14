"""The bench's data block and index constants as functions of the bench size N (1..``MAX_BENCH``).

The game's 9-slot structures never grow: the bench lives in this block, in the bench's DOL section in front of
its code. Everything that depends on N (field offsets, the positions screen's cursor indices, the roster panel's
widget numbers, the D-pad tables) is derived here once, so the code and the layout transform never carry a
hard-coded size.

Data block (``Layout.<field>`` = offset):

  SEL_ON .. NBEN   8 flag bytes: select mode on, bench valid, defense-screen mode (1 Change the defense, 2
                   Substitute), reload step, changed slot count, backdrop load pending, the screen's team, the
                   screen's bench count
  CHG              9 bytes: the changed slots (M11 -> M12)
  SRC              9 + N bytes: the defense screen's source map (cell -> record source; 9.. = bench k)
  OUT              2N bytes: re-entry flags per team and bench slot (1 = he came out, can't go back in)
  NOUT             N bytes: the next OUT row while M11 builds it
  ON_ROSTER        1 byte: the roster screen (1) or the positions screen (0) is drawing
  CARD             u32: the info card's entry pointer handed from ``card`` to ``card_read``
  FAKE             2 teams x 9 pick-style entries of 0x10 (the game's own pick entry: s16 id, +0xC position,
                   +0xD star flag); entry k of a team is bench slot k, position 9 + k, entries N.. position -1
  SCR              9 pick-style entries: the defense screen's bench list (M5)
  REC              2N bench records of 0x90 (the game's 0x8E roster record, padded)
  SCRATCH          (9 + N) x 0x90: M11's snapshot of the records; ``dh_sync``'s swap buffer
  BUF              0x100: the pick pool (u16 ids) for the CPU benches' random fill
  VT               two 0x10 vtable copies (Base / portrait widgets) whose draw entry is ours
  MENU_ON/OFF      the batting pause menu (10 s32) with / without "Substitute"
  BW               2N widget pointers (the roster panels' bench widgets)
  DHSEL            2 x s16: whom the DH bats for (``DH_PITCHER`` / ``DH_OFF`` / a character id)
  DHFOR            2 x s8: the resolved roster slot (-1 none)
  DHIN             2 x u8: the DH record is swapped in
  DHDX, BASEDX, SLOT10DX, NUMDX   f32 label offsets
  BASETXT          3 x 8: "1B" / "2B" / "3B" in the message encoding
  SLOT10W          2 widget pointers (the 10th order slot)
  BMII             2N s32: the bench slots' Mii registry ids (-1 no Mii), the bench's part of the game's
                   per-slot table (``hooks.MII_IDS``); S8 fills it, M11 and ``dh_sync`` keep it with the records
  MIIH             (9 + N) x 8: the defense screen's Mii handles by record source ({flag 1, registry id}; M5)
"""

import struct
from dataclasses import dataclass, field

MAX_BENCH = 7            # the position -> frame table has 7 spare bytes (hooks.FRAME_TABLE)
DEFAULT_BENCH = 5
DH_PITCHER, DH_OFF = -2, -1
ENTRY = 0x10             # a pick-style entry
REC_STRIDE = 0x90        # a roster record (0x8E) padded
RECORD = 0x8E
PRE_BENCH = 0x28         # the positions screen's first bench cursor index (stock indices end at 0x27)
PRE_FIELD = (0x16, 0x1F) # the two teams' first field cursor index
BENCH_CELL = 11          # the defense screen's first bench cursor index (cell 9 + 2)
BENCH_FRAME = 10         # element 0xB's first bench frame
MENU_WORDS = 10
# float label offsets (Slugout's values)
DH_LABEL_DX, BASE_LABEL_DX, SLOT10_LABEL_DX = -34.0, 32.0, -40.0
# nav tables: field positions LF / SS / 3B lead left into the bench column's slots 1..3
LEFT_COLUMN = ((6, 1), (5, 2), (4, 3))
DH_FROM = (1, 2)         # C / 1B lead down into the DH cell
DH_UP, DH_LEFT = 2, 1    # the DH cell leads up to 1B, left to C


class BenchLayoutError(ValueError):
    pass


def check_size(n: int) -> int:
    if not isinstance(n, int) or not 1 <= n <= MAX_BENCH:
        raise BenchLayoutError(f'bench slots per team: {n!r}, allowed 1..{MAX_BENCH}')
    return n


def left_column(dh: bool = True) -> tuple:
    """(field position, bench column slot k) pairs of the left presses: with a DH the column starts at slot 1
    (slot 0 is the DH cell), without one at slot 0."""
    shift = 0 if dh else 1
    return tuple((p, k - shift) for p, k in LEFT_COLUMN)


def column_back(n: int, dh: bool = True) -> tuple:
    """Bench column slot k -> the field position a right press returns to (LF, SS, 3B, then 3B); None for the
    DH cell (slot 0 with a DH)."""
    back = dict((k, p) for p, k in left_column(dh))
    first = 1 if dh else 0
    return tuple(None if k < first else back.get(k, 4) for k in range(n))


@dataclass
class Layout:
    n: int
    dh: bool = True
    fields: dict = field(default_factory=dict, repr=False)
    size: int = 0

    def __post_init__(self):
        check_size(self.n)
        n = self.n
        at = 0

        def put(name, length, align=1):
            nonlocal at
            at += -at % align
            self.fields[name] = (at, length)
            setattr(self, name, at)
            at += length
        for i, name in enumerate(('SEL_ON', 'VALID', 'MODE', 'STEP', 'NCHG', 'BD', 'TEAM', 'NBEN')):
            put(name, 1)
        put('CHG', 9)
        put('SRC', 9 + n)
        put('OUT', 2 * n)
        put('NOUT', n)
        put('ON_ROSTER', 1)
        put('CARD', 4, 4)
        put('FAKE', 2 * 9 * ENTRY, 16)
        put('SCR', 9 * ENTRY, 16)
        put('REC', 2 * n * REC_STRIDE, 16)
        put('SCRATCH', (9 + n) * REC_STRIDE, 16)
        put('BUF', 0x100, 16)
        put('VT', 2 * 0x10, 16)
        put('MENU_ON', 4 * MENU_WORDS, 4)
        put('MENU_OFF', 4 * MENU_WORDS, 4)
        put('BW', 4 * 2 * n, 4)
        put('DHSEL', 4, 4)
        put('DHFOR', 2)
        put('DHIN', 2)
        put('DHDX', 4, 4)
        put('BASETXT', 3 * 8, 4)
        put('BASEDX', 4, 4)
        put('SLOT10W', 8, 4)
        put('SLOT10DX', 4, 4)
        put('NUMDX', 4, 4)
        put('CLS', self.index_end)                       # cursor index -> (team << 4) | kind, 0xFF other
        put('BMII', 4 * 2 * n, 4)
        put('MIIH', 8 * (9 + n), 4)
        self.size = at + (-at % 32)

    # -- derived constants -------------------------------------------------------------------------------------
    @property
    def slot10(self) -> int:
        """Cursor index of team 0's 10th order slot (team 1: + 1)."""
        return PRE_BENCH + 2 * self.n

    @property
    def index_end(self) -> int:
        """One past the last cursor index the positions screen uses."""
        return self.slot10 + 2

    @property
    def slot10_widget(self) -> int:
        return 9 + self.n

    @property
    def column_back(self) -> tuple:
        return column_back(self.n, self.dh)

    @property
    def left_column(self) -> tuple:
        return left_column(self.dh)

    @property
    def col0(self) -> int:
        """The bench column's first slot: 1 with a DH (slot 0 sits in the DH cell), 0 without."""
        return 1 if self.dh else 0

    @property
    def widget_end(self) -> int:
        """One past the roster panels' last widget we add: the bench slots, then the 10th order slot (DH only)."""
        return 9 + self.n + (1 if self.dh else 0)

    @property
    def fake_stride(self) -> int:
        return 9 * ENTRY

    def fake(self, team: int, k: int) -> int:
        return self.FAKE + team * self.fake_stride + k * ENTRY

    def rec(self, team: int, k: int) -> int:
        return self.REC + (team * self.n + k) * REC_STRIDE

    def dhsel(self) -> int:
        return DH_PITCHER if self.dh else DH_OFF

    def classify(self, x: int) -> tuple[int, int]:
        """(team, kind) of a positions-screen cursor index: kind 0 order slot, 1 field, 3 bench, 4 the 10th order
        slot (DH only); (-1, -1) anything else (the grid, buttons)."""
        n = self.n
        ranges = [(4, 0xD, 0, 0), (0xD, 0x16, 1, 0), (0x16, 0x1F, 0, 1), (0x1F, 0x28, 1, 1),
                  (PRE_BENCH, PRE_BENCH + n, 0, 3), (PRE_BENCH + n, PRE_BENCH + 2 * n, 1, 3)]
        if self.dh:
            ranges += [(self.slot10, self.slot10 + 1, 0, 4), (self.slot10 + 1, self.slot10 + 2, 1, 4)]
        for lo, hi, team, kind in ranges:
            if lo <= x < hi:
                return team, kind
        return -1, -1

    def classify_table(self) -> bytes:
        out = bytearray()
        for x in range(self.index_end):
            team, kind = self.classify(x)
            out.append(0xFF if kind < 0 else (team << 4) | kind)
        return bytes(out)

    def overlaps(self) -> list[str]:
        """Field pairs that share a byte (none, by construction; the test keeps it so)."""
        spans = sorted((at, at + length, name) for name, (at, length) in self.fields.items())
        return [f'{a[2]} / {b[2]}' for a, b in zip(spans, spans[1:]) if a[1] > b[0]]


def initial_data(lay: Layout, menu_stock: tuple, msg: int, sub_code: int, vt_stock: dict, draw: dict) -> bytes:
    """The data block's bytes: the two batting menus (``menu_stock``: the game's 10 words, ``msg`` the message
    index of "Substitute", ``sub_code`` its menu code), the empty pick entries, the empty records and scratch list,
    DHSEL from the DH switch, the label offsets, "1B".."3B", and the two vtable copies (``vt_stock``: {'base': 4
    words, 'kao': 4 words} from the DOL; ``draw``: {'base': address, 'kao': address} of our draw entries)."""
    blob = bytearray(lay.size)
    on = menu_stock[:2] + (sub_code, msg) + menu_stock[2:8]
    struct.pack_into(f'>{MENU_WORDS}i', blob, lay.MENU_ON, *on)
    struct.pack_into(f'>{MENU_WORDS}i', blob, lay.MENU_OFF, *menu_stock)
    for t in range(2):
        for k in range(9):
            e = lay.fake(t, k)
            struct.pack_into('>h', blob, e, -1)
            blob[e + 0xC] = 9 + k if k < lay.n else 0xFF
        for k in range(lay.n):
            struct.pack_into('>h', blob, lay.rec(t, k), -1)
    for i in range(9):
        struct.pack_into('>h', blob, lay.SCR + ENTRY * i, -1)
        blob[lay.SCR + ENTRY * i + 0xC] = 0xFF
    struct.pack_into('>hhbb', blob, lay.DHSEL, lay.dhsel(), lay.dhsel(), -1, -1)
    struct.pack_into('>f', blob, lay.DHDX, DH_LABEL_DX)
    for i in range(3):                                   # fullwidth "1".."3" + "B", terminator
        struct.pack_into('>3H', blob, lay.BASETXT + 8 * i, 0xFF11 + i, 0xFF22, 0)
    struct.pack_into('>f', blob, lay.BASEDX, BASE_LABEL_DX)
    struct.pack_into('>f', blob, lay.SLOT10DX, SLOT10_LABEL_DX)
    for i, kind in enumerate(('base', 'kao')):
        words = vt_stock[kind]
        struct.pack_into('>4I', blob, lay.VT + 0x10 * i, words[0], 0, draw[kind], words[3])
    blob[lay.CLS:lay.CLS + lay.index_end] = lay.classify_table()
    struct.pack_into(f'>{2 * lay.n}i', blob, lay.BMII, *[-1] * (2 * lay.n))
    for i in range(9 + lay.n):
        struct.pack_into('>Ii', blob, lay.MIIH + 8 * i, 0x01000000, -1)
    return bytes(blob)
