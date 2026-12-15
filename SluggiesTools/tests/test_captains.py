"""Added captains (``Captains/``): the moved captain table, the borrow table and its stubs, the carry across
rebuilds, the command's arguments and the Captains page's helpers."""

import struct
import unittest
from unittest import mock

from SluggiesTools.AutoPicker import check as K
from SluggiesTools.AutoPicker import teams as T
from SluggiesTools.AutoPicker import view
from SluggiesTools.Captains import carry, runner
from SluggiesTools.Captains import table as C
from SluggiesTools.Dol import dolfile, ppc, relocate
from SluggiesTools.GameOptions import game_options as go
from SluggiesTools.Roster import dol_hammerspace as dhs
from SluggiesTools.tests.ppc_sim import Sim
from SluggiesTools.tests.test_game_options import synthetic_dol

ADDED = [C.Captain(0x1C, 4), C.Captain(0x30, 0)]


def pair_words() -> dict[int, int]:
    """``lis r3, TABLE@ha`` / ``addi r3, r3, TABLE@l`` at every pair of the captain table."""
    words = {}
    for lis_site, low_site in C.PAIRS:
        words[lis_site] = ppc.one(lis_site, lambda a: a.lis(3, ppc.ha(C.TABLE)))
        words[low_site] = ppc.one(low_site, lambda a: a.addi(3, 3, ppc.signed16(ppc.lo(C.TABLE))))
    return words


def captain_dol() -> dolfile.DolImage:
    """A DOL with the captain table, its 29 references and the 8 reader sites."""
    words = pair_words() | {s.site: s.stock for s in C.SITES}
    stock = struct.pack(f'>{C.STOCK_COUNT}I', *C.STOCK) + struct.pack('>I', 0x11223344)     # and a neighbour
    return dolfile.DolImage(synthetic_dol(words, blobs=((C.TABLE, stock),)))


def stock_bytes(image: dolfile.DolImage) -> list[int]:
    return [image.u32(site) for pair in C.PAIRS for site in pair] + [image.u32(s.site) for s in C.SITES]


class TableTests(unittest.TestCase):
    def test_a_stock_game_has_the_twelve(self):
        image = captain_dol()
        self.assertIsNone(C.detect(image))
        self.assertEqual(C.read_table(image), C.STOCK)
        self.assertEqual(C.table_address(image), C.TABLE)

    def test_apply_moves_the_table_and_hooks_the_readers(self):
        image = captain_dol()
        C.apply(image, ADDED)
        self.assertEqual(C.detect(image), ADDED)
        self.assertEqual(C.read_table(image), C.STOCK + (0x1C, 0x30))
        table = C.table_address(image)
        self.assertTrue(dhs.TEXT_BASE <= table < dhs.TEXT_LIMIT)
        for lis_site, low_site in C.PAIRS:
            self.assertEqual(relocate.pair_address(image, lis_site, low_site), table)
        for s in C.SITES:
            target = ppc.branch_target(image.u32(s.site), s.site)
            self.assertTrue(dhs.TEXT_BASE <= target < dhs.TEXT_LIMIT, s.label)
        self.assertEqual(image.u32(C.TABLE + 4 * C.STOCK_COUNT), 0x11223344)       # the neighbour is not touched
        self.assertEqual(tuple(image.u32(C.TABLE + 4 * k) for k in range(C.STOCK_COUNT)), C.STOCK)

    def test_off_is_the_stock_code_again(self):
        image = captain_dol()
        before = stock_bytes(image)
        C.apply(image, ADDED)
        C.apply(image, [])
        self.assertIsNone(C.detect(image))
        self.assertEqual(stock_bytes(image), before)

    def test_a_new_list_replaces_the_old_one(self):
        image = captain_dol()
        C.apply(image, ADDED)
        C.apply(image, [C.Captain(0x30, 7)])
        self.assertEqual(C.detect(image), [C.Captain(0x30, 7)])
        self.assertEqual(C.read_table(image), C.STOCK + (0x30,))
        data = image.to_bytes()
        C.apply(image, [C.Captain(0x30, 7)])                    # the same list again: nothing is written
        self.assertEqual(image.to_bytes(), data)

    def test_bad_lists_are_refused(self):
        for added, message in (([(0x00, 1)], 'captains already'), ([(0x1C, 1), (0x1C, 2)], 'twice'),
                               ([(0x1C, 12)], 'one of the twelve'), ([(0x100, 0)], 'not a character id'),
                               ([(0x70 + k, 0) for k in range(C.MAX_CAPTAINS)], 'at most')):
            with self.assertRaisesRegex(C.CaptainError, message):
                C.apply(captain_dol(), added)

    def test_a_changed_site_is_refused(self):
        image = captain_dol()
        image.write_word(C.STARS.site, 0x60000000)
        with self.assertRaisesRegex(C.CaptainError, 'another patch changed it'):
            C.apply(image, ADDED)
        self.assertIsNone(C.detect(image))


class StubTests(unittest.TestCase):
    """Each reader's stub, run: an added captain's index becomes the index it borrows from, a stock one stays."""

    def setUp(self):
        self.image = captain_dol()
        C.apply(self.image, ADDED)
        base = ppc.branch_target(self.image.u32(C.LOGO.site), C.LOGO.site) - C.CODE_AT
        self.sim = Sim()
        size = C.table_address(self.image) + 4 * (C.STOCK_COUNT + len(ADDED)) - base
        self.sim.load(base, self.image.read(base, size))
        for s in C.SITES:
            self.sim.load(s.site, self.image.read(s.site, 4))

    def run_site(self, s: C.Site, index: int) -> Sim:
        sim = self.sim
        sim.r = [0x5A5A0000 + n for n in range(32)]
        if s.kind == 'load':
            sim.r[s.scratch] = 0x80700000
            sim.w8(0x80700014, index)
        else:
            sim.r[s.index] = index
        sim.r[31] = 0x80701000
        self.assertEqual(sim.run(s.site, {s.site + 4}), s.site + 4)
        return sim

    def test_loads(self):
        for s in (C.STARS, C.CHANCE, C.JINGLE, C.PORTRAIT, C.RECORDS):
            for index, want in ((0, 0), (11, 11), (12, 4), (13, 0)):
                self.assertEqual(self.run_site(s, index).r[s.index], want, (s.label, index))

    def test_logo_row(self):
        for index, want in ((3, 3), (12, 4), (13, 0)):
            sim = self.run_site(C.LOGO, index)
            self.assertEqual((sim.r[3], sim.r[23]), (want + 0x0C, index))

    def test_emblem(self):
        for index, want in ((3, 3), (12, 4)):
            sim = self.run_site(C.EMBLEM, index)
            self.assertEqual((sim.u16(0x80701000 - 0x88), sim.r[23]), (want, index))

    def test_batting(self):
        for index, want in ((3, 3), (12, 4)):
            sim = self.run_site(C.BATTING, index)
            self.assertEqual((sim.r[3], sim.r[26]), (want * 2, index))


class CarryTests(unittest.TestCase):
    def test_missing_characters_are_left_out(self):
        image = captain_dol()
        with mock.patch.object(carry, 'characters', return_value={0x1C}):
            log = carry.apply(image, ADDED)
        self.assertEqual(C.detect(image), [C.Captain(0x1C, 4)])
        self.assertIn('0x30', log[-1])

    def test_miis_are_no_characters_here(self):
        there = carry.characters(captain_dol())
        self.assertIn(0x1C, there)
        self.assertFalse(there & set(range(carry.MII_FIRST, carry.MII_LAST + 1)))

    def test_none_when_there_are_none(self):
        self.assertIsNone(carry.detect(captain_dol()))

    def test_an_option_turned_off_rebuilds_the_sections_with_the_captains(self):
        image = captain_dol()
        go.apply(image, ['cpu_vs_cpu'])
        C.apply(image, ADDED)
        log = go.remove(image, ['cpu_vs_cpu'])
        self.assertIn('the added captains', log[-1])
        self.assertEqual(C.detect(image), ADDED)
        self.assertEqual(go.detect(image), [])

    def test_the_last_captain_gone_drops_the_sections(self):
        image = captain_dol()
        stock = image.to_bytes()
        runner.build(image, ADDED)
        self.assertIsNotNone(dhs.DolHammerspace.open(image))
        runner.build(image, [])
        self.assertIsNone(dhs.DolHammerspace.open(image))
        self.assertEqual(image.to_bytes(), stock)


class RunnerTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(runner.parse(['0x1C:0x04', '48:0']), [C.Captain(0x1C, 4), C.Captain(0x30, 0)])
        self.assertEqual(runner.parse(['0x1C:0x13']), [C.Captain(0x1C, 11)])
        for item in ('0x1C', '0x1C:x', '0x1C:0x1D'):
            with self.assertRaises(runner.CaptainRunError):
                runner.parse([item])

    def test_a_character_the_game_lacks_is_refused(self):
        with self.assertRaisesRegex(runner.CaptainRunError, 'no character 0x4D'):
            runner.build(captain_dol(), [C.Captain(0x4D, 0)])


class ViewTests(unittest.TestCase):
    def game(self, added=()):
        characters = {cid: f'C{cid:02X}' for cid in (*C.STOCK, 0x1C, 0x30, T.MII_FIRST)}
        return K.Game(characters, C.STOCK + tuple(c for c, _s in added),
                      captain_sources=tuple(s for _c, s in added))

    def test_the_draft_starts_as_the_games_list(self):
        self.assertEqual(view.added_captains(self.game()), [])
        self.assertEqual(view.added_captains(self.game([(0x1C, 4)])), [[0x1C, 4]])

    def test_candidates_are_the_characters_that_are_no_captain(self):
        game = self.game()
        self.assertEqual(view.captain_candidates(game, []), [0x1C, 0x30])
        self.assertEqual(view.captain_candidates(game, [[0x1C, 0]]), [0x30])

    def test_add_move_and_command(self):
        game, draft = self.game(), []
        self.assertTrue(view.add_captain(game, draft, 0x1C, 4))
        self.assertTrue(view.add_captain(game, draft, 0x30))
        self.assertFalse(view.add_captain(game, draft, 0x30))            # twice
        self.assertFalse(view.add_captain(game, draft, 0x00))            # one of the twelve
        self.assertFalse(view.add_captain(game, draft, T.MII_FIRST))
        self.assertEqual(view.captain_command(game, draft), ('--captains', '0x1C:0x04', '0x30:0x00'))
        self.assertEqual(runner.parse(view.captain_command(game, draft)[1:]), ADDED)
        view.move_captain(draft, 0, 1)
        view.move_captain(draft, 1, 1)                                   # past the end: stays
        self.assertEqual(draft, [[0x30, 0], [0x1C, 4]])
        self.assertEqual(view.captain_command(game, []), ('--captains-off',))


if __name__ == '__main__':
    unittest.main()
