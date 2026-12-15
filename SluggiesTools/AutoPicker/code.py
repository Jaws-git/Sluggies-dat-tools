"""The auto team picker's resident hooks: one code blob (the parameter block, then eight stubs) for the DOL
hammerspace text section, and the sites that branch into it. US ``main.dol``.

Each stub acts only while the block is armed (``block.GO``) and its task sits in the idle state named below, where
it writes what the task's own "decided" path writes; an open popup or a running transition only delays it.
Otherwise it replays the stock instruction and returns, so the menus behave as stock. No stub reads the pad or a
fixed heap address: the match settings are ``*(r13-0xB00)``, the tasks come in ``r3``.

  mode       ``CMainSelModeTask`` Update, state +0x1C = 4: result +0x20 = 1 (Exhibition), state 7. Unarmed on
             the main menu: a CPU vs CPU pick that was given up is forgotten (``CPU_PENDING`` = 0).
  stadium    ``CMainSelStadiumTask`` Update, state +0x21 = 1: settings +5 stadium, +6 / +7 night, result +0x24 =
             1, state 2.
  explain    ``CMainSelSetumeiTask`` Update, state +0x19 = 2: result +0x1C = 1, state 3.
  captains   ``CExhiMainTask`` Update, state +0x18 = 5 (one frame, before captain select is created): settings
             +8..+0xC rules, +0x10 level, +0x14..+0x1B captains / leads / controllers, state 7 (captain select
             skipped); ``CPU_PENDING`` = the block's CPU flag. Unarmed (captain select opened by hand):
             ``CPU_PENDING`` = 0.
  roster     roster screen update, state +0x231 = 2: slots 1..8 of both teams (+0x2B4 / +0x2B8: id, position
             0xFF, star 0), the bench entries and DHSEL when the block names them; then +0x234 = 1 and state
             0xE, or, with ``STOP_ROSTER``, disarmed with the screen left open. With ``MII_N`` the Miis go in
             first (below) and the finish waits ``MII_WAIT`` frames for their models.
  order      positions screen update, state +0xB8 = 5: the game has just rebuilt its default lineup, so each
             team's entries (+0xC0 / +0xC4) are put in the block's batting order by character id (whole 0x10
             entries swapped), then position +0xC and star +0xD per row; both "order confirmed" bytes = 1. A
             ``MII_ROW`` row is found by its Mii's registry id (entry +4 -> handle +4) instead.

Miis (``_miis``, what the game's Mii panel does when a page is loaded and a Mii is picked, without the panel):
a Mii list of the console's database is made (``MII_LIST_NEW``, as the panel makes it); per Mii slot the list
index whose database slot (list virtual +0x20) is the wanted one goes to ``MII_LOAD``, which takes the Mii into
the registry, starts loading its model and returns the registry id; a handle {0, id} and a control block {0, 1,
``MII_CONTROL_VT``, handle} are allocated and ``MII_SET`` puts the pair into the team slot (type id, one use).
A bench Mii (``T_MII`` entries 8..) goes into the team's bench entry (``BENCH_PTR``) the same way.
The list is released again. A Mii that is not found or not loaded: disarmed, ``MII_FAILED``, the screen stays.
             With ``STOP_ORDER`` nothing is confirmed: disarmed, ``ORDER_STOP``, the screen stays for the user.
  settings   game settings screen (the Begin Screen) update, state +0x25 = 2: disarmed. Nothing is confirmed.
  commit     the Begin Screen's commit (both sides confirmed): a status of ``BEGIN_SCREEN`` or later becomes
             ``MATCH_STARTED``; with ``CPU_PENDING``, settings +0x18..+0x1B =
             0xFF (controllers 1-4 to the CPU), flag cleared.

Registers: the three menu stubs and ``captains`` sit on their function's first instruction, ``roster`` / ``order``
/ ``settings`` on the state load right after the prologue's register save, so r0 and r4-r12, ctr and cr0 are free
and r3 is the task. ``_miis`` calls game functions: it runs in a stack frame of its own that keeps r22-r31, and
hands r3 / r12 back (lr and the volatile registers are free there: the update's prologue has saved lr). ``commit`` sits mid-function on ``lwz r3,-0xB00(r13)``: it uses r0, r3 and r4 only (all three
are loaded by the next stock instructions) and cr0 (compared again before its next use).
"""

import struct
from dataclasses import dataclass

try:
    from ..Dol.ppc import Asm, branch_target
    from . import block as B
except ImportError:
    from Dol.ppc import Asm, branch_target
    from AutoPicker import block as B


@dataclass(frozen=True)
class Site:
    site: int
    stock: int
    label: str


MODE = Site(0x803A0BF0, 0x9421FFE0, 'mode')              # stwu r1,-0x20(r1)
STADIUM = Site(0x803A41FC, 0x9421FFD0, 'stadium')        # stwu r1,-0x30(r1)
EXPLAIN = Site(0x803A30A4, 0x9421FFD0, 'explain')        # stwu r1,-0x30(r1)
CAPTAINS = Site(0x802CEC18, 0x9421FFA0, 'captains')      # stwu r1,-0x60(r1)
ROSTER = Site(0x8006F1A8, 0x88030231, 'roster')          # lbz r0,0x231(r3)
ORDER = Site(0x80080034, 0x880300B8, 'order')            # lbz r0,0xB8(r3)
SETTINGS = Site(0x80086710, 0x88030025, 'settings')      # lbz r0,0x25(r3)
COMMIT = Site(0x80086F00, 0x806DF500, 'commit')          # lwz r3,-0xB00(r13)
SITES = (MODE, STADIUM, EXPLAIN, CAPTAINS, ROSTER, ORDER, SETTINGS, COMMIT)   # MODE first: ``block_address``

SETUP = -0xB00                           # r13: the match settings
ORDER_CONFIRMED = (-0x1EA4, -0x1EA3)     # r13: one byte per team
ENTRY = 0x10                             # a pick entry: s16 id, +0xC position, +0xD star
MODE_STATE, MODE_IDLE, MODE_RESULT, MODE_DECIDED, EXHIBITION = 0x1C, 4, 0x20, 7, 1
STADIUM_STATE, STADIUM_IDLE, STADIUM_RESULT, STADIUM_DECIDED = 0x21, 1, 0x24, 2
EXPLAIN_STATE, EXPLAIN_IDLE, EXPLAIN_RESULT, EXPLAIN_DECIDED = 0x19, 2, 0x1C, 3
EXHI_STATE, EXHI_CAPTAINS, EXHI_ROSTER = 0x18, 5, 7
ROSTER_STATE, ROSTER_PICKING, ROSTER_DONE, ROSTER_FINISH, ROSTER_TEAMS = 0x231, 2, 0x234, 0x0E, 0x2B4
ORDER_STATE, ORDER_IDLE, ORDER_TEAMS = 0xB8, 5, 0xC0
SETTINGS_STATE, SETTINGS_IDLE = 0x25, 2

MII_MANAGER = 0x803A6440                 # () -> the Mii manager
MII_LIST_NEW = 0x803A6608                # (out pair, manager, source 0 = the console's database, 1)
MII_LIST_READY, MII_LIST_COUNT = 0x803A911C, 0x803A914C      # (list)
MII_LIST_SLOT = 0x20                     # list virtual: (list, index) -> database slot
MII_LOAD = 0x803A5FB4                    # (list pair, index) -> registry id, -1 = not loaded
SOUND_PLAY, SOUND_PLAYER, SOUND_REFUSED = 0x804A7BE8, -0x178, 0x51     # (*(r13-0x178), id, 0, 1), as the menus call it
MII_SET = 0x8006367C                     # (team slot, reference pair)
MII_CONTROL_VT = 0x8063B720              # a Mii reference's control block: its deleter frees the registry id
NEW = 0x805211E0                         # (size) -> memory
MII_FRAME, MII_LIST, MII_PAIR, MII_SAVED = 0x50, 0x08, 0x10, 0x18


def _back(a: Asm, s: Site) -> None:
    a.label(s.label + '_back').word(s.stock).b(s.site + 4)


def _gate(a: Asm, s: Site, state: int, idle: int) -> None:
    """r12 = the block; go on when it is armed and the task r3 is idle, else back."""
    back = s.label + '_back'
    a.label(s.label).load_addr(12, a.base)
    a.lhz(11, B.ARMED, 12).cmplwi(11, B.GO).bne(back)
    a.lbz(11, state, 3).cmpwi(11, idle).bne(back)


def _team(a: Asm, field: int) -> None:
    """r8 = the block's ``field`` of team r10."""
    a.mulli(8, 10, B.TEAM_SIZE).add(8, 8, 12).addi(8, 8, B.TEAMS + field)


def _release(a: Asm, control: int, done: str) -> None:
    """Give up one use of the shared pointer whose control block is r``control`` (a kept register)."""
    a.lwz(5, 0, control).addi(5, 5, -1).stw(5, 0, control).cmpwi(5, 0).bne(done)
    a.lwz(12, 8, control).lwz(12, 0xC, 12).mr(3, control).mtctr(12).bctrl()
    a.lwz(5, 4, control).addi(5, 5, -1).stw(5, 4, control).cmpwi(5, 0).bne(done)
    a.lwz(12, 8, control).lwz(12, 0x10, 12).mr(3, control).mtctr(12).bctrl()


def _miis(a: Asm) -> None:
    """The block's Miis into their team slots (module docstring). In: r3 the roster task, r12 the block. Out:
    both again, r7 = 0 when every Mii is in its slot. r31 task, r30 block, r29 team, r28 slot, r27 list, r26
    wanted database slot / control block, r25 list index, r24 list length, r23 registry id / handle, r22 failed."""
    a.stwu(1, -MII_FRAME, 1).stmw(22, MII_SAVED, 1)
    a.mr(31, 3).mr(30, 12).li(22, 0)
    a.li(0, 0).stw(0, MII_LIST, 1).stw(0, MII_LIST + 4, 1)
    a.bl(MII_MANAGER)
    a.mr(4, 3).addi(3, 1, MII_LIST).li(5, 0).li(6, 1).bl(MII_LIST_NEW)
    a.lwz(27, MII_LIST, 1).cmpwi(27, 0).beq('mii_failed')
    a.mr(3, 27).bl(MII_LIST_READY).cmpwi(3, 0).beq('mii_failed')
    a.bl(MII_MANAGER).lwz(3, 0, 3).lwz(0, 0xC, 3).cmpwi(0, 0).bne('mii_failed')     # the panel's own check
    a.mr(3, 27).bl(MII_LIST_COUNT).clrlwi(24, 3, 16)
    a.li(29, 0)
    a.label('mii_team').li(28, 0)
    a.label('mii_slot')
    a.mulli(8, 29, B.TEAM_SIZE).add(8, 8, 30).add(8, 8, 28)
    a.lbz(26, B.TEAMS + B.T_MII, 8).cmpwi(26, B.NO_MII).beq('mii_next')
    a.li(25, 0)
    a.label('mii_find').cmpw(25, 24).bge('mii_miss')
    a.lwz(12, 0, 27).lwz(12, MII_LIST_SLOT, 12).mr(3, 27).mr(4, 25).mtctr(12).bctrl()
    a.clrlwi(3, 3, 16).cmpw(3, 26).beq('mii_found')
    a.addi(25, 25, 1).b('mii_find')
    a.label('mii_found')
    a.addi(3, 1, MII_LIST).mr(4, 25).bl(MII_LOAD).cmpwi(3, -1).beq('mii_miss')
    a.mr(23, 3)
    a.cmpwi(28, B.ROSTER_SLOTS).bge('mii_new')                       # a bench Mii: the order hook never looks
    a.mulli(8, 29, B.TEAM_SIZE).add(8, 8, 30).slwi(7, 28, 1).add(8, 8, 7).sth(23, B.TEAMS + B.T_MII_ID, 8)
    a.label('mii_new')
    a.li(3, 8).bl(NEW).cmpwi(3, 0).beq('mii_miss')
    a.li(0, 0).stw(0, 0, 3).stw(23, 4, 3).mr(23, 3).stw(3, MII_PAIR, 1)
    a.li(3, 0x10).bl(NEW).cmpwi(3, 0).beq('mii_miss')
    a.li(0, 0).stw(0, 0, 3).li(0, 1).stw(0, 4, 3)
    a.load_addr(5, MII_CONTROL_VT).stw(5, 8, 3).stw(23, 0xC, 3).stw(3, MII_PAIR + 4, 1)
    a.cmpwi(28, B.ROSTER_SLOTS).bge('mii_bench')
    a.slwi(7, 29, 2).add(7, 7, 31).lwz(3, ROSTER_TEAMS, 7)
    a.addi(4, 28, 1).slwi(4, 4, 4).add(3, 3, 4)                      # r3 = the team slot
    a.li(0, 0xFF).stb(0, 0xC, 3).li(0, 0).stb(0, 0xD, 3).b('mii_set')
    a.label('mii_bench')                                             # r3 = the bench entry (its star is written)
    a.slwi(7, 29, 2).add(7, 7, 30).lwz(3, B.BENCH_PTR, 7)
    a.addi(4, 28, -B.ROSTER_SLOTS).slwi(4, 4, 4).add(3, 3, 4)
    a.label('mii_set')
    a.addi(4, 1, MII_PAIR).bl(MII_SET)
    a.b('mii_next')
    a.label('mii_miss').li(22, 1)
    a.label('mii_next')
    a.addi(28, 28, 1).cmpwi(28, B.MII_ENTRIES).blt('mii_slot')
    a.addi(29, 29, 1).cmpwi(29, 2).blt('mii_team')
    a.b('mii_release')
    a.label('mii_failed').li(22, 1)
    a.label('mii_release')
    a.lwz(26, MII_LIST + 4, 1).cmpwi(26, 0).beq('mii_done')
    _release(a, 26, 'mii_done')
    a.label('mii_done')
    a.mr(3, 31).mr(12, 30).mr(7, 22)
    a.lmw(22, MII_SAVED, 1).addi(1, 1, MII_FRAME)


def code(base: int) -> Asm:
    """The blob for load address ``base``: the empty block, then the stubs (labels = ``Site.label``)."""
    a = Asm(base)
    a.words(struct.unpack(f'>{B.SIZE // 4}I', B.empty()))

    # -- main menu: mode list ------------------------------------------------------------------------------------
    a.label('mode').load_addr(12, base)
    a.lhz(11, B.ARMED, 12).cmplwi(11, B.GO).beq('mode_go')
    a.li(11, 0).stb(11, B.CPU_PENDING, 12)
    a.lbz(0, B.BEEP, 12).cmpwi(0, 0).beq('mode_back')                # a refused start: the menu's own sound
    a.stb(11, B.BEEP, 12)
    a.stwu(1, -0x10, 1).mflr(0).stw(0, 0x14, 1).stw(3, 8, 1)
    a.lwz(3, SOUND_PLAYER, 13).li(4, SOUND_REFUSED).li(5, 0).li(6, 1).bl(SOUND_PLAY)
    a.lwz(3, 8, 1).lwz(0, 0x14, 1).mtlr(0).addi(1, 1, 0x10).b('mode_back')
    a.label('mode_go')
    a.lbz(11, MODE_STATE, 3).cmpwi(11, MODE_IDLE).bne('mode_back')
    a.li(11, EXHIBITION).stw(11, MODE_RESULT, 3)
    a.li(11, MODE_DECIDED).stb(11, MODE_STATE, 3)
    a.li(11, B.MODE_DONE).stb(11, B.STATUS, 12)
    _back(a, MODE)

    # -- main menu: stadium select -------------------------------------------------------------------------------
    _gate(a, STADIUM, STADIUM_STATE, STADIUM_IDLE)
    a.lwz(11, SETUP, 13)
    a.lbz(0, B.STADIUM, 12).stb(0, 5, 11)
    a.lbz(0, B.NIGHT, 12).stb(0, 6, 11).stb(0, 7, 11)
    a.li(0, 1).stw(0, STADIUM_RESULT, 3)
    a.li(0, STADIUM_DECIDED).stb(0, STADIUM_STATE, 3)
    a.li(0, B.STADIUM_DONE).stb(0, B.STATUS, 12)
    _back(a, STADIUM)

    # -- main menu: explanation screen ---------------------------------------------------------------------------
    _gate(a, EXPLAIN, EXPLAIN_STATE, EXPLAIN_IDLE)
    a.li(0, 1).stw(0, EXPLAIN_RESULT, 3)
    a.li(0, EXPLAIN_DECIDED).stb(0, EXPLAIN_STATE, 3)
    a.li(0, B.EXPLANATION_DONE).stb(0, B.STATUS, 12)
    _back(a, EXPLAIN)

    # -- exhibition: captain select skipped ----------------------------------------------------------------------
    a.label('captains').load_addr(12, base)
    a.lbz(11, EXHI_STATE, 3).cmpwi(11, EXHI_CAPTAINS).bne('captains_back')
    a.lhz(11, B.ARMED, 12).cmplwi(11, B.GO).beq('captains_go')
    a.li(11, 0).stb(11, B.CPU_PENDING, 12).b('captains_back')
    a.label('captains_go')
    a.lwz(11, SETUP, 13)
    a.lwz(0, B.RULES, 12).stw(0, 8, 11).lbz(0, B.RULES + 4, 12).stb(0, 0xC, 11)
    a.lwz(0, B.LEVEL, 12).stw(0, 0x10, 11)
    a.lwz(0, B.PLAYERS, 12).stw(0, 0x14, 11).lwz(0, B.PLAYERS + 4, 12).stw(0, 0x18, 11)
    a.lbz(0, B.CPU, 12).stb(0, B.CPU_PENDING, 12)
    a.li(0, EXHI_ROSTER).stb(0, EXHI_STATE, 3)
    a.li(0, B.CAPTAINS_DONE).stb(0, B.STATUS, 12)
    _back(a, CAPTAINS)

    # -- roster screen -------------------------------------------------------------------------------------------
    _gate(a, ROSTER, ROSTER_STATE, ROSTER_PICKING)
    a.lbz(7, B.MII_PHASE, 12).cmpwi(7, 0).bne('roster_wait')
    a.li(10, 0)
    a.label('roster_team')
    a.slwi(9, 10, 2).add(9, 9, 3).lwz(9, ROSTER_TEAMS, 9)            # r9 = the team's 9 entries
    _team(a, B.T_ROSTER)
    a.li(7, B.ROSTER_SLOTS).mtctr(7)
    a.label('roster_slot')
    a.addi(9, 9, ENTRY)
    a.lha(7, 0, 8).addi(8, 8, 2)
    a.cmpwi(7, B.EMPTY).beq('roster_next')                           # a Mii slot: left to the user
    a.sth(7, 0, 9).li(7, 0xFF).stb(7, 0xC, 9).li(7, 0).stb(7, 0xD, 9)
    a.label('roster_next').bdnz('roster_slot')
    a.lbz(7, B.BENCH_N, 12).cmpwi(7, 0).beq('roster_no_bench')
    a.mtctr(7)
    a.slwi(9, 10, 2).add(9, 9, 12).lwz(9, B.BENCH_PTR, 9)            # r9 = the team's bench entries
    _team(a, B.T_BENCH)
    a.label('roster_bench')
    a.lha(7, 0, 8).sth(7, 0, 9).lbz(7, 2, 8).stb(7, 0xD, 9)
    a.addi(8, 8, 4).addi(9, 9, ENTRY).bdnz('roster_bench')
    a.label('roster_no_bench')
    a.addi(10, 10, 1).cmpwi(10, 2).blt('roster_team')
    a.lwz(9, B.DHSEL_PTR, 12).cmpwi(9, 0).beq('roster_no_dh')
    a.lwz(7, B.DHSEL, 12).stw(7, 0, 9)
    a.label('roster_no_dh')
    a.lbz(7, B.MII_N, 12).cmpwi(7, 0).beq('roster_end')
    _miis(a)
    a.cmpwi(7, 0).beq('roster_miis')
    a.li(7, 0).sth(7, B.ARMED, 12)
    a.li(7, B.MII_FAILED).stb(7, B.STATUS, 12).b('roster_back')
    a.label('roster_miis')
    a.lhz(7, B.MII_WAIT, 12).sth(7, B.COUNTER, 12)
    a.li(7, 1).stb(7, B.MII_PHASE, 12).b('roster_back')
    a.label('roster_wait')
    a.lhz(7, B.COUNTER, 12).cmpwi(7, 0).beq('roster_end')
    a.addi(7, 7, -1).sth(7, B.COUNTER, 12).b('roster_back')
    a.label('roster_end')
    a.lbz(7, B.STOP_ROSTER, 12).cmpwi(7, 0).beq('roster_finish')
    a.li(7, 0).sth(7, B.ARMED, 12)
    a.li(7, B.ROSTER_STOP).stb(7, B.STATUS, 12).b('roster_back')
    a.label('roster_finish')
    a.li(7, 1).stw(7, ROSTER_DONE, 3)
    a.li(7, ROSTER_FINISH).stb(7, ROSTER_STATE, 3)
    a.li(7, B.ROSTER_DONE).stb(7, B.STATUS, 12)
    _back(a, ROSTER)

    # -- positions screen ----------------------------------------------------------------------------------------
    _gate(a, ORDER, ORDER_STATE, ORDER_IDLE)
    a.li(10, 0)
    a.label('order_team')
    a.slwi(9, 10, 2).add(9, 9, 3).lwz(9, ORDER_TEAMS, 9)             # r9 = the entry of the row being filled
    _team(a, B.T_LINEUP)                                             # r8 = that row in the block
    a.li(7, 0)
    a.label('order_row')
    a.lha(6, 0, 8)                                                   # the character wanted in this row
    a.mr(5, 9).li(4, B.LINEUP_ROWS).subf(4, 7, 4).mtctr(4)           # search this row and the ones below
    a.cmpwi(6, B.MII_ROW).bge('order_mii')
    a.label('order_find')
    a.lha(0, 0, 5).cmpw(0, 6).beq('order_found')
    a.addi(5, 5, ENTRY).bdnz('order_find')
    a.b('order_next')                                                # not on the team: the row stays
    a.label('order_mii')                                             # a Mii: by the registry id of its slot
    a.addi(6, 6, -B.MII_ROW).slwi(6, 6, 1)
    a.mulli(4, 10, B.TEAM_SIZE).add(4, 4, 12).add(4, 4, 6).lha(6, B.TEAMS + B.T_MII_ID, 4)
    a.label('order_mii_find')
    a.lwz(4, 4, 5).cmpwi(4, 0).beq('order_mii_no')
    a.lwz(0, 4, 4).cmpw(0, 6).beq('order_found')
    a.label('order_mii_no')
    a.addi(5, 5, ENTRY).bdnz('order_mii_find')
    a.b('order_next')
    a.label('order_found')
    a.cmpw(5, 9).beq('order_placed')
    for k in range(0, ENTRY, 4):
        a.lwz(0, k, 5).lwz(4, k, 9).stw(0, k, 9).stw(4, k, 5)
    a.label('order_placed')
    a.lbz(0, 2, 8).stb(0, 0xC, 9).lbz(0, 3, 8).stb(0, 0xD, 9)
    a.label('order_next')
    a.addi(9, 9, ENTRY).addi(8, 8, 4).addi(7, 7, 1).cmpwi(7, B.LINEUP_ROWS).blt('order_row')
    a.addi(10, 10, 1).cmpwi(10, 2).blt('order_team')
    a.lbz(0, B.STOP_ORDER, 12).cmpwi(0, 0).beq('order_confirm')
    a.li(0, 0).sth(0, B.ARMED, 12)                                   # stop here: the user confirms both sides
    a.li(0, B.ORDER_STOP).stb(0, B.STATUS, 12).b('order_back')
    a.label('order_confirm')
    a.li(0, 1).stb(0, ORDER_CONFIRMED[0], 13).stb(0, ORDER_CONFIRMED[1], 13)
    a.li(0, B.ORDER_DONE).stb(0, B.STATUS, 12)
    _back(a, ORDER)

    # -- game settings screen (the Begin Screen): stop here ------------------------------------------------------
    _gate(a, SETTINGS, SETTINGS_STATE, SETTINGS_IDLE)
    a.li(11, 0).sth(11, B.ARMED, 12)
    a.li(11, B.BEGIN_SCREEN).stb(11, B.STATUS, 12)
    _back(a, SETTINGS)

    # -- "Begin" confirmed ---------------------------------------------------------------------------------------
    a.label('commit').load_addr(4, base)
    a.lbz(0, B.STATUS, 4).cmpwi(0, B.BEGIN_SCREEN).blt('commit_cpu')     # a pick ended before this "Begin":
    a.li(0, B.MATCH_STARTED).stb(0, B.STATUS, 4)                          # its match is played (the queue)
    a.label('commit_cpu')
    a.lbz(0, B.CPU_PENDING, 4).cmpwi(0, 0).beq('commit_back')
    a.li(0, 0).stb(0, B.CPU_PENDING, 4)
    a.lwz(3, SETUP, 13).li(0, -1).stw(0, 0x18, 3)
    _back(a, COMMIT)
    return a


def block_address(u32) -> int | None:
    """The block's address in a game whose words ``u32(address)`` reads (a DOL image, or Dolphin's RAM): in front
    of the stub the first site branches to. None when that site is not hooked; the caller checks ``block.MAGIC``."""
    target = branch_target(u32(MODE.site), MODE.site)
    return None if target is None else target - B.SIZE
