import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock


TOOLS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import maintenance
import model_files


def _write_sluggie(path, chunk, index, offset, **extra):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump({'SluggiesModel': {'ChunkNumber': chunk, 'FileIndex': index, 'ModelOffset': offset, **extra}},
                  handle, indent=2)


class DuplicateModelTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.models = os.path.join(self.root, maintenance.MODELS_FOLDER)

    def _path(self, *parts):
        return os.path.join(self.models, *parts)

    def test_clean_export_has_no_problems(self):
        _write_sluggie(self._path('18 Mario', 'a_mario.gpl', 'a_mario.gpl.sluggie'), 18, 0, '0x100')
        _write_sluggie(self._path('18 Mario', 'b_L_mario.gpl', 'b_L_mario.gpl.sluggie'), 18, 1, '0x200')
        self.assertEqual(maintenance.duplicate_models(self.root), [])

    def test_copied_model_folder_is_reported(self):
        original = self._path('18 Mario', 'a_mario.gpl', 'a_mario.gpl.sluggie')
        copy = self._path('Custom18 Mario 01', 'a_mario.gpl', 'a_mario.gpl.sluggie')
        _write_sluggie(original, 18, 0, '0x100')
        _write_sluggie(copy, 18, 0, '0x100')

        problems = maintenance.duplicate_models(self.root)

        self.assertEqual(len(problems), 1)
        self.assertEqual(set(problems[0].paths), {original, copy})
        self.assertIn('directory 18, file 0', problems[0].summary)

    def test_variant_under_a_new_name_is_not_reported(self):
        # A variant saved by the Blender export (or "x - Copy.sluggie"): a different name, the same model.
        folder = self._path('18 Mario', 'a_mario.gpl')
        _write_sluggie(os.path.join(folder, 'a_mario.gpl.sluggie'), 18, 0, '0x100')
        _write_sluggie(os.path.join(folder, 'a_mario_red.gpl.sluggie'), 18, 0, '0x100')
        _write_sluggie(self._path('18 Mario', 'variants', 'a_mario_blue.gpl.sluggie'), 18, 0, '0x100')
        self.assertEqual(maintenance.duplicate_models(self.root), [])

    def test_copied_variant_is_reported(self):
        # The same variant name twice: the patcher's name search cannot choose.
        first = self._path('18 Mario', 'a_mario.gpl', 'a_mario_red.gpl.sluggie')
        second = self._path('18 Mario', 'backup', 'a_mario_red.gpl.sluggie')
        _write_sluggie(first, 18, 0, '0x100')
        _write_sluggie(second, 18, 0, '0x100')
        problems = maintenance.duplicate_models(self.root)
        self.assertEqual(len(problems), 1)
        self.assertEqual(set(problems[0].paths), {first, second})
        self.assertIn("'a_mario_red.gpl.sluggie'", problems[0].summary)

    def test_shared_block_exported_for_two_directories_is_not_reported(self):
        # The export writes a block shared by two directories into both folders, under one name.
        _write_sluggie(self._path('137 Various A', 'x_bomhei.gpl', 'x_bomhei.gpl.sluggie'), 137, 5, '0x26d0b260')
        _write_sluggie(self._path('142 Various B', 'x_bomhei.gpl', 'x_bomhei.gpl.sluggie'), 142, 9, '0x26d0b260')
        self.assertEqual(maintenance.duplicate_models(self.root), [])

    def test_slot_export_is_not_reported(self):
        # "Export as .sluggie" keeps the base model's identity on purpose (own name, own donor block).
        _write_sluggie(self._path('18 Mario', 'a_mario.gpl', 'a_mario.gpl.sluggie'), 18, 0, '0x100')
        export = self._path('Custom Mario 01', 'a_mario.gpl', 'a_mario_Mario01.gpl.sluggie')
        os.makedirs(os.path.dirname(export))
        with open(export, 'w', encoding='utf-8') as handle:
            json.dump({'SluggiesModel': {'ChunkNumber': 18, 'FileIndex': 0, 'ModelOffset': '0x100',
                                         'ModelLength': 64, 'SlotExport': {'Character': '0x00'}}}, handle, indent=2)
        self.assertTrue(maintenance.is_slot_export(export))
        self.assertEqual(maintenance.duplicate_models(self.root), [])

    def test_archive_members_are_not_reported(self):
        # Container members share directory and file; their offsets tell them apart.
        _write_sluggie(self._path('136 Items', '1', 'a_ball.gpl', 'a_ball.gpl.sluggie'), 136, 0, '0x100')
        _write_sluggie(self._path('136 Items', '1', 'b_shadow.gpl', 'b_shadow.gpl.sluggie'), 136, 0, '0x900')
        self.assertEqual(maintenance.duplicate_models(self.root), [])

    def test_identity_found_beyond_the_head(self):
        # A writer that puts other keys first: the full parse still finds the model.
        path = self._path('18 Mario', 'a.sluggie')
        os.makedirs(os.path.dirname(path))
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'SluggiesModel': {'Padding': 'x' * 10000, 'ChunkNumber': 18, 'FileIndex': 0,
                                         'ModelOffset': '0x100'}}, handle)
        self.assertEqual(maintenance.model_identity(path), (18, 0, '0x100'))

    def test_unreadable_copy_is_reported_by_name(self):
        good = self._path('18 Mario', 'a.sluggie')
        broken = self._path('18 Mario copy', 'a.sluggie')
        _write_sluggie(good, 18, 0, '0x100')
        os.makedirs(os.path.dirname(broken))
        with open(broken, 'w', encoding='utf-8') as handle:
            handle.write('{ not json')

        problems = maintenance.duplicate_models(self.root)

        self.assertEqual(len(problems), 1)
        self.assertEqual(set(problems[0].paths), {good, broken})

    def test_missing_models_folder_has_no_problems(self):
        self.assertEqual(maintenance.scan(os.path.join(self.root, 'nowhere')), ([], []))


class ScanTests(unittest.TestCase):
    def test_a_failing_check_does_not_hide_the_others(self):
        def broken(_root):
            raise RuntimeError('boom')
        found = maintenance.Problem('Other', 'something', ('x',), 'fix it')
        checks = (('Broken', broken), ('Other', lambda _root: [found]))
        with mock.patch.object(maintenance, 'CHECKS', checks):
            problems, errors = maintenance.scan('unused')
        self.assertEqual(problems, [found])
        self.assertEqual(errors, [('Broken', 'RuntimeError: boom')])


class BrokenRouteTests(unittest.TestCase):
    """``broken_routes`` on small DAT files; the record slots of each ``main.dol`` are given directly."""

    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.slots = {}                                   # main.dol path -> {(chunk, index, lang): (offset, len)}
        import game_memory                       # maintenance imports it as SluggiesTools.game_memory when it can
        modules = [game_memory]
        try:
            from SluggiesTools import game_memory as package_memory
            modules.append(package_memory)
        except ImportError:
            pass
        for module in modules:
            self.enterContext(mock.patch.object(module, 'load', side_effect=lambda path: path))
        self.enterContext(mock.patch.object(maintenance, '_record_slots',
                                            side_effect=lambda _dh, path: self.slots[path]))

    def _game(self, folder, dat, slots):
        os.makedirs(os.path.join(self.root, folder), exist_ok=True)
        dol = os.path.join(self.root, folder, 'main.dol')
        with open(dol, 'wb') as handle:
            handle.write(b'dol')
        with open(os.path.join(self.root, folder, 'dt_na.dat'), 'wb') as handle:
            handle.write(dat)
        self.slots[dol] = slots

    def test_patched_block_lost_from_the_dat_is_reported(self):
        stock = bytes(range(1, 65)) * 2                                 # 128 bytes of file data at 0
        self._game('1_Input', stock + bytes(32), {(35, 0, 'en'): (0, 128), (35, 5, 'en'): (128, 32)})
        # The output routes file 0 into "hammerspace" at 256, which holds zeros; file 5 is the stock empty file.
        self._game('3_Output_Dat', stock + bytes(32) + bytes(96) + bytes(128),
                   {(35, 0, 'en'): (256, 128), (35, 0, 'fr'): (256, 128), (35, 5, 'en'): (128, 32)})
        problems = maintenance.broken_routes(self.root)
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0].check, 'Broken routes')
        self.assertIn('file 0', problems[0].summary)
        self.assertIn('0x100', problems[0].summary)
        self.assertIn('zeros', problems[0].summary)

    def test_route_past_the_end_is_reported(self):
        self._game('1_Input', bytes(range(1, 129)), {(18, 0, 'en'): (0, 128)})
        self._game('3_Output_Dat', bytes(range(1, 129)), {(18, 0, 'en'): (64, 128)})
        problems = maintenance.broken_routes(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn('past the end', problems[0].summary)

    def test_healthy_output_has_no_problems(self):
        data = bytes(range(1, 129))
        self._game('1_Input', data, {(18, 0, 'en'): (0, 128)})
        self._game('3_Output_Dat', data + data, {(18, 0, 'en'): (128, 128)})
        self.assertEqual(maintenance.broken_routes(self.root), [])

    def test_record_the_input_lacks_is_judged_by_size(self):
        # Own model directories have no input record: a zero block up to the input's largest empty file is fine.
        self._game('1_Input', bytes(range(1, 33)) + bytes(32), {(93, 5, 'en'): (32, 32)})
        self._game('3_Output_Dat', bytes(512), {(200, 5, 'en'): (0, 32), (200, 0, 'en'): (64, 256)})
        problems = maintenance.broken_routes(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn('file 0', problems[0].summary)

    def test_without_an_output_game_nothing_is_checked(self):
        self.assertEqual(maintenance.broken_routes(self.root), [])


class FindUniqueTests(unittest.TestCase):
    def test_none_one_and_several(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(model_files.find_unique(root, 'a.sluggie'))
            first = os.path.join(root, 'one', 'a.sluggie')
            os.makedirs(os.path.dirname(first))
            open(first, 'w').close()
            self.assertEqual(model_files.find_unique(root, 'a.sluggie'), first)
            second = os.path.join(root, 'two', 'a.sluggie')
            os.makedirs(os.path.dirname(second))
            open(second, 'w').close()
            with self.assertRaises(model_files.AmbiguousNameError) as caught:
                model_files.find_unique(root, 'a.sluggie')
            self.assertEqual(caught.exception.matches, [first, second])


if __name__ == '__main__':
    unittest.main()


class GeckoStatusTests(unittest.TestCase):
    def test_output_main_dol(self):
        from SluggiesTools.Dol import dolfile
        from SluggiesTools.GameOptions import game_options
        from SluggiesTools.tests.test_game_options import synthetic_dol
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(maintenance.gecko_status(root))
            os.makedirs(os.path.join(root, '3_Output_Dat'))
            path = os.path.join(root, '3_Output_Dat', 'main.dol')
            with open(path, 'wb') as handle:
                handle.write(synthetic_dol())
            self.assertTrue(maintenance.gecko_status(root).compatible)
            image = dolfile.DolImage(synthetic_dol())
            game_options.apply(image, ['cpu_vs_cpu'])
            with open(path, 'wb') as handle:
                handle.write(image.to_bytes())
            self.assertFalse(maintenance.gecko_status(root).compatible)


class SoundMemoryTests(unittest.TestCase):
    """The output archive's voice banks against ``char_voices.FAMILY_FILE_TESTED_MAX`` (synthetic DOL + archive)."""

    def setUp(self):
        from SluggiesTools.Roster import char_voices
        from SluggiesTools.tests.test_roster_grid import image_for_grid
        from SluggiesTools.tests.test_roster_voice_stats_reassign import fill_voice_tables
        import synthetic_sound as synth
        self.char_voices = char_voices
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        image = image_for_grid()
        fill_voice_tables(image)
        os.makedirs(os.path.join(self.tmp, '3_Output_Dat', 'sound_NA'))
        os.makedirs(os.path.join(self.tmp, '1_Input', 'sound_NA'))
        with open(os.path.join(self.tmp, '3_Output_Dat', 'main.dol'), 'wb') as handle:
            handle.write(image.to_bytes())
        self.archive = synth.build_voice_archive()[0]
        for folder in ('3_Output_Dat', '1_Input'):
            with open(os.path.join(self.tmp, folder, 'sound_NA', 'MY2.brsar'), 'wb') as handle:
                handle.write(self.archive)

    def test_banks_within_the_limit_are_fine(self):
        self.assertEqual(maintenance.sound_memory(self.tmp), [])

    def test_a_grown_bank_is_reported_once(self):
        with mock.patch.object(self.char_voices, 'FAMILY_FILE_TESTED_MAX', 100):
            problems = maintenance.sound_memory(self.tmp)
        self.assertEqual(len(problems), 41)                                    # one per family file, each once
        first = problems[0]
        self.assertEqual(first.check, 'Sound memory')
        self.assertIn('species 0x00', first.summary)
        self.assertIn('(vanilla ', first.summary)
        self.assertEqual(first.paths, (os.path.join(self.tmp, '3_Output_Dat', 'sound_NA', 'MY2.brsar'),))

    def test_without_an_output_archive_nothing_is_checked(self):
        os.remove(os.path.join(self.tmp, '3_Output_Dat', 'sound_NA', 'MY2.brsar'))
        self.assertEqual(maintenance.sound_memory(self.tmp), [])

