"""The error a user reads when a model build fails: the part of the model (BuildStage) and the root-cause line
the grid dialogs pick (grid_state.error_message)."""

import pathlib
import struct
import sys
import unittest

TOOLS_DIR = pathlib.Path(__file__).resolve().parents[1]
for import_path in (TOOLS_DIR, TOOLS_DIR / 'Hammerspace'):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import BuildStage
import texture_helper
from SluggiesTools import gui_grid


class BuildStageTests(unittest.TestCase):

    def test_a_stage_tags_the_exception_and_reraises_it(self):
        with self.assertRaises(ValueError) as caught:
            with BuildStage.stage(BuildStage.SKELETON):
                raise ValueError('bad bone')
        self.assertEqual(BuildStage.failure_part(caught.exception), BuildStage.SKELETON)

    def test_the_innermost_stage_wins(self):
        with self.assertRaises(struct.error) as caught:
            with BuildStage.stage(BuildStage.SETTINGS):
                with BuildStage.stage(BuildStage.TEXTURES):
                    struct.unpack('>I', b'')
        self.assertEqual(BuildStage.failure_part(caught.exception), BuildStage.TEXTURES)

    def test_a_texture_error_is_about_textures_wherever_it_is_raised(self):
        exc = texture_helper.TextureEncodingError('PNG not found: x/tex/a.png')
        with self.assertRaises(texture_helper.TextureEncodingError):
            with BuildStage.stage(BuildStage.MESHES):
                raise exc
        self.assertEqual(BuildStage.failure_part(exc), BuildStage.TEXTURES)

    def test_failure_line_names_model_part_cause_and_the_missing_png_fix(self):
        exc = texture_helper.TextureEncodingError('PNG not found: x/tex/a.png')
        line = BuildStage.failure_line('Zelda.sluggie', exc)
        self.assertTrue(line.startswith('Model build failed | Model: Zelda.sluggie | Part: textures | '
                                        'TextureEncodingError: PNG not found: x/tex/a.png | Fix: '), line)
        self.assertIn('.sluggiezip', line)

    def test_an_untagged_error_has_no_part_and_no_fix(self):
        self.assertEqual(BuildStage.failure_line('m.sluggie', KeyError('x')),
                         "Model build failed | Model: m.sluggie | KeyError: 'x'")


class ErrorMessageTests(unittest.TestCase):

    def test_the_cause_wins_over_the_chain_wrap_up_lines(self):
        output = '\n'.join([
            "[t] [Error] [hammerspace.main] Model build failed | Model: a.sluggie | Part: textures | boom",
            "[t] [Error] [dispatcher] Patch failed for 'E:\\x\\a.sluggie' (exit code 1)",
            "[t] [Error] [dispatcher] 'E:\\x\\L_a.sluggie' skipped: an earlier file of this slot patch failed.",
            "[t] [Error] [dispatcher] Slot chain step 1 failed; the remaining 0 step(s) were skipped.",
        ])
        self.assertEqual(gui_grid.error_message(output),
                         'Model build failed | Model: a.sluggie | Part: textures | boom')

    def test_only_wrap_up_lines_give_the_last_one(self):
        output = '[t] [Error] [dispatcher] Slot chain step 2 failed; the remaining 1 step(s) were skipped.\n'
        self.assertEqual(gui_grid.error_message(output),
                         'Slot chain step 2 failed; the remaining 1 step(s) were skipped.')


if __name__ == '__main__':
    unittest.main()
