"""The Stat Editor tab's files (``StatEditor/files.py``): stat sets, the Sluggers Stat Editor's saves, patch notes.

Synthetic DOLs as in ``test_stat_editor_gecko`` (``Game``). The editor's save
format prints numbers as decimals, so its tests run on ``plain_game``: the
synthetic DOL with plain numbers in every float field, chemistry 0-2 and star
boost rows the editor could have written. ``save_text`` mirrors the editor's
``saveChanges`` (editor.py v4.4) from a snapshot's shown values.
"""

import json
import os
import unittest

from SluggiesTools.Dol import dolfile
from SluggiesTools.Roster import ids
from SluggiesTools.StatEditor import apply, fields, files, gecko, view
from SluggiesTools.tests.test_stat_editor_carry import EXPANDED, vanilla
from SluggiesTools.tests.test_stat_editor_gecko import (
    BATTING, CHARGE, FIELDING_SPEED, GAMEPLAY, Game, HEIGHT, LEAD, PARAM, SINGLE, SPEED, some_edits,
)
from SluggiesTools.tests.test_roster_voice_stats_reassign import build as build_roster

STOCK = ids.STOCK_IDS
BOOST_ROWS = fields.keys(fields.STAR_BOOST_STATS_LIST)
BOOST_COLUMNS = fields.keys(fields.STAR_BOOST_LIST)


def plain_image() -> dolfile.DolImage:
    image = vanilla()
    for cid in range(STOCK):
        for f in fields.CHARACTER_FIELDS:
            if f.kind == 'f32':
                image.write(gecko.vanilla_address(cid, f), f.pack(1 + 0.25 * ((cid + f.index) % 8)))
        for other in range(STOCK):
            image.write(gecko.vanilla_chem_address(cid, other), bytes([(cid + other) % 3]))
    for g in fields.GLOBAL_FIELDS:
        if g.table == 'speed':
            image.write(g.address, g.pack(0.5 * int(g.row)))
        elif g.table == 'star_handicap':
            image.write(g.address, g.pack((1, 3, -1, -3)[int(g.row)] if g.column == '0' else 0.5))
        elif g.table == 'star_boost':
            image.write(g.address, g.pack({'add/mult': 1, 'amount': 1.5, 'min': 0, 'max': 9}[g.column]))
    return image


def text_of(value) -> str:
    return str(fields.short(value))


def save_text(snap: view.Snapshot, drafts: view.Drafts | None = None, traj: view.TrajGroups | None = None,
              boosts=None, v3: bool = False) -> str:
    """A save file as the editor writes it, for the values ``snap`` shows. ``boosts``: the star boost rows."""
    drafts = drafts or view.Drafts()
    traj = traj or view.TrajGroups()
    rows = []
    for cid in range(STOCK):
        rows.append([view.shown_chem(snap, drafts, cid, other) for other in range(STOCK)])
    for cid in range(STOCK):
        rows.append([view.shown(snap, drafts, cid, f) for f in view.fields_of('stats')])
    for row in fields.numbered(fields.TRAJ_ROWS):
        rows.append([view.shown_global(snap, drafts, g) for g in view.table_fields('traj_heights', row)])
    rows.append(list(traj.names))
    rows.append([int(u) for u in traj.used])
    if not v3:
        for cid in range(STOCK):
            rows.append([view.shown(snap, drafts, cid, f) for f in view.fields_of('size')])
        for cid in range(STOCK):
            rows.append([view.shown(snap, drafts, cid, f) for f in view.fields_of('pitching')])
        for table in ('speed', 'team_stars'):
            for row in fields.GLOBALS_BY_KEY[table].rows:
                rows.append([view.shown_global(snap, drafts, g) for g in view.table_fields(table, row)])
        rows += boosts if boosts is not None else [[1, 1.5, 0, 9]] * len(BOOST_ROWS)
        for table in ('star_handicap', 'handicap_params'):
            for row in fields.GLOBALS_BY_KEY[table].rows:
                rows.append([view.shown_global(snap, drafts, g) for g in view.table_fields(table, row)])
    return ''.join(','.join(text_of(v) if not isinstance(v, str) else v for v in row) + '\n' for row in rows)


def same_drafts(test: unittest.TestCase, found: view.Drafts, expected: view.Drafts) -> None:
    test.assertEqual(found.chem, expected.chem)
    test.assertEqual(found.chars.keys(), expected.chars.keys())
    test.assertEqual(found.globals.keys(), expected.globals.keys())
    for key, value in expected.chars.items():
        test.assertTrue(view.same(key[1], found.chars[key], value), key)
    for g, value in expected.globals.items():
        test.assertTrue(view.same(g, found.globals[g], value), g)


class StatSetTests(unittest.TestCase):
    def setUp(self):
        self.game = Game(self)
        self.snap = self.game.snap()
        self.path = os.path.join(self.game.folder, 'set' + files.EXTENSION)

    def raw(self, **doc) -> str:
        base = {'format': files.FORMAT, 'version': files.VERSION}
        base.update(doc)
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump(base, f)
        return self.path

    def test_round_trip(self):
        drafts = some_edits(self.snap)
        traj = view.TrajGroups()
        self.assertIsNone(traj.rename(3, 'Moon shot'))
        traj.used[3] = True
        count = files.save_set(self.path, self.snap, drafts, traj)
        self.assertEqual(count, len(drafts))
        with open(self.path, encoding='utf-8') as f:
            doc = json.load(f)
        self.assertEqual((doc['format'], doc['version']), ('sluggies-stat-set', 1))
        self.assertEqual(doc['characters']['0x05']['stats'], {'batting arm': 1, 'weight': 4, 'speed': 0x1234})
        self.assertEqual(doc['characters']['0x01']['chemistry'], {'0x02': 2})
        self.assertEqual(doc['characters']['0x03']['chemistry'], {'0x03': 0})
        self.assertEqual(doc['globals']['speed'], {'3': {'Fielding': 1.5}})
        self.assertEqual(set(doc['names']), set(doc['characters']))
        self.assertEqual(doc['names']['0x05'], self.snap.name(5))
        self.assertNotIn('star_boost', doc['globals'])
        loaded = view.Drafts()
        lines, found = files.load_set(self.path, self.snap, loaded)
        same_drafts(self, loaded, drafts)
        self.assertEqual(lines, [f'{count} values loaded from set.slgstats', files.SET_LOADED])
        self.assertEqual((found.names[3], found.used), ('Moon shot', [True, True, True, True, False, False]))

    def test_pending_values_are_saved_and_drafts_win(self):
        item = view.write_item(self.game.folder, view.document(self.snap, some_edits(self.snap)))
        pending = self.game.snap([apply.STATS_PREFIX + item])
        drafts = view.Drafts()
        view.set_value(pending, drafts, 5, SPEED, 99)
        files.save_set(self.path, pending, drafts)
        with open(self.path, encoding='utf-8') as f:
            doc = json.load(f)
        self.assertEqual(doc['characters']['0x05']['stats'], {'batting arm': 1, 'weight': 4, 'speed': 99})
        self.assertEqual(doc['trajectories'], view.TrajGroups().to_json())

    def test_everything(self):
        snap = Game(self, inp=plain_image()).snap()                         # chemistry 0-2 everywhere
        count = files.save_set(self.path, snap, view.Drafts(), everything=True)
        people = len(snap.ids)
        self.assertEqual(count, people * len(fields.CHARACTER_FIELDS) + people * people + len(view.SHOWN_GLOBALS))
        drafts = view.Drafts()
        lines, _traj = files.load_set(self.path, snap, drafts)
        self.assertEqual(len(drafts), 0)                                    # the game holds them all
        self.assertEqual(lines[0], f'{count} values loaded from set.slgstats')

    def test_an_unedited_game_saves_no_value(self):
        self.assertEqual(files.save_set(self.path, self.snap, view.Drafts()), 0)
        lines, _traj = files.load_set(self.path, self.snap, view.Drafts())
        self.assertEqual(lines[0], '0 values loaded from set.slgstats')

    def test_characters_the_roster_lacks_are_reported_by_name(self):
        big = Game(self, out=build_roster(EXPANDED)[0])
        snap = big.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x66, SPEED, 70)
        view.set_value(snap, drafts, 0x66, BATTING, 1)
        view.set_value(snap, drafts, 2, SPEED, 71)
        view.set_chem(snap, drafts, 3, 0x66, 2)                             # one byte: both directions
        view.set_chem(snap, drafts, 3, 4, 2)
        files.save_set(self.path, snap, drafts)
        loaded = view.Drafts()
        lines, _traj = files.load_set(self.path, self.snap, loaded)        # the stock game: no 0x66
        self.assertEqual(loaded.chars, {(2, SPEED): 71})
        self.assertEqual(loaded.chem, {(3, 4): 2})
        self.assertEqual(lines, ['2 values loaded from set.slgstats',
                                 f'{snap.name(0x66)} (0x66) is not in this roster: 4 values skipped',
                                 files.SET_LOADED])
        again = view.Drafts()
        lines, _traj = files.load_set(self.path, snap, again)              # the roster it was made on
        same_drafts(self, again, drafts)
        self.assertIn(view.ONE_BYTE_NOTE, lines)

    def test_star_boosts_in_a_file_are_skipped(self):
        path = self.raw(globals={'star_boost': {'curve': {'amount': 2.5}}, 'speed': {'3': {'Fielding': 1.5}}})
        drafts = view.Drafts()
        lines, traj = files.load_set(path, self.snap, drafts)
        self.assertEqual(list(drafts.globals), [FIELDING_SPEED])
        self.assertEqual(lines, ['1 value loaded from set.slgstats', files.BOOSTS_SKIPPED, files.SET_LOADED])
        self.assertIsNone(traj)

    def test_refusals_set_nothing(self):
        good = {'0x05': {'stats': {'speed': 70}}}
        for doc, message in (
                ({'format': 'sluggies-chemistry'}, 'not a stat set file'),
                ({'version': 2}, 'format version 2'),
                ({'characters': []}, 'not an object'),
                ({'characters': {'5': {}}}, 'not a character ID'),
                ({'characters': dict(good, **{'0x06': {'looks': {}}})}, 'unknown group'),
                ({'characters': dict(good, **{'0x06': {'stats': {'luck': 1}}})}, 'unknown field'),
                ({'characters': dict(good, **{'0x06': {'stats': {'speed': 70000}}})}, 'outside'),
                ({'characters': dict(good, **{'0x06': {'stats': {'speed': 1.5}}})}, 'not a whole number'),
                ({'characters': dict(good, **{'0x06': {'chemistry': {'0x07': 3}}})}, 'not one of'),
                ({'characters': good, 'globals': {'weather': {}}}, 'unknown global table'),
                ({'characters': good, 'globals': {'speed': {'99': {'Fielding': 1}}}}, 'unknown global field'),
                ({'characters': good, 'globals': {'speed': {'3': {'Fielding': 'fast'}}}}, 'not a finite number')):
            drafts = view.Drafts()
            with self.subTest(message=message), self.assertRaisesRegex(files.StatFileError, message):
                files.load_set(self.raw(**doc), self.snap, drafts)
            self.assertEqual(len(drafts), 0, message)
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write('not json')
        with self.assertRaisesRegex(files.StatFileError, 'could not read'):
            files.load_set(self.path, self.snap, view.Drafts())
        with self.assertRaisesRegex(files.StatFileError, 'could not read'):
            files.load_set(os.path.join(self.game.folder, 'missing.slgstats'), self.snap, view.Drafts())

    def test_save_path(self):
        self.assertEqual(files.save_path('folder/my set'), 'folder/my set.slgstats')
        self.assertEqual(files.save_path('folder/my set.json'), 'folder/my set.json')


class EditorSaveTests(unittest.TestCase):
    def setUp(self):
        self.game = Game(self, inp=plain_image())
        self.snap = self.game.snap()
        self.path = os.path.join(self.game.folder, 'save.txt')

    def write(self, text: str) -> str:
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(text)
        return self.path

    def edits(self) -> view.Drafts:
        drafts = view.Drafts()
        for cid, f, value in ((5, SPEED, 150), (5, BATTING, 1), (0x64, GAMEPLAY, 1.3), (9, CHARGE, 9.75)):
            view.set_value(self.snap, drafts, cid, f, value)
        view.set_chem(self.snap, drafts, 1, 2, (self.snap.pending.chem[(1, 2)] + 1) % 3)
        view.set_chem(self.snap, drafts, 3, 3, (self.snap.pending.chem[(3, 3)] + 1) % 3)
        for g, value in ((SINGLE, -30), (FIELDING_SPEED, 7.25), (HEIGHT, 77), (LEAD, 2.5), (PARAM, 9)):
            view.set_global(self.snap, drafts, g, value)
        return drafts

    def test_a_save_of_the_original_game_changes_nothing(self):
        drafts = view.Drafts()
        lines, traj = files.load_editor_save(self.write(save_text(self.snap)), self.snap, drafts, self.game.vanilla)
        self.assertEqual(len(drafts), 0)
        self.assertRegex(lines[0], r'^0 values taken from save.txt; \d+ values left alone')
        self.assertEqual(lines[-1], files.SAVE_LOADED)
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(traj.to_json(), view.TrajGroups().to_json())

    def test_only_the_changed_values_are_taken(self):
        drafts = self.edits()
        traj = view.TrajGroups()
        traj.rename(4, 'Line drive')
        traj.used[4] = True
        text = save_text(self.snap, drafts, traj)
        loaded = view.Drafts()
        lines, found = files.load_editor_save(self.write(text), self.snap, loaded, self.game.vanilla)
        same_drafts(self, loaded, drafts)
        self.assertRegex(lines[0], rf'^{len(drafts)} values taken from save.txt; ')
        self.assertEqual(lines[-1], files.SAVE_LOADED)
        self.assertEqual((found.names[4], found.used[4], found.used[5]), ('Line drive', True, False))

    def test_a_save_does_not_undo_what_the_game_holds(self):
        edited = plain_image()
        edited.write(gecko.vanilla_address(7, SPEED), SPEED.pack(444))      # an edit already in the game
        game = Game(self, out=edited, inp=plain_image())
        snap = game.snap()
        drafts = view.Drafts()
        files.load_editor_save(self.write(save_text(self.snap)), snap, drafts, game.vanilla)
        self.assertEqual(len(drafts), 0)                                    # the save's 7 is the original value
        self.assertEqual(view.shown(snap, drafts, 7, SPEED), 444)
        files.load_editor_save(self.write(save_text(self.snap, self.edits())), snap, drafts, game.vanilla)
        self.assertEqual(view.shown(snap, drafts, 5, SPEED), 150)
        self.assertEqual(view.shown(snap, drafts, 7, SPEED), 444)

    def test_star_boost_rows_are_skipped_with_a_line(self):
        boosts = [[1, 1.5, 0, 9]] * (len(BOOST_ROWS) - 1) + [[2, 3.0, 0, 9]]
        drafts = view.Drafts()
        lines, _traj = files.load_editor_save(self.write(save_text(self.snap, boosts=boosts)), self.snap, drafts,
                                              self.game.vanilla)
        self.assertEqual(len(drafts), 0)
        self.assertEqual(lines[1:], [files.BOOSTS_SKIPPED, files.SAVE_LOADED])

    def test_an_edited_handicap_lead_is_read_as_the_editor_writes_it(self):
        text = save_text(self.snap).splitlines()
        self.assertEqual(text[-6:-2], ['1,0.5', '3,0.5', '-1,0.5', '-3,0.5'])
        text[-5] = '2.0,0.5'                                                # float(...) of an edited lead
        drafts = view.Drafts()
        files.load_editor_save(self.write('\n'.join(text) + '\n'), self.snap, drafts, self.game.vanilla)
        self.assertEqual(drafts.globals, {LEAD: 2.0})

    def test_a_v3_save(self):
        drafts = self.edits()
        text = save_text(self.snap, drafts, v3=True)
        loaded = view.Drafts()
        lines, traj = files.load_editor_save(self.write(text), self.snap, loaded, self.game.vanilla)
        self.assertEqual(loaded.chem, drafts.chem)
        self.assertEqual(loaded.chars, {(5, SPEED): 150, (5, BATTING): 1})  # stats only, no sizes or pitching
        self.assertEqual(loaded.globals, {HEIGHT: 77})
        self.assertEqual(lines[-1], files.V3_LOADED)
        self.assertIn('corrupted size data', lines)
        self.assertIsNotNone(traj)

    def test_values_that_do_not_fit_are_skipped(self):
        rows = save_text(self.snap).splitlines()
        cells = rows[STOCK + 5].split(',')                                  # 0x05's stats
        cells[BATTING.index] = '999'                                        # a byte
        rows[STOCK + 5] = ','.join(cells)
        drafts = view.Drafts()
        lines, _traj = files.load_editor_save(self.write('\n'.join(rows) + '\n'), self.snap, drafts,
                                              self.game.vanilla)
        self.assertEqual(len(drafts), 0)
        self.assertIn('1 value does not fit its field and was skipped', lines)

    def test_refusals(self):
        good = save_text(self.snap)
        rows = good.splitlines()
        for text in ('', 'hello', '\n'.join(rows[:50]), good.replace(',', ';'),
                     '\n'.join(['3' + rows[0][1:]] + rows[1:])):            # chemistry 3
            drafts = view.Drafts()
            with self.subTest(text=text[:20]), self.assertRaisesRegex(files.StatFileError, 'v4.4 and earlier'):
                files.load_editor_save(self.write(text), self.snap, drafts, self.game.vanilla)
            self.assertEqual(len(drafts), 0)
        with self.assertRaisesRegex(files.StatFileError, '1_Input'):
            files.load_editor_save(self.write(good), self.snap, view.Drafts(), None)
        with self.assertRaisesRegex(files.StatFileError, 'could not read'):
            files.load_editor_save(os.path.join(self.game.folder, 'none.txt'), self.snap, view.Drafts(),
                                   self.game.vanilla)

    def test_parse_messages(self):
        rows = save_text(self.snap).splitlines()
        found, messages = files.parse_editor_save('\n'.join(rows))
        self.assertEqual(messages, [])
        self.assertEqual((len(found['chem']), len(found['stat'][0]), len(found['size'][0]), len(found['speed'])),
                         (STOCK, 30, 14, fields.SPEED_STEPS))
        rows[0] = rows[0].replace('0', 'x', 1)
        rows[-1] = 'a,b,c'
        self.assertEqual(files.parse_editor_save('\n'.join(rows)),
                         (None, ['corrupted chem data', 'corrupted team stars handicap params']))


class PatchNotesTests(unittest.TestCase):
    def setUp(self):
        self.game = Game(self)
        self.snap = self.game.snap()

    def test_nothing_changed(self):
        self.assertEqual(files.patch_notes(self.snap, view.Drafts()), 'Patch Notes\n')

    def test_sections(self):
        drafts = view.Drafts()
        view.set_value(self.snap, drafts, 5, SPEED, 150)
        view.set_value(self.snap, drafts, 5, GAMEPLAY, 1.25)
        view.set_value(self.snap, drafts, 5, CHARGE, 2.5)
        view.set_value(self.snap, drafts, 5, fields.character_field('stats', 'captain'), 1)
        view.set_chem(self.snap, drafts, 1, 2, 2)
        view.set_chem(self.snap, drafts, 2, 4, 0)
        for g, value in ((SINGLE, -30), (FIELDING_SPEED, 1.5), (HEIGHT, 77), (LEAD, 2.5), (PARAM, 9)):
            view.set_global(self.snap, drafts, g, value)
        view.set_global(self.snap, drafts, view.traj_field(4, 1, 0, 0), 55)
        traj = view.TrajGroups()
        traj.rename(4, 'Line drive')
        name = self.snap.name
        text = files.patch_notes(self.snap, drafts, traj)
        blocks = text.split('\n\n')
        self.assertEqual(blocks[0], 'Patch Notes')
        self.assertEqual(blocks[1::2], ['Chem Changes', 'Stat Changes', 'Traj Changes', 'Speeds Changes',
                                        'Star Gain Changes', 'Star Gain Handicap Changes'])
        self.assertEqual(blocks[2], f'{name(1)} chem {name(2)}\n{name(2)} anti-chem {name(4)}')
        old = self.snap.vanilla.chars[5]
        captain = fields.character_field('stats', 'captain')
        self.assertEqual(blocks[4].splitlines(), [
            f'{name(5)} :',
            f'   captain : {fields.value_text(captain, old[captain])} --> Yes',
            f'   speed : {old[SPEED]} --> 150',
            f'   hitbox Gameplay : {fields.short(old[GAMEPLAY])} --> 1.25',
            f'   pitching charge : {fields.short(old[CHARGE])} --> 2.5'])
        self.assertEqual(blocks[6], 'Medium\nLine drive')                    # rows 2 and 17: groups 0 and 4
        self.assertEqual(blocks[8].splitlines()[0], '30 :')
        self.assertRegex(blocks[8].splitlines()[1], r'^   Fielding : .* --> 1\.5$')
        self.assertEqual(blocks[10].splitlines()[0], 'Fireballs :')
        self.assertRegex(blocks[10].splitlines()[1], r'^   single : .* --> -30$')
        self.assertEqual(blocks[12].splitlines()[0], '2nd :')
        self.assertRegex(blocks[12].splitlines()[1], r'^   Lead By : .* --> 2\.5$')
        self.assertTrue(text.endswith('\n'))
        self.assertNotIn('Star Boost', text)

    def test_new_characters_are_in_the_notes(self):
        big = Game(self, out=build_roster(EXPANDED)[0])
        snap = big.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x66, SPEED, 150)
        view.set_chem(snap, drafts, 0x66, 0x67, 2)
        text = files.patch_notes(snap, drafts)
        self.assertIn(f'{snap.name(0x66)} chem {snap.name(0x67)}\n', text)
        self.assertIn(f'{snap.name(0x66)} :\n   speed : ', text)


if __name__ == '__main__':
    unittest.main()
