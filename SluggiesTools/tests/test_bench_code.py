"""The bench players' hook code (SluggiesTools/Bench/code.py), run in the PowerPC interpreter against stand-ins
for the game's data and functions: the roster screen, the positions screen, the match and the designated hitter."""

import struct
import unittest

from SluggiesTools.Bench import code as bench_code
from SluggiesTools.Bench import hooks as H
from SluggiesTools.Bench import layout
from SluggiesTools.tests.ppc_sim import Sim

D = 0x807C1020                          # the data block
R13 = 0x80700000
R2 = 0x80710000
STACK = 0x80680000
RETURN = 0x80001000                     # LR on entry: a stop
SETTINGS = 0x80610000                   # *(r13-0xB00): the match settings
RECORDS = 0x80612000                    # *(r13-0x2C8): the roster records (2 x 9 x 0x8E)
PICKS = 0x80614000                      # a pick-list object: team t's entries at +0x28 + 0x90 t
SCREEN = 0x80616000                     # the roster / positions screen object
LINEUP = 0x80618000                     # *(r13-0x15A8)
STAMINA = 0x8061A000                    # *(r13-0x1570)
PITCHES = 0x8061C000                    # *(r13-0x163C)
TEAMMAP = 0x8061E000                    # *(r13-0x1620)
GAME_OBJ = 0x80620000
ELEMENTS = {'dh': 204, 'num': 205, 'fo': 206}
FLAGS_OFF = 0x6BC
POOL_BUF_FILL = 0x80


class Machine:
    """The data block and the code in a ``Sim``, with the game's globals and recording stand-ins."""

    def __init__(self, n=5, dh=True, flags_off=FLAGS_OFF):
        self.lay = lay = layout.Layout(n, dh)
        self.asm = bench_code.code(D + lay.size, D, lay, flags_off, ELEMENTS)
        self.labels = self.asm.labels
        vt = {'base': H.VT_BASE_STOCK, 'kao': H.VT_KAO_STOCK}
        data = layout.initial_data(lay, H.MENU_STOCK, 0x125, H.SUB_CODE, vt,
                                   {'base': self.labels['draw_base'], 'kao': self.labels['draw_kao']})
        self.sim = sim = Sim()
        sim.load(D, data)
        sim.load(self.asm.base, self.asm.assemble())
        sim.r[1], sim.r[2], sim.r[13], sim.lr = STACK, R2, R13, RETURN
        for offset, at in ((-0xB00, SETTINGS), (-0x2C8, RECORDS), (-0x15A8, LINEUP), (-0x1570, STAMINA),
                           (-0x163C, PITCHES), (-0x1620, TEAMMAP)):
            sim.w32(R13 + offset, at)
        self.calls: list = []
        self.random = 0

        def record(name, result=None, write=None):
            def fn(s):
                self.calls.append((name, tuple(s.r[3:8])))
                if write is not None:
                    write(s)
                if result is not None:
                    s.r[3] = result(s) if callable(result) else result
                s.r[0] = s.r[11] = s.r[12] = 0xDEAD          # a call clobbers the volatile registers
            return fn
        sim.calls[H.SET_ENTRY] = record('set_entry', write=self._set_entry)
        sim.calls[H.SET_MII] = record('set_mii', write=self._set_mii)
        sim.calls[H.RECORD] = record('record', write=self._build_record)
        sim.calls[H.RANDOM] = record('random', result=lambda s: self.random)
        sim.calls[H.SOUND] = record('sound')
        sim.calls[H.MEMCPY] = record('memcpy', write=lambda s: s.load(s.r[3], s.read(s.r[4], s.r[5])))
        sim.calls[H.GAME] = record('game', result=GAME_OBJ)
        sim.calls[H.PRE_CHANGED] = record('changed')
        sim.calls[H.PRE_HELD_ICON] = record('held_icon')
        sim.calls[H.CAPTAIN] = record('captain', result=lambda s: self.captain)
        sim.calls[H.MAX_STAMINA] = record('max_stamina', result=lambda s: 100 + s.r[4])
        self.captain = 0x7F
        self.mii_type = 0x4D

    def _set_entry(self, s):
        """``CMemberSlot::Set``: the id; the entry's Mii reference is released and cleared."""
        s.w16(s.r[3], s.r[4])
        s.w32(s.r[3] + 4, 0)
        s.w32(s.r[3] + 8, 0)

    def _set_mii(self, s):
        """The Mii variant: the entry takes the reference pair at r4 (the type id comes from the registry)."""
        s.w16(s.r[3], self.mii_type)
        s.w32(s.r[3] + 4, s.u32(s.r[4]))
        s.w32(s.r[3] + 8, s.u32(s.r[4] + 4))

    def _build_record(self, s):
        s.w16(s.r[4], s.r[5])
        s.w8(s.r[4] + 0x8D, s.r[6])

    def cpu(self, team: int, is_cpu: bool = True):
        self.sim.w8(SETTINGS + 0x16 + team, 0xFF if is_cpu else 0)

    def fake(self, team: int, k: int) -> int:
        return D + self.lay.fake(team, k)

    def set_bench(self, team: int, ids, stars=()):
        for k in range(9):
            at = self.fake(team, k)
            cid = ids[k] if k < len(ids) else -1
            self.sim.w16(at, cid)
            self.sim.w8(at + 0xD, stars[k] if k < len(stars) else 0)

    def bench(self, team: int) -> list[int]:
        return [self.sim.s16(self.fake(team, k)) for k in range(self.lay.n)]

    def flag(self, name: str) -> int:
        return self.sim.u8(D + getattr(self.lay, name))

    def set_flag(self, name: str, value: int):
        self.sim.w8(D + getattr(self.lay, name), value)

    def run(self, label: str, stops=(), **regs) -> int:
        for name, value in regs.items():
            self.sim.r[int(name[1:])] = value & 0xFFFFFFFF
        return self.sim.run(self.labels[label], {RETURN, *stops})

    def pick_list(self, team: int, ids, positions=None) -> None:
        """The pick-list object's 9 entries of ``team`` (positions default to the slot order 0..8)."""
        for k in range(9):
            at = PICKS + 0x28 + 0x90 * team + 0x10 * k
            self.sim.w16(at, ids[k] if k < len(ids) else -1)
            self.sim.w8(at + 0xC, positions[k] if positions else k)


def names(calls):
    return [c[0] for c in calls]


# ================================================================== roster screen ====================================

class RosterScreenTests(unittest.TestCase):
    def test_s1_empties_the_benches_and_turns_select_mode_on(self):
        m = Machine(3)
        m.set_bench(0, [1, 2, 3])
        m.sim.w32(D + m.lay.BW + 4, 0x12345678)
        m.set_flag('VALID', 1)
        m.sim.w16(D + m.lay.DHSEL, 7)
        stop = m.run('s1', {H.S1.site + 4}, r9=0x999, r10=0xAAA)
        self.assertEqual(stop, H.S1.site + 4)
        self.assertEqual((m.sim.r[9], m.sim.r[10]), (0x999, 0xAAA))     # the arguments survive
        self.assertEqual(m.sim.r[1], STACK - 0x30)                        # the site's own stwu
        for t in range(2):
            for k in range(9):
                at = m.fake(t, k)
                self.assertEqual((m.sim.s16(at), m.sim.u8(at + 0xC), m.sim.u8(at + 0xD)),
                                 (-1, 9 + k if k < 3 else 0xFF, 0))
        self.assertEqual((m.flag('SEL_ON'), m.flag('VALID')), (1, 0))
        self.assertEqual(m.sim.read(D + m.lay.BW, 8 * 3), bytes(24))
        self.assertEqual(m.sim.s16(D + m.lay.DHSEL), layout.DH_PITCHER)
        off = Machine(3, dh=False)
        off.sim.w16(D + off.lay.DHSEL, 7)
        off.run('s1', {H.S1.site + 4})
        self.assertEqual(off.sim.s16(D + off.lay.DHSEL), layout.DH_OFF)

    def test_first_empty(self):
        m = Machine(4)
        m.set_bench(1, [5, 6])
        m.run('first_empty', r3=1)
        self.assertEqual(m.sim.r[3], 2)
        m.set_bench(1, [5, 6, 7, 8])
        m.run('first_empty', r3=1)
        self.assertEqual(m.sim.r[3] & 0xFFFFFFFF, 0xFFFFFFFF)
        m.run('first_empty', r3=0)
        self.assertEqual(m.sim.r[3], 0)

    def test_fill_takes_random_characters_from_the_pool(self):
        m = Machine(3)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [0x10])
        pool = [0x20, 0x21, 0x22, 0x23]

        def pool_fn(s):
            self.assertEqual((s.r[3], s.r[4], s.r[5], s.r[6]), (SCREEN, D + m.lay.BUF, 0, 0))
            for i, cid in enumerate(pool):
                s.w16(s.r[4] + 2 * i, cid)
            s.r[3] = len(pool)
        m.sim.calls[H.POOL] = pool_fn
        m.random = 2
        m.run('fill', r3=SCREEN, r4=0)
        self.assertEqual(m.bench(0), [0x10, 0x22, 0x22])
        self.assertEqual([c for c in m.calls if c[0] == 'random'], [('random', (0, 3, 0, 0, 0))] * 2)
        self.assertEqual(m.sim.u8(m.fake(0, 1) + 0xD), 0)                 # no star
        # select mode off: nothing
        m = Machine(3)
        m.sim.calls[H.POOL] = pool_fn
        m.run('fill', r3=SCREEN, r4=0)
        self.assertEqual(m.bench(0), [-1, -1, -1])
        # an empty pool stops the fill
        m = Machine(3)
        m.set_flag('SEL_ON', 1)
        m.sim.calls[H.POOL] = lambda s: setattr(s, 'r', s.r[:3] + [0] + s.r[4:])
        m.run('fill', r3=SCREEN, r4=1)
        self.assertEqual(m.bench(1), [-1, -1, -1])
        self.assertEqual(names(m.calls), [])

    def test_fill_clamps_the_pool_to_the_buffer(self):
        m = Machine(1)
        m.set_flag('SEL_ON', 1)
        m.sim.calls[H.POOL] = lambda s: setattr(s, 'r', s.r[:3] + [200] + s.r[4:])
        m.random = 0
        m.run('fill', r3=SCREEN, r4=0)
        self.assertEqual(m.calls[0], ('random', (0, 0x7F, 0, 0, 0)))

    def s2(self, m, team, target_team, slot=3):
        out_team, out_slot = STACK + 0x100, STACK + 0x104

        def target(s):
            s.w32(out_team, target_team & 0xFFFFFFFF)
            s.w32(out_slot, slot)
        m.sim.calls[H.TARGET] = target
        m.run('s2', r3=SCREEN, r4=team, r5=out_team, r6=out_slot)
        return struct.unpack('>i', m.sim.read(out_team, 4))[0], m.sim.u32(out_slot)

    def test_s2_sends_an_overflow_pick_to_the_bench(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        self.assertEqual(self.s2(m, 0, 0), (0, 3))                        # the 9 have room: untouched
        m.set_bench(0, [0x10])
        self.assertEqual(self.s2(m, 0, -1), (0, 9 + 1))                   # own bench slot 1
        m.set_bench(0, [0x10, 0x11])
        self.assertEqual(self.s2(m, 0, -1), (-1, 3))                      # full, the other team is human
        m.cpu(1)
        self.assertEqual(self.s2(m, 0, -1), (1, 9))                       # the CPU team's bench
        m.set_bench(1, [0x20, 0x21])
        self.assertEqual(self.s2(m, 0, -1), (-1, 3))
        m.set_flag('SEL_ON', 0)
        m.set_bench(0, [])
        self.assertEqual(self.s2(m, 0, -1), (-1, 3))                      # select mode off: stock

    def test_s3_stores_a_bench_pick_in_our_entry(self):
        m = Machine(3)
        heads = SCREEN
        m.sim.w8(heads + FLAGS_OFF + 7, 1)                                 # head 7 has the star
        m.sim.w32(STACK + 8, 9 + 2)                                        # slot 11: bench 2
        m.sim.w32(STACK + 0xC, 1)                                          # team 1
        m.sim.cr[1] = 0                                                    # not "less": the slot is >= 9
        stop = m.run('s3', {H.S3_LT, H.S3_NE, H.S3_STORED}, r26=0x33, r27=heads, r31=7)
        self.assertEqual(stop, H.S3_STORED)
        self.assertEqual(m.calls, [('set_entry', (m.fake(1, 2), 0x33, 0, 0, 0))])
        self.assertEqual((m.sim.s16(m.fake(1, 2)), m.sim.u8(m.fake(1, 2) + 0xD)), (0x33, 1))
        m.sim.w32(STACK + 8, 9 + 3)
        self.assertEqual(m.run('s3', {H.S3_LT, H.S3_NE, H.S3_STORED}), H.S3_NE)
        m.sim.cr[1] = -1
        self.assertEqual(m.run('s3', {H.S3_LT, H.S3_NE, H.S3_STORED}), H.S3_LT)

    def test_s4_bench_characters_are_taken(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        m.set_bench(1, [0x30, 0x31])
        entry = STACK + 0x200
        m.sim.w16(entry, 0x31)
        self.assertEqual(m.run('s4', {H.S4.site + 4}, r4=entry), RETURN)
        self.assertEqual(m.sim.r[3], 0)
        m.sim.w16(entry, 0x32)
        self.assertEqual(m.run('s4', {H.S4.site + 4}, r4=entry), H.S4.site + 4)
        m.set_flag('SEL_ON', 0)
        m.sim.w16(entry, 0x31)
        m.sim.r[1] = STACK
        self.assertEqual(m.run('s4', {H.S4.site + 4}, r4=entry), H.S4.site + 4)

    def test_s5_reroll_clears_the_bench_then_fills_it(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [0x10, 0x11])
        order = []
        m.sim.calls[H.RANDOM_FILL] = lambda s: order.append(('random_fill', s.r[3], s.r[4]))

        def pool(s):
            order.append('pool')
            s.w16(s.r[4], 0x40)
            s.r[3] = 1
        m.sim.calls[H.POOL] = pool
        m.run('s5_reroll', r3=SCREEN, r4=0)
        self.assertEqual(order, [('random_fill', SCREEN, 0), 'pool', 'pool'])
        self.assertEqual(m.bench(0), [0x40, 0x40])

    def test_no_automatic_cpu_bench_fill(self):
        """The bench stays as drafted when both teams confirm: the retired S6 site is left stock."""
        self.assertNotIn(H.S6, H.sites(3))
        self.assertIn(H.S6, H.RETIRED)
        self.assertNotIn('s6', H.labels_needed())

    def take(self, m, team, hit_slot, pointer_bits=2):
        picks = SCREEN
        pad = STACK + 0x300
        m.sim.w32(pad + 0x94, pointer_bits)                                # the pointer is on screen
        m.sim.w32(R13 - 0x2BC, pad)
        for t in range(2):
            for k in range(m.lay.n):
                m.sim.w32(D + m.lay.BW + 4 * (t * m.lay.n + k), 0x80630000 + 0x100 * (t * m.lay.n + k))
        m.sim.w32(picks + 0x2E0 + 4 * team, 0xFFFFFFFF)                   # nothing held
        hits = []

        def hit(s):
            hits.append(s.r[3])
            s.r[3] = int(s.r[3] == 0x80630000 + 0x100 * hit_slot) if hit_slot is not None else 0
        m.sim.calls[H.HIT] = hit
        m.run('take', r3=picks, r4=team, r5=0, r6=0, r7=0x77)
        return m.sim.r[3], hits

    def test_take_removes_a_bench_player_and_moves_the_later_ones_up(self):
        m = Machine(3)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [0x10, 0x11, 0x12], [1, 0, 1])
        result, hits = self.take(m, 0, 1)
        self.assertEqual(result, 1)
        self.assertEqual(hits, [0x80630000, 0x80630100])
        self.assertEqual(m.bench(0), [0x10, 0x12, -1])
        self.assertEqual([m.sim.u8(m.fake(0, k) + 0xD) for k in range(3)], [1, 1, 0])
        self.assertEqual(names(m.calls), ['set_entry', 'sound'])         # his Mii reference (if any) released
        self.assertEqual(m.calls[0][1][:2], (m.fake(0, 1), 0xFFFFFFFF))
        self.assertEqual(m.calls[1][1][2], H.SOUND_CANCEL)
        # the other team's bench only when it is a CPU's
        m.set_bench(1, [0x20])
        result, hits = self.take(m, 0, 3)
        self.assertEqual((result, m.bench(1)), (0, [0x20, -1, -1]))
        m.cpu(1)
        result, hits = self.take(m, 0, 3)
        self.assertEqual((result, m.bench(1)), (1, [-1, -1, -1]))
        # a miss, something held, or select mode off: nothing
        self.assertEqual(self.take(m, 0, None)[0], 0)
        m.sim.w32(SCREEN + 0x2E0, 5)
        m.sim.calls[H.HIT] = lambda s: setattr(s, 'r', s.r[:3] + [1] + s.r[4:])
        m.run('take', r3=SCREEN, r4=0, r5=0, r6=0, r7=0)
        self.assertEqual(m.sim.r[3], 0)

    def test_s11_skips_the_stock_handler_after_a_take(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [0x10, 0x11])
        m.sim.w32(SCREEN + 0x2E0, 0xFFFFFFFF)
        pad = STACK + 0x300
        m.sim.w32(pad + 0x94, 2)
        m.sim.w32(R13 - 0x2BC, pad)
        m.sim.w32(D + m.lay.BW, 0x80630000)
        m.sim.calls[H.HIT] = lambda s: setattr(s, 'r', s.r[:3] + [1] + s.r[4:])
        stop = m.run('s11', {H.S11_SKIP, H.S11.site + 4}, r30=SCREEN, r22=0, r18=0, r19=0, r23=0)
        self.assertEqual((stop, m.bench(0)), (H.S11_SKIP, [0x11, -1]))
        stop = m.run('s11', {H.S11_SKIP, H.S11.site + 4}, r30=SCREEN, r22=1, r18=0, r19=0, r23=0)
        self.assertEqual(stop, H.S11.site + 4)

    def test_s8_builds_the_bench_records_and_resolves_the_dh(self):
        m = Machine(3)
        m.set_flag('SEL_ON', 1)
        m.set_bench(0, [0x10, 0x11], [1, 0])
        m.set_bench(1, [0x20])
        for t in range(2):
            m.sim.w8(D + m.lay.OUT + t * 3 + 1, 1)                        # stale re-entry flags
        m.pick_list(0, [1, 2, 3, 4, 5, 6, 7, 8, 9], positions=[3, 0, 1, 2, 4, 5, 6, 7, 8])
        m.pick_list(1, [11, 12, 13, 14, 15, 16, 17, 18, 19])
        m.sim.w16(D + m.lay.DHSEL + 2, 15)                                 # team 1's DH bats for id 15
        stop = m.run('s8', {H.S8.site + 4}, r26=PICKS)
        self.assertEqual(stop, H.S8.site + 4)
        recs = [c for c in m.calls if c[0] == 'record']
        self.assertEqual([(c[1][0], c[1][1], c[1][2], c[1][3]) for c in recs],
                         [(RECORDS, D + m.lay.rec(0, 0), 0x10, 1), (RECORDS, D + m.lay.rec(0, 1), 0x11, 0),
                          (RECORDS, D + m.lay.rec(1, 0), 0x20, 0)])
        self.assertEqual([m.sim.s16(D + m.lay.rec(0, k)) for k in range(3)], [0x10, 0x11, -1])
        self.assertEqual([m.sim.s16(D + m.lay.rec(1, k)) for k in range(3)], [0x20, -1, -1])
        self.assertEqual(m.sim.read(D + m.lay.OUT, 6), bytes(6))
        self.assertEqual((m.flag('VALID'), m.flag('SEL_ON')), (1, 0))
        self.assertEqual(struct.unpack('>bb', m.sim.read(D + m.lay.DHFOR, 2)), (1, 4))   # the pitcher's slot; id 15
        self.assertEqual(m.sim.read(D + m.lay.DHIN, 2), bytes(2))
        # no bench at all: invalid, no records
        m = Machine(3)
        m.pick_list(0, list(range(9)))
        m.pick_list(1, list(range(9)))
        m.run('s8', {H.S8.site + 4}, r26=PICKS)
        self.assertEqual((m.flag('VALID'), names(m.calls)), (0, []))
        self.assertEqual(struct.unpack('>bb', m.sim.read(D + m.lay.DHFOR, 2)), (-1, -1))

    def test_s9_invalidates(self):
        m = Machine(2)
        m.set_flag('VALID', 1)
        m.sim.w16(D + m.lay.DHIN, 0x0101)
        m.sim.w16(D + m.lay.DHFOR, 0x0203)
        self.assertEqual(m.run('s9', {H.S9.site + 4}), H.S9.site + 4)
        self.assertEqual((m.flag('VALID'), m.sim.u16(D + m.lay.DHIN), m.sim.u16(D + m.lay.DHFOR)), (0, 0, 0xFFFF))

    def test_s10_and_the_update_flags(self):
        m = Machine(2)
        m.set_flag('SEL_ON', 1)
        self.assertEqual(m.run('s10', {H.CHALLENGE_INIT}), H.CHALLENGE_INIT)
        self.assertEqual(m.flag('SEL_ON'), 0)
        self.assertEqual(m.run('r_on', {H.ROSTER_UPDATE.site + 4}), H.ROSTER_UPDATE.site + 4)
        self.assertEqual(m.flag('ON_ROSTER'), 1)
        m.sim.r[1] = STACK
        self.assertEqual(m.run('r_off', {H.POSITIONS_UPDATE.site + 4}), H.POSITIONS_UPDATE.site + 4)
        self.assertEqual(m.flag('ON_ROSTER'), 0)


if __name__ == '__main__':
    unittest.main()
