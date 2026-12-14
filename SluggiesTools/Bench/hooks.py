"""The bench's hook sites in the US ``main.dol``: what each site holds in the stock game and what the bench puts
there. Every address was checked against the clean game (2026-11-29/30).

Four kinds of site:

* ``Hook``: the stock instruction is replaced by ``b <label>``; the stub replays the instruction and comes back.
* ``BlSite``: a ``bl`` to a game function becomes ``bl <label>``; the stub wraps the call.
* ``Word``: a plain word written in place (bounds raised by N, a ``bge`` with a new target).
* ``Pointer``: a data word (a jump-table entry, a vtable slot) that gets a label's address.

``relies``: bytes the code reads or rewrites that must be stock (the position -> frame table, the batting pause
menu, the vtables it copies).

Letters as in the Slugout patcher (``S`` roster screen, ``P`` positions screen, ``M`` match, ``H`` designated
hitter); the reference ``_docs/_docs_bench/Bench.md`` lists what each one does.
"""

from dataclasses import dataclass

try:
    from ..Dol.ppc import one
except ImportError:
    from Dol.ppc import one


@dataclass(frozen=True)
class Hook:
    site: int
    stock: int
    label: str


@dataclass(frozen=True)
class BlSite:
    site: int
    target: int          # the game function the stock ``bl`` calls
    label: str

    @property
    def stock(self) -> int:
        return one(self.site, lambda a: a.bl(self.target))


@dataclass(frozen=True)
class Word:
    site: int
    stock: int
    new: int


@dataclass(frozen=True)
class Pointer:
    site: int
    stock: int
    label: str


# -- game functions and data the code calls or reads -------------------------------------------------------------
MEMCPY, NEW, HEAP = 0x8000626C, 0x80521224, 0x803A57C4
SET_ENTRY = 0x8006345C             # (entry, id): writes a pick entry's id, releases its Mii reference
SET_MII = 0x8006367C               # (entry, reference pair): the entry takes that Mii (type id, a use more)
MII_IDS = 0xA44                    # *(r13-0x2C8) + team*0x24 + slot*4 + this: the slot's Mii registry id, -1 none
RANDOM = 0x80478BB4                # (0, n - 1) -> a random number
POOL = 0x800721A0                  # (screen, buffer, 0, team) -> the count of characters still free
TARGET, RANDOM_FILL = 0x8007372C, 0x800722EC
WIDGET_INIT, WIDGET_ADD = 0x8008E81C, 0x8051E688
RECORD = 0x8046DD60                # (master table, record, id, star): builds a roster record
CAPTAIN = 0x802D9910               # (settings, team) -> the captain's id
GAME = 0x801319BC                  # -> the game object
LINEUP_POS = 0x8015A96C
MAX_STAMINA = 0x8015C914
GROUP = 0x801519F0
FREE_A, FREE_B = 0x8014B8EC, 0x8014B588
FIELDER_MODEL, FIELDER_ANIM, PITCHER_GEAR, CATCHER_GEAR = 0x8014B3D8, 0x8014B83C, 0x8014B934, 0x8014B9C4
RUNNER_MODEL, BATTER_ANIM, RUNNER_ANIM = 0x80154774, 0x80154AE4, 0x80154A64
RUNNER_INIT = 0x80175630
BACKDROPS, BACKDROP_LOAD, BACKDROP_READY = 0x802C3C24, 0x802C3DC0, 0x802C3DC8
LOADING_A, LOADING_B = 0x80381CA4, 0x80381E84
RUNNERS = 0x807098C8               # 4 pointers: the batter and the runners on 1B..3B
SWAP_FN, APPLY_FN, VPAD_FN, HPAD_FN = 0x8031F9BC, 0x803207C0, 0x8031FD38, 0x8031FEC8
HIT = 0x8008E478                   # (widget, f1 x, f2 y) -> hit
SOUND, SOUND_CANCEL = 0x804B2714, 0x50
PRE_ENTRY = 0x80082684             # the positions screen's (screen, index, &team, &slot) -> entry found
PRE_HELD_ICON, PRE_CHANGED = 0x8006BF84, 0x802C946C
PRE_UP, PRE_DOWN, PRE_SIDE = 0x80082EBC, 0x800833A8, 0x8008388C
PANEL_HIT = 0x800663B4
TEXT = 0x8043D62C                  # draws a message
ELEMENT_DRAW = 0x8051892C          # draws a layout element
DH_TEXT_ELEMENT = 0x0E
STATE_RETURN = 0x80134EEC
DEFENSE_CASE, NOOP_CASE = 0x80134748, 0x80134990
SUB_CODE = 11                      # the pause menu code of "Substitute" (jump table entry 11, a no-op in stock)
S3_LT, S3_NE, S3_STORED = 0x80073E34, 0x80073EA4, 0x80073F64
S3M_LT, S3M_NE, S3M_STORED = 0x80074178, 0x8007428C, 0x800743D8     # the same three in the Mii panel's pick
MII_PICK_PAIR = 0x24               # that pick's stack frame: the picked Mii's reference pair
S11_SKIP = 0x8006FD38
P4_TO = 0x800806B8
CHALLENGE_INIT = 0x801893E4

# -- stock data the code rests on -----------------------------------------------------------------------------------
FRAME_TABLE = 0x8063CAF0
FRAME_TABLE_STOCK = bytes((4, 3, 0, 1, 2, 5, 6, 7, 8)) + bytes(7)       # then a pointer: 7 spare bytes
BATTING_MENU = 0x806D2D38
MENU_STOCK = (0, 0x5E, 8, 0x5F, 9, 0x60, 4, 0x61, -1, 0)
JUMP_TABLE = 0x80643D44
VT_KITEI, VT_BASE, VT_KAO = 0x8063A3B0, 0x8063A348, 0x8063A278
DRAW_BASE, DRAW_KAO = 0x80064234, 0x800643F0
VT_BASE_STOCK = (0x8078E270, 0, DRAW_BASE, 0x800664F8)
VT_KAO_STOCK = (0x8078E260, 0, DRAW_KAO, 0x800665B0)

# -- the sites ------------------------------------------------------------------------------------------------------
S1 = Hook(0x802C91E0, 0x9421FFD0, 's1')
S2 = BlSite(0x80073E08, TARGET, 's2')
S3 = Hook(0x80073E30, 0x40840074, 's3')
S2_MII = BlSite(0x8007414C, TARGET, 's2')        # the Mii panel's pick (2026-12-14): the same target call
S3_MII = Hook(0x80074174, 0x40840118, 's3_mii')
S4 = Hook(0x80071ABC, 0x9421FFD0, 's4')
S5 = (BlSite(0x8006F5D0, RANDOM_FILL, 's5_reroll'), BlSite(0x8006FC24, RANDOM_FILL, 's5_reroll'))
S5_KEEP = (0x8006FA58, 0x8006FB44)      # the OK button's Random Fill: left alone
S6 = Hook(0x80070344, 0x38600001, 's6')  # retired 2026-11-30: no automatic CPU bench fill (RETIRED)
S7 = Hook(0x80066124, 0x81CD00D8, 's7')
S8 = Hook(0x802C9458, 0xBA810010, 's8')
S9 = Hook(0x8046DDF0, 0x9421FFE0, 's9')
S10 = Pointer(0x8064AB88, CHALLENGE_INIT, 's10')
S11 = Hook(0x8006F560, 0x801902D8, 's11')
ROSTER_UPDATE = Hook(0x8006F184, 0x9421FFA0, 'r_on')
POSITIONS_UPDATE = Hook(0x80080010, 0x9421FFA0, 'r_off')
P2 = Hook(0x8008042C, 0x7EA32214, 'p2')
P3 = Hook(0x80082428, 0x2C050003, 'p3')
P4 = Word(0x80080544, 0x40800190, one(0x80080544, lambda a: a.bge(P4_TO)))
P5 = Hook(0x800828B4, 0x9421FFB0, 'p5')
P6 = (BlSite(0x80080908, PRE_UP, 'p6_up'), BlSite(0x80080968, PRE_DOWN, 'p6_down'),
      BlSite(0x800809CC, PRE_SIDE, 'p6_side'), BlSite(0x80080A30, PRE_SIDE, 'p6_side'))
P7 = Hook(0x80081698, 0x38800000, 'p7')
P8 = (Hook(DRAW_BASE, 0x9421FFE0, 'p8_base'), Hook(DRAW_KAO, 0x9421FFC0, 'p8_kao'))
P9 = BlSite(0x800803CC, PANEL_HIT, 'p9')
CARD = BlSite(0x8007E81C, PRE_ENTRY, 'card')
CARD_READ = Hook(0x8007E844, 0x808400C0, 'card_read')
M1_COUNT = Hook(0x80386904, 0x881E000F, 'm1_count')
M1_ID = Hook(0x803868A0, 0x7C0402AE, 'm1_id')
M2 = Hook(0x801346D0, 0x80010030, 'm2')
M3 = (Pointer(JUMP_TABLE + 10 * 4, DEFENSE_CASE, 'm3_def'), Pointer(JUMP_TABLE + SUB_CODE * 4, NOOP_CASE, 'm3_sub'))
M4 = Hook(0x803176D4, 0x8863002B, 'm4')
M5 = Hook(0x8032029C, 0x83ADF860, 'm5')
M6 = Hook(0x80089F44, 0x2C120009, 'm6')
CELL_DRAWS = (Hook(0x80088E50, 0x9421FFD0, 'm7_0'), Hook(0x8008915C, 0x9421FF50, 'm7_1'),
              Hook(0x800892E0, 0x9421FFE0, 'm7_2'), Hook(0x800893F8, 0x9421FF40, 'm7_3'))
CELL_BASE = Hook(0x80088D3C, 0x9421FFF0, 'm7_base')
BALLOON = Hook(0x8031CE10, 0x9421FFD0, 'balloon')
BALLOON_BOUND = (0x8031CEC0, 0x2C83000A)
BOUNDS = ((0x8031E5B4, 0x2C1E000B), (0x8031E600, 0x2C03000B), (0x8031E70C, 0x2C00000A),
          (0x8031E8C0, 0x2C03000A), (0x8031E8EC, 0x2C04000A), (0x8031E924, 0x2C04000A))
M8 = (BlSite(0x8031E800, VPAD_FN, 'm8_v'), BlSite(0x8031E818, VPAD_FN, 'm8_v'),
      BlSite(0x8031E830, HPAD_FN, 'm8_h'), BlSite(0x8031E848, HPAD_FN, 'm8_h'))
M9 = BlSite(0x8031E718, SWAP_FN, 'm9')
M10 = Hook(0x8031EAD8, 0x381B0090, 'm10')
M11 = BlSite(0x80320B30, APPLY_FN, 'm11')
M12 = Hook(0x80134E60, 0x4801CB91, 'm12')
H1 = Hook(0x80137598, 0x80630044, 'h1')
H2 = Hook(0x801372D8, 0x7C7A1B78, 'h2')
H3 = Hook(0x80152DE8, 0x88030003, 'h3')

DETECT_SITE = S1                   # the site whose branch says the bench is on
# Sites older builds hooked and this one leaves stock: ``section.unhook`` still writes their stock word back
# when one branches into the bench section (a game patched before the site was retired).
RETIRED = (S6,)


def sites(n: int) -> list:
    """Every site for a bench of ``n`` slots, in patch order."""
    out = [S1, S2, S3, S2_MII, S3_MII, S4, *S5, S7, S8, S9, S10, S11, ROSTER_UPDATE, POSITIONS_UPDATE,
           P2, P3, P4, P5, *P6, P7, *P8, P9, CARD, CARD_READ,
           M1_COUNT, M1_ID, M2, *M3, M4, M5, M6, *CELL_DRAWS, CELL_BASE, BALLOON,
           Word(BALLOON_BOUND[0], BALLOON_BOUND[1], BALLOON_BOUND[1] + n)]
    out += [Word(site, stock, stock + n) for site, stock in BOUNDS]
    out += [*M8, M9, M10, M11, M12, H1, H2, H3]
    return out


def labels_needed() -> set[str]:
    return {s.label for s in sites(1) if hasattr(s, 'label')}


def site_addresses() -> list[int]:
    return [s.site for s in sites(1)]
