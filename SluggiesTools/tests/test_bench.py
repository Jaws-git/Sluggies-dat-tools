"""Bench players (SluggiesTools/Bench): the data layout, the site table and the DOL section."""

import struct
import unittest

from SluggiesTools.Bench import hooks, layout
from SluggiesTools.Dol import dolfile, ppc
from SluggiesTools.Roster import dol_hammerspace as dhs
from SluggiesTools.tests.test_roster_dev import synthetic_dol


class LayoutTests(unittest.TestCase):
    def test_no_two_fields_overlap_for_every_size(self):
        for n in range(1, layout.MAX_BENCH + 1):
            lay = layout.Layout(n)
            self.assertEqual(lay.overlaps(), [], n)
            self.assertEqual(lay.size % 32, 0)
            self.assertLessEqual(lay.size, 0x1800)
            for name, (at, length) in lay.fields.items():
                self.assertLessEqual(at + length, lay.size, name)
            # the fields the code addresses by multiples
            self.assertEqual(lay.fake(1, 0) - lay.fake(0, 0), 0x90)
            self.assertEqual(lay.rec(1, 0) - lay.rec(0, 0), n * layout.REC_STRIDE)
            self.assertEqual(lay.fields['OUT'][1], 2 * n)
            self.assertEqual(lay.fields['SRC'][1], 9 + n)
            self.assertEqual(lay.fields['BW'][1], 8 * n)
            for name in ('FAKE', 'SCR', 'REC', 'SCRATCH'):
                self.assertEqual(getattr(lay, name) % 16, 0, name)
            for name in ('CARD', 'MENU_ON', 'MENU_OFF', 'BW', 'DHSEL', 'DHDX', 'BASEDX', 'SLOT10W', 'SLOT10DX',
                         'NUMDX'):
                self.assertEqual(getattr(lay, name) % 4, 0, name)

    def test_sizes_outside_the_range_are_refused(self):
        for n in (0, 8, -1, '5'):
            with self.assertRaises(layout.BenchLayoutError):
                layout.Layout(n)

    def test_derived_constants_follow_n(self):
        five = layout.Layout(5)
        self.assertEqual((five.slot10, five.index_end, five.slot10_widget), (0x32, 0x34, 14))     # Slugout's
        self.assertEqual(five.column_back, (None, 6, 5, 4, 4))
        seven = layout.Layout(7)
        self.assertEqual((seven.slot10, seven.index_end, seven.slot10_widget), (0x36, 0x38, 16))
        self.assertEqual(seven.column_back, (None, 6, 5, 4, 4, 4, 4))
        self.assertEqual(layout.Layout(1).column_back, (None,))
        self.assertEqual(layout.Layout(2).column_back, (None, 6))
        self.assertEqual((layout.Layout(3, dh=True).dhsel(), layout.Layout(3, dh=False).dhsel()),
                         (layout.DH_PITCHER, layout.DH_OFF))

    def test_initial_data(self):
        lay = layout.Layout(3, dh=False)
        vt = {'base': hooks.VT_BASE_STOCK, 'kao': hooks.VT_KAO_STOCK}
        blob = layout.initial_data(lay, hooks.MENU_STOCK, 0x125, hooks.SUB_CODE, vt,
                                   {'base': 0x807C1000, 'kao': 0x807C1100})
        self.assertEqual(len(blob), lay.size)
        self.assertEqual(struct.unpack_from('>10i', blob, lay.MENU_OFF), hooks.MENU_STOCK)
        self.assertEqual(struct.unpack_from('>10i', blob, lay.MENU_ON),
                         (0, 0x5E, hooks.SUB_CODE, 0x125, 8, 0x5F, 9, 0x60, 4, 0x61))
        for t in range(2):
            for k in range(9):
                e = lay.fake(t, k)
                self.assertEqual(struct.unpack_from('>h', blob, e)[0], -1)
                self.assertEqual(blob[e + 0xC], 9 + k if k < 3 else 0xFF)
            for k in range(3):
                self.assertEqual(struct.unpack_from('>h', blob, lay.rec(t, k))[0], -1)
        for i in range(9):
            self.assertEqual((struct.unpack_from('>h', blob, lay.SCR + 0x10 * i)[0], blob[lay.SCR + 0x10 * i + 0xC]),
                             (-1, 0xFF))
        self.assertEqual(struct.unpack_from('>hhbb', blob, lay.DHSEL), (layout.DH_OFF, layout.DH_OFF, -1, -1))
        self.assertEqual(struct.unpack_from('>f', blob, lay.DHDX)[0], layout.DH_LABEL_DX)
        self.assertEqual(struct.unpack_from('>3H', blob, lay.BASETXT + 8), (0xFF12, 0xFF22, 0))
        self.assertEqual(struct.unpack_from('>4I', blob, lay.VT), (0x8078E270, 0, 0x807C1000, 0x800664F8))
        self.assertEqual(struct.unpack_from('>4I', blob, lay.VT + 0x10), (0x8078E260, 0, 0x807C1100, 0x800665B0))
        self.assertEqual(blob[:8], bytes(8))


class HookTableTests(unittest.TestCase):
    def test_sites_are_unique_words_in_the_game_code_or_tables(self):
        for n in (1, 5, 7):
            table = hooks.sites(n)
            addresses = [s.site for s in table]
            self.assertEqual(len(addresses), len(set(addresses)), 'a site listed twice')
            self.assertTrue(all(a % 4 == 0 and 0x80000000 <= a < 0x80800000 for a in addresses))
            self.assertEqual(len(table), len(hooks.sites(1)))
        self.assertEqual(hooks.S2.stock, 0x4BFFF925)                       # bl 0x8007372C at 0x80073E08
        self.assertEqual(hooks.S2_MII.stock, 0x4BFFF5E1)                   # the same call at 0x8007414C
        self.assertEqual(hooks.M11.stock, 0x4BFFFC91)
        self.assertEqual(hooks.P4.new, 0x40800174)                          # bge 0x800806B8 at 0x80080544
        bounds = {s.site: s for s in hooks.sites(7) if isinstance(s, hooks.Word)}
        self.assertEqual(bounds[0x8031E5B4].new, 0x2C1E0012)
        self.assertEqual(bounds[hooks.BALLOON_BOUND[0]].new, 0x2C830011)
        self.assertNotIn(hooks.S5_KEEP[0], bounds)

    def test_every_label_the_table_needs_is_named_once_per_kind(self):
        labels = hooks.labels_needed()
        for name in ('s1', 's2', 's3', 's3_mii', 's4', 's5_reroll', 's7', 's8', 's9', 's10', 's11', 'r_on', 'r_off',
                     'p2', 'p3', 'p5', 'p6_up', 'p6_down', 'p6_side', 'p7', 'p8_base', 'p8_kao', 'p9', 'card',
                     'card_read', 'm1_count', 'm1_id', 'm2', 'm3_def', 'm3_sub', 'm4', 'm5', 'm6', 'm7_0', 'm7_1',
                     'm7_2', 'm7_3', 'm7_base', 'balloon', 'm8_v', 'm8_h', 'm9', 'm10', 'm11', 'm12', 'h1', 'h2',
                     'h3'):
            self.assertIn(name, labels)
        self.assertEqual(len(hooks.FRAME_TABLE_STOCK), 16)
        self.assertEqual(len(hooks.MENU_STOCK), layout.MENU_WORDS)


class SectionTests(unittest.TestCase):
    """The bench section of the DOL hammerspace: between the data section and the custom CPU section."""

    def test_three_sections_bench_behind_data(self):
        image = dolfile.DolImage(synthetic_dol())
        hs = dhs.DolHammerspace.create(image)
        hs.data.put(bytes(0x1234), 4)
        hs.set_bench(b'\x01' * 0x3000)
        hs.commit()
        slot = dhs.bench_slot(image)
        self.assertEqual(slot.address, dhs.DATA_BASE + 0x2000)
        self.assertEqual(image.read(slot.address, 16), dhs.BENCH_MAGIC)
        self.assertEqual(struct.unpack('>I', image.read(slot.address + 16, 4))[0], dhs.MARKER_SIZE + 0x3000)
        self.assertTrue(slot.is_text)
        self.assertEqual(dhs.arena_values(image), [dolfile.align_up(slot.address + 0x3020)] * 4)
        self.assertIsNone(dhs.cpu_slot(image))
        again = dhs.DolHammerspace.open(image)
        self.assertEqual(again.bench[0], slot.address)
        self.assertEqual(again.bench[1][dhs.MARKER_SIZE:dhs.MARKER_SIZE + 0x3000], b'\x01' * 0x3000)
        self.assertFalse(again.has_data is False)                       # the roster data is still seen
        self.assertEqual(again.cpu_base, dhs.DATA_BASE + 0x6000)         # behind the bench
        again.set_bench(None)
        again.commit()
        self.assertIsNone(dhs.bench_slot(image))
        self.assertEqual(dhs.arena_values(image), [dolfile.align_up(again.data.here)] * 4)

    def test_four_sections_cpu_behind_bench_and_the_orders_that_are_refused(self):
        image = dolfile.DolImage(synthetic_dol())
        hs = dhs.DolHammerspace.create(image)
        hs.set_bench(b'\x01' * 0x2800)
        hs.set_cpu(b'\x02' * 0x1000)
        hs.commit()
        bench, cpu = dhs.bench_slot(image), dhs.cpu_slot(image)
        self.assertEqual((bench.address, cpu.address), (dhs.DATA_BASE + 0x1000, dhs.DATA_BASE + 0x4000))
        self.assertEqual(dhs.arena_values(image), [cpu.end] * 4)
        self.assertEqual(cpu.file_offset + cpu.size, len(image.data))
        again = dhs.DolHammerspace.open(image)
        self.assertEqual((again.bench[0], again.cpu[0]), (bench.address, cpu.address))
        # a bigger bench would run into the CPU section: refused until the level is rebuilt
        with self.assertRaisesRegex(dhs.HammerspaceError, 'rebuild the custom CPU'):
            again.set_bench(b'\x01' * 0x3000)
        again.set_cpu(None)
        again.set_bench(b'\x01' * 0x3000)
        again.set_cpu(b'\x02' * 0x1000)
        again.commit()
        self.assertEqual(dhs.cpu_slot(image).address, dhs.DATA_BASE + 0x5000)
        # data that grows into the bench section is refused at commit
        again.data.put(bytes(0x1000), 4)
        with self.assertRaisesRegex(dhs.HammerspaceError, 'bench'):
            again.commit()
        self.assertIn('bench 0x', again.summary())

    def test_remove_sections_drops_the_bench_too(self):
        image = dolfile.DolImage(synthetic_dol())
        hs = dhs.DolHammerspace.create(image)
        hs.set_bench(b'\x01' * 0x100)
        hs.commit()
        self.assertTrue(dhs.remove_sections(image))
        self.assertIsNone(dhs.bench_slot(image))
        self.assertIsNone(dhs.DolHammerspace.open(image))
        self.assertEqual(dhs.arena_values(image), [0x807B6E80, 0x807B4E80, 0x807B6E80, 0x807B4E80])
        self.assertEqual(len(image.data), len(synthetic_dol()))

    def test_bench_words_assemble_at_the_section(self):
        base = dhs.DATA_BASE + 0x1000 + dhs.MARKER_SIZE
        a = ppc.Asm(base).lhax('r12', 'r11', 'r12').extsh('r3', 'r3').xor('r4', 'r4', 'r0')
        self.assertEqual(struct.unpack('>3I', a.assemble()), (0x7D8B62AE, 0x7C630734, 0x7C840278))


if __name__ == '__main__':
    unittest.main()
