"""Gecko codes of the Stat Editor tab (``StatEditor/gecko.py``).

Synthetic DOLs as in ``test_stat_editor_carry`` (``vanilla()``: row i of every
per-ID table holds the byte i). ``Game`` writes an output and an input DOL into
a temporary folder and takes the tab's snapshot of them; ``run_code`` is a
small Gecko interpreter of its own (not ``gecko.parse``).
"""

import os
import struct
import tempfile
import unittest

from SluggiesTools.Dol import dolfile
from SluggiesTools.Gameplay.view import load_image
from SluggiesTools.Roster import ids
from SluggiesTools.StatEditor import apply, fields, gecko, view
from SluggiesTools.tests.test_stat_editor_carry import EXPANDED, copy, vanilla
from SluggiesTools.tests.test_roster_voice_stats_reassign import build as build_roster

SPEED = fields.character_field('stats', 'speed')                       # u16, stats row
BATTING = fields.character_field('stats', 'batting arm')               # u8, stats row
WEIGHT = fields.character_field('stats', 'weight')
STAMINA = fields.character_field('stats', 'stamina')                   # u16, own table
PITCH_TYPE = fields.character_field('stats', 'star pitch type')        # u8, one byte per character
GAMEPLAY = fields.character_field('size', 'Gameplay')                  # f32
CHARGE = fields.character_field('pitching', 'charge')
SINGLE = fields.global_field('team_stars', 'Fireballs', 'single')      # s16
FIELDING_SPEED = fields.global_field('speed', '3', 'Fielding')         # f32
HEIGHT = fields.global_field('traj_heights', '2', '7')                 # u8
LEAD = fields.global_field('star_handicap', '1', '0')
PARAM = fields.global_field('handicap_params', '1', '2')               # u8 in code
BOOST = fields.global_field('star_boost', 'curve', 'amount')


class Game:
    """An output and an input ``main.dol`` in a temporary folder."""

    def __init__(self, test: unittest.TestCase, out: dolfile.DolImage | None = None,
                 inp: dolfile.DolImage | None = None):
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.out = os.path.join(self.folder, 'out.dol')
        self.inp = os.path.join(self.folder, 'in.dol')
        with open(self.inp, 'wb') as f:
            f.write((inp or vanilla()).to_bytes())
        with open(self.out, 'wb') as f:
            f.write((out or inp or vanilla()).to_bytes())

    def snap(self, items=()) -> view.Snapshot:
        return view.snapshot(self.out, self.inp, list(items))

    @property
    def vanilla(self) -> dolfile.DolImage:
        return load_image(self.inp)


def run_code(image: dolfile.DolImage, code: str) -> dolfile.DolImage:
    """``image`` after the Gecko code ``code`` (types 00, 02, 04 and 06)."""
    out = copy(image)
    lines = [line.split() for line in code.splitlines() if line.strip()]
    i = 0
    while i < len(lines):
        head, value = int(lines[i][0], 16), lines[i][1]
        kind, address = head >> 24, 0x80000000 + (head & 0x01FFFFFF)
        i += 1
        if kind == 0x00:
            out.write(address, bytes([int(value[6:], 16)]) * (int(value[:4], 16) + 1))
        elif kind == 0x02:
            out.write(address, bytes.fromhex(value[4:]) * (int(value[:4], 16) + 1))
        elif kind == 0x04:
            out.write(address, bytes.fromhex(value))
        elif kind == 0x06:
            size = int(value, 16)
            rows = -(-size // 8)
            data = b''.join(bytes.fromhex(a + b) for a, b in lines[i:i + rows])
            i += rows
            out.write(address, data[:size])
        else:
            raise AssertionError(f'unexpected code type {kind:02X}')
    return out


def some_edits(snap: view.Snapshot) -> view.Drafts:
    drafts = view.Drafts()
    for cid, f, value in ((5, SPEED, 0x1234), (5, BATTING, 1), (5, WEIGHT, 4), (6, STAMINA, 300),
                          (0x64, GAMEPLAY, 1.25), (9, CHARGE, 2.5), (4, PITCH_TYPE, 3), (6, PITCH_TYPE, 1)):
        view.set_value(snap, drafts, cid, f, value)
    view.set_chem(snap, drafts, 1, 2, 2)
    view.set_chem(snap, drafts, 3, 3, 0)                      # a character's chemistry with itself
    view.set_chem(snap, drafts, 0x10, 0x20, 0, both=True)
    for g, value in ((SINGLE, -30), (FIELDING_SPEED, 1.5), (HEIGHT, 77), (LEAD, 2.0), (PARAM, 9)):
        view.set_global(snap, drafts, g, value)
    for column in range(9):                                   # a long run: a 06 write of several lines
        view.set_global(snap, drafts, fields.global_field('traj_heights', '5', str(column)), 90 + column)
    return drafts


def written(image: dolfile.DolImage, snap: view.Snapshot, drafts: view.Drafts) -> dolfile.DolImage:
    """``image`` with the drafts written by the stat values item (``apply``)."""
    out = copy(image)
    prepared = apply.prepare(out, [apply.Stats('drafts', view.document(snap, drafts))])
    apply.write(out, prepared)
    return out


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.game = Game(self)
        self.snap = self.game.snap()

    def test_an_unedited_game_gives_no_code(self):
        self.assertEqual(gecko.generate(self.snap, view.Drafts(), self.game.vanilla), '')

    def test_the_code_writes_what_patch_game_writes(self):
        drafts = some_edits(self.snap)
        code = gecko.generate(self.snap, drafts, self.game.vanilla)
        expected = written(vanilla(), self.snap, drafts)
        self.assertNotEqual(expected.to_bytes(), vanilla().to_bytes())
        self.assertEqual(run_code(vanilla(), code).to_bytes(), expected.to_bytes())
        for line in code.splitlines():
            self.assertRegex(line, r'^[0-9A-F]{8} [0-9A-F]{8}$')
        kinds = {line[:2] for line in code.splitlines()}
        self.assertTrue({'00', '02', '04', '06'} <= kinds, kinds)

    def test_values_the_game_or_a_pending_item_holds_are_in_the_code_too(self):
        drafts = some_edits(self.snap)
        expected = written(vanilla(), self.snap, drafts)
        patched = Game(self, out=expected)                                  # the values are in the game
        code = gecko.generate(patched.snap(), view.Drafts(), patched.vanilla)
        self.assertEqual(run_code(vanilla(), code).to_bytes(), expected.to_bytes())
        path = view.write_item(self.game.folder, view.document(self.snap, drafts))
        pending = self.game.snap([apply.STATS_PREFIX + path])               # the values are pending
        self.assertIsNone(pending.error)
        self.assertEqual(gecko.generate(pending, view.Drafts(), self.game.vanilla), code)

    def test_star_boosts_are_never_in_the_code(self):
        edited = vanilla()
        edited.write(BOOST.address, BOOST.pack(2.5))
        game = Game(self, out=edited)
        self.assertEqual(gecko.generate(game.snap(), view.Drafts(), game.vanilla), '')

    def test_members_limit_the_characters(self):
        drafts = view.Drafts()
        view.set_value(self.snap, drafts, 5, SPEED, 500)
        view.set_value(self.snap, drafts, 7, SPEED, 600)
        view.set_chem(self.snap, drafts, 7, 5, 2)
        view.set_global(self.snap, drafts, SINGLE, 12)
        out = run_code(vanilla(), gecko.generate(self.snap, drafts, self.game.vanilla, members=[5]))
        only = view.Drafts()
        view.set_value(self.snap, only, 5, SPEED, 500)
        view.set_global(self.snap, only, SINGLE, 12)                        # the global tables always
        self.assertEqual(out.to_bytes(), written(vanilla(), self.snap, only).to_bytes())

    def test_bytes_between_two_runs_are_the_shown_or_the_original_ones(self):
        drafts = view.Drafts()
        for cid, value in ((4, 3), (5, 2), (6, 1)):                         # one byte per character, side by side
            view.set_value(self.snap, drafts, cid, PITCH_TYPE, value)
        at = gecko.vanilla_address(5, PITCH_TYPE)
        runs = gecko.changed_runs(self.snap, drafts, self.game.vanilla, members=[4, 6])
        self.assertEqual(runs, [(at - 1, bytes([3, 2, 1]))])                # 5's shown value fills the gap
        runs = gecko.changed_runs(self.snap, drafts, self.game.vanilla, members=[4, 6], rest_vanilla=True)
        self.assertEqual(runs, [(at - 1, bytes([3, 5, 1]))])                # 1_Input's byte for 5 (row i holds i)
        code = gecko.generate(self.snap, drafts, self.game.vanilla, members=[4, 6], rest_vanilla=True)
        self.assertEqual(run_code(vanilla(), code).read(at - 1, 3), bytes([3, 5, 1]))

    def test_far_apart_bytes_are_separate_writes(self):
        drafts = view.Drafts()
        view.set_global(self.snap, drafts, fields.global_field('traj_heights', '0', '0'), 91)
        view.set_global(self.snap, drafts, fields.global_field('traj_heights', '0', '5'), 92)
        runs = gecko.changed_runs(self.snap, drafts, self.game.vanilla)
        self.assertEqual([len(data) for _at, data in runs], [1, 1])
        for i, row in enumerate(fields.HANDICAP_PARAMS):                     # immediates in code: never joined
            for j, _address in enumerate(row):
                g = fields.global_field('handicap_params', str(i), str(j))
                view.set_global(self.snap, drafts, g, (self.snap.pending.globals[g] + 1) % 256)
        code = gecko.generate(self.snap, drafts, self.game.vanilla)
        self.assertEqual(sum(1 for line in code.splitlines() if line.startswith('00180')), 6)

    def test_pack(self):
        self.assertEqual(gecko.pack([(0x806CE9A7, b'\x07')]), ['006CE9A7 00000007'])
        self.assertEqual(gecko.pack([(0x80626E88, b'\x12\x34')]), ['02626E88 00001234'])
        self.assertEqual(gecko.pack([(0x80626E88, b'\x01\x02\x03\x04')]), ['04626E88 01020304'])
        self.assertEqual(gecko.pack([(0x80626E89, b'\x12\x34')]), ['06626E89 00000002', '12340000 00000000'])
        self.assertEqual(gecko.pack([(0x80626E88, bytes(range(1, 10)))]),
                         ['06626E88 00000009', '01020304 05060708', '09000000 00000000'])

    def test_refusals(self):
        moved = Game(self, out=build_roster(EXPANDED)[0])
        snap = moved.snap()
        self.assertTrue(snap.moved)
        with self.assertRaisesRegex(gecko.GeckoError, 'new character IDs'):
            gecko.generate(snap, view.Drafts(), moved.vanilla)
        snap.characters = [c for c in snap.characters if c.kind != 'new']
        with self.assertRaisesRegex(gecko.GeckoError, 'moved the stat tables'):
            gecko.generate(snap, view.Drafts(), moved.vanilla)
        with self.assertRaisesRegex(gecko.GeckoError, '1_Input'):
            gecko.generate(self.snap, view.Drafts(), None)
        with self.assertRaisesRegex(gecko.GeckoError, 'no stat values'):
            gecko.generate(view.Snapshot(), view.Drafts(), self.game.vanilla)
        self.assertIsNone(gecko.refusal(self.snap))
        with self.assertRaises(gecko.GeckoError):
            gecko.vanilla_address(ids.FIRST_NEW, SPEED)
        with self.assertRaises(gecko.GeckoError):
            gecko.vanilla_chem_address(0, ids.FIRST_NEW)

    def test_line_count(self):
        self.assertEqual(gecko.line_count(''), 0)
        self.assertEqual(gecko.line_count('00000000 00000000\n\n00000000 00000000\n'), 2)
        self.assertFalse(gecko.too_big('\n'.join(['00000000 00000000'] * gecko.TOO_BIG)))
        self.assertTrue(gecko.too_big('\n'.join(['00000000 00000000'] * (gecko.TOO_BIG + 1))))


class ParseTests(unittest.TestCase):
    def test_code_types(self):
        self.assertEqual(gecko.parse('006CE9A7 00020007'), {0x806CE9A7 + i: 7 for i in range(3)})
        self.assertEqual(gecko.parse('02626E88 00011234'),
                         {0x80626E88: 0x12, 0x80626E89: 0x34, 0x80626E8A: 0x12, 0x80626E8B: 0x34})
        self.assertEqual(gecko.parse('04626E88 01020304'), {0x80626E88 + i: i + 1 for i in range(4)})
        self.assertEqual(gecko.parse('06626E88 00000009\n01020304 05060708\n09FFFFFF FFFFFFFF'),
                         {0x80626E88 + i: i + 1 for i in range(9)})

    def test_serial_writes(self):
        self.assertEqual(gecko.parse('08626E88 00000010\n00020003 00000002'),
                         {0x80626E88: 0x10, 0x80626E8B: 0x12, 0x80626E8E: 0x14})
        self.assertEqual(gecko.parse('08626E88 000001FF\n10010004 00000001'),
                         {0x80626E88: 0x01, 0x80626E89: 0xFF, 0x80626E8C: 0x02, 0x80626E8D: 0x00})
        self.assertEqual(gecko.parse('08626E88 01020304\n20000000 00000000'),
                         {0x80626E88 + i: i + 1 for i in range(4)})

    def test_names_comments_and_blank_lines_are_skipped(self):
        self.assertEqual(gecko.parse('$Stats\n*made by hand\n\n  006CE9A7 00000007  \n'), {0x806CE9A7: 7})

    def test_a_later_write_wins(self):
        self.assertEqual(gecko.parse('006CE9A7 00000007\n006CE9A7 00000009'), {0x806CE9A7: 9})

    def test_refusals(self):
        for text in ('006CE9A7', '006CE9A7 0000000G', '006CE9A700000007', 'hello world'):
            with self.subTest(text=text), self.assertRaisesRegex(gecko.GeckoError, 'xxxxxxxx xxxxxxxx'):
                gecko.parse(text)
        for text in ('C26CE9A7 00000001', '206CE9A7 00000001', 'E0000000 80008000'):
            with self.subTest(text=text), self.assertRaisesRegex(gecko.GeckoError, '00,02,04,06 or 08'):
                gecko.parse(text)
        for text in ('06626E88 00000009\n01020304 05060708', '08626E88 00000010'):
            with self.subTest(text=text), self.assertRaisesRegex(gecko.GeckoError, 'lines are missing'):
                gecko.parse(text)


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.game = Game(self)
        self.snap = self.game.snap()

    def test_round_trip(self):
        drafts = some_edits(self.snap)
        code = gecko.generate(self.snap, drafts, self.game.vanilla)
        loaded = view.Drafts()
        lines = gecko.load(code, self.snap, loaded)
        self.assertEqual(lines[-1], gecko.LOADED)
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(loaded.chem, drafts.chem)
        self.assertEqual(loaded.chars.keys(), drafts.chars.keys())
        self.assertEqual(loaded.globals.keys(), drafts.globals.keys())
        for key, value in drafts.chars.items():
            self.assertTrue(view.same(key[1], loaded.chars[key], value), key)
        for g, value in drafts.globals.items():
            self.assertTrue(view.same(g, loaded.globals[g], value), g)
        self.assertEqual(gecko.generate(self.snap, loaded, self.game.vanilla), code)

    def test_a_part_of_a_value_lands_on_the_shown_value(self):
        drafts = view.Drafts()
        view.set_value(self.snap, drafts, 5, SPEED, 0x1234)
        at = gecko.vanilla_address(5, SPEED)
        gecko.load(gecko.pack([(at + 1, b'\x99')])[0], self.snap, drafts)       # the low byte only
        self.assertEqual(drafts.chars[(5, SPEED)], 0x1299)

    def test_what_is_not_taken_is_counted(self):
        drafts = view.Drafts()
        nan = struct.pack('>f', float('nan'))
        code = '\n'.join(gecko.pack([
            (BOOST.address, BOOST.pack(2.5)),                                   # 4 star boost bytes
            (0x80003100, b'\x01\x02'),                                          # 2 bytes of no stat table
            (gecko.vanilla_chem_address(1, 2), b'\x07'),                        # no chemistry value
            (gecko.vanilla_address(5, GAMEPLAY), nan),                          # no number
            (gecko.vanilla_address(5, BATTING), b'\x01')]))
        lines = gecko.load(code, self.snap, drafts)
        self.assertEqual(drafts.chars, {(5, BATTING): 1})
        self.assertFalse(drafts.chem or drafts.globals)
        self.assertEqual(lines[0], '1 value read from the gecko code')
        self.assertIn('4 star boost bytes skipped: the star boosts are edited in the Gameplay tab', lines)
        self.assertIn('2 bytes outside the stat tables ignored', lines)
        self.assertIn('2 values do not fit their fields and were skipped', lines)
        self.assertEqual(lines[-1], gecko.LOADED)

    def test_a_bad_code_sets_nothing(self):
        drafts = view.Drafts()
        code = gecko.pack([(gecko.vanilla_address(5, BATTING), b'\x01')])[0] + '\nC2000000 00000001'
        with self.assertRaises(gecko.GeckoError):
            gecko.load(code, self.snap, drafts)
        self.assertEqual(len(drafts), 0)

    def test_a_code_loads_onto_a_roster_with_moved_tables(self):
        moved = Game(self, out=build_roster(EXPANDED)[0])
        snap = moved.snap()
        drafts = view.Drafts()
        code = '\n'.join(gecko.pack([(gecko.vanilla_address(7, SPEED), SPEED.pack(321)),
                                     (gecko.vanilla_chem_address(7, 8), b'\x02')]))
        lines = gecko.load(code, snap, drafts)
        self.assertEqual(drafts.chars, {(7, SPEED): 321})                   # the stock ID, wherever its row is now
        self.assertEqual(drafts.chem, {(7, 8): 2})
        self.assertEqual(lines, ['2 values read from the gecko code', gecko.LOADED])
        out = written(load_image(moved.out), snap, drafts)
        from SluggiesTools.tests.test_stat_editor_carry import Editor
        self.assertEqual(Editor(out).get(7, SPEED), 321)


if __name__ == '__main__':
    unittest.main()
