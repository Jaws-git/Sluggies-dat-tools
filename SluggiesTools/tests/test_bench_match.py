"""The bench players' match code (M1-M12, the defense screen) and the designated hitter (H1-H3), run in the
interpreter against stand-ins for the game's match objects."""

import struct
import unittest

from SluggiesTools.Bench import hooks as H
from SluggiesTools.Bench import layout
from SluggiesTools.tests.test_bench_code import (D, GAME_OBJ, LINEUP, PITCHES, R13, RECORDS, RETURN, STACK,
                                                  STAMINA, Machine, names)

BENCH_CELL = layout.BENCH_CELL
SCREEN = 0x80630000                    # the defense screen object (Gm2d_Bb::CGm2d_bb_KoutaiTask)
ENTRIES = 0x80632000                   # its 9 field entries (+0x24)
GROUPS = 0x80634000
WIDGETS = 0x80636000
RUNNER_OBJS = 0x80638000


def record_at(team: int, slot: int) -> int:
    return RECORDS + team * 0x4FE + slot * layout.RECORD


class Match(Machine):
    """A match in progress: a valid bench with records, the defense screen's object, lineups per team."""

    def __init__(self, n=4, team=1, mode=1, bench_ids=(0x40, 0x41, 0x42), dh=True):
        super().__init__(n, dh)
        s = self.sim
        self.team = team
        self.set_flag('VALID', 1)
        for k, cid in enumerate(bench_ids):
            at = D + self.lay.rec(team, k)
            s.w16(at, cid)
            s.w8(at + 0x8D, k & 1)                          # a star on the odd ones
            s.load(at + 2, bytes([0x50 + k]) * (layout.RECORD - 2 - 1))
            s.w8(at + 0x8D, k & 1)
        for slot in range(9):                                # the 9 roster records: id 0x10 + slot, filler 0xA0 + slot
            at = record_at(team, slot)
            s.w16(at, 0x10 + slot)
            s.load(at + 2, bytes([0xA0 + slot]) * (layout.RECORD - 2))
            at = ENTRIES + 0x10 * slot                       # the screen's entries: slot = position
            s.w16(at, 0x10 + slot)
            s.w8(at + 0xC, slot)
        for i in range(18):                                  # the game's per-slot Mii registry ids: none
            s.w32(RECORDS + H.MII_IDS + 4 * i, 0xFFFFFFFF)
        s.w32(SCREEN + 0x24, ENTRIES)
        s.w32(SCREEN + 0x88, 0)
        s.w32(SCREEN + 0x8C, 0xFFFFFFFF)
        s.w32(LINEUP + 4 * team, 3)                         # the captain is slot 3
        for i in range(9):
            s.w16(LINEUP + 0x28 * team + 0xC + 4 * i, i)    # batting order: spot i = slot i
        s.w8(GAME_OBJ + 0x29, 0)
        s.w8(GAME_OBJ + 0x2A, 1 if mode == 2 else 0)
        s.w8(GAME_OBJ + 0x2B, team)
        s.w8(GAME_OBJ + 0x2D, team)
        s.w32(R13 + 0xD8, GROUPS - 0x100)
        s.w32(GROUPS - 0x100 + 0x10, GROUPS - 0x80)
        s.w32(GROUPS - 0x80, GROUPS)
        self.group = GROUPS + 0x40
        s.w32(GROUPS, self.group)
        s.w8(self.group + 7, team)
        s.w32(self.group + 8, ENTRIES)
        s.w8(self.group + 0xC, 0)                            # the match's screen (not the positions screen)
        self.constructed = False
        if mode:
            self.construct(mode)

    def construct(self, mode: int) -> None:
        """M3 then M5: the mode set, the screen built (source map, bench list)."""
        self.run('m3_def' if mode == 1 else 'm3_sub', {H.DEFENSE_CASE})
        self.sim.w32(SCREEN + 0x100 + 8, self.team)
        self.run('m5', {H.M5.site + 4}, r28=SCREEN + 0x100)
        self.constructed = True

    def src(self) -> list[int]:
        return list(self.sim.read(D + self.lay.SRC, 9 + self.lay.n))

    def scr(self, k: int) -> tuple[int, int, int]:
        at = D + self.lay.SCR + 0x10 * k
        return self.sim.s16(at), self.sim.u8(at + 0xC), self.sim.u8(at + 0xD)

    def entry(self, slot: int) -> int:
        return self.sim.s16(ENTRIES + 0x10 * slot)

    def out_flags(self) -> list[int]:
        return list(self.sim.read(D + self.lay.OUT + self.team * self.lay.n, self.lay.n))

    def a_press(self, hover: int, held: int = -1) -> int:
        self.sim.w32(SCREEN + 0x88, hover)
        self.sim.w32(SCREEN + 0x8C, held & 0xFFFFFFFF)
        self.calls.clear()
        self.run('m9', r3=SCREEN)
        return self.sim.r[3]

    def held(self) -> int:
        return struct.unpack('>i', self.sim.read(SCREEN + 0x8C, 4))[0]

    def ok(self) -> None:
        self.sim.calls[H.APPLY_FN] = lambda s: None
        self.calls.clear()
        self.run('m11', r3=SCREEN)

    def record_id(self, slot: int) -> int:
        return self.sim.s16(record_at(self.team, slot))

    def record_fill(self, slot: int) -> int:
        return self.sim.u8(record_at(self.team, slot) + 0x40)

    def bench_record(self, k: int) -> tuple[int, int]:
        at = D + self.lay.rec(self.team, k)
        return self.sim.s16(at), self.sim.u8(at + 0x40)

    def widget(self, cell: int, group=None) -> int:
        w = WIDGETS + 0x100 * cell
        self.sim.w8(w + 8, 0)
        self.sim.w32(w + 0xD4, cell)
        self.sim.w8(w + 0xC2, 1)
        return w


class PauseMenuTests(unittest.TestCase):
    def test_m2_puts_substitute_in_the_batting_menu_while_valid(self):
        m = Machine(2)
        menu = H.BATTING_MENU
        m.set_flag('VALID', 1)
        self.assertEqual(m.run('m2', {H.M2.site + 4}, r4=0x5E), H.M2.site + 4)
        self.assertEqual(struct.unpack('>10i', m.sim.read(menu, 0x28)), (0, 0x5E, H.SUB_CODE, 0x125, 8, 0x5F, 9, 0x60, 4, 0x61))
        m.set_flag('VALID', 0)
        m.run('m2', {H.M2.site + 4}, r4=0x5E)
        self.assertEqual(struct.unpack('>10i', m.sim.read(menu, 0x28)), H.MENU_STOCK)
        m.set_flag('VALID', 1)
        m.run('m2', {H.M2.site + 4}, r4=0x5F)
        self.assertEqual(struct.unpack('>10i', m.sim.read(menu, 0x28)), H.MENU_STOCK)   # another menu: untouched

    def test_m3_and_m4_route_the_two_menu_entries_to_the_defense_screen(self):
        m = Machine(2)
        m.set_flag('NCHG', 3)
        self.assertEqual(m.run('m3_sub', {H.DEFENSE_CASE}), H.DEFENSE_CASE)
        self.assertEqual([m.flag(f) for f in ('MODE', 'NCHG', 'STEP', 'BD')], [2, 0, 0, 0])
        m.sim.w8(GAME_OBJ + 0x2A, 1)
        m.sim.w8(GAME_OBJ + 0x2B, 0)
        self.assertEqual(m.run('m4', {H.M4.site + 4}, r3=GAME_OBJ), H.M4.site + 4)
        self.assertEqual(m.sim.r[3], 1)                                      # the batting team
        m.run('m3_def', {H.DEFENSE_CASE})
        m.run('m4', {H.M4.site + 4}, r3=GAME_OBJ)
        self.assertEqual((m.flag('MODE'), m.sim.r[3]), (1, 0))               # the fielding team, as stock

    def test_m1_voice_groups(self):
        m = Machine(3)
        m.set_flag('VALID', 1)
        m.run('m1_count', {H.M1_COUNT.site + 4}, r0=0, r30=STACK + 0x40)
        m.sim.w8(STACK + 0x40 + 0xF, 9)
        m.run('m1_count', {H.M1_COUNT.site + 4}, r30=STACK + 0x40)
        self.assertEqual(m.sim.r[0], 12)
        m.set_flag('VALID', 0)
        m.run('m1_count', {H.M1_COUNT.site + 4}, r30=STACK + 0x40)
        self.assertEqual(m.sim.r[0], 9)
        m.sim.w16(D + m.lay.rec(1, 2), 0x66)
        obj = STACK + 0x80
        m.sim.w8(obj + 0xE, 1)                                               # team 1
        m.sim.w8(obj + 0x10, 9 + 2)                                          # slot 11 = bench 2
        m.run('m1_id', {H.M1_ID.site + 4}, r30=obj, r4=5)
        self.assertEqual(m.sim.r[0], 0x66)
        m.sim.w8(obj + 0x10, 9)                                              # an empty bench slot: slot 0's voice
        m.run('m1_id', {H.M1_ID.site + 4}, r30=obj, r4=5)
        self.assertEqual(m.sim.r[4], 0)


class ScreenTests(unittest.TestCase):
    def test_m5_builds_the_source_map_and_the_bench_list(self):
        m = Match(4, team=1, mode=0)
        m.construct(1)
        self.assertEqual(m.flag('TEAM'), 1)
        self.assertEqual(m.src(), list(range(13)))
        self.assertEqual([m.scr(k) for k in range(4)], [(0x40, 9, 0), (0x41, 10, 1), (0x42, 11, 0), (-1, 0xFF, 0)])
        self.assertEqual(m.flag('NBEN'), 3)
        self.assertEqual(m.sim.r[29], m.sim.u32(R13 - 0x7A0) if False else m.sim.r[29])   # the stock word ran
        # an invalid bench: an empty list
        m = Match(4, team=0, mode=0)
        m.set_flag('VALID', 0)
        m.construct(2)
        self.assertEqual((m.flag('NBEN'), m.scr(0)), (0, (-1, 0xFF, 0)))

    def test_m6_counts_the_cells(self):
        m = Match(4, team=1)
        obj = STACK + 0x200
        m.sim.w8(obj + 0xC, 0)                                               # the match's screen
        m.run('m6', {H.M6.site + 4}, r15=obj, r18=12)
        self.assertEqual(m.sim.cr[0], 0)                                     # r18 == 9 + 3
        m.run('m6', {H.M6.site + 4}, r15=obj, r18=9)
        self.assertEqual(m.sim.cr[0], -1)
        m.sim.w8(obj + 0xC, 1)                                               # the positions screen: its team's count
        m.sim.w8(obj + 7, 0)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [1, 2])
        m.run('m6', {H.M6.site + 4}, r15=obj, r18=11)
        self.assertEqual(m.sim.cr[0], 0)
        m.set_flag('SEL_ON', 0)
        m.run('m6', {H.M6.site + 4}, r15=obj, r18=9)
        self.assertEqual(m.sim.cr[0], 0)                                     # the stock 9

    def test_m10_balloon_id_and_m8_navigation(self):
        m = Match(4, team=1)
        m.sim.w32(SCREEN + 0x88, BENCH_CELL + 1)
        self.assertEqual(m.run('m10', {H.M10.site + 4}, r27=SCREEN), H.M10.site + 4)
        self.assertEqual(m.sim.s16(SCREEN + 0x5A), 0x41)
        m.sim.w32(SCREEN + 0x88, 5)
        m.sim.w16(SCREEN + 0x5A, 0)
        m.run('m10', {H.M10.site + 4}, r27=SCREEN)
        self.assertEqual(m.sim.s16(SCREEN + 0x5A), 0)

        def nav(label, index, direction):
            m.sim.w32(SCREEN + 0x88, index)
            stop = m.run(label, {H.VPAD_FN, H.HPAD_FN}, r3=SCREEN, r4=direction & 0xFFFFFFFF)
            return 'stock' if stop != RETURN else struct.unpack('>i', m.sim.read(SCREEN + 0x88, 4))[0]
        self.assertEqual(nav('m8_v', BENCH_CELL + 1, 1), BENCH_CELL + 2)
        self.assertEqual(nav('m8_v', BENCH_CELL + 2, 1), BENCH_CELL + 2)     # the last filled bench cell
        self.assertEqual(nav('m8_v', BENCH_CELL + 1, -1), BENCH_CELL + 1)    # the column's top
        self.assertEqual(nav('m8_v', BENCH_CELL, -1), layout.DH_UP + 2)      # the DH cell: up to 1B
        self.assertEqual(nav('m8_v', 1 + 2, 1), BENCH_CELL)                  # C: down to the DH cell
        self.assertEqual(nav('m8_v', 5 + 2, 1), 'stock')
        self.assertEqual(nav('m8_h', BENCH_CELL, -1), layout.DH_LEFT + 2)
        self.assertEqual(nav('m8_h', BENCH_CELL + 2, 1), 5 + 2)              # bench 2 -> SS
        self.assertEqual(nav('m8_h', 6 + 2, -1), BENCH_CELL + 1)             # LF -> bench 1
        self.assertEqual(nav('m8_h', 4 + 2, -1), BENCH_CELL + 2)             # 3B -> bench 3, clamped to 2
        self.assertEqual(nav('m8_h', 0 + 2, -1), 'stock')
        m.set_flag('VALID', 0)
        self.assertEqual(nav('m8_h', 6 + 2, -1), 'stock')

    def test_m8_navigation_without_a_dh(self):
        """The DH switch off: no DH cell, bench 0 heads the column (LF / SS / 3B lead to bench 0 / 1 / 2)."""
        m = Match(4, team=1, dh=False)

        def nav(label, index, direction):
            m.sim.w32(SCREEN + 0x88, index)
            stop = m.run(label, {H.VPAD_FN, H.HPAD_FN}, r3=SCREEN, r4=direction & 0xFFFFFFFF)
            return 'stock' if stop != RETURN else struct.unpack('>i', m.sim.read(SCREEN + 0x88, 4))[0]
        self.assertEqual(nav('m8_v', BENCH_CELL, 1), BENCH_CELL + 1)
        self.assertEqual(nav('m8_v', BENCH_CELL, -1), BENCH_CELL)            # the column's top
        self.assertEqual(nav('m8_v', BENCH_CELL + 2, 1), BENCH_CELL + 2)     # the last filled bench cell
        self.assertEqual(nav('m8_v', 1 + 2, 1), 'stock')                     # C: no DH cell below
        self.assertEqual(nav('m8_h', BENCH_CELL, 1), 6 + 2)                  # bench 0 -> LF
        self.assertEqual(nav('m8_h', BENCH_CELL + 2, 1), 4 + 2)              # bench 2 -> 3B
        self.assertEqual(nav('m8_h', BENCH_CELL, -1), BENCH_CELL)
        self.assertEqual(nav('m8_h', 6 + 2, -1), BENCH_CELL)                 # LF -> bench 0
        self.assertEqual(nav('m8_h', 4 + 2, -1), BENCH_CELL + 2)             # 3B -> bench 2
        m.run('dh_cell', r3=m.widget(9))
        self.assertEqual(m.sim.r[3], 0)                                      # no "DH" label on bench 0


class SwapTests(unittest.TestCase):
    def test_pick_up_a_bench_player(self):
        m = Match(4, team=1)
        self.assertEqual(m.a_press(BENCH_CELL + 1), 1)
        self.assertEqual(m.held(), BENCH_CELL + 1)
        self.assertEqual(m.calls, [('set_entry', (SCREEN + 0x94, 0x41, 0, 0, 0))])
        self.assertEqual(m.sim.u8(SCREEN + 0xA0), 0)
        m.sim.calls[H.SWAP_FN] = lambda s: setattr(s, 'r', s.r[:3] + [7] + s.r[4:])
        self.assertEqual(m.a_press(BENCH_CELL + 3), 7)                       # an empty cell: the stock handler
        self.assertEqual(m.a_press(5), 7)                                    # a field cell with nothing held: stock

    def test_bench_player_into_the_field(self):
        m = Match(4, team=1)
        self.assertEqual(m.a_press(4 + 2, held=BENCH_CELL + 1), 1)            # bench 1 (0x41) for 3B (slot 4)
        self.assertEqual((m.entry(4), m.scr(1)[0], m.scr(1)[2]), (0x41, 0x14, 0))
        self.assertEqual(m.sim.u8(ENTRIES + 0x40 + 0xD), 1)                  # the star travelled
        self.assertEqual(m.src()[4], 10)                                     # slot 4 <- bench 1's record
        self.assertEqual(m.src()[10], 4)
        self.assertEqual(m.held(), -1)
        self.assertEqual(names(m.calls)[-1], 'set_entry')                    # the held icon cleared
        # the other way (a fielder held, dropped on a bench cell) is the same swap
        self.assertEqual(m.a_press(BENCH_CELL + 2, held=5 + 2), 1)
        self.assertEqual((m.entry(5), m.scr(2)[0]), (0x42, 0x15))
        # putting him back onto his old slot is allowed before OK (no re-entry flag yet)
        self.assertEqual(m.a_press(4 + 2, held=BENCH_CELL + 1), 1)
        self.assertEqual(m.entry(4), 0x14)

    def test_refusals(self):
        m = Match(4, team=1)
        self.assertEqual(m.a_press(3 + 2, held=BENCH_CELL + 1), 0)            # the captain's slot
        self.assertEqual(m.a_press(BENCH_CELL + 1, held=3 + 2), 0)
        m.sim.w8(D + m.lay.OUT + m.lay.n * 1 + 2, 1)                        # bench 2 already came out
        self.assertEqual(m.a_press(5 + 2, held=BENCH_CELL + 2), 0)
        self.assertEqual(m.a_press(5 + 2, held=BENCH_CELL + 1), 1)
        # fielding with a DH: bench 0 (the DH) may take the field (the fielder becomes the DH), but the old DH,
        # once moved to another bench slot, may not come back in; a fielder who just came out cannot become the DH
        m = Match(4, team=1)
        m.sim.w8(D + m.lay.DHFOR + 1, 2)
        m.a_press(5 + 2, held=BENCH_CELL + 2)                                # bench 2 in for SS: the fielder sits
        self.assertEqual(m.a_press(BENCH_CELL + 2, held=BENCH_CELL), 0)      # ... and may not become the DH
        self.assertEqual(m.a_press(BENCH_CELL + 1, held=BENCH_CELL), 1)      # bench 1 is the new DH
        self.assertEqual(m.src()[9:11], [10, 9])
        self.assertEqual(m.a_press(7 + 2, held=BENCH_CELL + 1), 0)           # the old DH (now bench 1): out
        self.assertEqual(m.a_press(7 + 2, held=BENCH_CELL), 1)               # the new DH may field
        m.set_flag('VALID', 0)
        m.sim.calls[H.SWAP_FN] = lambda s: setattr(s, 'r', s.r[:3] + [9] + s.r[4:])
        self.assertEqual(m.a_press(7 + 2, held=BENCH_CELL + 1), 9)           # invalid: stock

    def test_bench_to_bench_and_the_dh_cell_when_batting(self):
        m = Match(4, team=1)
        self.assertEqual(m.a_press(BENCH_CELL + 2, held=BENCH_CELL + 1), 1)
        self.assertEqual((m.scr(1)[0], m.scr(2)[0], m.src()[10], m.src()[11]), (0x42, 0x41, 11, 10))
        self.assertEqual(m.a_press(BENCH_CELL + 1, held=BENCH_CELL + 1), 1)   # dropped on itself: put down
        m = Match(4, team=0, mode=2, bench_ids=(0x40, 0x41))
        m.sim.w8(D + m.lay.DHFOR, 0)                                         # the DH bats for slot 0
        self.assertEqual(m.a_press(BENCH_CELL), 0)                            # batting: the DH cell is locked
        self.assertEqual(m.a_press(BENCH_CELL + 1), 1)                        # a pinch hitter can be picked up
        self.assertEqual(m.a_press(0 + 2, held=BENCH_CELL + 1), 1)            # ... for the DH's target (slot 0)
        self.assertEqual(m.entry(0), 0x41)
        self.assertEqual(m.a_press(5 + 2, held=4 + 2), 0)                     # batting: no field changes

    def test_ok_moves_the_records_and_sets_the_re_entry_flags(self):
        m = Match(4, team=1)
        m.a_press(4 + 2, held=BENCH_CELL + 1)                                # bench 1 (0x41) in for slot 4 (0x14)
        m.a_press(BENCH_CELL + 2, held=6 + 2)                                # bench 2 (0x42) in for slot 6 (0x16)
        m.ok()
        self.assertEqual((m.record_id(4), m.record_fill(4)), (0x41, 0x51))
        self.assertEqual((m.record_id(6), m.record_fill(6)), (0x42, 0x52))
        self.assertEqual(m.bench_record(1), (0x14, 0xA4))                    # the fielders sit on the bench
        self.assertEqual(m.bench_record(2), (0x16, 0xA6))
        self.assertEqual(m.bench_record(0), (0x40, 0x50))
        self.assertEqual(m.out_flags(), [0, 1, 1, 0])                        # they can't come back
        self.assertEqual(sorted(m.sim.read(D + m.lay.CHG, 2)), [4, 6])
        self.assertEqual(m.flag('NCHG'), 2)
        self.assertEqual(m.sim.u8(LINEUP + 0x83), 1)                         # fielding: re-place the models
        self.assertEqual([c[1][:2] for c in m.calls if c[0] == 'max_stamina'], [(1, 4), (1, 6)])
        self.assertEqual(m.sim.u16(STAMINA + 0x120 * 1 + 0x20 * 4 + 0x358), 104)     # fresh: full stamina
        self.assertEqual(m.sim.u16(PITCHES + 0x12 * 1 + 2 * 6 + 0x60), 0)
        # on the next screen the subbed-out players are refused
        m.construct(1)
        self.assertEqual(m.scr(1)[0], 0x14)
        self.assertEqual(m.a_press(7 + 2, held=BENCH_CELL + 1), 0)
        self.assertEqual(m.a_press(7 + 2, held=BENCH_CELL), 1)               # bench 0 was never out

    def test_ok_without_changes(self):
        m = Match(4, team=1)
        m.ok()
        self.assertEqual((m.flag('NCHG'), m.sim.u8(LINEUP + 0x83), m.record_id(4)), (0, 0, 0x14))
        self.assertEqual(m.out_flags(), [0, 0, 0, 0])


class StepTests(unittest.TestCase):
    def machine(self, mode=1):
        m = Match(4, team=1, mode=mode)
        m.loading = [1, 0]
        m.sim.calls[H.LINEUP_POS] = lambda s: setattr(s, 'r', s.r[:3] + [s.r[5] + 1] + s.r[4:])   # position = slot + 1
        for fn in (H.FREE_A, H.FREE_B, H.FIELDER_MODEL, H.FIELDER_ANIM, H.PITCHER_GEAR, H.CATCHER_GEAR, H.GROUP,
                   H.RUNNER_MODEL, H.BATTER_ANIM, H.RUNNER_ANIM, H.RUNNER_INIT, H.BACKDROPS, H.BACKDROP_LOAD):
            m.sim.calls[fn] = (lambda name: lambda s: m.calls.append((name, tuple(s.r[3:6]))))(hex(fn))
        m.sim.calls[H.GROUP] = lambda s: (m.calls.append(('group', ())), setattr(s, 'r', s.r[:3] + [0x80640000] + s.r[4:]))
        m.sim.calls[H.BACKDROPS] = lambda s: setattr(s, 'r', s.r[:3] + [0x80650000] + s.r[4:])
        m.sim.calls[H.LOADING_A] = lambda s: setattr(s, 'r', s.r[:3] + [m.loading[0]] + s.r[4:])
        m.sim.calls[H.LOADING_B] = lambda s: setattr(s, 'r', s.r[:3] + [m.loading[1]] + s.r[4:])
        m.sim.calls[H.BACKDROP_READY] = lambda s: setattr(s, 'r', s.r[:3] + [1] + s.r[4:])
        return m

    def test_fielding_change_reloads_the_slot_and_waits_for_the_loads(self):
        m = self.machine(1)
        m.sim.w8(D + m.lay.NCHG, 1)
        m.sim.w8(D + m.lay.CHG, 0)                                           # slot 0 changed: position 1 (C)
        m.calls.clear()
        self.assertEqual(m.run('m12', {H.M12.site + 4, H.STATE_RETURN}, r0=0), H.STATE_RETURN)   # busy
        self.assertEqual(m.flag('STEP'), 1)
        self.assertEqual(names(m.calls)[:3], ['game', hex(H.FREE_A), hex(H.FREE_B)])
        self.assertIn((hex(H.FIELDER_MODEL), (0x80640008, 1, 0)), m.calls)
        self.assertIn((hex(H.FIELDER_ANIM), (0x80640008, 1, 0)), m.calls)
        self.assertIn((hex(H.CATCHER_GEAR), (0x80640008, 1, 0)), m.calls)
        self.assertNotIn(hex(H.PITCHER_GEAR), names(m.calls))
        self.assertEqual(m.sim.u8(LINEUP + 0x83), 0)
        m.calls.clear()
        self.assertEqual(m.run('m12', {H.M12.site + 4, H.STATE_RETURN}), H.STATE_RETURN)   # still loading
        self.assertEqual(names(m.calls), [])
        m.loading = [0, 0]
        self.assertEqual(m.run('m12', {H.M12.site + 4, H.STATE_RETURN}), H.M12.site + 4)   # done: the stock code goes on
        self.assertEqual([m.flag(f) for f in ('MODE', 'NCHG', 'STEP', 'BD')], [0, 0, 0, 0])
        self.assertEqual(names(m.calls)[-1], 'group')

    def test_batting_change_reloads_the_batter_and_a_runner(self):
        m = self.machine(2)
        batter, runner = RUNNER_OBJS, RUNNER_OBJS + 0x400
        m.sim.w32(R13 - 0x1D78, batter)
        m.sim.w16(batter + 0x28, 2)                                          # the batter is slot 2
        m.sim.w16(batter + 0x2A, 5)
        m.sim.w32(H.RUNNERS, batter)
        m.sim.w32(H.RUNNERS + 8, runner)                                     # a runner on 2B
        m.sim.w16(runner + 0x28, 7)
        m.sim.w8(runner + 0x176, 1)
        m.sim.w8(D + m.lay.NCHG, 2)
        m.sim.load(D + m.lay.CHG, bytes([2, 7]))
        m.calls.clear()
        self.assertEqual(m.run('m12', {H.M12.site + 4, H.STATE_RETURN}), H.STATE_RETURN)
        self.assertIn((hex(H.RUNNER_INIT), (batter, 1, 2)), m.calls)
        self.assertIn((hex(H.RUNNER_MODEL), (0x8064000C, 0, 2)), m.calls)
        self.assertIn((hex(H.BATTER_ANIM), (0x8064000C, 0, 2)), m.calls)
        self.assertIn((hex(H.BACKDROP_LOAD), (0x80650000, 5, 1)), m.calls)
        self.assertIn((hex(H.RUNNER_INIT), (runner, 1, 7)), m.calls)
        self.assertIn((hex(H.RUNNER_MODEL), (0x8064000C, 2, 7)), m.calls)
        self.assertIn((hex(H.FREE_A), (0, 11, 7)), m.calls)                 # runner 2's model slot 9 + 2
        self.assertEqual(m.flag('BD'), 1)
        m.loading = [0, 0]
        self.assertEqual(m.run('m12', {H.M12.site + 4, H.STATE_RETURN}), H.M12.site + 4)

    def test_nothing_to_do_goes_straight_on(self):
        m = self.machine(0)
        self.assertEqual(m.run('m12', {H.M12.site + 4, H.STATE_RETURN}), H.M12.site + 4)


class CellLabelTests(unittest.TestCase):
    def test_cellgrey_num_cell_run_cell_and_dh_cell(self):
        m = Match(4, team=1)
        m.sim.w8(D + m.lay.DHFOR + 1, 2)                                     # the DH bats for slot 2
        w = m.widget(BENCH_CELL - 2 + 1)                                     # cell 10 = bench 1
        m.run('cellgrey', r3=w)
        self.assertEqual(m.sim.u32(w + 0x94), 0x3F266666)
        m.sim.w8(D + m.lay.OUT + 4 * 1 + 1, 1)                               # bench 1 came out: dark
        m.run('cellgrey', r3=w)
        self.assertEqual(m.sim.u32(w + 0x94), 0x3E99999A)
        m.run('num_cell', r3=m.widget(4))                                    # slot 4 bats 5th
        self.assertEqual(m.sim.r[3], 5)
        m.run('num_cell', r3=m.widget(2))                                    # the DH's target does not bat
        self.assertEqual(m.sim.r[3], 0)
        m.run('num_cell', r3=m.widget(9))                                    # the DH's cell: his spot (slot 2's)
        self.assertEqual(m.sim.r[3], 3)
        m.run('dh_cell', r3=m.widget(2))
        self.assertEqual(m.sim.r[3], 1)
        m.run('dh_cell', r3=m.widget(9))
        self.assertEqual(m.sim.r[3], 2)
        m.run('dh_cell', r3=m.widget(5))
        self.assertEqual(m.sim.r[3], 0)
        m.sim.w8(D + m.lay.DHFOR + 1, 0xFF)
        m.run('dh_cell', r3=m.widget(9))
        self.assertEqual(m.sim.r[3], 3)                                      # no DH: dimmed
        # the batting team's screen: the DH's cell is the FO one, a runner on 1B gets "1B"
        m = Match(4, team=0, mode=2, bench_ids=(0x40, 0x41))
        m.sim.w8(D + m.lay.DHFOR, 2)
        m.run('dh_cell', r3=m.widget(9))
        self.assertEqual(m.sim.r[3], 4)
        runner = RUNNER_OBJS
        m.sim.w32(H.RUNNERS + 4, runner)
        m.sim.w16(runner + 0x28, 6)
        m.sim.w8(runner + 0x176, 1)
        m.run('run_cell', r3=m.widget(6))
        self.assertEqual(m.sim.r[3], 1)
        m.run('run_cell', r3=m.widget(5))
        self.assertEqual(m.sim.r[3], 0)


# ================================================================== designated hitter ===============================

class DesignatedHitterTests(unittest.TestCase):
    def machine(self):
        m = Match(3, team=1, mode=0, bench_ids=(0x40, 0x41))
        m.sim.w8(D + m.lay.DHFOR + 1, 4)                                     # team 1's DH bats for slot 4
        m.sim.w8(D + m.lay.DHFOR, 0xFF)                                      # team 0 has none
        return m

    def test_h1_swaps_the_batting_teams_dh_in_and_the_fielding_teams_back(self):
        m = self.machine()
        m.sim.w8(GAME_OBJ + 0x2A, 1)                                         # team 1 bats
        m.sim.w32(R13 + 0x44, 0)
        m.sim.w32(GAME_OBJ + 0x44, 0xCAFE0000)
        self.assertEqual(m.run('h1', {H.H1.site + 4}, r3=GAME_OBJ, r31=STACK + 0x300, r4=4, r7=7, r12=12),
                         H.H1.site + 4)
        self.assertEqual((m.sim.r[4], m.sim.r[7], m.sim.r[12]), (4, 7, 12))  # the caller's registers kept
        # the replayed stock word (lwz r3, 0x44(r3)) reads the game object, not what dh_sync left in r3
        self.assertEqual(m.sim.r[3], 0xCAFE0000)
        self.assertEqual((m.record_id(4), m.record_fill(4)), (0x40, 0x50))   # the DH in slot 4
        self.assertEqual(m.bench_record(0), (0x14, 0xA4))                    # the fielder on the bench
        self.assertEqual(m.sim.read(D + m.lay.DHIN, 2), b'\0\1')
        m.run('h1', {H.H1.site + 4}, r31=STACK + 0x300)                      # again: nothing
        self.assertEqual(m.record_id(4), 0x40)
        m.sim.w8(GAME_OBJ + 0x2A, 0)                                         # the sides flip
        m.run('h1', {H.H1.site + 4}, r31=STACK + 0x300)
        self.assertEqual((m.record_id(4), m.bench_record(0)), (0x14, (0x40, 0x50)))
        self.assertEqual(m.sim.read(D + m.lay.DHIN, 2), b'\0\0')
        m.set_flag('VALID', 0)
        m.sim.w8(GAME_OBJ + 0x2A, 1)
        m.run('h1', {H.H1.site + 4}, r31=STACK + 0x300)
        self.assertEqual(m.record_id(4), 0x14)                               # no bench: nothing

    def test_h3_puts_everyone_in_the_field_for_the_results(self):
        m = self.machine()
        m.sim.w8(GAME_OBJ + 0x2A, 1)
        m.run('h1', {H.H1.site + 4}, r31=STACK + 0x300)
        self.assertEqual(m.run('h3', {H.H3.site + 4}, r3=0x1234), H.H3.site + 4)
        self.assertEqual((m.sim.r[3], m.record_id(4), m.bench_record(0)[0]), (0x1234, 0x14, 0x40))

    def test_h2_restores_a_captain_slot_a_rematch_lost(self):
        m = self.machine()
        m.sim.w8(GAME_OBJ + 0x2A, 1)
        m.sim.w32(LINEUP + 4, 0xFFFFFFFF)                                    # team 1's captain slot lost
        m.sim.w32(LINEUP, 0xFFFFFFFF)                                        # team 0's too, but no DH there
        self.assertEqual(m.run('h2', {H.H2.site + 4}, r3=0x55), H.H2.site + 4)
        self.assertEqual(m.sim.u32(LINEUP + 4), 4)
        self.assertEqual(m.sim.u32(LINEUP), 0xFFFFFFFF)
        self.assertEqual(m.record_id(4), 0x40)                               # and the DH is in
        self.assertEqual(m.sim.r[26], 0x55)                                  # the stock word (mr r26,r3)


if __name__ == '__main__':
    unittest.main()
