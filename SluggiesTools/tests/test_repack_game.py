"""repack_game.py: packing the unpacked game into a disc image (start.py --repack-game).

wit and DolphinTool are Python stubs here (``unpack_game._tool_cmd`` runs a ``.py`` tool with this Python): the wit
stub records its arguments and writes the image (or fails with ``STUB_FAIL``), printing \\r progress; the
DolphinTool stub's ``convert`` copies its input to its output.
"""

import json
import os
import sys
import tempfile
import textwrap
import unittest

_TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import repack_game  # noqa: E402

_WIT = textwrap.dedent('''
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ['STUB_LOG'], 'a') as f:
        f.write(json.dumps(['wit'] + args) + '\\n')
    sys.stdout.write(' 10% copied\\r 55% copied\\r100% copied\\n')
    if os.environ.get('STUB_FAIL'):
        print('!wit: ERROR: stub failure')
        sys.exit(1)
    open(args[2], 'wb').write(b'IMAGE:' + args[1].encode())
''')
_DOLPHIN = textwrap.dedent('''
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ['STUB_LOG'], 'a') as f:
        f.write(json.dumps(['dolphin'] + args) + '\\n')
    data = open(args[args.index('-i') + 1], 'rb').read()
    open(args[args.index('-o') + 1], 'wb').write(b'RVZ:' + data)
''')


class DefaultsTests(unittest.TestCase):
    def test_default_output(self):
        self.assertEqual(repack_game.default_output(r'D:\Games\MSS.iso'), r'D:\Games\MSS_Modded.iso')
        self.assertEqual(repack_game.default_output('/g/Sluggers.rvz'), '/g/Sluggers_Modded.rvz')
        self.assertEqual(repack_game.default_output('/g/Sluggers.bin'), '/g/Sluggers_Modded.iso')
        self.assertEqual(repack_game.default_output(''), '')

    def test_output_problem(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(repack_game.output_problem(os.path.join(folder, 'a.wbfs')))
            self.assertIn('unknown image type', repack_game.output_problem(os.path.join(folder, 'a.zip')))
            self.assertIn('does not exist', repack_game.output_problem(os.path.join(folder, 'no', 'a.iso')))
            existing = os.path.join(folder, 'old.iso')
            open(existing, 'wb').close()
            self.assertIsNone(repack_game.output_problem(existing))     # replaced, allowed
        self.assertTrue(repack_game.needs_dolphin('x.RVZ'))
        self.assertFalse(repack_game.needs_dolphin('x.iso'))

    def test_pack_source(self):
        with tempfile.TemporaryDirectory() as game:
            self.assertEqual(repack_game.pack_source(game), os.path.join(game, 'DATA'))
            os.makedirs(os.path.join(game, 'disc'))
            open(os.path.join(game, 'disc', 'header.bin'), 'wb').close()
            self.assertEqual(repack_game.pack_source(game), game)


class RepackTests(unittest.TestCase):
    def setUp(self):
        self.base = self.enterContext(tempfile.TemporaryDirectory())
        self.game = os.path.join(self.base, 'game')
        for sub in ('files', 'sys'):
            os.makedirs(os.path.join(self.game, 'DATA', sub))
        self.wit = os.path.join(self.base, 'wit.py')
        self.dolphin = os.path.join(self.base, 'dolphin.py')
        for path, text in ((self.wit, _WIT), (self.dolphin, _DOLPHIN)):
            with open(path, 'w') as f:
                f.write(text)
        self.log_file = os.path.join(self.base, 'calls.log')
        os.environ['STUB_LOG'] = self.log_file
        self.addCleanup(os.environ.pop, 'STUB_LOG', None)
        self.lines = []

    def log(self, severity, text):
        self.lines.append((severity, text))

    def calls(self):
        with open(self.log_file) as f:
            return [json.loads(line) for line in f]

    def test_iso_written_by_wit(self):
        out = os.path.join(self.base, 'MSS_Modded.iso')
        self.assertTrue(repack_game.repack(self.game, out, self.wit, log=self.log))
        call = self.calls()[0]
        self.assertEqual(call[1:3], ['copy', os.path.join(self.game, 'DATA')])
        self.assertIn('--iso', call)
        self.assertTrue(call[3].endswith('.sluggiestmp.iso'))
        with open(out, 'rb') as f:
            self.assertTrue(f.read().startswith(b'IMAGE:'))
        self.assertEqual(sorted(os.listdir(self.base)), sorted(['MSS_Modded.iso', 'game', 'wit.py', 'dolphin.py',
                                                                'calls.log']))
        self.assertIn(('info', 'wit: 55%'), self.lines)               # \r progress, logged per tenth

    def test_replaces_existing_only_when_complete(self):
        out = os.path.join(self.base, 'MSS.wbfs')
        with open(out, 'wb') as f:
            f.write(b'ORIGINAL')
        os.environ['STUB_FAIL'] = '1'
        try:
            self.assertFalse(repack_game.repack(self.game, out, self.wit, log=self.log))
        finally:
            del os.environ['STUB_FAIL']
        with open(out, 'rb') as f:
            self.assertEqual(f.read(), b'ORIGINAL')
        self.assertTrue(repack_game.repack(self.game, out, self.wit, log=self.log))
        self.assertIn('--wbfs', self.calls()[-1])
        with open(out, 'rb') as f:
            self.assertTrue(f.read().startswith(b'IMAGE:'))

    def test_rvz_converted_by_dolphin(self):
        out = os.path.join(self.base, 'MSS_Modded.rvz')
        self.assertTrue(repack_game.repack(self.game, out, self.wit, dolphin_tool=self.dolphin, log=self.log))
        wit_call, dolphin_call = self.calls()
        self.assertIn('--iso', wit_call)
        self.assertEqual(dolphin_call[1], 'convert')
        self.assertEqual(dolphin_call[dolphin_call.index('-f') + 1], 'rvz')
        with open(out, 'rb') as f:
            self.assertTrue(f.read().startswith(b'RVZ:IMAGE:'))
        self.assertFalse([n for n in os.listdir(self.base) if repack_game.TEMP_TAG in n])


if __name__ == '__main__':
    unittest.main()
