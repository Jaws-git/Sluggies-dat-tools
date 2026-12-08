"""``Sound/library_reset``: emptying the sound effect and volume libraries and writing 1_Input's archive to the
output again, on the synthetic archive of ``test_sound_export``."""

import os
import pathlib
import shutil
import sys
import tempfile
import unittest

TESTS_DIR = pathlib.Path(__file__).resolve().parent
TOOLS_DIR = TESTS_DIR.parent
for _p in (TOOLS_DIR, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from Sound import brsar, brsar_write, effects, library_reset, volumes   # noqa: E402
from test_sound_export import make_archive                              # noqa: E402


class LibraryResetTests(unittest.TestCase):
    def setUp(self):
        self.data = make_archive()[0]
        self.root = tempfile.mkdtemp(prefix='sluggies_sound_reset_test_')
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, '1_Input', 'sound_NA'))
        with open(os.path.join(self.root, '1_Input', brsar.ARCHIVE), 'wb') as handle:
            handle.write(self.data)
        self.output = os.path.join(self.root, '3_Output_Dat', brsar.ARCHIVE)
        archive = brsar.Brsar(self.data)
        hit = next(s for s in archive.sounds() if s.name == 'hit_a')
        self.rwav = brsar_write.sound_rwav(archive, hit)

    def fill(self):
        """One replaced effect and one set volume, both in the output archive."""
        effects.set_effect(self.root, 'hit_a', self.rwav, origin='C:/x/boom.wav')
        effects.sync_output(self.root)
        volumes.set_volume(self.root, 'hit_a', 120)

    def output_bytes(self):
        with open(self.output, 'rb') as handle:
            return handle.read()

    def test_nothing_to_reset(self):
        self.assertEqual(library_reset.library_counts(self.root), (0, 0))
        self.assertEqual(library_reset.clear_libraries(self.root), [])
        self.assertFalse(os.path.exists(self.output))
        self.assertEqual(len(library_reset.restore_output(self.root)), 1)     # the output archive is made
        self.assertEqual(self.output_bytes(), self.data)
        self.assertEqual(library_reset.reset(self.root), [])                  # and is 1_Input's already

    def test_reset_empties_both_libraries_and_restores_the_archive(self):
        self.fill()
        self.assertEqual(library_reset.library_counts(self.root), (1, 1))
        self.assertNotEqual(self.output_bytes(), self.data)
        lines = library_reset.reset(self.root)
        self.assertEqual(len(lines), 3)
        self.assertIn('hit_a', lines[0])
        self.assertIn('hit_a', lines[1])
        self.assertEqual(self.output_bytes(), self.data)
        self.assertEqual((effects.load_library(self.root), volumes.load_library(self.root)), ({}, {}))
        folder = effects.library_dir(self.root)
        self.assertEqual(os.listdir(folder), [])
        self.assertFalse(os.path.exists(volumes.library_path(self.root)))
        # a roster run after it applies nothing
        self.assertEqual(effects.apply_library(self.data, self.root), (self.data, []))
        self.assertEqual(volumes.apply(self.data, self.root), (self.data, []))

    def test_clear_libraries_leaves_the_output_archive(self):
        self.fill()
        modded = self.output_bytes()
        self.assertEqual(len(library_reset.clear_libraries(self.root)), 2)
        self.assertEqual(self.output_bytes(), modded)

    def test_unreadable_libraries_are_removed(self):
        os.makedirs(effects.library_dir(self.root))
        for path in (os.path.join(effects.library_dir(self.root), effects.LIBRARY_FILE),
                     volumes.library_path(self.root)):
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('{not json')
        self.assertEqual(library_reset.library_counts(self.root), (1, 1))
        lines = library_reset.clear_libraries(self.root)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all('unreadable' in line for line in lines))
        self.assertEqual(library_reset.library_counts(self.root), (0, 0))

    def test_no_input_archive_writes_nothing(self):
        os.remove(os.path.join(self.root, '1_Input', brsar.ARCHIVE))
        self.assertEqual(library_reset.restore_output(self.root), [])
        self.assertFalse(os.path.exists(self.output))


if __name__ == '__main__':
    unittest.main()
