"""Miis and the bench (SluggiesTools/Bench/code.py): a Mii moves like any player. Before the match his pick entry's
reference pair (+4 handle, +8 count block) travels with him; during it his registry id (the game's per-slot table,
``hooks.MII_IDS``, and ``Layout.BMII`` for the bench) follows his roster record."""

import struct
import unittest

from SluggiesTools.Bench import hooks as H
from SluggiesTools.Bench.layout import BENCH_CELL
from SluggiesTools.tests.test_bench_code import D, GAME_OBJ, PICKS, RECORDS, SCREEN, STACK, Machine, names
from SluggiesTools.tests.test_bench_match import ENTRIES, Match
from SluggiesTools.tests.test_bench_match import SCREEN as DEFENSE
from SluggiesTools.tests.test_bench_positions import PICK, Screen

HANDLES = 0x80660000                    # Mii handles ({flag byte, registry id}) and their count blocks
MII = 0x52                              # a Mii type id (0x4D..0x64)


def handle(m, n: int, registry_id: int) -> tuple[int, int]:
    """Handle n with its count block in the machine's memory -> (handle, count block)."""
    h, c = HANDLES + 0x20 * n, HANDLES + 0x20 * n + 8
    m.sim.w32(h, 0)
    m.sim.w32(h + 4, registry_id)
    m.sim.w32(c, 1)
    m.sim.w32(c + 0xC, h)
    return h, c


def put_mii(m, at: int, n: int, registry_id: int, type_id: int = MII) -> tuple[int, int]:
    pair = handle(m, n, registry_id)
    m.sim.w16(at, type_id)
    m.sim.w32(at + 4, pair[0])
    m.sim.w32(at + 8, pair[1])
    return pair


def pair_at(m, at: int) -> tuple[int, int]:
    return m.sim.u32(at + 4), m.sim.u32(at + 8)


def mii_id(m, team: int, slot: int) -> int:
    return struct.unpack('>i', m.sim.read(RECORDS + H.MII_IDS + 0x24 * team + 4 * slot, 4))[0]


def bench_mii_id(m, team: int, k: int) -> int:
    return struct.unpack('>i', m.sim.read(D + m.lay.BMII + 4 * (team * m.lay.n + k), 4))[0]


class RosterScreenTests(unittest.TestCase):
    def test_s4_a_mii_on_the_bench_is_taken_another_of_his_type_is_not(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        m.set_bench(1, [0x30, MII])
        put_mii(m, m.fake(1, 1), 0, registry_id=7)
        entry = STACK + 0x200
        put_mii(m, entry, 1, registry_id=7)                                  # the same Mii
        self.assertEqual(m.run('s4', {H.S4.site + 4}, r4=entry), 0x80001000)
        self.assertEqual(m.sim.r[3], 0)
        put_mii(m, entry, 1, registry_id=8)                                  # another Mii of that type: the stock check
        self.assertEqual(m.run('s4', {H.S4.site + 4}, r4=entry), H.S4.site + 4)

    def test_s3_mii_a_mii_picked_past_a_full_nine_goes_to_the_bench(self):
        m = Machine(3)
        stops = {H.S3M_LT, H.S3M_NE, H.S3M_STORED}
        pair = handle(m, 0, registry_id=5)
        m.sim.w32(STACK + H.MII_PICK_PAIR, pair[0])                          # the pick's temporary entry (+4, +8)
        m.sim.w32(STACK + H.MII_PICK_PAIR + 4, pair[1])
        m.sim.w32(STACK + 8, 9 + 1)                                          # bench 1
        m.sim.w32(STACK + 0xC, 1)                                            # of team 1
        m.sim.w8(m.fake(1, 1) + 0xD, 1)
        m.sim.cr[1] = 0
        m.mii_type = MII
        self.assertEqual(m.run('s3_mii', stops), H.S3M_STORED)
        self.assertEqual(m.calls, [('set_mii', (m.fake(1, 1), STACK + H.MII_PICK_PAIR, 0, 0, 0))])
        self.assertEqual((m.sim.s16(m.fake(1, 1)), pair_at(m, m.fake(1, 1)), m.sim.u8(m.fake(1, 1) + 0xD)),
                         (MII, pair, 0))
        m.sim.w32(STACK + 8, 9 + 3)                                          # past the bench: held, as in stock
        self.assertEqual(m.run('s3_mii', stops), H.S3M_NE)
        m.sim.cr[1] = -1                                                     # one of the nine: the stock store
        self.assertEqual(m.run('s3_mii', stops), H.S3M_LT)

    def test_take_releases_the_mii_and_moves_the_references_up(self):
        m = Machine(3)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [MII, 0x11, MII + 1])
        put_mii(m, m.fake(0, 0), 0, 3)
        last = put_mii(m, m.fake(0, 2), 1, 4, MII + 1)
        pad = STACK + 0x300
        m.sim.w32(pad + 0x94, 2)
        m.sim.w32(0x80700000 - 0x2BC, pad)
        for k in range(3):
            m.sim.w32(D + m.lay.BW + 4 * k, 0x80630000 + 0x100 * k)
        m.sim.w32(SCREEN + 0x2E0, 0xFFFFFFFF)
        m.sim.calls[H.HIT] = lambda s: setattr(s, 'r', s.r[:3] + [int(s.r[3] == 0x80630000)] + s.r[4:])
        m.run('take', r3=SCREEN, r4=0, r5=0, r6=0, r7=0)
        self.assertEqual(m.calls[0][0], 'set_entry')                         # bench 0's Mii released by the game
        self.assertEqual(m.calls[0][1][:2], (m.fake(0, 0), 0xFFFFFFFF))
        self.assertEqual(m.bench(0), [0x11, MII + 1, -1])
        self.assertEqual([pair_at(m, m.fake(0, k)) for k in range(3)], [(0, 0), last, (0, 0)])

    def test_s5_reroll_releases_the_bench_miis(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [MII, 0x11])
        put_mii(m, m.fake(0, 0), 0, 3)
        m.sim.calls[H.RANDOM_FILL] = lambda s: None
        m.sim.calls[H.POOL] = lambda s: setattr(s, 'r', s.r[:3] + [0] + s.r[4:])     # nobody left to draw
        m.run('s5_reroll', r3=SCREEN, r4=0)
        self.assertEqual([c[1][:2] for c in m.calls if c[0] == 'set_entry'],
                         [(m.fake(0, 0), 0xFFFFFFFF), (m.fake(0, 1), 0xFFFFFFFF)])
        self.assertEqual(pair_at(m, m.fake(0, 0)), (0, 0))

    def test_s8_keeps_a_bench_miis_registry_id_for_the_match(self):
        m = Machine(3)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [0x10, MII])
        m.set_bench(1, [MII + 2])                                            # a Mii type id without a reference
        h, _ = put_mii(m, m.fake(0, 1), 0, registry_id=9)
        m.sim.w32(D + m.lay.BMII, 5)                                         # stale
        m.pick_list(0, list(range(1, 10)))
        m.pick_list(1, list(range(11, 20)))
        m.run('s8', {H.S8.site + 4}, r26=PICKS)
        self.assertEqual([bench_mii_id(m, 0, k) for k in range(3)], [-1, 9, -1])
        self.assertEqual([bench_mii_id(m, 1, k) for k in range(3)], [-1, -1, -1])
        self.assertEqual(m.sim.u8(h), 1)                                     # the handle's "keep for the match" flag
        self.assertEqual([c[1][2] for c in m.calls if c[0] == 'record'], [0x10, MII, MII + 2])


class PositionsScreenTests(unittest.TestCase):
    def test_a_mii_fielder_and_a_bench_player_trade_places_with_the_reference(self):
        m = Screen(3)
        m.set_bench(0, [0x40, 0x41], [0, 1])
        m.pick_list(0, [0x10, 0x11, 0x12, 0x13, 0x14, MII, 0x16, 0x17, 0x18])
        pair = put_mii(m, PICK[0] + 0x10 * 5, 0, registry_id=6)
        self.assertEqual(m.p5(0, m.bench_index(0, 1), held=m.field_index(0, 5)), 1)
        self.assertEqual((m.entry(0, 5), m.bench_entry(0, 1)), ((0x41, 1), (MII, 0)))
        self.assertEqual((pair_at(m, PICK[0] + 0x10 * 5), pair_at(m, m.fake(0, 1))), ((0, 0), pair))
        self.assertEqual(m.sim.u32(pair[1]), 1)                              # the use count untouched
        self.assertEqual(names(m.calls), ['pre_entry', 'captain', 'changed', 'set_entry'])
        # and back in, for another fielder
        self.assertEqual(m.p5(0, m.field_index(0, 2), held=m.bench_index(0, 1)), 1)
        self.assertEqual((m.entry(0, 2), m.bench_entry(0, 1)), ((MII, 0), (0x12, 0)))
        self.assertEqual((pair_at(m, PICK[0] + 0x10 * 2), pair_at(m, m.fake(0, 1))), (pair, (0, 0)))

    def test_picking_up_a_bench_mii_shows_his_face(self):
        m = Screen(3)
        m.set_bench(0, [0x40, MII])
        pair = put_mii(m, m.fake(0, 1), 0, registry_id=6)
        m.mii_type = MII
        self.assertEqual(m.p5(0, m.bench_index(0, 1)), 1)
        self.assertEqual(names(m.calls), ['set_mii', 'held_icon'])
        self.assertEqual(m.calls[0][1][:2], (SCREEN + 0x16C, m.fake(0, 1) + 4))
        self.assertEqual((m.sim.s16(SCREEN + 0x16C), pair_at(m, SCREEN + 0x16C)), (MII, pair))
        m.sim.w32(m.fake(0, 1) + 4, 0)                                       # a Mii type id without a reference
        self.assertEqual(m.p5(0, m.bench_index(0, 1)), 1)
        self.assertEqual(names(m.calls), ['set_entry', 'held_icon'])

    def test_a_mii_can_be_the_dh_and_the_one_he_bats_for(self):
        m = Screen(3)
        m.set_bench(0, [MII, 0x41])
        pair = put_mii(m, m.fake(0, 0), 0, registry_id=6)
        # the Mii DH takes a fielder's place: the fielder is the new DH
        self.assertEqual(m.p5(0, m.bench_index(0, 0), held=m.field_index(0, 4)), 1)
        self.assertEqual((m.entry(0, 4), m.bench_entry(0, 0)), ((MII, 0), (0x14, 0)))
        self.assertEqual(pair_at(m, PICK[0] + 0x10 * 4), pair)
        # the 10th slot (the pitcher sits) <-> the Mii's order slot: the DH bats for the Mii now
        self.assertEqual(m.p5(0, m.order_index(0, 4), held=m.lay.slot10), 1)
        self.assertEqual(m.dhsel(0), MII)
        self.assertEqual((m.entry(0, 0)[0], pair_at(m, PICK[0])), (MII, pair))       # the entries traded whole


class MatchTests(unittest.TestCase):
    def match(self, mode=1):
        """Team 1: a Mii (registry id 6) in slot 5, another (id 8) on bench 2."""
        m = Match(4, team=1, mode=0, bench_ids=(0x40, 0x41, MII + 1))
        m.sim.w16(RECORDS + 0x4FE + 0x8E * 5, MII)
        put_mii(m, ENTRIES + 0x10 * 5, 0, registry_id=6)                     # the screen's own entry of slot 5
        m.sim.w32(RECORDS + H.MII_IDS + 0x24 + 4 * 5, 6)
        m.sim.w32(D + m.lay.BMII + 4 * (m.lay.n + 2), 8)
        m.construct(mode)
        return m

    def handle_of(self, m, at: int) -> int:
        h = m.sim.u32(at + 4)
        return struct.unpack('>i', m.sim.read(h + 4, 4))[0] if h else -1

    def test_m5_gives_the_bench_miis_cell_a_handle(self):
        m = self.match()
        scr = D + m.lay.SCR
        self.assertEqual([self.handle_of(m, scr + 0x10 * k) for k in range(3)], [-1, -1, 8])
        self.assertEqual(m.sim.u32(scr + 0x28), 0)                           # no count block: nothing to release
        h = m.sim.u32(scr + 0x24)
        self.assertEqual((h, m.sim.u8(h)), (D + m.lay.MIIH + 8 * 11, 1))

    def test_picking_up_a_bench_mii_hands_his_handle_to_the_held_icon(self):
        m = self.match()
        self.assertEqual(m.a_press(BENCH_CELL + 2), 1)
        self.assertEqual((m.sim.u32(DEFENSE + 0x98), m.sim.u32(DEFENSE + 0x9C)), (D + m.lay.MIIH + 8 * 11, 0))
        self.assertEqual(m.a_press(BENCH_CELL + 1), 1)                       # (the test's held state is per press)
        self.assertEqual(m.sim.u32(DEFENSE + 0x98), 0)

    def test_miis_go_to_the_bench_and_come_in_and_ok_moves_their_ids(self):
        m = self.match()
        # the Mii fielder (slot 5) sits for bench 1; the bench Mii (bench 2) comes in for slot 7
        self.assertEqual(m.a_press(BENCH_CELL + 1, held=5 + 2), 1)
        self.assertEqual((m.entry(5), m.scr(1)[0]), (0x41, MII))
        self.assertEqual(pair_at(m, ENTRIES + 0x10 * 5), (0, 0))             # his reference released (SET_ENTRY)
        self.assertEqual(self.handle_of(m, D + m.lay.SCR + 0x10), 6)
        self.assertEqual(m.a_press(7 + 2, held=BENCH_CELL + 2), 1)
        self.assertEqual((m.entry(7), m.scr(2)[0]), (MII + 1, 0x17))
        self.assertEqual(self.handle_of(m, ENTRIES + 0x10 * 7), 8)
        self.assertEqual(m.sim.u32(ENTRIES + 0x10 * 7 + 8), 0)
        self.assertEqual(self.handle_of(m, D + m.lay.SCR + 0x20), -1)
        # bench <-> bench: the handle goes along
        self.assertEqual(m.a_press(BENCH_CELL, held=BENCH_CELL + 1), 1)
        self.assertEqual([self.handle_of(m, D + m.lay.SCR + 0x10 * k) for k in range(4)], [6, -1, -1, -1])
        m.ok()
        self.assertEqual([mii_id(m, 1, s) for s in range(9)], [-1, -1, -1, -1, -1, -1, -1, 8, -1])
        self.assertEqual([bench_mii_id(m, 1, k) for k in range(4)], [6, -1, -1, -1])
        self.assertEqual([mii_id(m, 0, s) for s in range(9)], [-1] * 9)      # the other team untouched
        self.assertEqual((m.record_id(5), m.record_id(7), m.bench_record(0)[0]), (0x41, MII + 1, MII))
        # the next screen starts from the new places
        m.construct(1)
        self.assertEqual([self.handle_of(m, D + m.lay.SCR + 0x10 * k) for k in range(4)], [6, -1, -1, -1])

    def test_a_mii_fielder_can_come_back_before_ok(self):
        m = self.match()
        m.a_press(BENCH_CELL + 1, held=5 + 2)
        self.assertEqual(m.a_press(5 + 2, held=BENCH_CELL + 1), 1)
        self.assertEqual((m.entry(5), self.handle_of(m, ENTRIES + 0x10 * 5)), (MII, 6))
        m.ok()
        self.assertEqual((mii_id(m, 1, 5), bench_mii_id(m, 1, 1), m.flag('NCHG')), (6, -1, 0))

    def test_the_dh_swap_takes_the_mii_ids_along(self):
        m = Match(3, team=1, mode=0, bench_ids=(MII, 0x41))
        m.sim.w8(D + m.lay.DHFOR + 1, 4)                                     # team 1's Mii DH bats for slot 4
        m.sim.w8(D + m.lay.DHFOR, 0xFF)
        m.sim.w32(D + m.lay.BMII + 4 * m.lay.n, 9)
        m.sim.w8(GAME_OBJ + 0x2A, 1)                                         # team 1 bats
        m.sim.w32(GAME_OBJ + 0x44, 0)
        m.run('h1', {H.H1.site + 4}, r3=GAME_OBJ)
        self.assertEqual((m.record_id(4), mii_id(m, 1, 4), bench_mii_id(m, 1, 0)), (MII, 9, -1))
        m.sim.w8(GAME_OBJ + 0x2A, 0)                                         # the sides flip
        m.run('h1', {H.H1.site + 4}, r3=GAME_OBJ)
        self.assertEqual((m.record_id(4), mii_id(m, 1, 4), bench_mii_id(m, 1, 0)), (0x14, -1, 9))


if __name__ == '__main__':
    unittest.main()
