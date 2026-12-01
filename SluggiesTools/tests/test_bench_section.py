"""The bench's DOL section (SluggiesTools/Bench/section.py), its survival of section rebuilds and roster resets,
the caption table it shares with the custom CPU level, and the select layout transform on a synthetic file."""

import functools
import struct
import unittest

from PIL import Image

from SluggiesTools.Bench import carry, dat, hooks as H, layout, section
from SluggiesTools.CustomCpu import engine, settings as cpu_settings
from SluggiesTools.Dol import dolfile, ppc
from SluggiesTools.GameOptions import game_options as go
from SluggiesTools.Icons import layout2d
from SluggiesTools.Icons.tests.test_layout2d import make_bank, make_element, make_track
from SluggiesTools.Roster import dol_hammerspace as dhs
from SluggiesTools.Roster import grid, messages, names, reset
from SluggiesTools.tests.test_roster_dev import synthetic_dol

TEXT_RANGE = (0x80060000, 0x80470000)
DATA_RANGES = ((0x80620000, 0x80631000), (0x80631060, 0x806D4000))   # around synthetic_dol's D0
CPU_DATA_RANGE = (0x807971C0, 0x807972A0)
ELEMENTS = {'dh': 204, 'num': 205, 'fo': 206}


@functools.lru_cache(maxsize=None)
def bench_dol() -> bytes:
    """test_roster_dev's DOL plus one text and one data section holding the clean game's words at every bench
    site (and the custom CPU level's, so both can be on)."""
    blob = bytearray(synthetic_dol())
    struct.pack_into('>I', blob, 0xDC, 0x80000)
    image = dolfile.DolImage(bytes(blob))
    words: dict[int, int] = {s.site: s.stock for s in H.sites(1)}
    words.update({engine.HOOK: engine.HOOK_STOCK, engine.OPEN_DIALOG[0]: engine.OPEN_DIALOG[1],
                  engine.OPEN_SITE: engine.OPEN_STOCK, engine.ANSWER_SITE: engine.ANSWER_STOCK,
                  engine.ANSWER_LOW: ppc.one(engine.ANSWER_LOW, lambda a: a.b(0x802CCCE0)),
                  go.CLOSE_PLAY_SITE: go.CLOSE_PLAY_STOCK, go.CPU_SITE: go.CPU_STOCK})
    for site, value in engine.STOCK_STORES.items():
        for i, word in enumerate(struct.unpack('>3I', engine._store_words(value))):
            words[site + 4 * i] = word
    for i, value in enumerate(engine.ENTRY_STOCK):
        words[engine.ENTRY + 4 * i] = value & 0xFFFFFFFF
    for i, value in enumerate((3, 2, 1, 0, 0)):
        words[engine.TIER - 16 + 4 * i] = value
    for i, value in enumerate(H.MENU_STOCK):
        words[H.BATTING_MENU + 4 * i] = value & 0xFFFFFFFF
    for i, value in enumerate(H.VT_BASE_STOCK):
        words[H.VT_BASE + 4 * i] = value
    for i, value in enumerate(H.VT_KAO_STOCK):
        words[H.VT_KAO + 4 * i] = value
    for site in grid.HEAD_SITES:
        words[site] = grid._stock(site)
    stock = dict(cpu_settings.DECLARED_STOCK)
    for at, word in words.items():
        stock.update({at + i: b for i, b in enumerate(struct.pack('>I', word))})
    for i, b in enumerate(H.FRAME_TABLE_STOCK + struct.pack('>I', 0x8078E5F0)):
        stock[H.FRAME_TABLE + i] = b
    for kind, (start, end) in (('text', TEXT_RANGE), *(('data', r) for r in DATA_RANGES), ('data', CPU_DATA_RANGE)):
        body = bytearray(b'\x60' * (end - start) if kind == 'text' else bytes(end - start))
        for at, b in stock.items():
            if start <= at < end:
                body[at - start] = b
        image.add_section(kind, start, bytes(body))
    return image.to_bytes()


class SectionTests(unittest.TestCase):
    def setUp(self):
        self.image = dolfile.DolImage(bench_dol())

    def test_apply_detect_unhook_round_trip(self):
        self.assertIsNone(section.detect(self.image))
        settings = section.Settings(5, True)
        log = section.apply_dol(self.image, settings, ELEMENTS)
        self.assertIn('5 bench slots per team, designated hitter on', log[0])
        deployed = section.detect(self.image)
        self.assertEqual((deployed.settings, deployed.message, deployed.flags_off, deployed.elements),
                         (settings, messages.SUBSTITUTE, section.STOCK_FLAGS, ELEMENTS))
        slot = dhs.bench_slot(self.image)
        self.assertEqual(slot.address, dhs.DATA_BASE + dhs.BENCH_ALIGN)
        self.assertEqual(deployed.base, slot.address + dhs.MARKER_SIZE)
        self.assertEqual(dhs.arena_values(self.image), [slot.end] * 4)
        self.assertFalse(dhs.DolHammerspace.open(self.image).has_data)        # no roster
        # every hook branches into the section, the words and pointers are what the table says
        for s in H.sites(5):
            word = self.image.u32(s.site)
            if isinstance(s, (H.Hook, H.BlSite)):
                target = ppc.branch_target(word, s.site)
                self.assertTrue(slot.address <= target < slot.end, hex(s.site))
                self.assertEqual(word & 1, 1 if isinstance(s, H.BlSite) else 0)
            elif isinstance(s, H.Pointer):
                self.assertTrue(slot.address <= word < slot.end, hex(s.site))
            else:
                self.assertEqual(word, s.new, hex(s.site))
        self.assertEqual(self.image.read(H.FRAME_TABLE, 16), bytes((4, 3, 0, 1, 2, 5, 6, 7, 8, 10, 11, 12, 13, 14, 0, 0)))
        # the data block starts with the header's data offset; the code with the s1 stub
        base = deployed.base
        _s, _m, _f, _e, _o, data_at, code_at = section.parse_header(self.image.read(base, section.HEADER))
        lay = layout.Layout(5)
        self.assertEqual(code_at - data_at, lay.size)
        self.assertEqual(struct.unpack_from('>10i', self.image.read(base + data_at + lay.MENU_OFF, 0x28)), H.MENU_STOCK)
        self.assertTrue(section.unhook(self.image))
        self.assertIsNone(section.detect(self.image))
        self.assertIsNone(dhs.bench_slot(self.image))
        self.assertEqual(self.image.read(H.FRAME_TABLE, 16), H.FRAME_TABLE_STOCK)
        for s in H.sites(5):
            self.assertEqual(self.image.u32(s.site), s.stock, hex(s.site))
        self.assertFalse(section.unhook(self.image))
        section.check_stock(self.image)

    def test_unhook_restores_a_retired_site(self):
        """A game patched while S6 was still hooked: turning the bench off puts S6's stock word back too."""
        from SluggiesTools.Dol.ppc import one
        self.image.write_word(H.S6.site, H.S6.stock)                       # the test image fills sites() only
        section.apply_dol(self.image, section.Settings(3, False), ELEMENTS)
        self.assertEqual(self.image.u32(H.S6.site), H.S6.stock)              # no longer hooked
        target = section.detect(self.image).base + 0x100
        self.image.write_word(H.S6.site, one(H.S6.site, lambda a: a.b(target)))
        self.assertTrue(section.unhook(self.image))
        self.assertEqual(self.image.u32(H.S6.site), H.S6.stock)
        section.check_stock(self.image)

    def test_redeploy_changes_the_size_in_place(self):
        section.apply_dol(self.image, section.Settings(2, False), ELEMENTS)
        size = len(self.image.data)
        section.apply_dol(self.image, section.Settings(7, True), ELEMENTS)
        self.assertEqual(section.detect(self.image).settings, section.Settings(7, True))
        self.assertGreater(len(self.image.data), size)
        self.assertEqual(self.image.u32(H.BOUNDS[0][0]), H.BOUNDS[0][1] + 7)
        self.assertEqual(self.image.read(H.FRAME_TABLE + 9, 7), bytes(range(10, 17)))
        section.apply_dol(self.image, section.Settings(1, True), ELEMENTS)
        self.assertEqual(self.image.u32(H.BOUNDS[0][0]), H.BOUNDS[0][1] + 1)
        self.assertEqual(self.image.read(H.FRAME_TABLE + 9, 7), bytes([10, 0, 0, 0, 0, 0, 0]))

    def test_a_changed_site_is_refused(self):
        self.image.write_word(H.P3.site, 0x60000000)
        with self.assertRaisesRegex(section.BenchError, 'another patch'):
            section.apply_dol(self.image, section.Settings(), ELEMENTS)
        self.assertIsNone(section.detect(self.image))
        self.image = dolfile.DolImage(bench_dol())
        self.image.write(H.FRAME_TABLE + 9, b'\x0A')
        with self.assertRaisesRegex(section.BenchError, 'frame table'):
            section.apply_dol(self.image, section.Settings(), ELEMENTS)

    def test_flags_offset_follows_the_grid_remap(self):
        self.assertEqual(section.flags_offset(self.image), 0x260)
        for site in grid.HEAD_SITES:
            stock = grid._stock(site)
            d = stock & 0xFFFF
            if 0x260 <= d < 0x289:
                self.image.write_word(site, (stock & 0xFFFF0000) | (grid.FLAGS + d - 0x260))
            elif 0x289 <= d < 0x2B1:
                self.image.write_word(site, (stock & 0xFFFF0000) | (grid.SEL + d - 0x289))
        self.assertEqual(section.flags_offset(self.image), grid.FLAGS)
        section.apply_dol(self.image, section.Settings(3), ELEMENTS)
        self.assertEqual(section.detect(self.image).flags_off, grid.FLAGS)

    def test_custom_cpu_section_follows_the_bench_in_either_order(self):
        record = engine.Record('Custom Level', {'press_delay': 8})
        engine.apply_dol(self.image, record)
        cpu_before = dhs.cpu_slot(self.image).address
        section.apply_dol(self.image, section.Settings(4), ELEMENTS)
        bench, cpu = dhs.bench_slot(self.image), dhs.cpu_slot(self.image)
        self.assertEqual(bench.address, dhs.DATA_BASE + dhs.BENCH_ALIGN)
        self.assertGreaterEqual(cpu.address, bench.end)
        self.assertNotEqual(cpu.address, cpu_before)
        self.assertEqual(engine.detect(self.image), record)
        self.assertEqual(section.detect(self.image).settings, section.Settings(4))
        self.assertEqual(dhs.arena_values(self.image), [cpu.end] * 4)
        # the other order: the custom level on second lands behind the bench
        other = dolfile.DolImage(bench_dol())
        section.apply_dol(other, section.Settings(4), ELEMENTS)
        engine.apply_dol(other, record)
        self.assertEqual(dhs.cpu_slot(other).address, cpu.address)
        self.assertEqual(other.to_bytes(), self.image.to_bytes())
        # the bench off leaves the custom level in place
        section.unhook(self.image)
        self.assertEqual(engine.detect(self.image), record)
        self.assertEqual(dhs.cpu_slot(self.image).address, cpu.address)
        self.assertEqual(dhs.arena_values(self.image), [cpu.end] * 4)

    def test_an_option_rebuild_carries_the_bench(self):
        section.apply_dol(self.image, section.Settings(6, False), ELEMENTS)
        go.apply(self.image, ['cpu_vs_cpu'])
        self.assertTrue(go.is_on(self.image, 'cpu_vs_cpu'))
        go.remove(self.image, ['cpu_vs_cpu'])
        self.assertFalse(go.is_on(self.image, 'cpu_vs_cpu'))
        self.assertEqual(section.detect(self.image).settings, section.Settings(6, False))
        self.assertEqual(self.image.u32(H.BOUNDS[1][0]), H.BOUNDS[1][1] + 6)
        self.assertEqual(len(dhs.DolHammerspace.open(self.image).code.blob), dhs.MARKER_SIZE)

    def test_the_roster_reset_drops_the_section_and_the_carry_reads_it_first(self):
        section.apply_dol(self.image, section.Settings(3, True), ELEMENTS)
        deployed = carry.detect(self.image)
        bare, _log = reset.reset_dol(self.image.to_bytes(), bench_dol())
        bare_image = dolfile.DolImage(bare)
        self.assertIsNone(dhs.bench_slot(bare_image))
        self.assertIsNone(section.detect(bare_image))
        self.assertEqual(bare_image.u32(H.S1.site), H.S1.stock)
        log = carry.apply(bare_image, None, deployed, None)
        self.assertIn('dt_na.dat is missing', log[-1])
        self.assertEqual(carry.detect(bare_image).settings, section.Settings(3, True))


class HeaderTests(unittest.TestCase):
    def test_header_round_trip(self):
        blob = section.header(section.Settings(7, False), 0x125, 0x6BC, ELEMENTS, 0x20, 0x1520, True)
        self.assertEqual(len(blob), section.HEADER)
        self.assertEqual(section.parse_header(blob),
                         (section.Settings(7, False), 0x125, 0x6BC, ELEMENTS, True, 0x20, 0x1520))
        with self.assertRaises(section.BenchError):
            section.parse_header(bytes(0x20))
        self.assertEqual(section.Settings.from_dict({'slots': 3, 'dh': 0}), section.Settings(3, False))
        self.assertEqual(section.Settings().to_dict(), {'slots': 5, 'dh': True})
        with self.assertRaises(layout.BenchLayoutError):
            section.Settings(8)


class MessageTests(unittest.TestCase):
    def stock(self):
        return names.build_table([f'm{n}'.encode('utf-16-be') for n in range(messages.STOCK_COUNT)])

    def test_reserved_indices(self):
        stock = self.stock()
        self.assertEqual(messages.table(stock, {}), stock)
        both = names.messages(messages.table(stock, {messages.POPUP: b'\0A', messages.SUBSTITUTE: b'\0B'}))
        self.assertEqual((len(both), both[messages.POPUP], both[messages.SUBSTITUTE]), (0x126, b'\0A', b'\0B'))
        popup_only = names.messages(messages.table(stock, {messages.POPUP: b'\0A'}))
        self.assertEqual(len(popup_only), 0x125)
        sub_only = names.messages(messages.table(stock, {messages.SUBSTITUTE: b'\0B'}))
        self.assertEqual((len(sub_only), sub_only[messages.POPUP], sub_only[messages.SUBSTITUTE]), (0x126, b'', b'\0B'))
        with self.assertRaisesRegex(messages.MessageFileError, 'reserved'):
            messages.table(stock, {5: b''})
        with self.assertRaisesRegex(messages.MessageFileError, 'messages'):
            messages.table(messages.table(stock, {messages.POPUP: b'\0x'}), {messages.POPUP: b'\0x'})
        self.assertEqual(messages.substitute_message()[:2], b'\xF0\x00')
        self.assertEqual(messages.encode_text('Sub 1'), bytes.fromhex('FF33 FF55 FF42 0020 FF11'))


def layout_file(screen_dx: int = 0) -> bytes:
    """A synthetic select layout: 0xBB elements, the roster rows, the stat cards, the cell element, the sprite
    template and the digit rows on a 256 x 256 page."""
    def sprite_element(x, y):
        rec = bytearray(0x50)
        rec[1] = 0x14
        rec[4] = 4
        struct.pack_into('>H', rec, 6, 0x45)
        for o in (8, 0x18, 0x1C):
            struct.pack_into('>hh', rec, o, x, y)
        struct.pack_into('>ff', rec, 0x38, 1.0, 1.0)
        track = make_track([bytes(rec)])
        info = bytes(0x10)
        header = 0x0C + 4 * 2
        return struct.pack('>HHII', 1, 0, 2, header + len(info) + len(track)) + struct.pack('>II', header, header + len(info)) + info + track
    elements = []
    for k in range(0xBB):
        if k == dat.DEFENSE_CELLS:
            elements.append(make_element([(10 * i, 20 * i, 0xFF) for i in range(10)]))
        elif k in dat.ROSTER_ROWS:
            elements.append(make_element([(47 + 53 * i, 358, 0xFF) for i in range(9)]))
        elif k in dat.STAT_CARDS['elements']:
            elements.append(make_element([(567 + screen_dx, 73, 0xFF), (567 + screen_dx, 120, 0xFF)]))
        elif k == dat.SPRITE_TEMPLATE:
            elements.append(sprite_element(0, 0))
        else:
            elements.append(make_element([(0, 0, 0xFF)]))
    rows = [(0, (0.0, 0.0, 0.1, 0.1))] * (dat.NUM_ROW0 + 10)
    for i in range(9):
        rows[dat.NUM_ROW0 + 1 + i] = (0, (0.0, 0.0, 22 / 256, 20 / 256))
    bank = bytearray(make_bank(elements, resource_rows=rows))
    lay = layout2d.Layout(bytes(bank))
    prefix = bytearray(0x24 + 0x20 + 0x20)                                   # one 256 x 256 page, image at 0x60
    struct.pack_into('>I', prefix, 0, 0x20)
    struct.pack_into('>I', prefix, 4, len(prefix))
    struct.pack_into('>H', prefix, 0x20, 1)
    struct.pack_into('>IIHH', prefix, 0x24, 0x60 - 0x20, 0, 256, 256)
    prefix[0x24 + 0x17] = names.GX_RGB5A3
    lay.prefix = bytes(prefix)
    return lay.to_bytes()


class LayoutFileTests(unittest.TestCase):
    def test_transform_adds_the_nodes_and_the_elements(self):
        data = layout_file()
        dh = Image.new('RGBA', dat.DH_ART_SIZE, (255, 0, 0, 255))
        fo = Image.new('RGBA', dat.FO_ART_SIZE, (0, 255, 0, 255))
        self.assertEqual(dat.element_ids(data), {'dh': 0xBB, 'num': 0xBC, 'fo': 0xBD})
        for n in (1, 5, 7):
            out, ids = dat.layout_bytes(data, n, 0, dh, fo)
            lay = layout2d.Layout(out)
            self.assertEqual(ids, {'dh': 0xBB, 'num': 0xBC, 'fo': 0xBD})
            self.assertEqual(len(lay.elements), 0xBE)
            for element in dat.ROSTER_ROWS:
                nodes = lay.node_blobs(element)
                self.assertEqual(len(nodes), 9 + n + 1)
                xs = [dat._xy(node)[0] for node in nodes[9:]]
                cfg = dat.roster_bench(n)
                self.assertEqual(xs[:n], [535 + i * cfg['step'] for i in range(n)])
                self.assertEqual(xs[n], 471 + dat.SLOT10_DX)
                self.assertLessEqual(xs[n - 1] - xs[0], dat.ROSTER_SPAN)
                self.assertAlmostEqual(struct.unpack_from('>f', nodes[9], 4 + 0x34)[0], cfg['scale'], places=5)
            cells = lay.node_blobs(dat.DEFENSE_CELLS)
            self.assertEqual(len(cells), 10 + n)
            self.assertEqual(dat._xy(cells[10]), (84, 84))
            if n > 1:
                self.assertEqual(dat._xy(cells[11]), (-121, -72))
                self.assertLessEqual(dat._xy(cells[-1])[1] - dat._xy(cells[11])[1], dat.FIELD_SPAN)
            self.assertEqual(len(lay.node_blobs(ids['dh'])), 2)
            self.assertEqual(len(lay.node_blobs(ids['num'])), 9)
            self.assertEqual(len(lay.node_blobs(ids['fo'])), 1)
            self.assertEqual(struct.unpack_from('>H', out, 0x20)[0], 3)                  # two pages added
            for element in dat.STAT_CARDS['elements']:
                for node in lay.node_blobs(element):
                    self.assertEqual(dat._xy(node)[0], dat.STAT_CARDS['new_anchor'])
            layout2d.parse_bank(out)
        # refusals: a file that already carries the bench, or a moved stat card
        with self.assertRaisesRegex(dat.BenchLayoutFileError, 'roster slots|frames'):
            dat.layout_bytes(out, 5, 0, dh, fo)
        with self.assertRaisesRegex(dat.BenchLayoutFileError, 'stat card'):
            dat.layout_bytes(layout_file(screen_dx=40), 5, 0, dh, fo)
        dat.layout_bytes(layout_file(screen_dx=40), 5, 40, dh, fo)

    def test_transform_without_a_dh(self):
        """The DH switch off: no 10th order slot node, every bench cell in the left column, the same ids."""
        dh = Image.new('RGBA', dat.DH_ART_SIZE, (255, 0, 0, 255))
        fo = Image.new('RGBA', dat.FO_ART_SIZE, (0, 255, 0, 255))
        out, ids = dat.layout_bytes(layout_file(), 3, 0, dh, fo, designated=False)
        lay = layout2d.Layout(out)
        self.assertEqual(ids, {'dh': 0xBB, 'num': 0xBC, 'fo': 0xBD})
        for element in dat.ROSTER_ROWS:
            self.assertEqual(len(lay.node_blobs(element)), 9 + 3)
        cells = lay.node_blobs(dat.DEFENSE_CELLS)
        self.assertEqual([dat._xy(c) for c in cells[10:]], [(-121, -72), (-121, -32), (-121, 8)])
        with self.assertRaisesRegex(dat.BenchLayoutFileError, 'roster slots|frames'):
            dat.layout_bytes(out, 3, 0, dh, fo, designated=False)

    def test_placements(self):
        self.assertEqual(dat.roster_bench(5), dict(x0=535, step=44, scale=0.75))
        self.assertEqual(dat.roster_bench(7)['step'], 31)
        self.assertEqual(dat.field_bench(5)['step'], 40)
        self.assertEqual(dat.field_bench(7)['step'], 26)
        self.assertEqual(dat.field_bench_xy(0, dat.field_bench(3)), (84, 84))
        self.assertEqual(dat.field_bench_xy(2, dat.field_bench(3)), (-121, -32))
        no_dh = dat.field_bench(3, designated=False)                          # all three in the column
        self.assertEqual([dat.field_bench_xy(k, no_dh) for k in range(3)], [(-121, -72), (-121, -32), (-121, 8)])
        self.assertEqual(dat.field_bench(7, designated=False)['step'], 22)


if __name__ == '__main__':
    unittest.main()
