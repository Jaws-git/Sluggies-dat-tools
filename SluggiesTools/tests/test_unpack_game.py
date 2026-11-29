"""unpack_game.py: unpacking the game image with DolphinTool into a game folder and 1_Input (start.py --unpack-game).

DolphinTool is a Python stub here (``unpack_game._tool_cmd`` runs a ``.py`` tool with this Python): ``header``
prints the game ID from ``STUB_GAME_ID``, ``extract`` writes a tiny DATA tree (or fails with ``STUB_FAIL``).
"""

import os
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

_TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import grid_commands  # noqa: E402
import unpack_game  # noqa: E402

_REAL_DOLPHIN_TOOL = unpack_game.dolphin_tool      # the tests patch it to the stub

_STUB = textwrap.dedent('''
    import json, os, sys
    args = sys.argv[1:]
    def value(flag):
        return args[args.index(flag) + 1]
    if args[:2] == ['extract', '--help']:
        print('Usage: extract [options]...' + ('' if os.environ.get('STUB_OLD') else '  -g, --gameonly'))
        sys.exit(1 if os.environ.get('STUB_OLD') else 0)
    if args[0] == 'header':
        game_id = os.environ.get('STUB_GAME_ID', 'RMBE01')
        print(json.dumps({'game_id': game_id, 'region': 'NTSC-U', 'internal_name': 'Stub'} if game_id != 'NONE' else {}))
        sys.exit(0)
    if args[0] == 'extract':
        out = value('-o')
        files = os.path.join(out, 'DATA', 'files')
        system = os.path.join(out, 'DATA', 'sys')
        os.makedirs(os.path.join(files, 'sound_NA', 'stream'))
        os.makedirs(system)
        print('Extracting: dt_na.dat | 1%')
        if os.environ.get('STUB_FAIL'):
            print('Error: stub failure')
            sys.exit(1)
        if not os.environ.get('STUB_NO_DOL'):
            open(os.path.join(system, 'main.dol'), 'wb').write(b'DOL')
        open(os.path.join(files, 'dt_na.dat'), 'wb').write(b'DAT')
        open(os.path.join(system, 'fst.bin'), 'wb').write(b'FST')
        open(os.path.join(files, 'sound_NA', 'MY2.brsar'), 'wb').write(b'BRSAR')
        open(os.path.join(files, 'sound_NA', 'stream', 'a.brstm'), 'wb').write(b'A')
        print('Extracting: a.brstm | 100%')
        print('Finished Successfully!')
        sys.exit(0)
    sys.exit(2)
''')


class UnpackGameTests(unittest.TestCase):
    def setUp(self):
        self.base = self.enterContext(tempfile.TemporaryDirectory())
        self.root = os.path.join(self.base, 'sluggies')
        os.makedirs(os.path.join(self.root, '1_Input'))
        self.dolphin = os.path.join(self.base, 'Dolphin')
        os.makedirs(self.dolphin)
        self.stub = os.path.join(self.base, 'stub_tool.py')
        with open(self.stub, 'w', encoding='utf-8') as f:
            f.write(_STUB)
        self.image = os.path.join(self.base, 'game.iso')
        with open(self.image, 'wb') as f:
            f.write(b'ISO')
        self.games = os.path.join(self.base, 'Games')
        os.makedirs(self.games)
        self.target = os.path.join(self.games, 'SluggersModded')
        self.enterContext(mock.patch.object(unpack_game, 'dolphin_tool', return_value=self.stub))
        self.enterContext(mock.patch.object(unpack_game.slogger, 'configure'))
        self.enterContext(mock.patch.dict(os.environ, {}, clear=False))
        for key in ('STUB_OLD', 'STUB_GAME_ID', 'STUB_FAIL', 'STUB_NO_DOL'):
            os.environ.pop(key, None)
        self.logged = []

    def log(self, severity, text):
        self.logged.append((severity, text))

    def run_main(self, *extra):
        return unpack_game.main(['--image', self.image, '--dolphin', self.dolphin, '--target', self.target,
                                 '--root', self.root, *extra])

    def read(self, *parts):
        with open(os.path.join(*parts), 'rb') as f:
            return f.read()

    def put(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)

    # ------------------------------------------------------------------ input_ready

    def test_input_ready_needs_both_dat_and_dol_only(self):
        inp = os.path.join(self.root, '1_Input')
        self.assertFalse(unpack_game.input_ready(self.root))
        self.put(os.path.join(inp, 'dt_na.dat'), b'D')
        self.assertFalse(unpack_game.input_ready(self.root))
        self.put(os.path.join(inp, 'main.dol'), b'D')
        self.assertTrue(unpack_game.input_ready(self.root))      # no fst.bin, no sound_NA: still ready

    def test_images_in_input(self):
        inp = os.path.join(self.root, '1_Input')
        self.put(os.path.join(inp, 'Game.RVZ'), b'x')
        self.put(os.path.join(inp, 'notes.txt'), b'x')
        self.assertEqual(unpack_game.images_in_input(self.root), [os.path.join(inp, 'Game.RVZ')])

    # ------------------------------------------------------------------ checks

    def test_dolphin_problem(self):
        self.assertIsNone(unpack_game.dolphin_problem(self.dolphin))
        self.assertIn('no Dolphin folder', unpack_game.dolphin_problem(''))
        self.assertIn('does not exist', unpack_game.dolphin_problem(os.path.join(self.base, 'nope')))
        os.environ['STUB_OLD'] = '1'
        self.assertIn('too old', unpack_game.dolphin_problem(self.dolphin))

    def test_dolphin_problem_without_tool(self):
        with mock.patch.object(unpack_game, 'dolphin_tool', return_value=None):
            self.assertIn('no DolphinTool', unpack_game.dolphin_problem(self.dolphin))

    def test_dolphin_tool_finds_the_windows_name(self):
        self.put(os.path.join(self.dolphin, 'DolphinTool.exe'), b'')
        self.assertEqual(_REAL_DOLPHIN_TOOL(self.dolphin), os.path.join(self.dolphin, 'DolphinTool.exe'))
        self.assertIsNone(_REAL_DOLPHIN_TOOL(self.games))
        self.assertIsNone(_REAL_DOLPHIN_TOOL(''))

    def test_image_problem(self):
        self.assertIsNone(unpack_game.image_problem(self.stub, self.image))
        self.assertIn('does not exist', unpack_game.image_problem(self.stub, self.image + '.missing'))
        os.environ['STUB_GAME_ID'] = 'RMBP01'
        problem = unpack_game.image_problem(self.stub, self.image)
        self.assertIn('RMBP01', problem)
        self.assertIn('RMBE01', problem)
        os.environ['STUB_GAME_ID'] = 'NONE'            # DolphinTool prints {} for a file that is no disc
        self.assertIn('not a Wii or GameCube disc', unpack_game.image_problem(self.stub, self.image))

    def test_target_problem(self):
        self.assertIsNone(unpack_game.target_problem(self.target, self.root))
        os.makedirs(self.target)
        self.assertIsNone(unpack_game.target_problem(self.target, self.root))         # empty is fine
        self.put(os.path.join(self.target, 'x'), b'x')
        self.assertIn('not empty', unpack_game.target_problem(self.target, self.root))
        self.assertIn('does not exist', unpack_game.target_problem(os.path.join(self.base, 'a', 'b'), self.root))
        self.assertIn('no target', unpack_game.target_problem('', self.root))

    def test_space_problem(self):
        usage = mock.Mock(free=10)
        with mock.patch.object(unpack_game.shutil, 'disk_usage', return_value=usage):
            self.assertIn('not enough free space', unpack_game.target_problem(self.target, self.root))

    # ------------------------------------------------------------------ Dolphin.ini

    def write_ini(self, user_dir, text):
        self.put(os.path.join(user_dir, 'Config', 'Dolphin.ini'), text.encode('utf-8'))

    def test_game_folders_of_a_portable_dolphin(self):
        self.put(os.path.join(self.dolphin, 'portable.txt'), b'')
        self.write_ini(os.path.join(self.dolphin, 'User'),
                       f'[General]\nISOPath0 = {self.games}\nISOPath1 = \nISOPaths = 2\nRecursiveISOPaths = True\n')
        self.assertEqual(unpack_game.dolphin_game_folders(self.dolphin), [self.games])
        self.assertEqual(unpack_game.default_target(self.dolphin), self.target)
        self.assertTrue(unpack_game.in_game_folders(self.target, self.dolphin))
        self.assertFalse(unpack_game.in_game_folders(os.path.join(self.base, 'elsewhere'), self.dolphin))

    def test_game_list_needs_search_subfolders(self):
        self.put(os.path.join(self.dolphin, 'portable.txt'), b'')
        self.write_ini(os.path.join(self.dolphin, 'User'), f'[General]\nISOPath0 = {self.games}\nISOPaths = 1\n')
        self.assertFalse(unpack_game.in_game_folders(self.target, self.dolphin))
        self.assertIn('tick "Search Subfolders"', unpack_game.game_list_hint(self.target, self.dolphin))
        elsewhere = os.path.join(self.base, 'elsewhere', 'Game')
        self.assertIn(f'add "{os.path.dirname(elsewhere)}"', unpack_game.game_list_hint(elsewhere, self.dolphin))
        sys_dir = os.path.join(self.target, 'DATA', 'sys')            # the game's sys folder as a game folder
        self.write_ini(os.path.join(self.dolphin, 'User'), f'[General]\nISOPath0 = {sys_dir}\nISOPaths = 1\n')
        self.assertTrue(unpack_game.in_game_folders(self.target, self.dolphin))
        self.assertIsNone(unpack_game.game_list_hint(self.target, self.dolphin))

    def test_default_target_skips_used_folders(self):
        self.put(os.path.join(self.dolphin, 'portable.txt'), b'')
        self.write_ini(os.path.join(self.dolphin, 'User'), f'[General]\nISOPath0 = {self.games}\nISOPaths = 1\n')
        self.put(os.path.join(self.target, 'DATA', 'x'), b'x')
        self.assertEqual(unpack_game.default_target(self.dolphin), self.target + ' (2)')

    def test_no_game_folders(self):
        self.put(os.path.join(self.dolphin, 'portable.txt'), b'')
        self.write_ini(os.path.join(self.dolphin, 'User'), '[General]\nISOPaths = 0\n')
        self.assertEqual(unpack_game.dolphin_game_folders(self.dolphin), [])
        self.assertEqual(unpack_game.default_target(self.dolphin), '')

    def test_installed_dolphin_reads_appdata(self):
        appdata = os.path.join(self.base, 'AppData')
        self.write_ini(os.path.join(appdata, 'Dolphin Emulator'), f'[General]\nISOPaths = 1\nISOPath0 = {self.games}\n')
        with mock.patch.object(unpack_game, 'dolphin_user_dirs', return_value=[os.path.join(appdata, 'Dolphin Emulator')]):
            self.assertEqual(unpack_game.dolphin_game_folders(self.dolphin), [self.games])

    # ------------------------------------------------------------------ the unpack

    def test_unpack_fills_everything(self):
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.read(self.target, 'DATA', 'sys', 'main.dol'), b'DOL')
        self.assertIsNone(grid_commands.game_dir_problem(self.target))
        inp = os.path.join(self.root, '1_Input')
        self.assertEqual(self.read(inp, 'dt_na.dat'), b'DAT')
        self.assertEqual(self.read(inp, 'main.dol'), b'DOL')
        self.assertEqual(self.read(inp, 'fst.bin'), b'FST')
        self.assertEqual(self.read(inp, 'sound_NA', 'MY2.brsar'), b'BRSAR')
        self.assertEqual(self.read(inp, 'sound_NA', 'stream', 'a.brstm'), b'A')
        stored = grid_commands.read_game_dir(os.path.join(self.root, grid_commands.GAME_DIR_FILE_REL))
        self.assertEqual(stored, os.path.abspath(self.target))
        self.assertFalse(os.path.exists(self.target + unpack_game.TEMP_SUFFIX))

    def test_unpack_keeps_files_already_in_input(self):
        inp = os.path.join(self.root, '1_Input')
        self.put(os.path.join(inp, 'main.dol'), b'MINE')
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.read(inp, 'main.dol'), b'MINE')
        self.assertEqual(self.read(inp, 'dt_na.dat'), b'DAT')

    def test_unpack_into_an_empty_existing_folder(self):
        os.makedirs(self.target)
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.read(self.target, 'DATA', 'files', 'dt_na.dat'), b'DAT')

    def test_non_empty_target_is_refused_untouched(self):
        self.put(os.path.join(self.target, 'DATA', 'sys', 'main.dol'), b'PATCHED')
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.read(self.target, 'DATA', 'sys', 'main.dol'), b'PATCHED')
        self.assertFalse(unpack_game.input_ready(self.root))

    def test_wrong_game_is_refused(self):
        os.environ['STUB_GAME_ID'] = 'RSBE01'
        self.assertEqual(self.run_main(), 1)
        self.assertFalse(os.path.exists(self.target))

    def test_failed_extract_leaves_nothing(self):
        os.environ['STUB_FAIL'] = '1'
        self.assertEqual(self.run_main(), 1)
        self.assertFalse(os.path.exists(self.target))
        self.assertFalse(os.path.exists(self.target + unpack_game.TEMP_SUFFIX))
        self.assertFalse(unpack_game.input_ready(self.root))
        self.assertFalse(os.path.exists(os.path.join(self.root, grid_commands.GAME_DIR_FILE_REL)))

    def test_incomplete_extract_leaves_nothing(self):
        os.environ['STUB_NO_DOL'] = '1'
        self.assertFalse(unpack_game.unpack(self.stub, self.image, self.target, self.root, self.log))
        self.assertFalse(os.path.exists(self.target))
        self.assertTrue(any('main.dol' in text for severity, text in self.logged if severity == 'error'))

    def test_leftover_temp_folder_is_replaced(self):
        self.put(os.path.join(self.target + unpack_game.TEMP_SUFFIX, 'junk'), b'x')
        self.assertTrue(unpack_game.unpack(self.stub, self.image, self.target, self.root, self.log))
        self.assertFalse(os.path.exists(os.path.join(self.target, 'junk')))

    def test_progress_is_logged(self):
        self.assertTrue(unpack_game.unpack(self.stub, self.image, self.target, self.root, self.log))
        self.assertIn(('info', 'Unpacking: 100%'), self.logged)


if __name__ == '__main__':
    unittest.main()
