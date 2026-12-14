"""The bench players' hook code: one ``Asm`` for the roster screen, the positions screen, the match and the
designated hitter, built for its address behind the data block (``layout.Layout``).

A port of the Slugout 0.8 patcher's bench module with its labels kept (``s1``..``s11``, ``p2``..``p9``, ``m1_*``
..``m12``, ``h1``..``h3``, ``dh_*``, ``fill``, ``take``, ``mkw``, ``step``, ``label``, ``card*``, ``balloon``,
``cellgrey``, ``num_cell``, ``run_cell``). Reference: ``_docs/_docs_bench/Bench.md`` (what each hook does and
where). Changes from the source: the bench size and every offset come from the ``Layout``; the per-slot code is
loops, not unrolled; the positions screen's index classification reads a table in the data block
(``Layout.CLS``) instead of eight inline compares at every use; the pitcher stamina HUD and the quickboot
preset are not here.

Conventions: ``D`` is the data block's address, ``r13`` the game's small-data base. ``fake(dst, team, k)`` is
the address of a team's pick-style bench entry; ``is_cpu`` tests the sign of ``*(r13-0xB00) + 0x16 + team``.
A hook stub ends with the site's stock instruction and a branch back; a ``bl`` wrapper calls the game function
itself; the two draw entries (``draw_base`` / ``draw_kao``) sit in the vtable copies of the data block.
"""

try:
    from ..Dol.ppc import Asm
    from . import hooks as H
    from .layout import (BENCH_CELL, BENCH_FRAME, DH_FROM, DH_LEFT, DH_OFF, DH_UP, ENTRY, PRE_BENCH,
                         PRE_FIELD, RECORD, REC_STRIDE, Layout)
except ImportError:
    from Dol.ppc import Asm
    from Bench import hooks as H
    from Bench.layout import (BENCH_CELL, BENCH_FRAME, DH_FROM, DH_LEFT, DH_OFF, DH_UP, ENTRY,
                              PRE_BENCH, PRE_FIELD, RECORD, REC_STRIDE, Layout)

__all__ = ['A', 'code', 'BENCH_FRAME']

GREY = 0x3F266666               # a greyed cell's colour (f32 0.65)
DARK = 0x3E99999A               # a subbed-out player's cell (0.3)
WHITE = 0x3F800000
DH_ABOVE_NODE = 1               # the "DH" picture's node drawn above a field cell
DH_TEXT_ELEMENT = H.DH_TEXT_ELEMENT


class A(Asm):
    """``Asm`` with the frame, colour and widget-group helpers the bench code uses."""

    @staticmethod
    def frame(n: int) -> int:
        return max(0x40, (0x28 + 4 * n + 15) & ~15)

    def enter(self, n: int) -> 'A':
        """A frame saving LR and r31..r(32-n) at its top; locals at 0x08..0x27."""
        assert n <= 8
        f = self.frame(n)
        self.stwu('r1', -f, 'r1').mflr('r0').stw('r0', f + 4, 'r1')
        for i in range(n):
            self.stw(31 - i, f - 4 - 4 * i, 'r1')
        return self

    def leave(self, n: int) -> 'A':
        f = self.frame(n)
        for i in range(n):
            self.lwz(31 - i, f - 4 - 4 * i, 'r1')
        return self.lwz('r0', f + 4, 'r1').mtlr('r0').addi('r1', 'r1', f).blr()

    def grey(self, w, tmp, value: int = GREY) -> 'A':
        """Widget w's base colour (+0x94 / +0x98 / +0x9C; copied to its draw colour every frame)."""
        self.lis(tmp, value >> 16).ori(tmp, tmp, value & 0xFFFF)
        return self.stw(tmp, 0x94, w).stw(tmp, 0x98, w).stw(tmp, 0x9C, w)

    def group(self, dst, w, tmp) -> 'A':
        """dst = the widget group of widget w: *(*(*(r13+0xD8)+0x10)) + w[8] * 4."""
        self.lwz(tmp, 0xD8, 13).lwz(tmp, 0x10, tmp).lwz(tmp, 0, tmp)
        return self.lbz(dst, 8, w).slwi(dst, dst, 2).lwzx(dst, tmp, dst)


def code(base: int, D: int, lay: Layout, flags_off: int, elements: dict) -> A:
    """The whole module at ``base`` for the data block at ``D``. ``flags_off``: the roster screen object's
    per-head star flags (``grid.FLAGS`` with the 12 x 5 grid, 0x260 stock). ``elements``: the layout element ids
    of the "DH" picture, the batting-order digits and the "FO" picture (``{'dh', 'num', 'fo'}``). Returns the
    ``A`` (labels in ``.labels``)."""
    n = lay.n
    N = n
    SLOT10, SLOT10_WIDGET = lay.slot10, lay.slot10_widget
    DH_ELEMENT, NUM_ELEMENT, FO_ELEMENT = elements['dh'], elements['num'], elements['fo']
    COLUMN_BACK = lay.column_back
    DH = lay.dh                     # off: no DH cell (bench 0 heads the column), no 10th order slot, no DH labels
    COL0, COLUMN = lay.col0, lay.left_column
    a = A(base)
    L = a.label
    counter = [0]

    def uniq(s: str) -> str:
        counter[0] += 1
        return f'{s}_{counter[0]}'

    def fake(dst, team, k=None, kreg=None):
        """dst = the pick-style entry of (team register, bench slot k / register). Uses r12 (r11 when dst is r12)
        and r0 (with kreg); never r0 as a base, which addi reads as 0."""
        tmp = 'r11' if dst == 'r12' else 'r12'
        assert tmp not in (team, kreg), 'fake(): scratch register clash'
        a.mulli(dst, team, lay.fake_stride).load_addr(tmp, D + lay.FAKE).add(dst, dst, tmp)
        if kreg is not None:
            a.slwi('r0', kreg, 4).add(dst, dst, 'r0')
        elif k:
            a.addi(dst, dst, ENTRY * k)

    def is_cpu(team, tmp, not_cpu):
        a.lwz(tmp, -0xB00, 13).add(tmp, tmp, team).lbz(tmp, 0x16, tmp).extsb(tmp, tmp).cmpwi(tmp, 0).bge(not_cpu)

    def count(dst, team, tmp, tmp2):
        """dst = the number of filled bench slots of ``team`` (they fill from slot 0)."""
        top, done = uniq('cnt'), uniq('cnt_done')
        a.mulli(tmp, team, lay.fake_stride).load_addr(tmp2, D + lay.FAKE).add(tmp, tmp, tmp2).li(dst, 0)
        L(top)
        a.cmpwi(dst, N).bge(done).lha(tmp2, 0, tmp).cmpwi(tmp2, 0).blt(done)
        a.addi(dst, dst, 1).addi(tmp, tmp, ENTRY).b(top)
        L(done)

    def classify(x, team, kind, tmp):
        """team / kind of positions-screen index x (``Layout.classify``): kind 0 order slot, 1 field, 3 bench, 4
        the 10th order slot, -1 other (team -1). ``tmp``: a scratch register other than r0."""
        assert tmp != 'r0' and len({x, team, kind, tmp}) == 4
        done = uniq('cl')
        a.li(team, -1).li(kind, -1)
        a.cmplwi(x, lay.index_end).bge(done)
        a.load_addr(tmp, D + lay.CLS).lbzx(tmp, tmp, x)
        a.cmpwi(tmp, 0xFF).beq(done)
        a.srwi(team, tmp, 4).andi_(kind, tmp, 0xF)
        L(done)

    def stock(site):
        a.word(site.stock).b(site.site + 4)

    # ============================================================== roster screen (S) ==========================
    L('fill')                                      # (screen r3, team r4): random characters into the empty slots
    a.enter(5).mr('r31', 'r3').mr('r30', 'r4').load_addr('r29', D)
    a.lbz('r0', lay.SEL_ON, 'r29').cmpwi('r0', 0).beq('fill_out')
    a.li('r28', 0)
    L('fill_loop')
    a.cmpwi('r28', N).bge('fill_out')
    fake('r27', 'r30', kreg='r28')
    a.lha('r0', 0, 'r27').cmpwi('r0', 0).bge('fill_next')
    a.mr('r3', 'r31').addi('r4', 'r29', lay.BUF).li('r5', 0).mr('r6', 'r30').bl(H.POOL)
    a.cmpwi('r3', 0).ble('fill_out')
    a.cmpwi('r3', 0x80).ble('fill_pool')                 # the pool buffer holds 128 ids (our grids offer <= 60)
    a.li('r3', 0x80)
    L('fill_pool')
    a.addi('r4', 'r3', -1).li('r3', 0).bl(H.RANDOM)
    a.slwi('r3', 'r3', 1).addi('r4', 'r29', lay.BUF).lhax('r4', 'r4', 'r3')
    a.mr('r3', 'r27').bl(H.SET_ENTRY)
    a.li('r0', 0).stb('r0', 0xD, 'r27')
    L('fill_next')
    a.addi('r28', 'r28', 1).b('fill_loop')
    L('fill_out')
    a.leave(5)

    L('s1')                                        # the pick-list init: empty benches, select mode on, invalid
    a.stw('r9', -8, 'r1').stw('r10', -4, 'r1')          # below the frame the site makes next
    a.load_addr('r11', D).addi('r12', 'r11', lay.FAKE).li('r9', 2)
    L('s1_team')
    a.li('r10', 0)
    L('s1_k')
    a.li('r0', -1).sth('r0', 0, 'r12').li('r0', 0).stw('r0', 4, 'r12').stw('r0', 8, 'r12').stb('r0', 0xD, 'r12')
    a.addi('r0', 'r10', 9).cmpwi('r10', N).blt('s1_pos').li('r0', -1)
    L('s1_pos')
    a.stb('r0', 0xC, 'r12')
    a.addi('r12', 'r12', ENTRY).addi('r10', 'r10', 1).cmpwi('r10', 9).blt('s1_k')
    a.addi('r9', 'r9', -1).cmpwi('r9', 0).bne('s1_team')
    a.li('r12', lay.dhsel()).sth('r12', lay.DHSEL, 'r11').sth('r12', lay.DHSEL + 2, 'r11')
    a.li('r12', 1).stb('r12', lay.SEL_ON, 'r11').li('r12', 0).stb('r12', lay.VALID, 'r11')
    a.addi('r10', 'r11', lay.BW).li('r9', 2 * N)
    L('s1_bw')
    a.stw('r12', 0, 'r10').addi('r10', 'r10', 4).addi('r9', 'r9', -1).cmpwi('r9', 0).bne('s1_bw')
    a.lwz('r9', -8, 'r1').lwz('r10', -4, 'r1')
    stock(H.S1)

    L('first_empty')                               # (team r3) -> r3 = the first empty bench slot, -1 full
    fake('r12', 'r3')
    a.li('r3', 0)
    L('fe_loop')
    a.cmpwi('r3', N).bge('fe_none').lha('r0', 0, 'r12').cmpwi('r0', 0).blt('fe_out')
    a.addi('r3', 'r3', 1).addi('r12', 'r12', ENTRY).b('fe_loop')
    L('fe_none')
    a.li('r3', -1)
    L('fe_out')
    a.blr()

    L('s2')                                        # around the grid pick's target: a full 9 -> a bench slot
    a.enter(4).mr('r31', 'r3').mr('r30', 'r4').mr('r29', 'r5').mr('r28', 'r6')
    a.bl(H.TARGET)
    a.lwz('r0', 0, 'r29').cmpwi('r0', 0).bge('s2_out')
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('s2_out')
    a.mr('r3', 'r30').bl('first_empty').cmpwi('r3', 0).blt('s2_other')
    a.stw('r30', 0, 'r29').addi('r3', 'r3', 9).stw('r3', 0, 'r28').b('s2_out')
    L('s2_other')                                  # own bench full: the CPU team's
    a.li('r10', 1).subf('r10', 'r30', 'r10')
    is_cpu('r10', 'r9', 's2_out')
    a.mr('r3', 'r10').bl('first_empty').cmpwi('r3', 0).blt('s2_out')
    a.li('r10', 1).subf('r10', 'r30', 'r10').stw('r10', 0, 'r29').addi('r3', 'r3', 9).stw('r3', 0, 'r28')
    L('s2_out')
    a.leave(4)

    L('s3')                                        # slots 9..: the pick goes into our entry (id, star flag)
    a.blt('s3_lt', cr=1)
    a.lwz('r0', 8, 'r1').cmpwi('r0', 9 + N).bge('s3_ne')
    a.lwz('r3', 0xC, 'r1').lwz('r4', 8, 'r1').addi('r4', 'r4', -9)
    fake('r3', 'r3', kreg='r4')
    a.mr('r4', 'r26').bl(H.SET_ENTRY)
    a.lwz('r3', 0xC, 'r1').lwz('r4', 8, 'r1').addi('r4', 'r4', -9)
    fake('r3', 'r3', kreg='r4')
    a.extsb('r0', 'r31').add('r4', 'r27', 'r0').lbz('r0', flags_off, 'r4').stb('r0', 0xD, 'r3')
    a.b(H.S3_STORED)
    L('s3_lt')
    a.b(H.S3_LT)
    L('s3_ne')
    a.b(H.S3_NE)

    L('s3_mii')                                    # the Mii panel's pick, slots 9..: our entry takes the Mii
    a.blt('s3m_lt', cr=1)
    a.lwz('r0', 8, 'r1').cmpwi('r0', 9 + N).bge('s3m_ne')
    a.lwz('r3', 0xC, 'r1').lwz('r4', 8, 'r1').addi('r4', 'r4', -9)
    fake('r3', 'r3', kreg='r4')
    a.addi('r4', 'r1', H.MII_PICK_PAIR).bl(H.SET_MII)                # one more use; the pick's own is released
    a.lwz('r3', 0xC, 'r1').lwz('r4', 8, 'r1').addi('r4', 'r4', -9)
    fake('r3', 'r3', kreg='r4')
    a.li('r0', 0).stb('r0', 0xD, 'r3')
    a.b(H.S3M_STORED)
    L('s3m_lt')
    a.b(H.S3M_LT)
    L('s3m_ne')
    a.b(H.S3M_NE)

    L('s4')                                        # available?: bench characters are taken
    a.lha('r0', 0, 'r4').cmpwi('r0', 0).blt('s4_orig')
    a.load_addr('r12', D).lbz('r11', lay.SEL_ON, 'r12').cmpwi('r11', 0).beq('s4_orig')
    a.addi('r12', 'r12', lay.FAKE).li('r10', 18)
    L('s4_loop')
    a.lha('r11', 0, 'r12').cmpw('r0', 'r11').bne('s4_next')
    a.cmpwi('r0', 0x4D).blt('s4_no').cmpwi('r0', 0x64).bgt('s4_no')
    a.lwz('r9', 4, 'r4').lwz('r8', 4, 'r12')                                           # a Mii: the same one?
    a.cmpwi('r9', 0).beq('s4_next').cmpwi('r8', 0).beq('s4_next')
    a.lwz('r9', 4, 'r9').lwz('r8', 4, 'r8').cmpw('r9', 'r8').beq('s4_no')
    L('s4_next')
    a.addi('r12', 'r12', ENTRY).addi('r10', 'r10', -1).cmpwi('r10', 0).bne('s4_loop')
    L('s4_orig')
    stock(H.S4)
    L('s4_no')
    a.li('r3', 0).blr()

    L('s5_reroll')                                 # the Random buttons: the bench is rolled again
    a.enter(4).mr('r31', 'r3').mr('r30', 'r4').bl(H.RANDOM_FILL)
    fake('r29', 'r30')
    a.li('r28', N)
    L('s5_clear')                                  # SET_ENTRY: a Mii's reference is released with him
    a.mr('r3', 'r29').li('r4', -1).bl(H.SET_ENTRY)
    a.addi('r29', 'r29', ENTRY).addi('r28', 'r28', -1).cmpwi('r28', 0).bne('s5_clear')
    a.mr('r3', 'r31').mr('r4', 'r30').bl('fill')
    a.leave(4)

    L('s7')                                        # the roster panels: our widgets
    a.mr('r3', 'r27').mr('r4', 'r29').mr('r5', 'r28').bl('mkw')
    stock(H.S7)

    L('mkw')                                       # (panel r3, r4, r5): Base + portrait widgets for slots 9.. and FO
    a.enter(6).mr('r31', 'r3').mr('r30', 'r4').mr('r29', 'r5')
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('mkw_out')
    a.li('r28', 9)
    L('mkw_loop')
    a.cmpwi('r28', lay.widget_end).bge('mkw_out')
    for i, kind in enumerate((3, 4)):
        a.li('r3', 3).bl(H.HEAP).mr('r4', 'r3').li('r3', 0xDC).bl(H.NEW)
        a.cmpwi('r3', 0).beq(f'mkw_skip{i}').mr('r26', 'r3')
        a.li('r3', 3).bl(H.HEAP).mr('r10', 'r3')
        a.li('r0', 1).stw('r0', 8, 'r1').stw('r28', 0xC, 'r1')
        a.mr('r3', 'r26').li('r4', 0).mr('r5', 'r30').li('r6', -1).li('r7', kind).li('r8', 0).mr('r9', 'r29')
        a.bl(H.WIDGET_INIT)
        a.load_addr('r11', H.VT_KITEI).stw('r11', 0xC, 'r26')
        a.li('r0', 0).stw('r0', 0xD8, 'r26').li('r0', 6).stw('r0', 0xC8, 'r26').stw('r0', 0xCC, 'r26')
        a.lwz('r3', 0x24, 'r26').lwz('r3', 0, 'r3').li('r0', 0xA6).sth('r0', 0x2C, 'r3')
        a.li('r0', 0).stb('r0', 0x2E, 'r3').stb('r0', 0x2F, 'r3')
        a.lwz('r3', 0x24, 'r26').lwz('r3', 0, 'r3').li('r0', 0xB7).sth('r0', 0x44, 'r3')
        a.li('r0', 2).stb('r0', 0x46, 'r3').li('r0', 0).stb('r0', 0x47, 'r3')
        a.load_addr('r11', D + lay.VT + 0x10 * i).stw('r11', 0xC, 'r26')
        a.grey('r26', 'r11')
        if kind == 3:
            a.li('r0', 8).stw('r0', 0xC8, 'r26').stw('r0', 0xCC, 'r26')
        a.lwz('r3', 0xD8, 13).mr('r4', 'r26').lbz('r5', 6, 'r31').li('r6', 0).bl(H.WIDGET_ADD)
        if kind == 3:                              # the Base widget pointer: BW[team * N + k] or SLOT10W[team]
            s10, done = uniq('mkw_s10'), uniq('mkw_bw')
            a.cmpwi('r28', SLOT10_WIDGET).beq(s10)
            a.lbz('r11', 7, 'r31').mulli('r11', 'r11', N).add('r11', 'r11', 'r28').addi('r11', 'r11', -9)
            a.slwi('r11', 'r11', 2).load_addr('r12', D + lay.BW).stwx('r26', 'r12', 'r11').b(done)
            L(s10)
            a.lbz('r11', 7, 'r31').slwi('r11', 'r11', 2).load_addr('r12', D + lay.SLOT10W).stwx('r26', 'r12', 'r11')
            L(done)
        L(f'mkw_skip{i}')
    a.addi('r28', 'r28', 1).b('mkw_loop')
    L('mkw_out')
    a.leave(6)

    for name, draw in (('draw_base', 'p8_base_o'), ('draw_kao', 'p8_kao_o')):
        L(name)                                    # our widgets' draw entry: the stock draw on our pick list
        a.lwz('r0', 0xD4, 'r3').cmpwi('r0', SLOT10_WIDGET).beq(f'{name}_s10')
        a.load_addr('r12', D).lbz('r0', lay.ON_ROSTER, 'r12').cmpwi('r0', 0).bne(f'{name}_on')
        a.li('r3', 0).blr()                        # the positions screen: the bench rows are not drawn
        L(f'{name}_on')
        a.enter(4).mr('r31', 'r3')
        a.group('r30', 'r31', 'r12')
        a.lwz('r29', 8, 'r30')
        a.lbz('r3', 7, 'r30')
        fake('r12', 'r3')
        a.addi('r12', 'r12', -lay.fake_stride).stw('r12', 8, 'r30')      # entry 9 + k = our slot k
        a.li('r28', 0)                             # the group's 9.. "confirmed" bytes off while it draws
        L(f'{name}_save')
        a.add('r12', 'r30', 'r28').lbz('r0', 0x2D, 'r12').addi('r11', 'r1', 0x10).stbx('r0', 'r11', 'r28')
        a.li('r0', 0).stb('r0', 0x2D, 'r12').addi('r28', 'r28', 1).cmpwi('r28', N).blt(f'{name}_save')
        a.mr('r3', 'r31').bl(draw)
        a.stw('r29', 8, 'r30').li('r28', 0)
        L(f'{name}_restore')
        a.addi('r11', 'r1', 0x10).lbzx('r0', 'r11', 'r28').add('r12', 'r30', 'r28').stb('r0', 0x2D, 'r12')
        a.addi('r28', 'r28', 1).cmpwi('r28', N).blt(f'{name}_restore')
        a.leave(4)
        L(f'{name}_s10')                           # the 10th order slot's widget: who sits (positions screen only)
        a.load_addr('r12', D).lbz('r0', lay.ON_ROSTER, 'r12').cmpwi('r0', 0).bne(f'{name}_s10_no')
        a.lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq(f'{name}_s10_no')
        a.enter(4).mr('r31', 'r3')
        a.group('r30', 'r31', 'r12')
        a.lwz('r29', 8, 'r30')
        a.lbz('r3', 7, 'r30')
        fake('r12', 'r3')
        a.lha('r0', 0, 'r12').cmpwi('r0', 0).blt(f'{name}_s10_out')
        a.mr('r3', 'r29').lbz('r4', 7, 'r30').bl('s10_entry')
        a.addi('r3', 'r3', -ENTRY * SLOT10_WIDGET).stw('r3', 8, 'r30')
        a.lbz('r28', 0x24 + SLOT10_WIDGET, 'r30').li('r0', 0).stb('r0', 0x24 + SLOT10_WIDGET, 'r30')
        a.mr('r3', 'r31').bl(draw)
        a.stw('r29', 8, 'r30').stb('r28', 0x24 + SLOT10_WIDGET, 'r30')
        if name == 'draw_base':
            a.lbz('r0', 0xC2, 'r31').cmpwi('r0', 0).beq(f'{name}_s10_out')
            a.load_addr('r12', D).lfs('f1', lay.SLOT10DX, 'r12').li('r4', 0).lis('r5', WHITE >> 16).mr('r3', 'r31')
            a.li('r6', FO_ELEMENT).li('r7', -1).bl('label')
        L(f'{name}_s10_out')
        a.li('r3', 0).leave(4)
        L(f'{name}_s10_no')
        a.li('r3', 0).blr()

    L('s10_entry')                                 # (pick list r3, team r4) -> the entry the 10th slot shows
    a.enter(3).mr('r31', 'r3').mr('r30', 'r4')
    a.bl('dh_slot').cmpwi('r3', 0).blt('s10e_dh')
    a.slwi('r3', 'r3', 4).add('r3', 'r3', 'r31').b('s10e_out')
    L('s10e_dh')
    fake('r3', 'r30')
    L('s10e_out')
    a.leave(3)

    L('s11')                                       # A on a bench slot with nothing held: off the bench
    a.mr('r3', 'r30').mr('r4', 'r22').mr('r5', 'r18').mr('r6', 'r19').mr('r7', 'r23').bl('take')
    a.cmpwi('r3', 0).beq('s11_o').b(H.S11_SKIP)
    L('s11_o')
    stock(H.S11)

    L('take')                                      # (screen, team, pointer x off, y off, pad) -> taken?
    a.enter(6).mr('r31', 'r3').mr('r30', 'r4').mr('r27', 'r7').load_addr('r29', D)
    a.lbz('r0', lay.SEL_ON, 'r29').cmpwi('r0', 0).beq('take_no')
    a.slwi('r0', 'r30', 2).add('r9', 'r31', 'r0').lwz('r0', 0x2E0, 'r9').cmpwi('r0', 0).bge('take_no')
    a.lwz('r9', -0x2BC, 13).add('r10', 'r9', 'r5').lwz('r0', 0x94, 'r10').andi_('r0', 'r0', 2).beq('take_no')
    a.addi('r9', 'r9', 0x34).add('r9', 'r9', 'r6').lfs('f0', 0, 'r9').stfs('f0', 0x10, 'r1')
    a.lfs('f0', 4, 'r9').stfs('f0', 0x14, 'r1')
    for pass_ in range(2):                         # own bench, then a CPU's
        if pass_ == 0:
            a.mr('r28', 'r30')
        else:
            a.li('r28', 1).subf('r28', 'r30', 'r28')
            is_cpu('r28', 'r9', 'take_no')
        a.li('r26', 0)
        L(f'take_k{pass_}')
        a.cmpwi('r26', N).bge(f'take_next{pass_}')
        a.mulli('r11', 'r28', N).add('r11', 'r11', 'r26').slwi('r11', 'r11', 2).add('r11', 'r11', 'r29')
        a.lwz('r3', lay.BW, 'r11').cmpwi('r3', 0).beq(f'take_skip{pass_}')
        fake('r11', 'r28', kreg='r26')
        a.lha('r0', 0, 'r11').cmpwi('r0', 0).blt(f'take_skip{pass_}')
        a.lfs('f1', 0x10, 'r1').lfs('f2', 0x14, 'r1').bl(H.HIT).cmpwi('r3', 0).bne('take_hit')
        L(f'take_skip{pass_}')
        a.addi('r26', 'r26', 1).b(f'take_k{pass_}')
        L(f'take_next{pass_}')
    L('take_no')
    a.li('r3', 0).b('take_out')
    L('take_hit')                                  # slot r26 of team r28: the later ones move up
    fake('r3', 'r28', kreg='r26')
    a.li('r4', -1).bl(H.SET_ENTRY)                 # a Mii's reference is released
    fake('r11', 'r28', kreg='r26')
    L('take_shift')
    a.addi('r26', 'r26', 1).cmpwi('r26', N).bge('take_last')
    a.lha('r0', ENTRY, 'r11').sth('r0', 0, 'r11').lbz('r0', ENTRY + 0xD, 'r11').stb('r0', 0xD, 'r11')
    a.lwz('r0', ENTRY + 4, 'r11').stw('r0', 4, 'r11').lwz('r0', ENTRY + 8, 'r11').stw('r0', 8, 'r11')
    a.addi('r11', 'r11', ENTRY).b('take_shift')
    L('take_last')                                 # its reference moved up with it: cleared, not released
    a.li('r0', -1).sth('r0', 0, 'r11').li('r0', 0).stb('r0', 0xD, 'r11').stw('r0', 4, 'r11').stw('r0', 8, 'r11')
    a.lwz('r3', -0x158, 13).addi('r3', 'r3', 0x33C).addi('r4', 'r31', 0x678).li('r5', H.SOUND_CANCEL).mr('r6', 'r27')
    a.bl(H.SOUND)
    a.li('r3', 1)
    L('take_out')
    a.leave(6)

    L('s8')                                        # the commit's epilogue: bench records, VALID, DHFOR
    a.load_addr('r31', D)
    a.li('r27', 0)
    L('s8_team')
    a.li('r25', 0)
    L('s8_k')
    a.mulli('r24', 'r27', N).add('r24', 'r24', 'r25')
    a.add('r23', 'r24', 'r31').li('r0', 0).stb('r0', lay.OUT, 'r23')
    a.mulli('r24', 'r24', REC_STRIDE).addi('r24', 'r24', lay.REC).add('r24', 'r24', 'r31')
    a.li('r0', -1).sth('r0', 0, 'r24')
    a.mulli('r21', 'r27', N).add('r21', 'r21', 'r25').slwi('r21', 'r21', 2).add('r21', 'r21', 'r31')
    a.stw('r0', lay.BMII, 'r21')
    fake('r22', 'r27', kreg='r25')
    a.lha('r5', 0, 'r22').cmpwi('r5', 0).blt('s8_skip')
    a.cmpwi('r5', 0x4D).blt('s8_rec').cmpwi('r5', 0x64).bgt('s8_rec')
    a.lwz('r9', 4, 'r22').cmpwi('r9', 0).beq('s8_rec')                                 # a Mii: his registry id,
    a.lwz('r0', 4, 'r9').stw('r0', lay.BMII, 'r21').li('r0', 1).stb('r0', 0, 'r9')     # kept for the match
    L('s8_rec')
    a.lwz('r3', -0x2C8, 13).mr('r4', 'r24').lbz('r6', 0xD, 'r22').bl(H.RECORD)
    a.li('r0', 1).stb('r0', lay.VALID, 'r31')
    L('s8_skip')
    a.addi('r25', 'r25', 1).cmpwi('r25', N).blt('s8_k')
    a.addi('r27', 'r27', 1).cmpwi('r27', 2).blt('s8_team')
    a.li('r27', 0)
    L('s8_dh')                                     # DHSEL -> the slot the DH bats for
    a.mulli('r3', 'r27', 0x90).add('r3', 'r3', 'r26').addi('r3', 'r3', 0x28).mr('r4', 'r27').bl('dh_slot')
    a.add('r9', 'r31', 'r27').stb('r3', lay.DHFOR, 'r9').li('r0', 0).stb('r0', lay.DHIN, 'r9')
    a.addi('r27', 'r27', 1).cmpwi('r27', 2).blt('s8_dh')
    a.li('r0', 0).stb('r0', lay.SEL_ON, 'r31')
    stock(H.S8)

    L('s9')                                        # every mode's roster commit: bench invalid
    a.load_addr('r12', D).li('r0', 0).stb('r0', lay.VALID, 'r12').sth('r0', lay.DHIN, 'r12')
    a.li('r0', -1).stb('r0', lay.DHFOR, 'r12').stb('r0', lay.DHFOR + 1, 'r12')
    stock(H.S9)

    for name, site, on_roster in (('r_on', H.ROSTER_UPDATE, 1), ('r_off', H.POSITIONS_UPDATE, 0)):
        L(name)
        a.load_addr('r12', D).li('r0', on_roster).stb('r0', lay.ON_ROSTER, 'r12')
        stock(site)

    L('s10')                                       # Challenge mode's pick-list init: select mode off
    a.load_addr('r12', D).li('r0', 0).stb('r0', lay.SEL_ON, 'r12')
    a.b(H.CHALLENGE_INIT)

    # ============================================================== positions screen (P) =====================
    L('p2')                                        # pointer: field cell >= 9 -> bench cursor index
    a.cmpwi('r3', 9).blt('p2_o')
    a.lwz('r12', 8, 'r1').mulli('r12', 'r12', N).addi('r12', 'r12', PRE_BENCH - 9).add('r21', 'r3', 'r12')
    a.b(H.P2.site + 4)
    L('p2_o')
    stock(H.P2)

    L('p3')                                        # index valid? (screen r3, team r4, index r5)
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('p3_orig')
    a.slwi('r11', 'r4', 2).add('r11', 'r11', 'r3').lwz('r10', 0x160, 'r11')          # the held index
    a.cmpwi('r5', PRE_BENCH).bge('p3_ours').cmpwi('r10', PRE_BENCH).bge('p3_ours')
    L('p3_orig')
    stock(H.P3)
    L('p3_ours')
    a.cmpwi('r5', lay.index_end).bge('p3_no')
    classify('r5', 'r6', 'r7', 'r9')
    a.cmpwi('r7', 0).blt('p3_no')
    a.addi('r9', 13, -0x1EA4).lbzx('r0', 'r9', 'r4').cmpwi('r0', 0).bne('p3_no')     # this player confirmed?
    a.lbz('r0', 0x20, 'r3').cmpwi('r0', 0).beq('p3_n20').cmpwi('r6', 1).beq('p3_no')
    L('p3_n20')
    a.cmpwi('r7', 4).beq('p3_k0')                                                      # the 10th slot: slot 0
    a.cmpwi('r7', 3).bne('p3_filled')                                                  # a bench cell: filled?
    a.mulli('r8', 'r6', N).subf('r8', 'r8', 'r5').addi('r8', 'r8', -PRE_BENCH)
    a.b('p3_k')
    L('p3_k0')
    a.li('r8', 0)
    L('p3_k')
    fake('r9', 'r6', kreg='r8')
    a.lha('r0', 0, 'r9').cmpwi('r0', 0).blt('p3_no')
    L('p3_filled')
    a.cmpwi('r10', 0).bge('p3_held')
    a.li('r9', 1).subf('r9', 'r4', 'r9').cmpw('r6', 'r9').bne('p3_yes')             # own team
    is_cpu('r9', 'r8', 'p3_no')                                                       # or a CPU's
    a.b('p3_yes')
    L('p3_held')                                   # something held: the same team, a known kind
    classify('r10', 'r8', 'r9', 'r11')
    a.cmpw('r8', 'r6').bne('p3_no').cmpwi('r9', 0).blt('p3_no')
    L('p3_yes')
    a.li('r3', 1).blr()
    L('p3_no')
    a.li('r3', 0).blr()

    L('dh_slot')                                   # (pick list r3, team r4) -> the slot the DH bats for, -1 none
    a.enter(5).mr('r31', 'r3').mr('r30', 'r4').load_addr('r29', D)
    fake('r9', 'r30')
    a.lha('r0', 0, 'r9').cmpwi('r0', 0).blt('dh_none')
    a.slwi('r9', 'r30', 1).add('r9', 'r9', 'r29').lha('r28', lay.DHSEL, 'r9')
    a.cmpwi('r28', DH_OFF).beq('dh_none')
    a.li('r27', 0)
    L('dh_id')                                     # a character id: his slot
    a.cmpwi('r28', 0).blt('dh_p')
    a.slwi('r9', 'r27', 4).lhax('r0', 'r31', 'r9').cmpw('r0', 'r28').beq('dh_check')
    a.addi('r27', 'r27', 1).cmpwi('r27', 9).blt('dh_id')
    L('dh_p')                                      # the pitcher (position 0), or an id no longer on the team
    a.li('r27', 0)
    L('dh_ploop')
    a.slwi('r9', 'r27', 4).add('r9', 'r9', 'r31').lbz('r0', 0xC, 'r9').cmpwi('r0', 0).beq('dh_check')
    a.addi('r27', 'r27', 1).cmpwi('r27', 9).blt('dh_ploop')
    a.b('dh_none')
    L('dh_check')
    a.mr('r3', 'r27').b('dh_out')
    L('dh_none')
    a.li('r3', -1)
    L('dh_out')
    a.leave(5)

    L('dh_card')                                   # (screen r3, index r4) -> the index whose entry to show
    a.enter(3).mr('r31', 'r3').mr('r30', 'r4')
    a.cmpwi('r4', 4).blt('dcard_same').cmpwi('r4', 0x16).bge('dcard_same')
    a.li('r29', 0).cmpwi('r4', 0xD).blt('dcard_t0').li('r29', 1)
    L('dcard_t0')
    a.slwi('r0', 'r29', 2).add('r3', 'r31', 'r0').lwz('r3', 0xC0, 'r3').mr('r4', 'r29').bl('dh_slot')
    a.cmpwi('r3', 0).blt('dcard_same')
    a.mulli('r9', 'r29', 9).subf('r9', 'r9', 'r30').addi('r9', 'r9', -4).cmpw('r3', 'r9').bne('dcard_same')
    a.mulli('r3', 'r29', N).addi('r3', 'r3', PRE_BENCH).b('dcard_out')               # the DH's bench cell
    L('dcard_same')
    a.mr('r3', 'r30')
    L('dcard_out')
    a.leave(3)

    L('p5')                                        # A (screen r3, player r4): pick up / swap
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('p5_tramp')
    a.enter(8).mr('r31', 'r3').mr('r30', 'r4').load_addr('r27', D)
    a.slwi('r0', 'r30', 2).add('r26', 'r31', 'r0')
    a.lwz('r29', 0x158, 'r26').lwz('r28', 0x160, 'r26')                              # hover, held
    a.li('r0', 0).stw('r0', 0x24, 'r1')                                              # DHSEL to update, or 0
    a.stw('r29', 0x08, 'r1').stw('r28', 0x0C, 'r1')
    a.mr('r3', 'r31').mr('r4', 'r29').bl('dh_card').mr('r29', 'r3')
    a.cmpwi('r28', 0).blt('p5_mapped')
    a.mr('r3', 'r31').mr('r4', 'r28').bl('dh_card').mr('r28', 'r3')
    L('p5_mapped')
    a.cmpwi('r28', 0).bge('p5_held')
    a.cmpwi('r29', PRE_BENCH).blt('p5_stock')
    classify('r29', 'r6', 'r7', 'r8')              # picking up a bench player / the 10th slot's
    a.stw('r29', 0x160, 'r26')
    a.cmpwi('r7', 4).beq('p5_pick10')
    a.mulli('r8', 'r6', N).subf('r8', 'r8', 'r29').addi('r8', 'r8', -PRE_BENCH)
    fake('r9', 'r6', kreg='r8')
    a.b('p5_icon')
    L('p5_pick10')
    a.slwi('r0', 'r6', 2).add('r3', 'r31', 'r0').lwz('r3', 0xC0, 'r3').mr('r4', 'r6').bl('s10_entry').mr('r9', 'r3')
    L('p5_icon')
    a.stw('r9', 0x10, 'r1')
    a.mulli('r0', 'r30', 0x14).add('r3', 'r31', 'r0').addi('r3', 'r3', 0x16C).lha('r4', 0, 'r9')
    a.cmpwi('r4', 0x4D).blt('p5_icon_id').cmpwi('r4', 0x64).bgt('p5_icon_id')
    a.lwz('r0', 4, 'r9').cmpwi('r0', 0).beq('p5_icon_id')
    a.addi('r4', 'r9', 4).bl(H.SET_MII).b('p5_icon_set')                              # a Mii: his face too
    L('p5_icon_id')
    a.bl(H.SET_ENTRY)
    L('p5_icon_set')
    a.lwz('r9', 0x10, 'r1').lbz('r0', 0xD, 'r9').cmpwi('r0', 0).beq('p5_s0').li('r0', 1)
    L('p5_s0')
    a.mulli('r3', 'r30', 0x14).add('r3', 'r3', 'r31').stb('r0', 0x178, 'r3')
    a.addi('r3', 'r31', 0x1A8).mr('r4', 'r30').bl(H.PRE_HELD_ICON)
    a.li('r3', 1).b('p5_out')
    L('p5_held')
    a.cmpwi('r28', PRE_BENCH).bge('p5_hb').cmpwi('r29', PRE_BENCH).blt('p5_stock')
    classify('r29', 'r6', 'r7', 'r8')              # a player held, dropped on a bench cell / the 10th slot
    a.mr('r4', 'r28').cmpwi('r7', 4).beq('p5_s10p')
    if DH:                                         # without a DH, bench 0 swaps like the others
        a.cmpwi('r29', PRE_BENCH).beq('p5_dhin').cmpwi('r29', PRE_BENCH + N).beq('p5_dhin')
    a.mr('r4', 'r28').mr('r5', 'r29').b('p5_pair')
    L('p5_hb')
    a.cmpw('r28', 'r29').beq('p5_drop')
    classify('r28', 'r6', 'r7', 'r8')
    a.cmpwi('r7', 4).beq('p5_held10')
    a.cmpwi('r29', PRE_BENCH).blt('p5_hb_player')
    classify('r29', 'r6', 'r7', 'r8')              # bench <-> bench / the 10th slot
    a.mr('r4', 'r28').cmpwi('r7', 4).beq('p5_s10b')
    a.b('p5_bb')
    L('p5_hb_player')                              # a bench player held, dropped on a field / order slot
    a.mr('r4', 'r29')
    if DH:
        a.cmpwi('r28', PRE_BENCH).beq('p5_dhin').cmpwi('r28', PRE_BENCH + N).beq('p5_dhin')
    a.b('p5_hb_pair')
    L('p5_held10')                                 # the 10th slot's player held
    a.mr('r4', 'r29').cmpwi('r29', PRE_BENCH).blt('p5_s10p')
    a.b('p5_s10b')
    L('p5_hb_pair')
    a.mr('r4', 'r29').mr('r5', 'r28')
    L('p5_pair')                                   # r4 = the player's index, r5 = the bench index
    a.stw('r5', 0x14, 'r1')
    a.mr('r3', 'r31').addi('r5', 'r1', 0x18).addi('r6', 'r1', 0x1C).bl(H.PRE_ENTRY)
    a.cmpwi('r3', 0).beq('p5_fail')
    a.lwz('r0', 0x18, 'r1').slwi('r0', 'r0', 2).add('r9', 'r31', 'r0').lwz('r9', 0xC0, 'r9')
    a.lwz('r0', 0x1C, 'r1').slwi('r0', 'r0', 4).add('r25', 'r9', 'r0')               # the player's entry
    a.lwz('r5', 0x14, 'r1')
    classify('r5', 'r6', 'r7', 'r8')
    a.mulli('r8', 'r6', N).subf('r8', 'r8', 'r5').addi('r8', 'r8', -PRE_BENCH)
    fake('r24', 'r6', kreg='r8')                   # the bench entry
    a.b('p5_swap')
    L('p5_bb')                                     # bench <-> bench
    classify('r28', 'r6', 'r7', 'r8')
    a.mulli('r8', 'r6', N).subf('r8', 'r8', 'r28').addi('r8', 'r8', -PRE_BENCH)
    fake('r25', 'r6', kreg='r8')
    classify('r29', 'r6', 'r7', 'r8')
    a.mulli('r8', 'r6', N).subf('r8', 'r8', 'r29').addi('r8', 'r8', -PRE_BENCH)
    fake('r24', 'r6', kreg='r8')
    a.b('p5_swap2')
    L('p5_swap')                                   # never the captain
    a.lwz('r3', -0xB00, 13).lwz('r4', 0x18, 'r1').bl(H.CAPTAIN)
    a.lha('r0', 0, 'r25').extsh('r3', 'r3').cmpw('r0', 'r3').beq('p5_fail')
    L('p5_swap2')                                  # swap id, Mii reference (as it is: no count changes) and star flag
    a.lha('r0', 0, 'r25').lha('r9', 0, 'r24').sth('r9', 0, 'r25').sth('r0', 0, 'r24')
    for off in (4, 8):
        a.lwz('r0', off, 'r25').lwz('r9', off, 'r24').stw('r9', off, 'r25').stw('r0', off, 'r24')
    a.lbz('r0', 0xD, 'r25').lbz('r9', 0xD, 'r24').stb('r9', 0xD, 'r25').stb('r0', 0xD, 'r24')
    a.lwz('r9', 0x24, 'r1').cmpwi('r9', 0).beq('p5_swapped')
    a.lha('r0', 0, 'r25').sth('r0', 0, 'r9')                                          # DHSEL follows the DH's target
    L('p5_swapped')
    a.bl(H.PRE_CHANGED)
    L('p5_drop')
    a.li('r0', -1).stw('r0', 0x160, 'r26')
    a.mulli('r0', 'r30', 0x14).add('r3', 'r31', 'r0').addi('r3', 'r3', 0x16C).li('r4', -1).bl(H.SET_ENTRY)
    a.li('r3', 1).b('p5_out')
    L('p5_s10p')                                   # the 10th slot <-> a player (r4): who sits
    a.mr('r3', 'r31').addi('r5', 'r1', 0x18).addi('r6', 'r1', 0x1C).bl(H.PRE_ENTRY)
    a.cmpwi('r3', 0).beq('p5_fail')
    a.lwz('r0', 0x18, 'r1').slwi('r0', 'r0', 2).add('r9', 'r31', 'r0').lwz('r25', 0xC0, 'r9')
    a.lwz('r0', 0x1C, 'r1').slwi('r0', 'r0', 4).add('r24', 'r25', 'r0')
    a.mr('r3', 'r25').lwz('r4', 0x18, 'r1').bl('dh_slot')
    a.cmpwi('r3', 0).blt('p5_s10p_on')
    a.lwz('r0', 0x1C, 'r1').cmpw('r3', 'r0').bne('p5_s10p_swap')
    a.li('r0', DH_OFF).b('p5_s10p_store')                                             # he sits himself: no DH
    L('p5_s10p_swap')
    a.slwi('r3', 'r3', 4).add('r3', 'r3', 'r25')
    for off in range(0, ENTRY, 4):                 # the sitter's and the player's entries trade places
        a.lwz('r10', off, 'r24').lwz('r11', off, 'r3').stw('r11', off, 'r24').stw('r10', off, 'r3')
    a.lha('r0', 0, 'r3').b('p5_s10p_store')
    L('p5_s10p_on')
    a.lha('r0', 0, 'r24')
    L('p5_s10p_store')
    a.lwz('r9', 0x18, 'r1').slwi('r9', 'r9', 1).add('r9', 'r9', 'r27').sth('r0', lay.DHSEL, 'r9')
    a.bl(H.PRE_CHANGED).b('p5_drop')
    L('p5_dhin')                                   # the DH cell <-> a player: the DH goes in there
    a.lwz('r5', 0x08, 'r1').lwz('r6', 0x0C, 'r1').cmpw('r4', 'r6').bne('p5_dhin_side').mr('r6', 'r5')
    L('p5_dhin_side')                              # r6 = the other side's index as the screen had it
    a.cmpwi('r6', PRE_BENCH).blt('p5_dhin_lineup')
    classify('r4', 'r7', 'r8', 'r9')
    a.cmpwi('r8', 1).bne('p5_dhin_lineup')
    a.mr('r3', 'r31').addi('r5', 'r1', 0x18).addi('r6', 'r1', 0x1C).bl(H.PRE_ENTRY)
    a.cmpwi('r3', 0).beq('p5_fail')
    a.lwz('r0', 0x18, 'r1').slwi('r0', 'r0', 2).add('r9', 'r31', 'r0').lwz('r25', 0xC0, 'r9')
    a.lwz('r0', 0x1C, 'r1').slwi('r0', 'r0', 4).add('r25', 'r25', 'r0')
    a.lwz('r6', 0x18, 'r1')
    fake('r24', 'r6')
    a.slwi('r9', 'r6', 1).add('r9', 'r9', 'r27').lha('r0', lay.DHSEL, 'r9').lha('r11', 0, 'r25').cmpw('r0', 'r11')
    a.bne('p5_swap')
    a.addi('r9', 'r9', lay.DHSEL).stw('r9', 0x24, 'r1').b('p5_swap')
    L('p5_dhin_lineup')
    a.mr('r3', 'r31').addi('r5', 'r1', 0x18).addi('r6', 'r1', 0x1C).bl(H.PRE_ENTRY)
    a.cmpwi('r3', 0).beq('p5_fail')
    a.lwz('r0', 0x18, 'r1').slwi('r0', 'r0', 2).add('r9', 'r31', 'r0').lwz('r25', 0xC0, 'r9')
    a.lwz('r0', 0x1C, 'r1').slwi('r0', 'r0', 4).add('r24', 'r25', 'r0')
    a.mr('r3', 'r25').lwz('r4', 0x18, 'r1').bl('dh_slot').lwz('r0', 0x1C, 'r1').cmpw('r3', 'r0').beq('p5_fail')
    a.lha('r0', 0, 'r24')
    a.b('p5_s10p_store')
    L('p5_s10b')                                   # the 10th slot <-> bench slot (r4)
    classify('r4', 'r6', 'r7', 'r8')
    a.mulli('r8', 'r6', N).subf('r8', 'r8', 'r4').addi('r8', 'r8', -PRE_BENCH)
    a.stw('r6', 0x18, 'r1').stw('r8', 0x1C, 'r1')
    a.slwi('r0', 'r6', 2).add('r9', 'r31', 'r0').lwz('r25', 0xC0, 'r9')
    a.mr('r3', 'r25').mr('r4', 'r6').bl('dh_slot')
    a.lwz('r6', 0x18, 'r1').lwz('r8', 0x1C, 'r1')
    a.cmpwi('r8', 0).bne('p5_s10b_k')
    a.cmpwi('r3', 0).blt('p5_fail')                                                   # the DH sits: no DH
    a.li('r0', DH_OFF).b('p5_s10p_store')
    L('p5_s10b_k')
    fake('r24', 'r6', kreg='r8')
    a.cmpwi('r3', 0).bge('p5_s10b_player')
    fake('r25', 'r6')                              # no DH: bench k <-> bench 0
    a.b('p5_swap2')
    L('p5_s10b_player')                            # bench k <-> the sitter
    a.slwi('r3', 'r3', 4).add('r25', 'r25', 'r3')
    a.slwi('r9', 'r6', 1).add('r9', 'r9', 'r27').addi('r9', 'r9', lay.DHSEL).stw('r9', 0x24, 'r1')
    a.b('p5_swap')
    L('p5_fail')
    a.li('r3', 0).b('p5_out')
    L('p5_stock')
    a.mr('r3', 'r31').mr('r4', 'r30').bl('p5_tramp')
    L('p5_out')
    a.leave(8)
    L('p5_tramp')
    stock(H.P5)

    def pre_team_count(team_reg):
        count('r12', team_reg, 'r10', 'r11')

    def field_pos(dst, x, team):
        """dst = the field position of field index x of ``team`` (dst may be x)."""
        t0 = uniq('fp')
        if dst != x:
            a.mr(dst, x)
        a.cmpwi(team, 0).beq(t0).addi(dst, dst, PRE_FIELD[0] - PRE_FIELD[1])
        L(t0)
        a.addi(dst, dst, -PRE_FIELD[0])

    def team_ok(team, no):
        """Branch to ``no`` unless ``team`` is the player's (r4) or a CPU's."""
        own = uniq('own')
        a.cmpw(team, 'r4').beq(own)
        is_cpu(team, 'r10', no)
        L(own)

    for name, stock_fn in (('p6_up', H.PRE_UP), ('p6_down', H.PRE_DOWN), ('p6_side', H.PRE_SIDE)):
        L(name)                                    # D-pad (screen r3, player r4, direction r5)
        a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq(f'{name}_stock')
        a.slwi('r9', 'r4', 2).add('r9', 'r9', 'r3').lwz('r8', 0x158, 'r9')          # the hover index
        classify('r8', 'r6', 'r7', 'r10')
        a.cmpwi('r7', 4).beq(f'{name}_s10')
        a.cmpwi('r7', 3).bne(f'{name}_field')
        a.mulli('r0', 'r6', N).subf('r7', 'r0', 'r8').addi('r7', 'r7', -PRE_BENCH)   # k
        if name == 'p6_side':
            if DH:
                a.cmpwi('r7', 0).bne('p6_side_col')
                a.cmpwi('r5', 0).bge('p6_side_stay').li('r7', DH_LEFT).b('p6_side_set')   # the DH cell: left to C
                L('p6_side_col')
            a.cmpwi('r5', 0).blt('p6_side_stay')                                      # the column: right back
            for k in range(COL0, N):
                nxt = uniq('back')
                a.cmpwi('r7', k).bne(nxt).li('r7', COLUMN_BACK[k]).b('p6_side_set')
                L(nxt)
            a.b('p6_side_stay')
            L('p6_side_set')                       # r7 = a field position of team r6
            a.cmpwi('r6', 0).beq('p6_side_t0').addi('r7', 'r7', PRE_FIELD[1] - PRE_FIELD[0])
            L('p6_side_t0')
            a.addi('r7', 'r7', PRE_FIELD[0]).stw('r7', 0x158, 'r9').li('r3', 1).blr()
            L('p6_side_stay')
            a.li('r3', 0).blr()
        else:
            if DH:
                a.cmpwi('r7', 0).bne(f'{name}_col')
                if name == 'p6_up':
                    a.li('r7', DH_UP).b('p6_side_set')                                # the DH cell: up to 1B
                else:
                    a.b(f'{name}_no')
                L(f'{name}_col')
            a.addi('r7', 'r7', -1 if name == 'p6_up' else 1).cmpwi('r7', COL0).blt(f'{name}_no')
            pre_team_count('r6')
            a.cmpw('r7', 'r12').bge(f'{name}_no')
            a.addi('r8', 'r8', -1 if name == 'p6_up' else 1).stw('r8', 0x158, 'r9').li('r3', 1).blr()
            L(f'{name}_no')
            a.li('r3', 0).blr()
        L(f'{name}_s10')                           # the 10th slot: left to order slot 9, up / down the panel
        a.mulli('r7', 'r6', 9).addi('r7', 'r7', 4 + 8)
        if name == 'p6_side':
            a.cmpwi('r5', 0).bge('p6_side_stay')
            a.stw('r7', 0x158, 'r9').li('r3', 1).blr()
        else:
            a.stwu('r1', -0x20, 'r1').mflr('r0').stw('r0', 0x24, 'r1').stw('r9', 0x10, 'r1').stw('r8', 0x14, 'r1')
            a.stw('r7', 0x158, 'r9').bl(stock_fn).cmpwi('r3', 0).bne(f'{name}_s10_out')
            a.lwz('r9', 0x10, 'r1').lwz('r8', 0x14, 'r1').stw('r8', 0x158, 'r9')
            L(f'{name}_s10_out')
            a.lwz('r0', 0x24, 'r1').mtlr('r0').addi('r1', 'r1', 0x20).blr()
        L(f'{name}_field')
        if name == 'p6_side':                      # right from order slot 9 to the 10th slot; left into the column
            if DH:
                a.cmpwi('r5', 0).blt('p6_side_left').cmpwi('r7', 0).bne('p6_side_stock')
                a.mulli('r10', 'r6', 9).addi('r10', 'r10', 4 + 8).cmpw('r8', 'r10').bne('p6_side_stock')
                team_ok('r6', 'p6_side_stock')
                fake('r11', 'r6')
                a.lha('r0', 0, 'r11').cmpwi('r0', 0).blt('p6_side_stock')
                a.addi('r7', 'r6', SLOT10).stw('r7', 0x158, 'r9').li('r3', 1).blr()
            else:
                a.cmpwi('r5', 0).bge('p6_side_stock')
            L('p6_side_left')
            a.cmpwi('r7', 1).bne('p6_side_stock')
            field_pos('r8', 'r8', 'r6')
            for pos, k in COLUMN:
                nxt = uniq('lc')
                a.cmpwi('r8', pos).bne(nxt).li('r7', k).b('p6_side_k')
                L(nxt)
            a.b('p6_side_stock')
            L('p6_side_k')
            team_ok('r6', 'p6_side_stock')
            pre_team_count('r6')
            a.cmpwi('r12', COL0 + 1).blt('p6_side_stock')                             # the column's first slot filled
            a.cmpw('r7', 'r12').blt('p6_side_in').addi('r7', 'r12', -1)
            L('p6_side_in')
            a.mulli('r0', 'r6', N).add('r7', 'r7', 'r0').addi('r7', 'r7', PRE_BENCH).stw('r7', 0x158, 'r9')
            a.li('r3', 1).blr()
        elif name == 'p6_down' and DH:             # down from C / 1B into the DH cell
            a.cmpwi('r7', 1).bne('p6_down_stock')
            field_pos('r8', 'r8', 'r6')
            for pos in DH_FROM:
                a.cmpwi('r8', pos).beq('p6_down_dh')
            a.b('p6_down_stock')
            L('p6_down_dh')
            team_ok('r6', 'p6_down_stock')
            pre_team_count('r6')
            a.cmpwi('r12', 0).beq('p6_down_stock')
            a.mulli('r7', 'r6', N).addi('r7', 'r7', PRE_BENCH).stw('r7', 0x158, 'r9').li('r3', 1).blr()
        L(f'{name}_stock')
        a.b(stock_fn)

    L('p7')                                        # hover / held highlights of the field groups
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('p7_o')
    for p in range(2):
        for fld, (hl, held) in ((0x158, (0x28, False)), (0x160, (0x29, True))):
            nxt = uniq('p7')
            a.lwz('r8', fld + 4 * p, 'r30')
            classify('r8', 'r6', 'r7', 'r10')
            s10 = uniq('p7_s10')
            a.cmpwi('r7', 4).beq(s10)
            a.cmpwi('r7', 3).bne(nxt)
            a.mulli('r0', 'r6', N).subf('r7', 'r0', 'r8').addi('r7', 'r7', -PRE_BENCH)
            a.mulli('r10', 'r6', 0x30).add('r10', 'r10', 'r30').addi('r10', 'r10', 0xCC)
            a.addi('r0', 'r7', 9).stb('r0', hl, 'r10')
            if held:
                a.li('r0', 1).stb('r0', 0x2E, 'r10')
                fake('r11', 'r6', kreg='r7')
                a.lha('r0', 0, 'r11').sth('r0', 0x2A, 'r10')
            a.b(nxt)
            L(s10)
            a.lwz('r10', 0x1C, 'r30').mulli('r0', 'r6', 0x174).add('r10', 'r10', 'r0')
            a.li('r0', SLOT10_WIDGET).stb('r0', 0x166 if held else 0x165, 'r10')
            L(nxt)
    L('p7_o')
    stock(H.P7)

    for name, site in zip(('p8_base', 'p8_kao'), H.P8):
        L(name)                                    # the stock panel draws: the DH's target's order slot shows the DH
        a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq(f'{name}_o')
        a.lbz('r0', lay.ON_ROSTER, 'r12').cmpwi('r0', 0).bne(f'{name}_o')
        a.lwz('r0', 0xD8, 'r3').cmpwi('r0', 0).bne(f'{name}_o')
        a.lwz('r0', 0xD4, 'r3').cmplwi('r0', 9).bge(f'{name}_o')
        a.enter(4).mr('r31', 'r3')
        a.group('r30', 'r31', 'r12')
        a.lwz('r3', 8, 'r30').lbz('r4', 7, 'r30').bl('dh_slot')
        a.lwz('r28', 0xD4, 'r31').cmpw('r3', 'r28').bne(f'{name}_plain')
        a.lwz('r29', 8, 'r30').lbz('r3', 7, 'r30')
        fake('r12', 'r3')
        a.slwi('r0', 'r28', 4).subf('r12', 'r0', 'r12').stw('r12', 8, 'r30')         # entry[slot] = bench 0
        a.mr('r3', 'r31').bl(f'{name}_o')
        a.stw('r29', 8, 'r30').b(f'{name}_out')
        L(f'{name}_plain')
        a.mr('r3', 'r31').bl(f'{name}_o')
        L(f'{name}_out')
        a.leave(4)
        L(f'{name}_o')
        stock(site)

    L('p9')                                        # after the panel hit test: the 10th slot's widget
    a.stwu('r1', -0x20, 'r1').mflr('r0').stw('r0', 0x24, 'r1')
    a.lwz('r0', 0x28, 'r1').stw('r0', 0x10, 'r1')
    a.bl(H.PANEL_HIT).cmpwi('r3', 0).bge('p9_out')
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('p9_miss')
    a.lbz('r0', lay.ON_ROSTER, 'r12').cmpwi('r0', 0).bne('p9_miss')
    a.lwz('r11', 0x10, 'r1')
    fake('r10', 'r11')
    a.lha('r0', 0, 'r10').cmpwi('r0', 0).blt('p9_miss')
    a.slwi('r11', 'r11', 2).load_addr('r12', D + lay.SLOT10W).lwzx('r3', 'r12', 'r11').cmpwi('r3', 0).beq('p9_miss')
    a.fmr('f1', 'f31').fmr('f2', 'f30').bl(H.HIT).cmpwi('r3', 0).beq('p9_miss')
    a.lwz('r0', 0x10, 'r1').cmpwi('r0', 0).bne('p9_t1')
    a.li('r3', SLOT10 - 4).b('p9_out')
    L('p9_t1')
    a.li('r3', SLOT10 + 1 - 0xD).b('p9_out')
    L('p9_miss')
    a.li('r3', -1)
    L('p9_out')
    a.lwz('r0', 0x24, 'r1').mtlr('r0').addi('r1', 'r1', 0x20).blr()

    L('card')                                      # the info card's entry lookup (screen r3, index r4, &team, &slot)
    a.load_addr('r12', D).lbz('r0', lay.SEL_ON, 'r12').cmpwi('r0', 0).beq('card_o')
    a.cmpwi('r4', PRE_BENCH).blt('card_order').cmpwi('r4', PRE_BENCH + 2 * N).bge('card_s10')
    classify('r4', 'r9', 'r10', 'r11')
    a.mulli('r0', 'r9', N).subf('r10', 'r0', 'r4').addi('r10', 'r10', -PRE_BENCH)
    fake('r11', 'r9', kreg='r10')
    a.lha('r0', 0, 'r11').cmpwi('r0', 0).blt('card_none')
    a.stw('r9', 0, 'r5').li('r0', 0).stw('r0', 0, 'r6')
    a.load_addr('r12', D).stw('r11', lay.CARD, 'r12').li('r3', 1).blr()
    L('card_none')
    a.li('r3', 0).blr()
    L('card_s10')
    a.cmpwi('r4', lay.index_end).bge('card_o')
    a.enter(4).mr('r31', 'r5').mr('r30', 'r6').addi('r29', 'r4', -SLOT10).mr('r28', 'r3')
    fake('r11', 'r29')
    a.lha('r0', 0, 'r11').cmpwi('r0', 0).blt('card_s10_none')
    a.slwi('r0', 'r29', 2).add('r3', 'r28', 'r0').lwz('r3', 0xC0, 'r3').mr('r4', 'r29').bl('dh_slot')
    a.stw('r29', 0, 'r31').cmpwi('r3', 0).blt('card_s10_dh')
    a.stw('r3', 0, 'r30').li('r3', 1).b('card_s10_out')
    L('card_s10_dh')
    fake('r11', 'r29')
    a.li('r0', 0).stw('r0', 0, 'r30').load_addr('r12', D).stw('r11', lay.CARD, 'r12').li('r3', 1).b('card_s10_out')
    L('card_s10_none')
    a.li('r3', 0)
    L('card_s10_out')
    a.leave(4)
    L('card_order')                                # an order slot showing the DH: his card
    a.cmpwi('r4', 4).blt('card_o').cmpwi('r4', 0x16).bge('card_o')
    a.enter(4).mr('r31', 'r5').mr('r30', 'r6').mr('r29', 'r3')
    a.bl(H.PRE_ENTRY).mr('r28', 'r3').cmpwi('r3', 0).beq('card_order_out')
    a.lwz('r4', 0, 'r31').slwi('r0', 'r4', 2).add('r3', 'r29', 'r0').lwz('r3', 0xC0, 'r3').bl('dh_slot')
    a.lwz('r0', 0, 'r30').cmpw('r3', 'r0').bne('card_order_out')
    a.lwz('r3', 0, 'r31')
    fake('r11', 'r3')
    a.load_addr('r12', D).stw('r11', lay.CARD, 'r12').li('r0', 0).stw('r0', 0, 'r30')
    L('card_order_out')
    a.mr('r3', 'r28').leave(4)
    L('card_o')
    a.b(H.PRE_ENTRY)

    L('card_read')                                 # the card reads our entry instead of the lineup's
    a.load_addr('r12', D).lwz('r11', lay.CARD, 'r12').cmpwi('r11', 0).beq('card_read_o')
    a.mr('r4', 'r11').li('r0', 0).stw('r0', lay.CARD, 'r12').b(H.CARD_READ.site + 4)
    L('card_read_o')
    stock(H.CARD_READ)

    # ============================================================== match (M) ================================
    L('m1_count')                                  # voice groups: N more slots per team while the bench is valid
    a.word(H.M1_COUNT.stock)
    a.load_addr('r12', D).lbz('r12', lay.VALID, 'r12').cmpwi('r12', 0).beq('m1c_out')
    a.li('r12', N).add('r0', 'r0', 'r12')
    L('m1c_out')
    a.b(H.M1_COUNT.site + 4)

    L('m1_id')                                     # slots 9.. read the bench record's id
    a.lbz('r12', 0x10, 'r30').extsb('r12', 'r12').cmpwi('r12', 9).blt('m1i_norm')
    a.lbz('r11', 0xE, 'r30').extsb('r11', 'r11').mulli('r11', 'r11', N).add('r12', 'r12', 'r11')
    a.addi('r12', 'r12', -9).mulli('r12', 'r12', REC_STRIDE).load_addr('r11', D + lay.REC).lhax('r12', 'r11', 'r12')
    a.cmpwi('r12', 0).blt('m1i_slot0').mr('r0', 'r12').b('m1i_out')
    L('m1i_slot0')                                 # an empty bench slot: slot 0's voice
    a.li('r4', 0)
    L('m1i_norm')
    a.word(H.M1_ID.stock)
    L('m1i_out')
    a.b(H.M1_ID.site + 4)

    L('m2')                                        # the batting pause menu: with "Substitute" while VALID
    a.cmpwi('r4', 0x5E).bne('m2_o')
    a.load_addr('r12', D).lbz('r11', lay.VALID, 'r12').cmpwi('r11', 0)
    a.addi('r12', 'r12', lay.MENU_ON).bne('m2_copy').addi('r12', 'r12', lay.MENU_OFF - lay.MENU_ON)
    L('m2_copy')
    a.load_addr('r11', H.BATTING_MENU)
    for i in range(0, 0x28, 4):
        a.lwz('r0', i, 'r12').stw('r0', i, 'r11')
    L('m2_o')
    stock(H.M2)

    for name, mode in (('m3_def', 1), ('m3_sub', 2)):
        L(name)                                    # jump table: Change the defense / Substitute -> our mode
        a.load_addr('r12', D).li('r11', mode).stb('r11', lay.MODE, 'r12').li('r11', 0)
        a.stb('r11', lay.NCHG, 'r12').stb('r11', lay.STEP, 'r12').stb('r11', lay.BD, 'r12')
        a.b(H.DEFENSE_CASE)

    L('m4')                                        # mode 2: the defense screen for the batting team
    a.load_addr('r12', D).lbz('r12', lay.MODE, 'r12').cmpwi('r12', 2).beq('m4_bat')
    a.lbz('r3', 0x2B, 'r3').b(H.M4.site + 4)
    L('m4_bat')
    a.lbz('r3', 0x2A, 'r3').b(H.M4.site + 4)

    L('m5')                                        # the screen's constructor: source map, bench list, bench count
    a.load_addr('r12', D).lwz('r11', 8, 'r28').stb('r11', lay.TEAM, 'r12')
    a.addi('r11', 'r12', lay.SRC).li('r10', 0)
    L('m5_src')
    a.stb('r10', 0, 'r11').addi('r11', 'r11', 1).addi('r10', 'r10', 1).cmpwi('r10', 9 + N).blt('m5_src')
    a.addi('r11', 'r12', lay.SCR).li('r10', 9)
    L('m5_scr')
    a.li('r0', -1).sth('r0', 0, 'r11').stb('r0', 0xC, 'r11')
    a.li('r0', 0).stw('r0', 4, 'r11').stw('r0', 8, 'r11').stb('r0', 0xD, 'r11')
    a.addi('r11', 'r11', ENTRY).addi('r10', 'r10', -1).cmpwi('r10', 0).bne('m5_scr')
    a.li('r0', 0).stb('r0', lay.NBEN, 'r12')
    a.lbz('r0', lay.VALID, 'r12').cmpwi('r0', 0).beq('m5_o')
    a.lbz('r0', lay.MODE, 'r12').cmpwi('r0', 0).beq('m5_o')
    # the Mii handles by record source: the 9 slots' registry ids (the game's table), then the bench's (BMII)
    a.lwz('r11', -0x2C8, 13).lbz('r10', lay.TEAM, 'r12').mulli('r10', 'r10', 0x24).add('r11', 'r11', 'r10')
    a.addi('r10', 'r12', lay.MIIH).li('r9', 9)
    L('m5_h9')
    a.lwz('r0', H.MII_IDS, 'r11').stw('r0', 4, 'r10').li('r0', 1).stb('r0', 0, 'r10')
    a.addi('r11', 'r11', 4).addi('r10', 'r10', 8).addi('r9', 'r9', -1).cmpwi('r9', 0).bne('m5_h9')
    a.lbz('r11', lay.TEAM, 'r12').mulli('r11', 'r11', 4 * N).add('r11', 'r11', 'r12').li('r9', N)
    L('m5_hb')
    a.lwz('r0', lay.BMII, 'r11').stw('r0', 4, 'r10').li('r0', 1).stb('r0', 0, 'r10')
    a.addi('r11', 'r11', 4).addi('r10', 'r10', 8).addi('r9', 'r9', -1).cmpwi('r9', 0).bne('m5_hb')
    a.lbz('r11', lay.TEAM, 'r12').mulli('r11', 'r11', N * REC_STRIDE).add('r11', 'r11', 'r12')
    a.addi('r11', 'r11', lay.REC)
    a.addi('r10', 'r12', lay.SCR).li('r9', 0)
    L('m5_loop')
    a.cmpwi('r9', N).bge('m5_miis')
    a.lha('r0', 0, 'r11').cmpwi('r0', 0).blt('m5_miis')
    a.sth('r0', 0, 'r10').addi('r0', 'r9', 9).stb('r0', 0xC, 'r10').lbz('r0', 0x8D, 'r11').stb('r0', 0xD, 'r10')
    a.addi('r9', 'r9', 1).stb('r9', lay.NBEN, 'r12')
    a.addi('r10', 'r10', ENTRY).addi('r11', 'r11', REC_STRIDE).b('m5_loop')
    L('m5_miis')                                   # a bench Mii's cell entry points at his handle (no count block)
    a.addi('r10', 'r12', lay.SCR).addi('r11', 'r12', lay.MIIH + 8 * 9).lbz('r9', lay.NBEN, 'r12')
    L('m5_mii')
    a.cmpwi('r9', 0).ble('m5_o')
    a.lwz('r0', 4, 'r11').cmpwi('r0', -1).beq('m5_mii_n').stw('r11', 4, 'r10')
    L('m5_mii_n')
    a.addi('r10', 'r10', ENTRY).addi('r11', 'r11', 8).addi('r9', 'r9', -1).b('m5_mii')
    L('m5_o')
    stock(H.M5)

    L('m6')                                        # the cell loop: 9 + the bench count
    a.load_addr('r12', D).lbz('r11', 0xC, 'r15').cmpwi('r11', 0).beq('m6_match')
    a.lbz('r11', lay.SEL_ON, 'r12').cmpwi('r11', 0).beq('m6_9')                     # the positions screen
    a.lbz('r9', 7, 'r15')
    count('r11', 'r9', 'r10', 'r12')
    a.addi('r11', 'r11', 9).cmpw('r18', 'r11').b(H.M6.site + 4)
    L('m6_match')
    a.lbz('r11', lay.VALID, 'r12').cmpwi('r11', 0).beq('m6_9')
    a.lbz('r11', lay.MODE, 'r12').cmpwi('r11', 0).beq('m6_9')
    a.lbz('r11', lay.NBEN, 'r12').addi('r11', 'r11', 9).cmpw('r18', 'r11').b(H.M6.site + 4)
    L('m6_9')
    stock(H.M6)

    for i, site in enumerate(H.CELL_DRAWS):
        L(f'm7_{i}')                               # the cell widgets: cells 9.. read our list
        a.lwz('r12', 0xD4, 'r3').cmpwi('r12', 9).bge(f'm7_{i}_swap')
        stock(site)
        L(f'm7_{i}_swap')
        a.enter(3).mr('r31', 'r3')
        a.bl('cellgrey')
        a.group('r30', 'r31', 'r12')
        a.lwz('r29', 8, 'r30')
        a.lbz('r0', 0xC, 'r30').cmpwi('r0', 0).beq(f'm7_{i}_scr')
        a.lbz('r3', 7, 'r30')                      # the positions screen: the team's pick entries
        fake('r12', 'r3')
        a.b(f'm7_{i}_set')
        L(f'm7_{i}_scr')
        a.load_addr('r12', D + lay.SCR)
        L(f'm7_{i}_set')
        a.stw('r12', 8, 'r30')
        a.mr('r3', 'r31').bl(f'm7_{i}_tramp')
        a.stw('r29', 8, 'r30')
        a.leave(3)
        L(f'm7_{i}_tramp')
        stock(site)

    def on_bench(reg, no, tmp, dreg):
        """Branch to ``no`` unless cursor index ``reg`` is a bench cell of the defense screen (dreg = D)."""
        a.cmpwi(reg, BENCH_CELL).blt(no).lbz(tmp, lay.NBEN, dreg).addi(tmp, tmp, BENCH_CELL).cmpw(reg, tmp).bge(no)

    L('cellgrey')                                  # a bench cell's base colour: grey, dark once subbed out
    a.group('r11', 'r3', 'r12')
    a.lbz('r0', 0xC, 'r11').cmpwi('r0', 0).bne('cg_grey')
    a.load_addr('r12', D).lwz('r10', 0xD4, 'r3').add('r10', 'r10', 'r12').lbz('r10', lay.SRC, 'r10')
    a.cmpwi('r10', 9).blt('cg_grey')
    a.lbz('r9', lay.TEAM, 'r12').mulli('r9', 'r9', N).add('r9', 'r9', 'r10').add('r9', 'r9', 'r12')
    a.lbz('r0', lay.OUT - 9, 'r9').cmpwi('r0', 0).beq('cg_grey')
    a.grey('r3', 'r12', DARK).blr()
    L('cg_grey')
    a.grey('r3', 'r12').blr()

    L('dh_cell')                                   # (cell widget r3) -> 0 plain, 1 the DH's target, 2 the DH,
    if not DH:                                     # 3 bench 0 without a DH, 4 the batting team's FO
        a.li('r3', 0).blr()                        # the DH switch off: no cell is ever marked
    a.enter(4).mr('r31', 'r3').load_addr('r29', D)
    a.group('r30', 'r31', 'r12')
    a.lwz('r28', 0xD4, 'r31')
    a.lbz('r0', 0xC, 'r30').cmpwi('r0', 0).beq('dhc_match')
    a.lbz('r0', lay.SEL_ON, 'r29').cmpwi('r0', 0).beq('dhc_none')
    a.lwz('r3', 8, 'r30').lbz('r4', 7, 'r30').bl('dh_slot').mr('r27', 'r3')
    a.cmpwi('r28', 9).bne('dhc_pfield')
    a.cmpwi('r27', 0).blt('dhc_off').b('dhc_dh')
    L('dhc_pfield')
    a.cmpwi('r27', 0).blt('dhc_none').b('dhc_target')
    L('dhc_match')
    a.lbz('r0', lay.VALID, 'r29').cmpwi('r0', 0).beq('dhc_none')
    a.lbz('r0', lay.MODE, 'r29').cmpwi('r0', 0).beq('dhc_none')
    a.lbz('r9', lay.TEAM, 'r29').add('r9', 'r9', 'r29').lbz('r27', lay.DHFOR, 'r9').extsb('r27', 'r27')
    a.cmpwi('r27', 0).bge('dhc_on')
    a.cmpwi('r28', 9).beq('dhc_off').b('dhc_none')
    L('dhc_on')
    a.lbz('r0', lay.MODE, 'r29').cmpwi('r0', 1).bne('dhc_bat')
    a.cmpwi('r28', 9).beq('dhc_dh')
    L('dhc_target')
    a.cmpwi('r28', 9).bge('dhc_none')
    a.lwz('r9', 8, 'r30').slwi('r0', 'r27', 4).add('r9', 'r9', 'r0').lbz('r0', 0xC, 'r9').extsb('r0', 'r0')
    a.cmpw('r0', 'r28').bne('dhc_none').li('r3', 1).b('dhc_out')
    L('dhc_bat')
    a.cmpwi('r28', 9).beq('dhc_fo').bgt('dhc_none')
    a.lwz('r9', 8, 'r30').slwi('r0', 'r27', 4).add('r9', 'r9', 'r0').lbz('r0', 0xC, 'r9').extsb('r0', 'r0')
    a.cmpw('r0', 'r28').bne('dhc_none')
    L('dhc_dh')
    a.li('r3', 2).b('dhc_out')
    L('dhc_off')
    a.li('r3', 3).b('dhc_out')
    L('dhc_fo')
    a.li('r3', 4).b('dhc_out')
    L('dhc_none')
    a.li('r3', 0)
    L('dhc_out')
    a.leave(4)

    L('num_cell')                                  # (cell widget r3) -> the batting-order spot 1..9, 0 none
    a.enter(4).mr('r31', 'r3').load_addr('r29', D)
    a.group('r30', 'r31', 'r12')
    a.lbz('r0', 0xC, 'r30').cmpwi('r0', 0).bne('nc_none')
    a.lbz('r0', lay.VALID, 'r29').cmpwi('r0', 0).beq('nc_none')
    a.lbz('r0', lay.MODE, 'r29').cmpwi('r0', 0).beq('nc_none')
    a.lbz('r9', lay.TEAM, 'r29').add('r9', 'r9', 'r29').lbz('r27', lay.DHFOR, 'r9').extsb('r27', 'r27')
    a.lwz('r10', 0xD4, 'r31').cmpwi('r10', 9).blt('nc_field')
    a.bne('nc_none')                               # bench 0 (the DH) when fielding
    a.lbz('r0', lay.MODE, 'r29').cmpwi('r0', 1).bne('nc_none')
    a.cmpwi('r27', 0).blt('nc_none').mr('r28', 'r27').b('nc_slot')
    L('nc_field')
    a.lwz('r11', 8, 'r30').li('r28', 0)
    L('nc_find')
    a.lbz('r0', 0xC, 'r11').extsb('r0', 'r0').cmpw('r0', 'r10').beq('nc_found')
    a.addi('r11', 'r11', ENTRY).addi('r28', 'r28', 1).cmpwi('r28', 9).blt('nc_find').b('nc_none')
    L('nc_found')
    a.lbz('r0', lay.MODE, 'r29').cmpwi('r0', 1).bne('nc_slot')
    a.cmpw('r28', 'r27').beq('nc_none')            # the DH's target does not bat
    L('nc_slot')
    a.bl(H.GAME).lbz('r4', 0x29, 'r3').lbz('r0', lay.TEAM, 'r29').xor('r4', 'r4', 'r0')
    a.mulli('r4', 'r4', 0x28).lwz('r9', -0x15A8, 13).add('r9', 'r9', 'r4').addi('r9', 'r9', 0xC).li('r3', 0)
    L('nc_loop')
    a.lha('r0', 0, 'r9').cmpw('r0', 'r28').beq('nc_hit')
    a.addi('r9', 'r9', 4).addi('r3', 'r3', 1).cmpwi('r3', 9).blt('nc_loop').b('nc_none')
    L('nc_hit')
    a.addi('r3', 'r3', 1).b('nc_out')
    L('nc_none')
    a.li('r3', 0)
    L('nc_out')
    a.leave(4)

    L('run_cell')                                  # (cell widget r3) -> the base 1..3 of a runner's cell, 0 none
    a.lwz('r10', 0xD4, 'r3').cmpwi('r10', 9).bge('rc_none')
    a.group('r11', 'r3', 'r12')
    a.lbz('r0', 0xC, 'r11').cmpwi('r0', 0).bne('rc_none')
    a.load_addr('r12', D).lbz('r0', lay.VALID, 'r12').cmpwi('r0', 0).beq('rc_none')
    a.lbz('r0', lay.MODE, 'r12').cmpwi('r0', 2).bne('rc_none')
    a.lwz('r11', 8, 'r11').li('r9', 0)
    L('rc_find')
    a.lbz('r0', 0xC, 'r11').extsb('r0', 'r0').cmpw('r0', 'r10').beq('rc_slot')
    a.addi('r11', 'r11', ENTRY).addi('r9', 'r9', 1).cmpwi('r9', 9).blt('rc_find').b('rc_none')
    L('rc_slot')
    a.load_addr('r12', H.RUNNERS).li('r3', 1)
    L('rc_loop')
    a.slwi('r0', 'r3', 2).lwzx('r11', 'r12', 'r0').cmpwi('r11', 0).beq('rc_next')
    a.lbz('r0', 0x176, 'r11').cmpwi('r0', 1).bne('rc_next')
    a.lha('r0', 0x28, 'r11').cmpw('r0', 'r9').beq('rc_out')
    L('rc_next')
    a.addi('r3', 'r3', 1).cmpwi('r3', 4).blt('rc_loop')
    L('rc_none')
    a.li('r3', 0)
    L('rc_out')
    a.blr()

    MTX, COL, WS, LF = 0x20, 0x50, 0x68, 0x80
    L('label')                                     # (widget r3, text r4 or 0, colour r5, element r6, node r7, f1 dx)
    a.stwu('r1', -LF, 'r1').mflr('r0').stw('r0', LF + 4, 'r1').stw('r31', LF - 4, 'r1').stw('r30', LF - 8, 'r1')
    a.mr('r31', 'r3').mr('r30', 'r4').stw('r6', WS + 8, 'r1').stw('r7', WS + 12, 'r1')
    for i in range(0, 0x30, 4):                    # the widget's matrix, shifted by dx
        a.lwz('r0', 0x60 + i, 'r31').stw('r0', MTX + i, 'r1')
    a.lfs('f0', MTX + 0xC, 'r1').fadds('f0', 'f0', 'f1').stfs('f0', MTX + 0xC, 'r1')
    a.lwz('r0', 0xA4, 'r31').stw('r0', COL, 'r1')
    a.stw('r5', COL + 4, 'r1').stw('r5', COL + 8, 'r1').stw('r5', COL + 0xC, 'r1')
    a.lwz('r0', 0xB4, 'r31').stw('r0', COL + 0x10, 'r1')
    a.addi('r0', 'r1', MTX).stw('r0', 8, 'r1').addi('r0', 'r1', COL).stw('r0', 0xC, 'r1')
    a.li('r0', 0).stw('r0', 0x10, 'r1').stw('r0', 0x1C, 'r1').li('r0', -1).stw('r0', 0x14, 'r1')
    a.lbz('r0', 0xC3, 'r31').stw('r0', 0x18, 'r1')
    a.cmpwi('r30', 0).beq('label_pic')
    a.mr('r3', 'r30').li('r4', -1).li('r5', 1).li('r6', 0)
    a.lwz('r7', 0xB8, 'r31').lwz('r8', 0xBC, 'r31').li('r9', 0).li('r10', DH_TEXT_ELEMENT).bl(H.TEXT)
    a.b('label_out')
    L('label_pic')                                 # a layout element's node, with the widget's own layout file
    a.lwz('r3', 0xB8, 'r31')
    a.lbz('r0', -0x244C, 13).stb('r0', WS, 'r1').lbz('r0', 0x28, 'r3').stb('r0', WS + 1, 'r1')
    a.lwz('r0', 0x20, 'r3').stw('r0', WS + 4, 'r1')
    a.lbz('r0', 0xC3, 'r31').cmpwi('r0', 0).beq('label_ws')
    a.li('r0', 1).stb('r0', -0x244C, 13).stb('r0', 0x28, 'r3').lwz('r0', -0x7F50, 2).stw('r0', 0x20, 'r3')
    L('label_ws')
    a.li('r4', 0).lwz('r5', WS + 8, 'r1').addi('r6', 'r1', MTX).addi('r7', 'r1', COL)
    a.lwz('r8', WS + 12, 'r1').mr('r9', 'r8').lwz('r10', 0xBC, 'r31').bl(H.ELEMENT_DRAW)
    a.lwz('r3', 0xB8, 'r31')
    a.lbz('r0', WS, 'r1').stb('r0', -0x244C, 13).lbz('r0', WS + 1, 'r1').stb('r0', 0x28, 'r3')
    a.lwz('r0', WS + 4, 'r1').stw('r0', 0x20, 'r3')
    L('label_out')
    a.lwz('r31', LF - 4, 'r1').lwz('r30', LF - 8, 'r1').lwz('r0', LF + 4, 'r1').mtlr('r0')
    a.addi('r1', 'r1', LF).blr()

    L('m7_base')                                   # the cell base: colours, then "DH" / "FO" / base / order labels
    a.stwu('r1', -0x20, 'r1').mflr('r0').stw('r0', 0x24, 'r1').stw('r31', 0x1C, 'r1').stw('r30', 0x18, 'r1')
    a.mr('r31', 'r3').bl('dh_cell').mr('r30', 'r3')
    a.lwz('r0', 0xD4, 'r31').cmpwi('r0', 9).blt('m7b_field')
    a.mr('r3', 'r31').bl('cellgrey').b('m7b_draw')
    L('m7b_field')
    a.cmpwi('r30', 1).bne('m7b_white')
    a.grey('r31', 'r12').b('m7b_draw')             # the DH's target: greyed
    L('m7b_white')
    a.lwz('r0', 0x94, 'r31').lis('r12', GREY >> 16).ori('r12', 'r12', GREY & 0xFFFF).cmpw('r0', 'r12').bne('m7b_draw')
    a.grey('r31', 'r12', WHITE)
    L('m7b_draw')
    a.mr('r3', 'r31').bl('m7_base_o')
    a.lbz('r0', 0xC2, 'r31').cmpwi('r0', 0).beq('m7b_out')
    a.cmpwi('r30', 4).beq('m7b_fo')
    a.cmpwi('r30', 2).blt('m7b_run')
    a.lis('r5', WHITE >> 16).beq('m7b_dh')
    a.lis('r5', GREY >> 16).ori('r5', 'r5', GREY & 0xFFFF)                               # dimmed: no DH
    L('m7b_dh')
    a.load_addr('r12', D).lfs('f1', lay.DHDX, 'r12').li('r7', 0)
    a.lwz('r0', 0xD4, 'r31').cmpwi('r0', 9).bge('m7b_dhdraw')
    a.lfs('f1', lay.NUMDX, 'r12').li('r7', DH_ABOVE_NODE)
    L('m7b_dhdraw')
    a.li('r4', 0).mr('r3', 'r31').li('r6', DH_ELEMENT).bl('label')
    a.b('m7b_run')
    L('m7b_fo')
    a.load_addr('r12', D).lfs('f1', lay.DHDX, 'r12').li('r4', 0).lis('r5', WHITE >> 16).mr('r3', 'r31')
    a.li('r6', FO_ELEMENT).li('r7', -1).bl('label')
    L('m7b_run')
    a.mr('r3', 'r31').bl('run_cell').cmpwi('r3', 0).beq('m7b_num')
    a.slwi('r3', 'r3', 3).load_addr('r4', D + lay.BASETXT - 8).add('r4', 'r4', 'r3')
    a.load_addr('r12', D).lfs('f1', lay.BASEDX, 'r12').lis('r5', WHITE >> 16).mr('r3', 'r31').bl('label')
    L('m7b_num')
    a.mr('r3', 'r31').bl('num_cell').cmpwi('r3', 0).beq('m7b_out')
    a.addi('r7', 'r3', -1).li('r6', NUM_ELEMENT).li('r4', 0).lis('r5', WHITE >> 16).mr('r3', 'r31')
    a.load_addr('r12', D).lfs('f1', lay.NUMDX, 'r12').bl('label')
    L('m7b_out')
    a.li('r3', 0).lwz('r31', 0x1C, 'r1').lwz('r30', 0x18, 'r1').lwz('r0', 0x24, 'r1').mtlr('r0')
    a.addi('r1', 'r1', 0x20).blr()
    L('m7_base_o')
    stock(H.CELL_BASE)

    L('balloon')                                   # the info balloon: a bench cell's entry from our list
    a.load_addr('r12', D).lbz('r11', lay.VALID, 'r12').cmpwi('r11', 0).beq('balloon_o')
    a.lbz('r11', lay.MODE, 'r12').cmpwi('r11', 0).beq('balloon_o')
    a.group('r10', 'r3', 'r11').cmpwi('r10', 0).beq('balloon_o').addi('r10', 'r10', -8)
    a.lwz('r11', 0x8C, 'r10').lwz('r0', 0xCC, 'r3').cmpwi('r11', 0).bge('balloon_held')
    a.cmpwi('r0', 0).bne('balloon_o').lwz('r11', 0x88, 'r10').b('balloon_idx')
    L('balloon_held')
    a.cmpwi('r0', 0).beq('balloon_idx').lwz('r11', 0x88, 'r10')
    L('balloon_idx')
    on_bench('r11', 'balloon_o', 'r9', 'r12')
    a.enter(2).mr('r31', 'r10').lwz('r30', 0x24, 'r31')
    a.load_addr('r12', D + lay.SCR).stw('r12', 0x24, 'r31')
    a.bl('balloon_o')
    a.stw('r30', 0x24, 'r31').leave(2)
    L('balloon_o')
    stock(H.BALLOON)

    L('m8_v')                                      # D-pad up / down (screen r3, direction r4)
    a.load_addr('r12', D).lbz('r11', lay.VALID, 'r12').cmpwi('r11', 0).beq('m8v_o')
    a.lbz('r11', lay.MODE, 'r12').cmpwi('r11', 0).beq('m8v_o')
    a.lwz('r11', 0x88, 'r3')
    on_bench('r11', 'm8v_field', 'r10', 'r12')
    if DH:
        a.cmpwi('r11', BENCH_CELL).bne('m8v_col')
        a.cmpwi('r4', 0).bge('m8v_stay').li('r11', DH_UP + 2).b('m8v_set')           # the DH cell: up to 1B
        L('m8v_col')
    a.add('r11', 'r11', 'r4').cmpwi('r11', BENCH_CELL + COL0).blt('m8v_stay').cmpw('r11', 'r10').bge('m8v_stay')
    L('m8v_set')
    a.stw('r11', 0x88, 'r3')
    L('m8v_stay')
    a.li('r0', 0).stb('r0', 0x7C, 'r3').blr()
    L('m8v_field')
    if DH:
        a.cmpwi('r4', 0).blt('m8v_o').lbz('r10', lay.NBEN, 'r12').cmpwi('r10', 0).beq('m8v_o')
        for pos in DH_FROM:
            a.cmpwi('r11', pos + 2).beq('m8v_dh')
        a.b('m8v_o')
        L('m8v_dh')
        a.li('r11', BENCH_CELL).b('m8v_set')
    L('m8v_o')
    a.b(H.VPAD_FN)

    L('m8_h')                                      # D-pad left / right
    a.load_addr('r12', D).lbz('r11', lay.VALID, 'r12').cmpwi('r11', 0).beq('m8h_o')
    a.lbz('r11', lay.MODE, 'r12').cmpwi('r11', 0).beq('m8h_o')
    a.lwz('r11', 0x88, 'r3')
    on_bench('r11', 'm8h_field', 'r10', 'r12')
    if DH:
        a.cmpwi('r11', BENCH_CELL).bne('m8h_col')
        a.cmpwi('r4', 0).bge('m8h_stay').li('r0', DH_LEFT + 2).b('m8h_set')
        L('m8h_col')
    a.cmpwi('r4', 0).blt('m8h_stay')
    a.addi('r11', 'r11', -BENCH_CELL)
    for k in range(COL0, N):
        nxt = uniq('m8b')
        a.cmpwi('r11', k).bne(nxt).li('r0', COLUMN_BACK[k] + 2).b('m8h_set')
        L(nxt)
    a.b('m8h_stay')
    L('m8h_field')
    a.cmpwi('r4', 0).bge('m8h_o').lbz('r10', lay.NBEN, 'r12').cmpwi('r10', COL0 + 1).blt('m8h_o')
    for pos, k in COLUMN:
        nxt = uniq('m8l')
        a.cmpwi('r11', pos + 2).bne(nxt).li('r11', k).b('m8h_bench')
        L(nxt)
    a.b('m8h_o')
    L('m8h_bench')
    a.cmpw('r11', 'r10').blt('m8h_in').addi('r11', 'r10', -1)
    L('m8h_in')
    a.addi('r0', 'r11', BENCH_CELL)
    L('m8h_set')
    a.stw('r0', 0x88, 'r3')
    L('m8h_stay')
    a.li('r0', 0).stb('r0', 0x7C, 'r3').blr()
    L('m8h_o')
    a.b(H.HPAD_FN)

    L('m9')                                        # A on the defense screen (screen r3): bench swaps
    a.enter(6).mr('r31', 'r3').load_addr('r28', D)
    a.lbz('r0', lay.VALID, 'r28').cmpwi('r0', 0).beq('m9_orig')
    a.lbz('r0', lay.MODE, 'r28').cmpwi('r0', 0).beq('m9_orig')
    a.lwz('r30', 0x88, 'r31').lwz('r29', 0x8C, 'r31')                                # hover, held
    a.lbz('r11', lay.TEAM, 'r28').add('r11', 'r11', 'r28').lbz('r0', lay.DHFOR, 'r11').extsb('r0', 'r0')
    a.li('r11', 0).cmpwi('r0', 0).blt('m9_dhs').lbz('r11', lay.MODE, 'r28')
    L('m9_dhs')
    a.stw('r11', 0x1C, 'r1')                       # 0x1C: the mode while a DH is set, else 0
    a.cmpwi('r11', 2).bne('m9_nolock')
    a.cmpwi('r30', BENCH_CELL).beq('m9_fail').cmpwi('r29', BENCH_CELL).beq('m9_fail')   # batting: the DH cell locked
    L('m9_nolock')
    a.cmpwi('r29', 0).bge('m9_picked')
    on_bench('r30', 'm9_orig', 'r10', 'r28')
    a.stw('r30', 0x8C, 'r31').addi('r0', 'r30', -BENCH_CELL).slwi('r0', 'r0', 4).add('r9', 'r28', 'r0')
    a.addi('r3', 'r31', 0x94).lha('r4', lay.SCR, 'r9').bl(H.SET_ENTRY)
    a.addi('r0', 'r30', -BENCH_CELL).slwi('r0', 'r0', 4).add('r9', 'r28', 'r0')
    a.lwz('r0', lay.SCR + 4, 'r9').stw('r0', 0x98, 'r31')                              # a Mii's handle: his face
    a.li('r0', 0).stb('r0', 0xA0, 'r31').li('r3', 1).b('m9_out')
    L('m9_picked')
    a.cmpwi('r29', BENCH_CELL).blt('m9_p2')
    a.cmpw('r29', 'r30').beq('m9_drop')
    a.cmpwi('r30', BENCH_CELL).bge('m9_bb')
    a.mr('r27', 'r29').b('m9_swap')                # a bench player held, dropped on a field cell
    L('m9_p2')
    a.cmpwi('r30', BENCH_CELL).blt('m9_both')
    a.mr('r27', 'r30').mr('r30', 'r29').b('m9_swap')                                  # a fielder held, on a bench cell
    L('m9_both')
    a.lbz('r0', lay.MODE, 'r28').cmpwi('r0', 2).beq('m9_fail')                        # batting: no field swaps
    a.b('m9_orig')
    L('m9_bb')                                     # bench <-> bench
    a.lwz('r0', 0x1C, 'r1').cmpwi('r0', 1).bne('m9_bb_go')
    a.cmpwi('r29', BENCH_CELL).bne('m9_bb_h').mr('r9', 'r30').b('m9_bb_new')
    L('m9_bb_h')
    a.cmpwi('r30', BENCH_CELL).bne('m9_bb_go').mr('r9', 'r29')
    L('m9_bb_new')                                 # a new DH from the bench: never one already subbed out
    a.addi('r9', 'r9', 9 - BENCH_CELL).add('r9', 'r9', 'r28').lbz('r0', lay.SRC, 'r9')
    a.cmpwi('r0', 9).blt('m9_fail').beq('m9_bb_go')
    a.lbz('r11', lay.TEAM, 'r28').mulli('r11', 'r11', N).add('r11', 'r11', 'r0').add('r11', 'r11', 'r28')
    a.lbz('r0', lay.OUT - 9, 'r11').cmpwi('r0', 0).bne('m9_fail')
    L('m9_bb_go')
    a.addi('r26', 'r29', -BENCH_CELL).addi('r27', 'r30', -BENCH_CELL)
    a.slwi('r9', 'r26', 4).add('r9', 'r9', 'r28').slwi('r10', 'r27', 4).add('r10', 'r10', 'r28')
    a.lha('r0', lay.SCR, 'r9').lha('r11', lay.SCR, 'r10').sth('r11', lay.SCR, 'r9').sth('r0', lay.SCR, 'r10')
    a.lbz('r0', lay.SCR + 0xD, 'r9').lbz('r11', lay.SCR + 0xD, 'r10')
    a.stb('r11', lay.SCR + 0xD, 'r9').stb('r0', lay.SCR + 0xD, 'r10')
    a.lwz('r0', lay.SCR + 4, 'r9').lwz('r11', lay.SCR + 4, 'r10')
    a.stw('r11', lay.SCR + 4, 'r9').stw('r0', lay.SCR + 4, 'r10')
    a.add('r9', 'r28', 'r26').add('r10', 'r28', 'r27')
    a.lbz('r0', lay.SRC + 9, 'r9').lbz('r11', lay.SRC + 9, 'r10').stb('r11', lay.SRC + 9, 'r9').stb('r0', lay.SRC + 9, 'r10')
    a.b('m9_drop')
    L('m9_swap')                                   # bench slot r27 - BENCH_CELL <-> field position r30 - 2
    a.addi('r27', 'r27', -BENCH_CELL)
    a.lwz('r0', 0x1C, 'r1').cmpwi('r0', 1).bne('m9_nodh')
    a.cmpwi('r27', 0).beq('m9_fresh')              # bench 0 (the DH) was never out; the old DH elsewhere is
    a.add('r9', 'r28', 'r27').lbz('r0', lay.SRC + 9, 'r9').cmpwi('r0', 9).beq('m9_fail')
    L('m9_nodh')
    a.add('r9', 'r28', 'r27').lbz('r0', lay.SRC + 9, 'r9').cmpwi('r0', 9).blt('m9_fresh')
    a.lbz('r11', lay.TEAM, 'r28').mulli('r11', 'r11', N).add('r11', 'r11', 'r0').add('r11', 'r11', 'r28')
    a.lbz('r0', lay.OUT - 9, 'r11').cmpwi('r0', 0).bne('m9_fail')                     # no re-entry
    L('m9_fresh')
    a.addi('r26', 'r30', -2).lwz('r10', 0x24, 'r31').li('r9', 0)
    L('m9_find')
    a.cmpwi('r9', 9).bge('m9_fail')
    a.lbz('r0', 0xC, 'r10').extsb('r0', 'r0').cmpw('r0', 'r26').beq('m9_found')
    a.addi('r10', 'r10', ENTRY).addi('r9', 'r9', 1).b('m9_find')
    L('m9_found')                                  # slot r9, entry r10: never the captain (unless the DH bats for him)
    a.lwz('r11', -0x15A8, 13).lbz('r0', lay.TEAM, 'r28').slwi('r0', 'r0', 2).lwzx('r0', 'r11', 'r0')
    a.cmpw('r0', 'r9').bne('m9_notcap')
    a.lwz('r0', 0x1C, 'r1').cmpwi('r0', 2).bne('m9_fail')
    a.lbz('r11', lay.TEAM, 'r28').add('r11', 'r11', 'r28').lbz('r0', lay.DHFOR, 'r11').extsb('r0', 'r0')
    a.cmpw('r0', 'r9').bne('m9_fail')
    L('m9_notcap')
    a.stw('r9', 0x10, 'r1').stw('r10', 0x14, 'r1')
    a.lha('r0', 0, 'r10').sth('r0', 0x18, 'r1').lbz('r0', 0xD, 'r10').stb('r0', 0x1A, 'r1')
    a.slwi('r26', 'r27', 4).add('r26', 'r26', 'r28')
    a.mr('r3', 'r10').lha('r4', lay.SCR, 'r26').bl(H.SET_ENTRY)
    a.lwz('r10', 0x14, 'r1').lbz('r0', lay.SCR + 0xD, 'r26').stb('r0', 0xD, 'r10')
    a.lha('r0', 0x18, 'r1').sth('r0', lay.SCR, 'r26').lbz('r0', 0x1A, 'r1').stb('r0', lay.SCR + 0xD, 'r26')
    a.lwz('r9', 0x10, 'r1').add('r11', 'r28', 'r9').add('r12', 'r28', 'r27')
    a.lbz('r0', lay.SRC, 'r11').lbz('r10', lay.SRC + 9, 'r12').stb('r10', lay.SRC, 'r11').stb('r0', lay.SRC + 9, 'r12')
    # the Mii handles follow the sources (SET_ENTRY released and cleared the field entry's own reference)
    a.lwz('r9', 0x10, 'r1').add('r11', 'r28', 'r9').lbz('r0', lay.SRC, 'r11')
    a.slwi('r0', 'r0', 3).add('r11', 'r28', 'r0').addi('r11', 'r11', lay.MIIH)
    a.lwz('r0', 4, 'r11').cmpwi('r0', -1).beq('m9_h_bench').lwz('r10', 0x14, 'r1').stw('r11', 4, 'r10')
    L('m9_h_bench')
    a.add('r11', 'r28', 'r27').lbz('r0', lay.SRC + 9, 'r11')
    a.slwi('r0', 'r0', 3).add('r11', 'r28', 'r0').addi('r11', 'r11', lay.MIIH)
    a.lwz('r0', 4, 'r11').cmpwi('r0', -1).bne('m9_h_set').li('r11', 0)
    L('m9_h_set')
    a.stw('r11', lay.SCR + 4, 'r26')
    L('m9_drop')
    a.li('r0', -1).stw('r0', 0x8C, 'r31').addi('r3', 'r31', 0x94).li('r4', -1).bl(H.SET_ENTRY)
    a.li('r3', 1).b('m9_out')
    L('m9_fail')
    a.li('r3', 0).b('m9_out')
    L('m9_orig')
    a.mr('r3', 'r31').bl(H.SWAP_FN)
    L('m9_out')
    a.leave(6)

    L('m10')                                       # the info balloon's id for a hovered bench cell
    a.load_addr('r12', D).lwz('r11', 0x88, 'r27')
    on_bench('r11', 'm10_o', 'r10', 'r12')
    a.lwz('r10', 0x8C, 'r27').cmpwi('r10', 0).bge('m10_o')
    a.addi('r11', 'r11', -BENCH_CELL).slwi('r11', 'r11', 4).add('r11', 'r11', 'r12')
    a.lha('r11', lay.SCR, 'r11').sth('r11', 0x5A, 'r27')
    L('m10_o')
    stock(H.M10)

    L('m11')                                       # OK: the records follow the source map
    a.enter(6).mr('r31', 'r3').bl(H.APPLY_FN)
    a.load_addr('r30', D)
    a.lbz('r0', lay.VALID, 'r30').cmpwi('r0', 0).beq('m11_o')
    a.lbz('r0', lay.MODE, 'r30').cmpwi('r0', 0).beq('m11_o')
    a.lbz('r29', lay.TEAM, 'r30')
    a.lwz('r28', -0x2C8, 13).mulli('r0', 'r29', 0x4FE).add('r28', 'r28', 'r0')      # the team's 9 records
    a.li('r27', 0)
    L('m11_snap')                                  # SCRATCH[i] = record i (9 roster, then the bench)
    a.cmpwi('r27', 9 + N).bge('m11_apply')
    a.cmpwi('r27', 9).bge('m11_snapb')
    a.mulli('r4', 'r27', RECORD).add('r4', 'r4', 'r28').b('m11_snapc')
    L('m11_snapb')
    a.mulli('r4', 'r29', N).add('r4', 'r4', 'r27').addi('r4', 'r4', -9).mulli('r4', 'r4', REC_STRIDE)
    a.addi('r4', 'r4', lay.REC).add('r4', 'r4', 'r30')
    L('m11_snapc')
    a.mulli('r3', 'r27', REC_STRIDE).addi('r3', 'r3', lay.SCRATCH).add('r3', 'r3', 'r30').li('r5', RECORD).bl(H.MEMCPY)
    a.addi('r27', 'r27', 1).b('m11_snap')
    L('m11_apply')
    a.li('r27', 0).li('r26', 0)
    L('m11_ap')                                    # roster slot i <- SCRATCH[SRC[i]] when it changed
    a.cmpwi('r27', 9).bge('m11_bench')
    a.add('r11', 'r30', 'r27').lbz('r4', lay.SRC, 'r11').cmpw('r4', 'r27').beq('m11_next')
    a.mulli('r4', 'r4', REC_STRIDE).addi('r4', 'r4', lay.SCRATCH).add('r4', 'r4', 'r30')
    a.mulli('r3', 'r27', RECORD).add('r3', 'r3', 'r28').li('r5', RECORD).bl(H.MEMCPY)
    a.add('r11', 'r30', 'r26').stb('r27', lay.CHG, 'r11').addi('r26', 'r26', 1)
    a.lbz('r0', lay.MODE, 'r30').cmpwi('r0', 1).bne('m11_ph')
    a.add('r11', 'r30', 'r29').lbz('r0', lay.DHFOR, 'r11').extsb('r0', 'r0').cmpwi('r0', 0).blt('m11_fresh')
    a.add('r11', 'r30', 'r27').lbz('r0', lay.SRC, 'r11').cmpwi('r0', 9).ble('m11_next')  # the DH's record: stamina kept
    a.b('m11_fresh')
    L('m11_ph')
    a.lbz('r0', lay.MODE, 'r30').cmpwi('r0', 2).bne('m11_fresh')
    a.add('r11', 'r30', 'r29').lbz('r0', lay.DHFOR, 'r11').extsb('r0', 'r0')
    a.cmpw('r0', 'r27').beq('m11_next')
    L('m11_fresh')                                 # a fresh player: full stamina, no pitches thrown
    a.mr('r3', 'r29').mr('r4', 'r27').bl(H.MAX_STAMINA)
    a.lwz('r11', -0x1570, 13).mulli('r0', 'r29', 0x120).add('r11', 'r11', 'r0')
    a.slwi('r0', 'r27', 5).add('r11', 'r11', 'r0').sth('r3', 0x358, 'r11')
    a.lwz('r11', -0x163C, 13).mulli('r0', 'r29', 0x12).add('r11', 'r11', 'r0')
    a.slwi('r0', 'r27', 1).add('r11', 'r11', 'r0').li('r0', 0).sth('r0', 0x60, 'r11')
    L('m11_next')
    a.addi('r27', 'r27', 1).b('m11_ap')
    L('m11_bench')                                 # bench slot k <- SCRATCH[SRC[9 + k]]; NOUT = who came out
    a.cmpwi('r27', 9 + N).bge('m11_out_copy')
    a.add('r11', 'r30', 'r27').lbz('r4', lay.SRC, 'r11')
    a.addi('r12', 'r27', lay.NOUT - 9).li('r0', 1).cmpwi('r4', 9).bge('m11_bold')
    a.cmpwi('r27', 9).bne('m11_setout')
    a.lbz('r10', lay.MODE, 'r30').cmpwi('r10', 1).bne('m11_setout')
    a.add('r10', 'r30', 'r29').lbz('r10', lay.DHFOR, 'r10').extsb('r10', 'r10').cmpwi('r10', 0).blt('m11_setout')
    a.li('r0', 0).b('m11_setout')                  # fielding: the DH's target to bench 0 is not "out"
    L('m11_bold')
    a.mulli('r10', 'r29', N).add('r10', 'r10', 'r4').add('r10', 'r10', 'r30').lbz('r0', lay.OUT - 9, 'r10')
    L('m11_setout')
    a.stbx('r0', 'r30', 'r12')
    a.cmpw('r4', 'r27').beq('m11_bnext')
    a.mulli('r4', 'r4', REC_STRIDE).addi('r4', 'r4', lay.SCRATCH).add('r4', 'r4', 'r30')
    a.mulli('r3', 'r29', N).add('r3', 'r3', 'r27').addi('r3', 'r3', -9).mulli('r3', 'r3', REC_STRIDE)
    a.addi('r3', 'r3', lay.REC).add('r3', 'r3', 'r30').li('r5', RECORD).bl(H.MEMCPY)
    L('m11_bnext')
    a.addi('r27', 'r27', 1).b('m11_bench')
    L('m11_out_copy')                              # fielding with a DH: the old DH went out when he left slot 0
    a.add('r11', 'r30', 'r29').lbz('r0', lay.DHFOR, 'r11').extsb('r0', 'r0').cmpwi('r0', 0).blt('m11_nodh')
    a.lbz('r0', lay.MODE, 'r30').cmpwi('r0', 1).bne('m11_nodh')
    a.lbz('r0', lay.SRC + 9, 'r30').cmpwi('r0', 9).beq('m11_nodh')
    a.li('r27', 1)
    L('m11_dh')
    a.cmpwi('r27', N).bge('m11_nodh')
    a.add('r11', 'r30', 'r27').lbz('r0', lay.SRC + 9, 'r11').cmpwi('r0', 9).bne('m11_dhn')
    a.li('r0', 1).stb('r0', lay.NOUT, 'r11')
    L('m11_dhn')
    a.addi('r27', 'r27', 1).b('m11_dh')
    L('m11_nodh')                                  # the Mii registry ids follow the records: slots, then the bench
    a.lwz('r11', -0x2C8, 13).mulli('r0', 'r29', 0x24).add('r11', 'r11', 'r0').li('r27', 0)
    L('m11_mii')
    a.add('r12', 'r30', 'r27').lbz('r0', lay.SRC, 'r12').slwi('r0', 'r0', 3).add('r12', 'r30', 'r0')
    a.lwz('r0', lay.MIIH + 4, 'r12').slwi('r12', 'r27', 2).add('r12', 'r12', 'r11').stw('r0', H.MII_IDS, 'r12')
    a.addi('r27', 'r27', 1).cmpwi('r27', 9).blt('m11_mii')
    a.mulli('r11', 'r29', 4 * N).add('r11', 'r11', 'r30')
    L('m11_bmii')
    a.add('r12', 'r30', 'r27').lbz('r0', lay.SRC, 'r12').slwi('r0', 'r0', 3).add('r12', 'r30', 'r0')
    a.lwz('r0', lay.MIIH + 4, 'r12').addi('r12', 'r27', -9).slwi('r12', 'r12', 2).add('r12', 'r12', 'r11')
    a.stw('r0', lay.BMII, 'r12')
    a.addi('r27', 'r27', 1).cmpwi('r27', 9 + N).blt('m11_bmii')
    a.mulli('r11', 'r29', N).add('r11', 'r11', 'r30').li('r27', 0)
    L('m11_oc')
    a.add('r12', 'r30', 'r27').lbz('r0', lay.NOUT, 'r12').add('r12', 'r11', 'r27').stb('r0', lay.OUT, 'r12')
    a.addi('r27', 'r27', 1).cmpwi('r27', N).blt('m11_oc')
    a.stb('r26', lay.NCHG, 'r30').cmpwi('r26', 0).beq('m11_o')
    a.lbz('r0', lay.MODE, 'r30').cmpwi('r0', 1).bne('m11_o')
    a.lwz('r11', -0x15A8, 13).li('r0', 1).stb('r0', 0x83, 'r11')                      # fielding: re-place the models
    L('m11_o')
    a.leave(6)

    L('m12')                                       # state 0x1D sub-state 6: reload the changed slots, then go on
    a.lwz('r3', -0x15A8, 13).li('r0', 0).stb('r0', 0x83, 'r3')
    a.bl('step').cmpwi('r3', 0).bne('m12_busy')
    a.bl(H.GROUP).b(H.M12.site + 4)
    L('m12_busy')
    a.b(H.STATE_RETURN)

    # ============================================================== designated hitter (H) ====================
    L('dh_sync')                                   # (r3: 1 the batting team's DH in, 0 everyone fielding)
    a.enter(6).mr('r30', 'r3').load_addr('r31', D)
    a.lbz('r0', lay.VALID, 'r31').cmpwi('r0', 0).beq('dhs_out')
    a.li('r29', -1).cmpwi('r30', 0).beq('dhs_teams')
    a.bl(H.GAME).lbz('r29', 0x2A, 'r3')            # the batting team
    L('dhs_teams')
    a.li('r27', 0)
    L('dhs_t')
    a.add('r9', 'r31', 'r27').lbz('r28', lay.DHFOR, 'r9').extsb('r28', 'r28').cmpwi('r28', 0).blt('dhs_next')
    a.li('r0', 0).cmpw('r29', 'r27').bne('dhs_w').li('r0', 1)
    L('dhs_w')                                     # r0 = wanted state; swap when DHIN differs
    a.add('r9', 'r31', 'r27').lbz('r11', lay.DHIN, 'r9').cmpw('r11', 'r0').beq('dhs_next')
    a.stb('r0', lay.DHIN, 'r9')
    a.mulli('r28', 'r28', RECORD).lwz('r0', -0x2C8, 13).add('r28', 'r28', 'r0')
    a.mulli('r0', 'r27', 0x4FE).add('r28', 'r28', 'r0')                                # the target's record
    a.mulli('r26', 'r27', N * REC_STRIDE).addi('r26', 'r26', lay.REC).add('r26', 'r26', 'r31')   # bench 0's
    a.addi('r3', 'r31', lay.SCRATCH).mr('r4', 'r26').li('r5', RECORD).bl(H.MEMCPY)
    a.mr('r3', 'r26').mr('r4', 'r28').li('r5', RECORD).bl(H.MEMCPY)
    a.mr('r3', 'r28').addi('r4', 'r31', lay.SCRATCH).li('r5', RECORD).bl(H.MEMCPY)
    a.add('r9', 'r31', 'r27').lbz('r10', lay.DHFOR, 'r9').slwi('r10', 'r10', 2)        # their Mii registry ids too
    a.mulli('r0', 'r27', 0x24).add('r10', 'r10', 'r0').lwz('r0', -0x2C8, 13).add('r10', 'r10', 'r0')
    a.mulli('r11', 'r27', 4 * N).add('r11', 'r11', 'r31')
    a.lwz('r0', H.MII_IDS, 'r10').lwz('r9', lay.BMII, 'r11').stw('r9', H.MII_IDS, 'r10').stw('r0', lay.BMII, 'r11')
    L('dhs_next')
    a.addi('r27', 'r27', 1).cmpwi('r27', 2).blt('dhs_t')
    L('dhs_out')
    a.leave(6)

    # the sides flip: the batting team's DH in. The replayed stock word is ``lwz r3, 0x44(r3)`` on the game object
    # in r3 (a virtual call follows), so r3 must survive dh_sync: its memcpy calls return a record address there
    # (a crash at the first flip with a DH, 2026-12-01). r0 and r4..r12 are kept too.
    H1_SAVED = (0, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)
    L('h1')
    a.stwu('r1', -0x40, 'r1')
    for i, r in enumerate(H1_SAVED):
        a.stw(r, 8 + 4 * i, 'r1')
    a.mflr('r0').stw('r0', 0x44, 'r1')
    a.li('r3', 1).bl('dh_sync')
    a.lwz('r0', 0x44, 'r1').mtlr('r0')
    for i, r in enumerate(H1_SAVED):
        a.lwz(r, 8 + 4 * i, 'r1')
    a.addi('r1', 'r1', 0x40)
    stock(H.H1)

    for name, site, on in (('h2', H.H2, 1), ('h3', H.H3, 0)):
        L(name)                                    # match start / rematch (on), the winner scene (off)
        a.stwu('r1', -0x20, 'r1').mflr('r0').stw('r0', 0x24, 'r1').stw('r3', 8, 'r1')
        a.li('r3', on).bl('dh_sync')
        if on:
            a.bl('dh_captain')
        a.lwz('r3', 8, 'r1').lwz('r0', 0x24, 'r1').mtlr('r0').addi('r1', 'r1', 0x20)
        stock(site)

    L('dh_captain')                                # a rematch lost a captain slot while the DH sat in it: restore
    a.load_addr('r12', D).lwz('r11', -0x15A8, 13).cmpwi('r11', 0).beq('dhk_out')
    for t in range(2):
        nxt = uniq('dhk')
        a.lwz('r0', 4 * t, 'r11').cmpwi('r0', 0).bge(nxt)
        a.lbz('r0', lay.DHFOR + t, 'r12').extsb('r0', 'r0').cmpwi('r0', 0).blt(nxt).stw('r0', 4 * t, 'r11')
        L(nxt)
    L('dhk_out')
    a.blr()

    L('step')                                      # -> r3 = 1 while the changed slots' models are reloading
    a.enter(6).load_addr('r31', D)
    a.lbz('r0', lay.MODE, 'r31').cmpwi('r0', 0).beq('st_zero')
    a.lbz('r0', lay.NCHG, 'r31').cmpwi('r0', 0).beq('st_done')
    a.lbz('r0', lay.STEP, 'r31').cmpwi('r0', 0).bne('st_wait')
    a.li('r0', 1).stb('r0', lay.STEP, 'r31').li('r30', 0)
    L('st_loop')
    a.lbz('r0', lay.NCHG, 'r31').cmpw('r30', 'r0').bge('st_busy')
    a.add('r11', 'r31', 'r30').lbz('r29', lay.CHG, 'r11').lbz('r28', lay.TEAM, 'r31')
    a.lbz('r0', lay.MODE, 'r31').cmpwi('r0', 1).bne('st_bat')
    # fielding: free the fielder at the slot's position and load him again (model, animation, P / C gear)
    a.bl(H.GAME).lbz('r4', 0x2D, 'r3').lwz('r3', -0x15A8, 13).mr('r5', 'r29').bl(H.LINEUP_POS).extsh('r27', 'r3')
    a.li('r3', 0).mr('r4', 'r27').bl(H.FREE_A).li('r3', 0).mr('r4', 'r27').bl(H.FREE_B)
    a.bl(H.GROUP).addi('r26', 'r3', 8)
    a.mr('r3', 'r26').mr('r4', 'r28').mr('r5', 'r29').bl(H.FIELDER_MODEL)
    a.mr('r3', 'r26').mr('r4', 'r27').bl(H.FIELDER_ANIM)
    a.cmpwi('r27', 0).bne('st_f1').mr('r3', 'r26').bl(H.PITCHER_GEAR)
    L('st_f1')
    a.cmpwi('r27', 1).bne('st_next').mr('r3', 'r26').bl(H.CATCHER_GEAR)
    a.b('st_next')
    L('st_bat')                                    # batting: the batter (pinch hitter) and the runners
    a.lwz('r3', -0x1D78, 13).cmpwi('r3', 0).bne('st_hb').lwz('r3', -0x1D7C, 13)
    L('st_hb')
    a.cmpwi('r3', 0).beq('st_runners')
    a.lha('r0', 0x28, 'r3').cmpw('r0', 'r29').bne('st_runners')
    a.stw('r3', 0x10, 'r1')
    a.load_addr('r11', H.RUNNERS).lwz('r3', 0, 'r11').cmpwi('r3', 0).beq('st_nb0')
    a.mr('r4', 'r28').mr('r5', 'r29').bl(H.RUNNER_INIT)
    L('st_nb0')
    a.li('r3', 0).li('r4', 9).bl(H.FREE_A).li('r3', 0).li('r4', 9).bl(H.FREE_B)
    a.bl(H.GROUP).addi('r26', 'r3', 0xC)
    a.mr('r3', 'r26').li('r4', 0).bl(H.RUNNER_MODEL)
    a.mr('r3', 'r26').bl(H.BATTER_ANIM)
    a.bl(H.BACKDROPS).lwz('r11', 0x10, 'r1').lha('r4', 0x2A, 'r11').li('r5', 1).bl(H.BACKDROP_LOAD)
    a.li('r0', 1).stb('r0', lay.BD, 'r31')
    L('st_runners')
    a.li('r27', 1)
    L('st_rl')
    a.cmpwi('r27', 4).bge('st_next')
    a.load_addr('r11', H.RUNNERS).slwi('r0', 'r27', 2).lwzx('r3', 'r11', 'r0').cmpwi('r3', 0).beq('st_rn')
    a.lha('r0', 0x28, 'r3').cmpw('r0', 'r29').bne('st_rn')
    a.lbz('r0', 0x176, 'r3').cmpwi('r0', 1).bne('st_rn')
    a.mr('r4', 'r28').mr('r5', 'r29').bl(H.RUNNER_INIT)
    a.li('r3', 0).addi('r4', 'r27', 9).bl(H.FREE_A).li('r3', 0).addi('r4', 'r27', 9).bl(H.FREE_B)
    a.bl(H.GROUP).addi('r26', 'r3', 0xC)
    a.mr('r3', 'r26').mr('r4', 'r27').bl(H.RUNNER_MODEL)
    a.mr('r3', 'r26').mr('r4', 'r27').bl(H.RUNNER_ANIM)
    L('st_rn')
    a.addi('r27', 'r27', 1).b('st_rl')
    L('st_next')
    a.addi('r30', 'r30', 1).b('st_loop')
    L('st_wait')                                   # until the loads are done (and the backdrop is ready)
    a.lwz('r3', -0x898, 13).bl(H.LOADING_A).cmpwi('r3', 0).bne('st_busy')
    a.lwz('r3', -0x898, 13).bl(H.LOADING_B).cmpwi('r3', 0).bne('st_busy')
    a.lbz('r0', lay.BD, 'r31').cmpwi('r0', 0).beq('st_done')
    a.bl(H.BACKDROPS).li('r4', 1).bl(H.BACKDROP_READY).extsh('r3', 'r3').cmpwi('r3', 0).beq('st_busy')
    L('st_done')
    a.li('r0', 0).stb('r0', lay.MODE, 'r31').stb('r0', lay.NCHG, 'r31').stb('r0', lay.STEP, 'r31').stb('r0', lay.BD, 'r31')
    L('st_zero')
    a.li('r3', 0).b('st_out')
    L('st_busy')
    a.li('r3', 1)
    L('st_out')
    a.leave(6)
    return a
