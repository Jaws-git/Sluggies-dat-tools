"""The bench players' positions-screen code (P2-P9, ``dh_slot``, ``card``): the cursor indices past the stock
0x27, picking up and swapping bench players, the DH cell and the 10th order slot."""

import struct
import unittest

from SluggiesTools.Bench import hooks as H
from SluggiesTools.Bench import layout
from SluggiesTools.tests.test_bench_code import D, PICKS, R13, RETURN, SCREEN, STACK, Machine, names

PRE_BENCH = layout.PRE_BENCH
PICK = {0: PICKS + 0x28, 1: PICKS + 0x28 + 0x90}         # the two teams' 9 pick entries
GROUPS = 0x80622000                                      # *(*(*(r13+0xD8)+0x10)): the widget groups
WIDGETS = 0x80624000


class Screen(Machine):
    """The positions screen: pick lists per team, hover / held per player, the stand-in for the game's entry
    lookup (``PRE_ENTRY``)."""

    def __init__(self, n=5, dh=True):
        super().__init__(n, dh)
        s = self.sim
        self.set_flag('SEL_ON', 1)
        for t in range(2):
            s.w32(SCREEN + 0xC0 + 4 * t, PICK[t])
            self.pick_list(t, [0x10 * (t + 1) + k for k in range(9)])
        s.w32(SCREEN + 0x1C, SCREEN + 0x800)
        s.calls[H.PRE_ENTRY] = self.pre_entry

    def pre_entry(self, s):
        index, team_out, slot_out = s.r[4], s.r[5], s.r[6]
        if 4 <= index < 0x16:
            team, slot = (index - 4) // 9, (index - 4) % 9
        elif 0x16 <= index < 0x28:
            team, pos = (index - 0x16) // 9, (index - 0x16) % 9
            slot = next(k for k in range(9) if s.u8(PICK[team] + 0x10 * k + 0xC) == pos)
        else:
            s.r[3] = 0
            return
        s.w32(team_out, team)
        s.w32(slot_out, slot)
        s.r[3] = 1
        self.calls.append(('pre_entry', (index, team, slot)))

    def entry(self, team: int, slot: int) -> tuple[int, int]:
        at = PICK[team] + 0x10 * slot
        return self.sim.s16(at), self.sim.u8(at + 0xD)

    def bench_entry(self, team: int, k: int) -> tuple[int, int]:
        at = self.fake(team, k)
        return self.sim.s16(at), self.sim.u8(at + 0xD)

    def cursor(self, player: int, hover: int, held: int = -1) -> None:
        self.sim.w32(SCREEN + 0x158 + 4 * player, hover & 0xFFFFFFFF)
        self.sim.w32(SCREEN + 0x160 + 4 * player, held & 0xFFFFFFFF)

    def held(self, player: int) -> int:
        return struct.unpack('>i', self.sim.read(SCREEN + 0x160 + 4 * player, 4))[0]

    def hover(self, player: int) -> int:
        return struct.unpack('>i', self.sim.read(SCREEN + 0x158 + 4 * player, 4))[0]

    def p5(self, player: int, hover: int, held: int = -1) -> int:
        self.cursor(player, hover, held)
        self.calls.clear()
        self.run('p5', {H.P5.site + 4}, r3=SCREEN, r4=player)
        return self.sim.r[3]

    def bench_index(self, team: int, k: int) -> int:
        return PRE_BENCH + team * self.lay.n + k

    def field_index(self, team: int, pos: int) -> int:
        return 0x16 + 9 * team + pos

    def order_index(self, team: int, slot: int) -> int:
        return 4 + 9 * team + slot

    def dhsel(self, team: int) -> int:
        return self.sim.s16(D + self.lay.DHSEL + 2 * team)


class CursorIndexTests(unittest.TestCase):
    def test_p2_maps_bench_cells_to_cursor_indices(self):
        m = Screen(3)
        m.sim.w32(STACK + 8, 1)
        self.assertEqual(m.run('p2', {H.P2.site + 4}, r3=9 + 2), H.P2.site + 4)
        self.assertEqual(m.sim.r[21], PRE_BENCH + 3 + 2)
        m.sim.w32(STACK + 8, 0)
        m.run('p2', {H.P2.site + 4}, r3=9, r21=0)
        self.assertEqual(m.sim.r[21], PRE_BENCH)
        m.run('p2', {H.P2.site + 4}, r3=4, r4=0x70, r21=0)
        self.assertEqual(m.sim.r[21], 0x74)                                  # the stock word (add r21,r3,r4) ran

    def valid(self, m, player, index, held=-1):
        m.cursor(player, 0, held)
        stop = m.run('p3', {H.P3.site + 4}, r3=SCREEN, r4=player, r5=index)
        return 'stock' if stop == H.P3.site + 4 else m.sim.r[3]

    def test_p3_validity_of_bench_and_slot_10_indices(self):
        m = Screen(3)
        m.set_bench(0, [0x40, 0x41])
        m.set_bench(1, [0x50])
        self.assertEqual(self.valid(m, 0, 5), 'stock')                       # stock indices: the game decides
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 0)), 1)
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 1)), 1)
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 2)), 0)           # empty
        self.assertEqual(self.valid(m, 0, m.bench_index(1, 0)), 0)           # the other (human) team's
        m.cpu(1)
        self.assertEqual(self.valid(m, 0, m.bench_index(1, 0)), 1)           # a CPU's bench may be edited
        self.assertEqual(self.valid(m, 1, m.bench_index(1, 0)), 1)
        self.assertEqual(self.valid(m, 0, m.lay.slot10), 1)                  # the 10th slot: bench 0 filled
        self.assertEqual(self.valid(m, 1, m.lay.slot10 + 1), 1)
        self.assertEqual(self.valid(m, 0, m.lay.index_end), 0)
        self.assertEqual(self.valid(m, 0, 0x27 + 1 + 2 * 3 + 2), 0)
        m.sim.w8(R13 - 0x1EA4, 1)                                            # player 0 confirmed
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 0)), 0)
        m.sim.w8(R13 - 0x1EA4, 0)
        m.set_flag('SEL_ON', 0)
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 0)), 'stock')

    def test_p3_with_something_held(self):
        m = Screen(2)
        m.set_bench(0, [0x40, 0x41])
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 1), held=m.field_index(0, 3)), 1)
        self.assertEqual(self.valid(m, 0, m.field_index(0, 3), held=m.bench_index(0, 1)), 1)   # a stock index, ours held
        self.assertEqual(self.valid(m, 0, m.bench_index(0, 1), held=m.field_index(1, 3)), 0)  # the other team's
        self.assertEqual(self.valid(m, 0, 2, held=m.bench_index(0, 1)), 0)                    # not a slot
        self.assertEqual(self.valid(m, 0, m.lay.slot10, held=m.order_index(0, 2)), 1)


class DhSlotTests(unittest.TestCase):
    def test_dh_slot_resolves_dhsel(self):
        m = Screen(3)
        m.pick_list(0, [1, 2, 3, 4, 5, 6, 7, 8, 9], positions=[3, 0, 1, 2, 4, 5, 6, 7, 8])
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3] & 0xFFFFFFFF, 0xFFFFFFFF)               # no DH on the bench
        m.set_bench(0, [0x40])
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3], 1)                                      # the pitcher's slot
        m.sim.w16(D + m.lay.DHSEL, 7)
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3], 6)                                      # id 7's slot
        m.sim.w16(D + m.lay.DHSEL, 77)                                       # an id no longer on the team
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3], 1)
        m.sim.w16(D + m.lay.DHSEL, layout.DH_OFF)
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3] & 0xFFFFFFFF, 0xFFFFFFFF)
        m.sim.w16(D + m.lay.DHSEL, layout.DH_PITCHER)
        m.set_bench(0, [0x50])                                               # a Mii DH: none
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3] & 0xFFFFFFFF, 0xFFFFFFFF)
        m.set_bench(0, [0x40])
        m.pick_list(0, [1, 0x60, 3, 4, 5, 6, 7, 8, 9], positions=[3, 0, 1, 2, 4, 5, 6, 7, 8])   # a Mii pitcher
        m.run('dh_slot', r3=PICK[0], r4=0)
        self.assertEqual(m.sim.r[3] & 0xFFFFFFFF, 0xFFFFFFFF)


class SwapTests(unittest.TestCase):
    def test_picking_up_a_bench_player(self):
        m = Screen(3)
        m.set_bench(0, [0x40, 0x41], [0, 1])
        self.assertEqual(m.p5(0, m.bench_index(0, 1)), 1)
        self.assertEqual(m.held(0), m.bench_index(0, 1))
        self.assertEqual(names(m.calls), ['set_entry', 'held_icon'])
        self.assertEqual(m.calls[0][1][:2], (SCREEN + 0x16C, 0x41))
        self.assertEqual(m.sim.u8(SCREEN + 0x178), 1)                        # the star travels with him
        self.assertEqual(m.calls[1][1][:2], (SCREEN + 0x1A8, 0))

    def test_stock_indices_go_to_the_stock_handler(self):
        m = Screen(3)
        m.cursor(1, m.field_index(1, 2))
        stop = m.run('p5', {H.P5.site + 4}, r3=SCREEN, r4=1)
        self.assertEqual(stop, H.P5.site + 4)
        self.assertEqual((m.sim.r[3], m.sim.r[4]), (SCREEN, 1))

    def test_field_player_and_bench_player_trade_places(self):
        m = Screen(3)
        m.set_bench(0, [0x40, 0x41], [0, 1])
        self.assertEqual(m.p5(0, m.bench_index(0, 1), held=m.field_index(0, 5)), 1)
        self.assertEqual(m.entry(0, 5), (0x41, 1))
        self.assertEqual(m.bench_entry(0, 1), (0x15, 0))
        self.assertEqual(m.held(0), -1)
        self.assertEqual(names(m.calls), ['pre_entry', 'captain', 'set_entry', 'set_entry', 'changed', 'set_entry'])
        self.assertEqual(m.calls[-1][1][:2], (SCREEN + 0x16C, 0xFFFFFFFF))   # the held icon cleared
        # the other way round: a bench player held, dropped on an order slot
        self.assertEqual(m.p5(0, m.order_index(0, 2), held=m.bench_index(0, 1)), 1)
        self.assertEqual((m.entry(0, 2), m.bench_entry(0, 1)), ((0x15, 0), (0x12, 0)))
        # the DH (bench 0) dropped on an order slot does not move: he bats for that player from now on
        self.assertEqual(m.p5(0, m.order_index(0, 3), held=m.bench_index(0, 0)), 1)
        self.assertEqual((m.entry(0, 3), m.bench_entry(0, 0)), ((0x13, 0), (0x40, 0)))
        self.assertEqual(m.dhsel(0), 0x13)

    def test_captains_and_miis_never_move(self):
        m = Screen(3)
        m.set_bench(0, [0x40])
        m.captain = 0x15
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 5)), 0)
        self.assertEqual((m.entry(0, 5), m.bench_entry(0, 0)), ((0x15, 0), (0x40, 0)))
        m.captain = 0x7F
        m.pick_list(0, [0x10, 0x11, 0x12, 0x13, 0x14, 0x50, 0x16, 0x17, 0x18])
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 5)), 0)      # a Mii fielder
        m.set_bench(0, [0x60])
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 4)), 0)      # a Mii on the bench

    def test_bench_to_bench(self):
        m = Screen(3)
        m.set_bench(1, [0x50, 0x51, 0x52], [1, 0, 0])
        self.assertEqual(m.p5(1, m.bench_index(1, 2), held=m.bench_index(1, 0)), 1)
        self.assertEqual([m.bench_entry(1, k) for k in range(3)], [(0x52, 0), (0x51, 0), (0x50, 1)])
        self.assertNotIn('captain', names(m.calls))
        self.assertEqual(m.p5(1, m.bench_index(1, 1), held=m.bench_index(1, 1)), 1)     # dropped on itself
        self.assertEqual([m.bench_entry(1, k) for k in range(3)], [(0x52, 0), (0x51, 0), (0x50, 1)])
        self.assertEqual(m.held(1), -1)

    def test_the_dh_cell_puts_the_dh_in_a_fielders_place(self):
        m = Screen(3)
        m.set_bench(0, [0x40, 0x41])
        # the DH bats for the pitcher (slot 0, id 0x10): dropping the pitcher on the DH cell swaps them and
        # DHSEL stays "the pitcher"; the old pitcher is the new DH
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 0)), 1)
        self.assertEqual((m.entry(0, 0), m.bench_entry(0, 0)), ((0x40, 0), (0x10, 0)))
        self.assertEqual(m.dhsel(0), layout.DH_PITCHER)
        # a fielder the DH does not bat for: a plain swap too
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 4)), 1)
        self.assertEqual((m.entry(0, 4), m.bench_entry(0, 0)), ((0x10, 0), (0x14, 0)))
        # the DH bats for a named player: that player onto the DH cell -> DHSEL follows
        m.sim.w16(D + m.lay.DHSEL, 0x10)
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 4)), 1)
        self.assertEqual((m.entry(0, 4), m.bench_entry(0, 0)), ((0x14, 0), (0x10, 0)))
        self.assertEqual(m.dhsel(0), 0x14)

    def test_the_tenth_order_slot_sets_whom_the_dh_bats_for(self):
        m = Screen(3)
        m.set_bench(0, [0x40, 0x41])
        # the 10th slot (showing the pitcher, slot 0, who sits) <-> order slot 5 (id 0x15): he sits now, and
        # the two trade lineup slots (positions and batting spots stay with the slot)
        self.assertEqual(m.p5(0, m.order_index(0, 5), held=m.lay.slot10), 1)
        self.assertEqual(m.dhsel(0), 0x15)
        self.assertEqual((m.entry(0, 0), m.entry(0, 5)), ((0x15, 0), (0x10, 0)))
        self.assertEqual(m.held(0), -1)
        self.assertIn('changed', names(m.calls))
        # dropping the sitter onto the DH's own cell: no DH (the DH sits)
        self.assertEqual(m.p5(0, m.lay.slot10, held=m.bench_index(0, 0)), 1)
        self.assertEqual(m.dhsel(0), layout.DH_OFF)
        # the DH cell is refused as a target for the 10th slot while it holds a Mii
        m.set_bench(0, [0x40, 0x41])
        m.sim.w16(D + m.lay.DHSEL, layout.DH_PITCHER)
        self.assertEqual(m.p5(0, m.lay.slot10, held=m.bench_index(0, 1)), 1)   # bench 1 into the 10th slot
        # (the pitcher's position moved to slot 5 with the whole-entry trade above, so slot 5 is the sitter)
        self.assertEqual((m.entry(0, 5), m.bench_entry(0, 1)), ((0x41, 0), (0x10, 0)))
        self.assertEqual(m.dhsel(0), 0x41)                                   # the DH now bats for the newcomer

    def test_the_dh_switch_off_makes_bench_0_a_plain_substitute(self):
        m = Screen(3, dh=False)
        m.set_bench(0, [0x40, 0x41])
        self.assertEqual(m.dhsel(0), layout.DH_OFF)
        # bench 0 dropped on an order slot comes in there (no "bats for")
        self.assertEqual(m.p5(0, m.order_index(0, 3), held=m.bench_index(0, 0)), 1)
        self.assertEqual((m.entry(0, 3), m.bench_entry(0, 0)), ((0x40, 0), (0x13, 0)))
        # a fielder dropped on bench 0: a plain swap
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 4)), 1)
        self.assertEqual((m.entry(0, 4), m.bench_entry(0, 0)), ((0x13, 0), (0x14, 0)))
        self.assertEqual(m.dhsel(0), layout.DH_OFF)
        # no 10th order slot: its indices are no cursor targets
        self.assertEqual(m.lay.classify(m.lay.slot10), (-1, -1))
        self.assertEqual(m.lay.widget_end, 9 + 3)

    def test_slot_10_is_refused_without_a_dh(self):
        m = Screen(3)
        m.set_bench(0, [0x40])
        m.sim.w16(D + m.lay.DHSEL, layout.DH_OFF)
        self.assertEqual(m.p5(0, m.lay.slot10, held=m.bench_index(0, 0)), 0)     # the DH's own cell -> itself: fail


class NavigationTests(unittest.TestCase):
    def pad(self, m, label, player, hover, direction=0):
        m.cursor(player, hover)
        m.calls.clear()
        stop = m.run(label, {H.PRE_UP, H.PRE_DOWN, H.PRE_SIDE}, r3=SCREEN, r4=player, r5=direction & 0xFFFFFFFF)
        return ('stock' if stop != RETURN else m.sim.r[3]), m.hover(player)

    def test_up_and_down_the_bench_column(self):
        m = Screen(4)
        m.set_bench(0, [0x40, 0x41, 0x42])
        self.assertEqual(self.pad(m, 'p6_down', 0, m.bench_index(0, 1)), (1, m.bench_index(0, 2)))
        self.assertEqual(self.pad(m, 'p6_down', 0, m.bench_index(0, 2)), (0, m.bench_index(0, 2)))   # the last filled
        self.assertEqual(self.pad(m, 'p6_up', 0, m.bench_index(0, 2)), (1, m.bench_index(0, 1)))
        self.assertEqual(self.pad(m, 'p6_up', 0, m.bench_index(0, 1)), (0, m.bench_index(0, 1)))
        self.assertEqual(self.pad(m, 'p6_up', 0, m.bench_index(0, 0)), (1, m.field_index(0, layout.DH_UP)))
        self.assertEqual(self.pad(m, 'p6_down', 0, m.bench_index(0, 0)), (0, m.bench_index(0, 0)))
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 0), -1), (1, m.field_index(0, layout.DH_LEFT)))
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 0), 1), (0, m.bench_index(0, 0)))
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 2), 1), (1, m.field_index(0, 5)))   # back to SS
        self.assertEqual(self.pad(m, 'p6_side', 1, m.bench_index(1, 1), 1), (1, m.field_index(1, 6)))   # LF
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 1), -1), (0, m.bench_index(0, 1)))

    def test_from_the_field_into_the_bench(self):
        m = Screen(4)
        m.set_bench(0, [0x40, 0x41, 0x42])
        self.assertEqual(self.pad(m, 'p6_down', 0, m.field_index(0, 1)), (1, m.bench_index(0, 0)))   # C -> DH
        self.assertEqual(self.pad(m, 'p6_down', 0, m.field_index(0, 2)), (1, m.bench_index(0, 0)))   # 1B -> DH
        self.assertEqual(self.pad(m, 'p6_down', 0, m.field_index(0, 3))[0], 'stock')
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(0, 6), -1), (1, m.bench_index(0, 1)))   # LF -> 1
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(0, 4), -1), (1, m.bench_index(0, 2)))   # 3B -> clamped
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(0, 0), -1)[0], 'stock')
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(1, 6), -1)[0], 'stock')   # the other team's field
        m.cpu(1)
        m.set_bench(1, [0x50, 0x51])
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(1, 6), -1), (1, m.bench_index(1, 1)))
        m.set_bench(1, [0x50])
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(1, 6), -1)[0], 'stock')   # no column yet
        self.assertEqual(self.pad(m, 'p6_side', 0, m.order_index(0, 8), 1), (1, m.lay.slot10))   # slot 9 -> the 10th
        self.assertEqual(self.pad(m, 'p6_side', 0, m.lay.slot10, -1), (1, m.order_index(0, 8)))
        self.assertEqual(self.pad(m, 'p6_side', 0, m.lay.slot10, 1), (0, m.lay.slot10))
        m.set_flag('SEL_ON', 0)
        self.assertEqual(self.pad(m, 'p6_down', 0, m.field_index(0, 1))[0], 'stock')

    def test_navigation_without_a_dh(self):
        """The DH switch off: no DH cell and no 10th slot; bench 0 heads the column."""
        m = Screen(4, dh=False)
        m.set_bench(0, [0x40, 0x41, 0x42])
        self.assertEqual(self.pad(m, 'p6_down', 0, m.bench_index(0, 0)), (1, m.bench_index(0, 1)))
        self.assertEqual(self.pad(m, 'p6_up', 0, m.bench_index(0, 0)), (0, m.bench_index(0, 0)))
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 0), 1), (1, m.field_index(0, 6)))   # LF
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 2), 1), (1, m.field_index(0, 4)))   # 3B
        self.assertEqual(self.pad(m, 'p6_side', 0, m.bench_index(0, 0), -1), (0, m.bench_index(0, 0)))
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(0, 6), -1), (1, m.bench_index(0, 0)))   # LF -> 0
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(0, 4), -1), (1, m.bench_index(0, 2)))   # 3B -> 2
        self.assertEqual(self.pad(m, 'p6_down', 0, m.field_index(0, 1))[0], 'stock')                   # C
        self.assertEqual(self.pad(m, 'p6_side', 0, m.order_index(0, 8), 1)[0], 'stock')               # slot 9
        m.set_bench(0, [0x40])
        self.assertEqual(self.pad(m, 'p6_side', 0, m.field_index(0, 5), -1), (1, m.bench_index(0, 0)))   # clamped

    def test_up_and_down_from_the_tenth_slot_try_the_stock_move_from_slot_9(self):
        m = Screen(2)
        m.set_bench(1, [0x50])

        def stock_up(s):
            self.assertEqual(m.hover(1), m.order_index(1, 8))
            s.w32(SCREEN + 0x158 + 4, m.order_index(1, 7))
            s.r[3] = 1
        m.sim.calls[H.PRE_UP] = stock_up
        m.cursor(1, m.lay.slot10 + 1)
        m.run('p6_up', r3=SCREEN, r4=1, r5=0)
        self.assertEqual((m.sim.r[3], m.hover(1)), (1, m.order_index(1, 7)))
        m.sim.calls[H.PRE_DOWN] = lambda s: setattr(s, 'r', s.r[:3] + [0] + s.r[4:])
        m.cursor(1, m.lay.slot10 + 1)
        m.run('p6_down', r3=SCREEN, r4=1, r5=0)
        self.assertEqual((m.sim.r[3], m.hover(1)), (0, m.lay.slot10 + 1))      # put back when nothing moved


class HighlightAndCardTests(unittest.TestCase):
    def test_p7_marks_the_hovered_and_held_bench_cells(self):
        m = Screen(3)
        m.set_bench(1, [0x50, 0x51])
        m.sim.w32(SCREEN + 0x158, m.bench_index(1, 1))                      # player 0 hovers team 1's bench 1
        m.sim.w32(SCREEN + 0x160, m.bench_index(0, 0) & 0xFFFFFFFF)         # and holds team 0's DH cell
        m.sim.w32(SCREEN + 0x15C, m.lay.slot10 + 1)                         # player 1 hovers team 1's 10th slot
        m.sim.w32(SCREEN + 0x164, 0xFFFFFFFF)
        m.set_bench(0, [0x40])
        self.assertEqual(m.run('p7', {H.P7.site + 4}, r30=SCREEN), H.P7.site + 4)
        group0, group1 = SCREEN + 0xCC, SCREEN + 0xCC + 0x30
        self.assertEqual(m.sim.u8(group1 + 0x28), 9 + 1)
        self.assertEqual((m.sim.u8(group0 + 0x29), m.sim.u8(group0 + 0x2E), m.sim.s16(group0 + 0x2A)), (9, 1, 0x40))
        self.assertEqual(m.sim.u8(SCREEN + 0x800 + 0x174 + 0x165), m.lay.slot10_widget)
        self.assertEqual(m.sim.r[4], 0)                                      # the stock word

    def test_p9_finds_the_tenth_slot_widget(self):
        m = Screen(3)
        m.set_bench(1, [0x50])
        m.sim.w32(D + m.lay.SLOT10W + 4, 0x80630000)
        m.sim.calls[H.PANEL_HIT] = lambda s: setattr(s, 'r', s.r[:3] + [0xFFFFFFFF] + s.r[4:])
        m.sim.calls[H.HIT] = lambda s: setattr(s, 'r', s.r[:3] + [int(s.r[3] == 0x80630000)] + s.r[4:])
        m.sim.w32(STACK + 8, 1)                                             # the caller's team argument
        m.run('p9')
        self.assertEqual(m.sim.r[3], m.lay.slot10 + 1 - 0xD)
        m.sim.w32(STACK + 8, 0)
        m.run('p9')
        self.assertEqual(m.sim.r[3] & 0xFFFFFFFF, 0xFFFFFFFF)               # team 0 has no bench: a miss
        m.sim.calls[H.PANEL_HIT] = lambda s: setattr(s, 'r', s.r[:3] + [7] + s.r[4:])
        m.run('p9')
        self.assertEqual(m.sim.r[3], 7)                                      # a panel hit comes first

    def test_card_shows_a_bench_player(self):
        m = Screen(3)
        m.set_bench(1, [0x50, 0x51])
        team_out, slot_out = STACK + 0x100, STACK + 0x104
        m.run('card', {H.PRE_ENTRY}, r3=SCREEN, r4=m.bench_index(1, 1), r5=team_out, r6=slot_out)
        self.assertEqual((m.sim.r[3], m.sim.u32(team_out), m.sim.u32(slot_out)), (1, 1, 0))
        self.assertEqual(m.sim.u32(D + m.lay.CARD), m.fake(1, 1))
        m.run('card_read', {H.CARD_READ.site + 4}, r4=0x1234)
        self.assertEqual((m.sim.r[4], m.sim.u32(D + m.lay.CARD)), (m.fake(1, 1), 0))
        m.run('card_read', {H.CARD_READ.site + 4}, r4=0x1234)
        self.assertEqual(m.sim.r[4], 0x1234 and m.sim.u32(0x1234 + 0xC0))      # the stock load
        m.run('card', {H.PRE_ENTRY}, r3=SCREEN, r4=m.bench_index(1, 2), r5=team_out, r6=slot_out)
        self.assertEqual(m.sim.r[3], 0)
        self.assertEqual(m.run('card', {H.PRE_ENTRY}, r3=SCREEN, r4=2, r5=team_out, r6=slot_out), H.PRE_ENTRY)
        # the 10th slot: the sitter's entry (team, slot), or the DH's own card
        m.run('card', {H.PRE_ENTRY}, r3=SCREEN, r4=m.lay.slot10 + 1, r5=team_out, r6=slot_out)
        self.assertEqual((m.sim.r[3], m.sim.u32(team_out), m.sim.u32(slot_out)), (1, 1, 0))
        m.sim.w16(D + m.lay.DHSEL + 2, layout.DH_OFF)
        m.run('card', {H.PRE_ENTRY}, r3=SCREEN, r4=m.lay.slot10 + 1, r5=team_out, r6=slot_out)
        self.assertEqual((m.sim.r[3], m.sim.u32(D + m.lay.CARD)), (1, m.fake(1, 0)))


class PanelDrawTests(unittest.TestCase):
    def widget(self, m, group_index, slot, team, kind_flag=0):
        s = m.sim
        s.w32(R13 + 0xD8, 0x80626000)
        s.w32(0x80626000 + 0x10, 0x80626100)
        s.w32(0x80626100, GROUPS)
        group = GROUPS + 0x100 * group_index
        s.w32(GROUPS + 4 * group_index, group)
        s.w8(group + 7, team)
        s.w32(group + 8, PICK[team])
        s.w8(group + 0xC, kind_flag)
        w = WIDGETS + 0x100 * slot
        s.w8(w + 8, group_index)
        s.w32(w + 0xD4, slot)
        s.w32(w + 0xD8, 0)
        return w, group

    def test_p8_an_order_slot_showing_the_dh(self):
        m = Screen(3)
        m.set_bench(0, [0x40])
        m.pick_list(0, [1, 2, 3, 4, 5, 6, 7, 8, 9], positions=[3, 0, 1, 2, 4, 5, 6, 7, 8])    # slot 1 pitches
        seen = []

        def draw(frame):
            def fn(s):
                seen.append(s.u32(group + 8))
                s.r[1] += frame                                              # the stock function's own epilogue
            return fn
        for name, site in zip(('p8_base', 'p8_kao'), H.P8):
            w, group = self.widget(m, 2, 1, 0)
            m.sim.calls[site.site + 4] = draw(0x10000 - (site.stock & 0xFFFF))
            m.run(name, r3=w)
            self.assertEqual(seen[-1], m.fake(0, 0) - 0x10 * 1)                  # entry[1] = bench 0
            self.assertEqual(m.sim.u32(group + 8), PICK[0])                     # put back
            w, group = self.widget(m, 2, 4, 0)
            m.run(name, r3=w)
            self.assertEqual(seen[-1], PICK[0])                                 # another slot: plain
        m.set_flag('ON_ROSTER', 1)                                             # the roster screen: stock
        w, group = self.widget(m, 2, 1, 0)
        self.assertEqual(m.run('p8_base', {H.DRAW_BASE + 4}, r3=w), H.DRAW_BASE + 4)

    def test_draw_entries_of_our_widgets(self):
        m = Screen(3)
        m.set_flag('ON_ROSTER', 1)
        m.set_bench(1, [0x50, 0x51])
        seen = []
        def draw(s):
            seen.append((s.u32(group + 8), s.read(group + 0x2D, 3)))
            s.r[1] += 0x20
        m.sim.calls[H.DRAW_BASE + 4] = draw
        w, group = self.widget(m, 3, 9 + 1, 1)
        m.sim.load(group + 0x2D, b'\1\1\1')
        m.run('draw_base', r3=w)
        self.assertEqual(seen, [(m.fake(1, 0) - 0x90, b'\0\0\0')])
        self.assertEqual((m.sim.u32(group + 8), m.sim.read(group + 0x2D, 3)), (PICK[1], b'\1\1\1'))
        m.set_flag('ON_ROSTER', 0)
        m.run('draw_base', r3=w)
        self.assertEqual((len(seen), m.sim.r[3]), (1, 0))                     # the positions screen: not drawn


if __name__ == '__main__':
    unittest.main()
