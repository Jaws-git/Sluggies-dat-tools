"""The bad chemistry marker: the option's stubs (run in ``ppc_sim``), the skull in a select layout file, the row
word in ``main.dol`` and the runners that keep the two together."""

import json
import os
import struct
import tempfile
import unittest
from unittest import mock

from PIL import Image

from SluggiesTools import gecko_compat
from SluggiesTools.Bench import dat as bench_dat
from SluggiesTools.Bench import section as bench_section
from SluggiesTools.Dol import dolfile, ppc
from SluggiesTools.GameOptions import game_options as go
from SluggiesTools.GameOptions import neg_chem
from SluggiesTools.GameOptions import runner as options_runner
from SluggiesTools.Icons import layout2d
from SluggiesTools.Icons.tests.test_layout2d import make_bank, make_element
from SluggiesTools.Roster import dat_hammerspace as dhs
from SluggiesTools.Roster import datfile, dol_hammerspace, layout_file, names
from SluggiesTools.Roster import runner as roster_runner
from SluggiesTools.tests import ppc_sim, test_bench_section, test_roster_layout
from SluggiesTools.tests.test_game_options import synthetic_dol

KEY = neg_chem.KEY
ROW_WORD = dol_hammerspace.NEG_CHEM_ROW
STUB = 0x807B7100
ROW = 0x1E3
SLOT = 0x8071FF78


def select_layout(tag: int = 0, rows: int = 3) -> bytes:
    """A small layout bank with a real texture table (one 8 x 8 RGB5A3 page), two elements and ``rows`` rows."""
    bank = make_bank([make_element([(1, 2, 0xFF)]), make_element([(3, 4, 0xFF)])],
                     tuple((0, (0.0, 0.0, 1.0, 1.0)) for _ in range(rows)))
    container = bank[0x40:]                              # every offset in it is relative
    image = bytes([tag]) * 0x80                          # 8 x 8 RGB5A3
    descriptor = bytearray(0x20)
    struct.pack_into('>IIHH', descriptor, 0, 0x24 + 0x20 - layout2d.TEXTURE_OFFSET_BASE, 0, 8, 8)
    descriptor[neg_chem.FORMAT_OFFSET] = names.GX_RGB5A3
    prefix = bytearray(0x24) + descriptor + image
    prefix += bytes(-len(prefix) % 0x20)
    struct.pack_into('>II', prefix, 0, layout2d.BANK_MAGIC, len(prefix))
    struct.pack_into('>H', prefix, 0x20, 1)
    return bytes(prefix) + container


def layouts() -> dict[str, bytes]:
    return {lang: select_layout(0xA0 + number) for number, lang in enumerate(dhs.LANGS)}


def run_stub(stub: ppc.Asm, stops, setup) -> ppc_sim.Sim:
    sim = ppc_sim.Sim()
    sim.load(STUB, stub.assemble())
    setup(sim)
    sim.pc = sim.run(STUB, stops)
    return sim


class StubTests(unittest.TestCase):
    def square(self, chemistry: int, row: int, player: int = 1):
        test, next_round, _row = go.NEG_CHEM_SQUARES[0]

        def setup(sim):
            sim.r[3], sim.r[31], sim.r[24], sim.r[29] = chemistry, player, 0x80400008, 1
            sim.w16(ROW_WORD, row)
        return run_stub(go._neg_chem_square_test(next_round)(STUB, test), {test + 4, next_round}, setup), test, next_round

    def test_square_test_lists_a_bad_pair(self):
        sim, _test, next_round = self.square(0, ROW)
        self.assertEqual(sim.pc, next_round)
        self.assertEqual(sim.u32(0x80400008), go.NEG_CHEM_BAD | 1)
        self.assertEqual((sim.r[24], sim.r[29]), (0x8040000C, 2))

    def test_square_test_is_the_stock_word_otherwise(self):
        for chemistry, row in ((0, 0), (1, ROW), (2, ROW)):
            sim, test, _next = self.square(chemistry, row)
            self.assertEqual(sim.pc, test + 4)
            self.assertEqual(ppc_sim.s32(sim.r[0]), chemistry - 2)        # addi r0,r3,-2
            self.assertEqual((sim.r[24], sim.r[29], sim.u32(0x80400008)), (0x80400008, 1, 0))

    def square_row(self, entry: int) -> int:
        site = go.NEG_CHEM_SQUARES[0][2]

        def setup(sim):
            sim.r[31], sim.r[26], sim.r[0] = 0x80400008, SLOT + 0x88, 0x62
            sim.w32(0x80400008, entry)
            sim.w16(ROW_WORD, ROW)
        return run_stub(go._neg_chem_square_row(STUB, site), {site + 4}, setup).u16(SLOT)

    def test_square_row_picks_the_skull_for_a_bad_entry(self):
        self.assertEqual(self.square_row(go.NEG_CHEM_BAD | 1), ROW)
        self.assertEqual(self.square_row(1), 0x62)

    def cell_flag(self, chemistry: int, row: int):
        site = go.NEG_CHEM_CELLS[0][0]

        def setup(sim):
            sim.r[3] = (chemistry - 2) & ppc_sim.M32               # addi r3,r3,-2 ran before the site
            sim.r[0] = 32 - sim.r[3].bit_length()                  # cntlzw r0,r3
            sim.cr[0] = 1                                          # the stock compare the beq behind the site reads
            sim.w16(ROW_WORD, row)
        return run_stub(go._neg_chem_cell_flag(STUB, site), {site + 4}, setup)

    def test_cell_flag(self):
        for chemistry, row, flag in ((2, ROW, 1), (1, ROW, 0), (0, ROW, 2), (0, 0, 0), (2, 0, 1)):
            sim = self.cell_flag(chemistry, row)
            self.assertEqual(sim.r[30], flag, (chemistry, row))
            self.assertEqual(sim.cr[0], 1)                         # cr0 is the stock code's

    def test_cell_draw_keeps_the_flag_in_r12(self):
        site = go.NEG_CHEM_CELLS[0][1]
        for flag in (0, 1, 2):
            sim = run_stub(go._neg_chem_cell_draw(STUB, site), {site + 4}, lambda s, f=flag: s.r.__setitem__(30, f))
            self.assertEqual(sim.r[12], flag)
            self.assertEqual(sim.cr[0] != 0, flag != 0)            # cmpwi r30,0

    def test_cell_row_picks_the_skull_for_flag_2(self):
        site = go.NEG_CHEM_CELLS[0][2]
        for flag, want in ((2, ROW), (1, 0x63)):
            def setup(sim, flag=flag):
                sim.r[12], sim.r[29], sim.r[0] = flag, SLOT + 0x88, 0x63
                sim.w16(ROW_WORD, ROW)
            self.assertEqual(run_stub(go._neg_chem_cell_row(STUB, site), {site + 4}, setup).u16(SLOT), want)

    def test_every_stub_ends_at_its_site(self):
        for hook in go.NEG_CHEM_HOOKS:
            words = struct.iter_unpack('>I', hook.stub(STUB, hook.site).assemble())
            targets = [ppc.branch_target(w, STUB + 4 * i) for i, (w,) in enumerate(words)]
            self.assertEqual(targets[-1], hook.site + 4)
            self.assertIn(hook.stock, [w for w, in struct.iter_unpack('>I', hook.stub(STUB, hook.site).assemble())])


class OptionTests(unittest.TestCase):
    def setUp(self):
        self.image = dolfile.DolImage(synthetic_dol())
        self.stock = self.image.to_bytes()

    def test_on_and_off(self):
        go.apply(self.image, [KEY])
        self.assertEqual(go.detect(self.image), [KEY])
        self.assertEqual(neg_chem.row_in_dol(self.image), 0)       # no picture yet: the stubs do nothing
        go.remove(self.image, [KEY])
        self.assertEqual(self.image.to_bytes(), self.stock)

    def test_the_row_survives_commits_and_section_rebuilds(self):
        go.apply(self.image, [KEY, 'cpu_vs_cpu'])
        neg_chem._set_row(self.image, ROW)
        go.apply(self.image, ['cpu_management'])                   # a commit of the text section
        self.assertEqual(neg_chem.row_in_dol(self.image), ROW)
        go.remove(self.image, ['cpu_vs_cpu'])                      # no roster: the sections are built anew
        self.assertEqual(go.detect(self.image), ['cpu_management', KEY])
        self.assertEqual(neg_chem.row_in_dol(self.image), ROW)
        go.remove(self.image, [KEY])
        self.assertEqual(neg_chem.row_in_dol(self.image), 0)       # gone with the option
        go.remove(self.image, ['cpu_management'])
        self.assertEqual(self.image.to_bytes(), self.stock)


class LayoutTests(unittest.TestCase):
    def test_art(self):
        self.assertEqual({len(line) for line in neg_chem.ART}, {neg_chem.ART_SIZE[0]})
        self.assertEqual(len(neg_chem.ART), neg_chem.ART_SIZE[1])
        self.assertEqual(len(neg_chem.page_bytes()), neg_chem.PAGE_SIZE[0] * neg_chem.PAGE_SIZE[1] * 2)

    def test_the_skull_is_added_once(self):
        data = select_layout()
        self.assertIsNone(neg_chem.find_row(data))
        out, row = neg_chem.layout_bytes(data)
        self.assertEqual(row, 3)                                   # the next free row
        bank = layout2d.parse_bank(out)
        self.assertEqual(bank.texture_count, 2)
        page, uv = layout2d.resource_rows(out, bank)[row]
        self.assertEqual((page, uv), (1, (0.0, 0.0, 1.0, 21 / 24)))
        lay = layout2d.Layout(out)
        self.assertEqual(lay.elements, layout2d.Layout(data).elements)
        self.assertEqual(lay.to_bytes(), out)
        self.assertEqual(neg_chem.find_row(out), row)
        self.assertEqual(neg_chem.layout_bytes(out), (out, row))


class BenchTests(unittest.TestCase):
    """The bench players and the skull in one game: both add to the select layout file and to the DOL sections."""

    def bench(self, data: bytes) -> tuple[bytes, dict]:
        dh = Image.new('RGBA', bench_dat.DH_ART_SIZE, (255, 0, 0, 255))
        fo = Image.new('RGBA', bench_dat.FO_ART_SIZE, (0, 255, 0, 255))
        return bench_dat.layout_bytes(data, 5, 0, dh, fo)

    def test_the_skull_after_the_bench_takes_the_next_row(self):
        stock = test_bench_section.layout_file()
        benched, ids = self.bench(stock)
        out, row = neg_chem.layout_bytes(benched)
        self.assertEqual(row, len(layout2d.Layout(benched).rows))            # behind the bench's rows
        lay = layout2d.Layout(out)
        self.assertEqual(lay.elements, layout2d.Layout(benched).elements)    # the bench's nodes and elements stay
        self.assertEqual(lay.rows[:row], layout2d.Layout(benched).rows)
        self.assertEqual(neg_chem.layout_bytes(out), (out, row))

    def test_the_bench_after_the_skull_keeps_its_row(self):
        stock = test_bench_section.layout_file()
        skulled, row = neg_chem.layout_bytes(stock)
        self.assertEqual(row, len(layout2d.Layout(stock).rows))
        out, ids = self.bench(skulled)
        self.assertEqual(ids, bench_dat.element_ids(stock))                  # the skull adds no element
        self.assertEqual(neg_chem.find_row(out), row)

    def test_the_row_word_survives_a_bench_deploy(self):
        image = dolfile.DolImage(test_bench_section.bench_dol())
        for hook in go.NEG_CHEM_HOOKS:                                       # the DOL holds the bench's sites only
            image.write_word(hook.site, hook.stock)
        go.apply(image, [KEY])
        neg_chem._set_row(image, ROW)
        bench_section.apply_dol(image, bench_section.Settings(5, True), test_bench_section.ELEMENTS)
        self.assertEqual(neg_chem.row_in_dol(image), ROW)
        bench_section.apply_dol(image, bench_section.Settings(3, False), test_bench_section.ELEMENTS)
        self.assertEqual((go.is_on(image, KEY), neg_chem.row_in_dol(image)), (True, ROW))
        bench_section.unhook(image)
        self.assertEqual((go.is_on(image, KEY), neg_chem.row_in_dol(image)), (True, ROW))
        go.remove(image, ['cpu_vs_cpu'])                                     # a section rebuild with the bench off
        self.assertEqual((go.is_on(image, KEY), neg_chem.row_in_dol(image)), (True, ROW))


class SyncTests(unittest.TestCase):
    """A game without a roster: the DOL of the game option tests with the layout record, a DAT with three stock
    copies of ``select_layout``."""

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {gecko_compat.ACCEPT_ENV: '1'}))
        self.enterContext(mock.patch.object(dhs, 'BASE_SIZE', test_roster_layout.BASE))
        self.enterContext(mock.patch.object(test_roster_layout, 'layouts', layouts))
        self.enterContext(mock.patch.object(test_roster_layout, 'synthetic_dol', synthetic_dol))
        self.dol_path, self.dat_path = test_roster_layout.synthetic_files(self.tmp)
        self.input_dir = os.path.join(self.tmp, '1_Input')
        os.makedirs(self.input_dir)
        with open(self.dol_path, 'rb') as f:
            self.original = f.read()
        with open(os.path.join(self.input_dir, 'main.dol'), 'wb') as f:
            f.write(self.original)
        with open(self.dat_path, 'rb') as f:
            self.original_dat = f.read()
        self.vanilla = dolfile.DolImage(self.original)
        self.config = os.path.join(self.tmp, 'roster.json')
        with open(self.config, 'w') as f:
            json.dump({'version': 1}, f)

    def image(self) -> dolfile.DolImage:
        with open(self.dol_path, 'rb') as f:
            return dolfile.DolImage(f.read())

    def copies(self, image) -> dict:
        dat = datfile.DatFile(self.dat_path)
        return {lang: dat.read(*where) for lang, where in bench_section.layout_copies(image).items()}

    def test_sync_adds_the_skull_and_gives_the_copies_back(self):
        image, dat = dolfile.DolImage(self.original), datfile.DatFile(self.dat_path)
        self.assertEqual(neg_chem.sync(image, dat, self.vanilla), [])              # off: nothing to do
        go.apply(image, [KEY])
        log = neg_chem.sync(image, dat, self.vanilla)
        self.assertIn('resource row 0x3', log[-1])
        self.assertEqual(neg_chem.row_in_dol(image), 3)
        for lang, (offset, length) in bench_section.layout_copies(image).items():
            self.assertGreaterEqual(offset, test_roster_layout.BASE)
            self.assertEqual(neg_chem.find_row(dat.read(offset, length)), 3)
            stock = test_roster_layout.STOCK[lang]
            self.assertEqual(dat.read(stock, len(layouts()[lang])), layouts()[lang])   # the stock copy stays
        self.assertEqual(neg_chem.sync(image, dat, self.vanilla), [])              # nothing twice
        moved = set(bench_section.layout_copies(image).values())
        go.remove(image, [KEY])
        log = neg_chem.sync(image, dat, self.vanilla)
        self.assertIn('back to the stock files', log[-1])
        self.assertEqual(image.to_bytes(), self.original)
        for offset, length in moved:
            self.assertEqual(dat.read(offset, length), bytes(length))

    def test_without_the_dat_the_stubs_stay_idle(self):
        image = dolfile.DolImage(self.original)
        go.apply(image, [KEY])
        neg_chem._set_row(image, 7)
        log = neg_chem.sync(image, None, self.vanilla)
        self.assertIn('dt_na.dat is missing', log[0])
        self.assertEqual(neg_chem.row_in_dol(image), 0)

    def test_the_runner_writes_both_files(self):
        options_runner.run(self.tmp, on=[KEY], dry_run=True, input_dir=self.input_dir)
        with open(self.dat_path, 'rb') as f:
            self.assertEqual(f.read(), self.original_dat)                          # a dry run writes nothing
        log = options_runner.run(self.tmp, on=[KEY], input_dir=self.input_dir)
        self.assertIn('resource row 0x3', ' '.join(log))
        image = self.image()
        self.assertEqual(go.detect(image), [KEY])
        self.assertEqual(neg_chem.row_in_dol(image), 3)
        self.assertEqual({neg_chem.find_row(data) for data in self.copies(image).values()}, {3})
        options_runner.run(self.tmp, on=['cpu_vs_cpu'], input_dir=self.input_dir)  # another option: the row stays
        self.assertEqual(neg_chem.row_in_dol(self.image()), 3)
        options_runner.run(self.tmp, off=[KEY, 'cpu_vs_cpu'], input_dir=self.input_dir)
        with open(self.dol_path, 'rb') as f:
            self.assertEqual(f.read(), self.original)

    def test_the_skull_survives_roster_runs(self):
        options_runner.run(self.tmp, on=[KEY], input_dir=self.input_dir)
        for remove_only in (False, True):
            roster_runner.run(self.tmp, config_path=None if remove_only else self.config, remove_only=remove_only,
                              input_dir=self.input_dir)
            image = self.image()
            self.assertEqual(go.detect(image), [KEY])
            rows = {neg_chem.find_row(data) for data in self.copies(image).values()}
            self.assertEqual(rows, {neg_chem.row_in_dol(image)})
            self.assertNotIn(None, rows)
            words = dhs.read_record(image, layout_file.RECORD)
            self.assertTrue(all(dhs.slot(words, lang)[0] >= test_roster_layout.BASE for lang in dhs.LANGS))


if __name__ == '__main__':
    unittest.main()
