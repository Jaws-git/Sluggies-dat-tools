"""The Stat Editor tab's model (``StatEditor/view.py``) and its staged item (``apply``'s ``stats:<file>``).

Synthetic DOLs as in ``test_stat_editor_carry`` (the roster steps run on
``image_for_grid``: row i of every per-ID table holds the byte i, stock
chemistry (a + b) % 4; new IDs 0x66 and 0x67).
"""

import json
import os
import tempfile
import unittest

from SluggiesTools import gui_grid
from SluggiesTools.Dol import dolfile
from SluggiesTools.Roster import slot_plan
from SluggiesTools.StatEditor import apply, carry, cli, fields, view
from SluggiesTools.tests.test_stat_editor_carry import EXPANDED, Editor, copy, vanilla
from SluggiesTools.tests.test_roster_voice_stats_reassign import build as build_roster

SPEED = fields.character_field('stats', 'speed')
BUNTING = fields.character_field('stats', 'bunting')
CAPTAIN = fields.character_field('stats', 'captain')
CHARGE = fields.character_field('pitching', 'charge')
GAMEPLAY = fields.character_field('size', 'Gameplay')
DIVE_HEIGHT = fields.character_field('size', 'line drive dive height')
SINGLE = fields.global_field('team_stars', 'Fireballs', 'single')
FIELDING_SPEED = fields.global_field('speed', '3', 'Fielding')


def stats(characters=None, globals_=None, **extra) -> apply.Stats:
    return apply.Stats('values.json', apply.stats_document(characters, globals_, **extra))


class StatsItemTests(unittest.TestCase):
    def setUp(self):
        self.image = build_roster(EXPANDED)[0]

    def applied(self, *documents):
        out = copy(self.image)
        prepared = apply.prepare(out, list(documents), vanilla=vanilla())
        apply.write(out, prepared)
        return out, prepared

    def test_every_kind_of_value_without_a_hash(self):
        step = stats({0x05: {'stats': {'speed': 0x23}, 'size': {'Gameplay': 1.25}, 'pitching': {'charge': 2.5},
                             'chemistry': {0x02: 2}},
                      0x66: {'stats': {'bunting': 9}, 'chemistry': {0x67: 0}}},
                     {'team_stars': {'Fireballs': {'single': -30}}, 'speed': {'3': {'Fielding': 1.5}}})
        self.assertNotIn('main_dol_sha1', step.doc)
        out, prepared = self.applied(step)
        ed = Editor(out)
        self.assertEqual((ed.get(0x05, SPEED), ed.get(0x05, GAMEPLAY), ed.get(0x05, CHARGE), ed.get(0x66, BUNTING)),
                         (0x23, 1.25, 2.5, 9))
        stats_table = ed.layouts['stats']
        self.assertEqual(out.read(stats_table.row_address(0x05) + fields.chemistry_offset(0x02), 1), b'\x02')
        self.assertEqual(SINGLE.unpack(out.read(SINGLE.address, SINGLE.size)), -30)
        self.assertEqual(prepared.warnings, [])
        again = copy(out)                                              # the same item fits the changed game too
        self.assertEqual(apply.prepare(again, [step]).changes, [])

    def test_ids_the_roster_lacks_are_skipped_with_a_warning(self):
        step = stats({0x70: {'stats': {'speed': 5, 'bunting': 6}}, 0x05: {'stats': {'speed': 7},
                                                                        'chemistry': {0x71: 2, 0x02: 0}}})
        out, prepared = self.applied(step)
        self.assertEqual(Editor(out).get(0x05, SPEED), 7)
        self.assertEqual(len(prepared.warnings), 2)
        self.assertIn('2 values for 0x70 are skipped', prepared.warnings[0])
        self.assertIn('1 value for 0x71 is skipped', prepared.warnings[1])

    def test_refusals(self):
        for bad, why in ((apply.Stats('x', {'format': 'other'}), 'not a stat values file'),
                         (apply.Stats('x', dict(apply.stats_document(), version=2)), 'format version'),
                         (stats(globals_={'star_boost': {'curve': {'amount': 2.0}}}), 'gameplay settings'),
                         (stats({0x05: {'stats': {'nope': 1}}}), 'unknown field'),
                         (stats({0x05: {'stats': {'speed': 0x10000}}}), 'outside'),
                         (stats({0x05: {'chemistry': {0x02: 3}}}), 'not one of'),
                         (stats({0x03: {'chemistry': {0x66: 2}}, 0x66: {'chemistry': {0x03: 0}}}), 'one byte')):
            with self.subTest(why=why), self.assertRaisesRegex(apply.EditFileError, why):
                apply.prepare(copy(self.image), [bad])

    def test_staging_order_and_the_warnings_of_an_edit_file(self):
        first = stats({0x05: {'stats': {'speed': 10, 'weight': 9}}})
        second = stats({0x05: {'stats': {'speed': 20}}})
        out, prepared = self.applied(first, second)
        self.assertEqual(Editor(out).get(0x05, SPEED), 20)
        self.assertTrue(any('weight' in w and 'outside' in w for w in prepared.warnings))
        out, _prepared = self.applied(second, apply.Reset(0x05))
        self.assertEqual(Editor(out).get(0x05, SPEED), Editor(self.image).get(0x05, SPEED))

    def test_parse_load_and_the_command_line(self):
        self.assertEqual({apply.STATS_PREFIX, slot_plan.STATS_PREFIX, gui_grid.STATS_PREFIX}, {'stats:'})
        self.assertEqual(apply.parse_item('stats:a b.json'), apply.Stats('a b.json'))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'values.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(stats({0x05: {'stats': {'speed': 0x55}}}).doc, f)
            loaded = apply.load_item(apply.STATS_PREFIX + path)
            self.assertEqual(loaded.doc['characters'], {'0x05': {'stats': {'speed': 0x55}}})
            self.assertEqual(cli._absolute('stats:values.json'), 'stats:' + os.path.abspath('values.json'))
            with open(os.path.join(tmp, 'main.dol'), 'wb') as f:
                f.write(self.image.to_bytes())
            prepared, _names = cli.apply_files([apply.STATS_PREFIX + path], tmp, input_dir=tmp)
            self.assertEqual(len(prepared.changes), 1)
            with open(os.path.join(tmp, 'main.dol'), 'rb') as f:
                self.assertEqual(Editor(dolfile.DolImage(f.read())).get(0x05, SPEED), 0x55)

    def test_describe_names_dropdown_values(self):
        _out, prepared = self.applied(stats({0x05: {'stats': {'captain': 1, 'speed': 3}}}))
        line = apply.describe(prepared)[0]
        self.assertIn('captain ', line)
        self.assertIn('-> Yes', line)
        self.assertIn('-> 3', line)

    def test_carried_through_a_roster_run(self):
        out, _prepared = self.applied(stats({0x66: {'stats': {'speed': 0x77}}}, {'speed': {'3': {'Fielding': 1.5}}}))
        detected = carry.detect(out, vanilla())
        self.assertEqual(detected.rows[0x66], {SPEED: SPEED.pack(0x77)})
        self.assertEqual(detected.globals, {FIELDING_SPEED: FIELDING_SPEED.pack(1.5)})


class PlanTests(unittest.TestCase):
    def test_a_stats_item_is_kept_behind_earlier_stat_items(self):
        class Env:
            def stat_edits(self, _path):
                return slot_plan.StatCheck(None)
        nothing = slot_plan.plan_stat_edits('stats:values.json', Env())
        self.assertTrue(nothing.nothing)
        self.assertIn('these stat values already', nothing.notes[0])
        kept = slot_plan.plan_stat_edits('stats:values.json', Env(), after_items=True)
        self.assertFalse(kept.nothing)
        self.assertEqual(kept.commands, [('--apply-stat-edits', 'stats:values.json')])
        self.assertIn('stat values', kept.effects['stat_edits'])


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.out_dol = os.path.join(self.tmp, 'out', 'main.dol')
        self.in_dol = os.path.join(self.tmp, 'in', 'main.dol')
        self.staging = os.path.join(self.tmp, 'staging')
        os.makedirs(os.path.dirname(self.out_dol))
        os.makedirs(os.path.dirname(self.in_dol))
        self.image = build_roster(EXPANDED)[0]
        Editor(self.image).set(0x02, SPEED, 0x99)                      # an edit the game holds
        with open(self.out_dol, 'wb') as f:
            f.write(self.image.to_bytes())
        with open(self.in_dol, 'wb') as f:
            f.write(vanilla().to_bytes())

    def snap(self, items=(), pastes=()):
        return view.snapshot(self.out_dol, self.in_dol, list(items), pastes=pastes)

    def staged(self, snap, drafts, earlier=None):
        return view.write_item(self.staging, view.document(snap, drafts, earlier))

    def test_layers_and_marks(self):
        snap = self.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x01, SPEED, 0x40)
        view.set_global(snap, drafts, SINGLE, -5)
        path = self.staged(snap, drafts)
        snap = self.snap([apply.STATS_PREFIX + path])
        self.assertFalse(snap.readonly)
        self.assertIsNone(snap.error)
        self.assertEqual(len(snap.characters), 103)
        self.assertTrue(snap.moved)
        self.assertEqual((snap.current.chars[0x01][SPEED], snap.pending.chars[0x01][SPEED]),
                         (Editor(self.image).get(0x01, SPEED), 0x40))
        self.assertEqual((snap.current.chars[0x02][SPEED], snap.vanilla.chars[0x02][SPEED] == 0x99), (0x99, False))
        self.assertNotIn('star_boost', {g.table for g in snap.current.globals})
        self.assertEqual(snap.current.chars[0x66], snap.vanilla.chars[0x66])       # the roster's own values
        none = view.Drafts()
        self.assertEqual((view.mark(snap, none, [0x01], SPEED), view.mark(snap, none, [0x02], SPEED),
                          view.mark(snap, none, [0x03], SPEED), view.mark_global(snap, none, SINGLE)),
                         (view.PENDING, view.CHANGED, None, view.PENDING))
        view.set_value(snap, none, 0x03, SPEED, 1)
        self.assertEqual(view.mark(snap, none, [0x02, 0x03], SPEED), view.DRAFT)   # the strongest of a group
        self.assertEqual(view.tooltip(snap, view.Drafts(), SINGLE), 'unedited: 0  /  pending: -5')

    def test_read_only_without_an_output_game_and_nothing_without_any(self):
        os.remove(self.out_dol)
        snap = self.snap()
        self.assertTrue(snap.readonly and snap.usable)
        self.assertEqual(len(snap.characters), 101)
        self.assertFalse(snap.moved)
        os.remove(self.in_dol)
        self.assertFalse(self.snap().usable)

    def test_an_unreadable_pending_item(self):
        snap = self.snap([apply.STATS_PREFIX + os.path.join(self.tmp, 'gone.json')])
        self.assertIn('cannot be read', snap.error)
        self.assertEqual(snap.pending.chars, snap.current.chars)

    def test_drafts_are_dropped_when_the_cell_shows_the_value_already(self):
        snap = self.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x05, GAMEPLAY, 1.1)
        self.assertEqual(len(drafts), 1)
        view.set_value(snap, drafts, 0x05, GAMEPLAY, snap.pending.chars[0x05][GAMEPLAY])
        view.set_value(snap, drafts, 0x70, SPEED, 3)                   # not in the roster
        view.set_global(snap, drafts, SINGLE, snap.pending.globals[SINGLE])
        self.assertEqual(len(drafts), 0)
        view.set_value(snap, drafts, 0x05, SPEED, 9)
        drafts.chem[(0x70, 0x71)] = 2
        view.prune_drafts(self.snap(), drafts)
        self.assertEqual(list(drafts.chars), [(0x05, SPEED)])
        self.assertEqual(drafts.chem, {})

    def test_group_reads(self):
        snap = self.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x01, SPEED, 10)
        view.set_value(snap, drafts, 0x03, SPEED, 30)
        found = view.group_value(snap, drafts, [0x01, 0x03], SPEED)
        self.assertEqual((found.low, found.high, found.single), (10, 30, False))
        self.assertEqual(view.group_text(SPEED, found), '10 - 30')
        self.assertEqual(view.group_text(SPEED, view.group_value(snap, drafts, [0x01], SPEED)), '10')
        view.set_value(snap, drafts, 0x01, CAPTAIN, 1)
        view.set_value(snap, drafts, 0x03, CAPTAIN, 0)
        mixed = view.group_value(snap, drafts, [0x01, 0x03], CAPTAIN)
        self.assertTrue(mixed.mixed)
        self.assertEqual(view.group_text(CAPTAIN, mixed), '')
        self.assertEqual(view.group_text(CAPTAIN, view.group_value(snap, drafts, [0x01], CAPTAIN)), 'Yes')
        self.assertTrue(view.is_captain(snap, drafts, [0x01]))
        self.assertFalse(view.is_captain(snap, drafts, [0x01, 0x03]))
        self.assertIsNone(view.group_value(snap, drafts, [0x70], SPEED))

    def test_change_and_reset_lines(self):
        snap = self.snap()
        drafts = view.Drafts()
        self.assertEqual(view.change(snap, drafts, [0x00], {SPEED: 77, BUNTING: 5}, 'Mario'),
                         ["Mario's speed and bunting changed"])
        self.assertEqual(view.change(snap, drafts, [0x06, 0x42], {SPEED: 1}, 'Yoshis'), ["Yoshis' speed changed"])
        self.assertEqual(view.change(snap, drafts, snap.ids, {SPEED: 2, BUNTING: 3, CAPTAIN: 0}, view.EVERYONE),
                         ['Everyone speed, bunting and captain changed'])
        self.assertEqual(view.shown(snap, drafts, 0x66, SPEED), 2)
        self.assertEqual(view.change(snap, drafts, [0x00], {}, 'Mario'), [])
        self.assertEqual(view.reset(snap, drafts, [0x00], [SPEED], 'Mario'), ["Mario's speed reset"])
        self.assertEqual(view.shown(snap, drafts, 0x00, SPEED), snap.vanilla.chars[0x00][SPEED])
        self.assertEqual(view.reset(snap, drafts, [0x02], view.fields_of('stats', 'pitching'), 'Luigi', 'all stats'),
                         ["Luigi's all stats reset"])
        self.assertEqual(view.shown(snap, drafts, 0x02, SPEED), snap.vanilla.chars[0x02][SPEED])   # not 0x99
        self.assertEqual(drafts.chars[(0x02, SPEED)], snap.vanilla.chars[0x02][SPEED])

    def test_force_precharge_keeps_each_characters_own_charge(self):
        snap = self.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x01, CHARGE, 3.0)
        view.set_value(snap, drafts, 0x02, CHARGE, 12.0)
        view.change(snap, drafts, [0x01, 0x02], {CHARGE: 99.0}, 'Bros', force_precharge=True)
        self.assertEqual((view.shown(snap, drafts, 0x01, CHARGE), view.shown(snap, drafts, 0x02, CHARGE)), (3.0, 7))
        view.change(snap, drafts, [0x01, 0x02], {CHARGE: 99.0}, 'Bros', force_precharge=False)
        self.assertEqual((view.shown(snap, drafts, 0x01, CHARGE), view.shown(snap, drafts, 0x02, CHARGE)), (8, 8))
        self.assertEqual((view.precharge(7), view.precharge(8), view.precharge(None)), (True, False, None))

    def test_final_sizes(self):
        regular = fields.character_field('size', 'regular')
        self.assertEqual(view.final_sizes(1.2, {regular: 130, DIVE_HEIGHT: 100}), {regular: 1.56, DIVE_HEIGHT: 2.5})

    def test_chemistry_tools(self):
        snap = self.snap()
        drafts = view.Drafts()
        lines = view.chem_change(snap, drafts, [0x01], [0x02, 0x04], view.GOOD, False, 'Luigi', 'Kongs')
        self.assertEqual(lines, ['Luigi to Kongs: good'])
        self.assertEqual((view.shown_chem(snap, drafts, 0x01, 0x02), view.shown_chem(snap, drafts, 0x02, 0x01)),
                         (view.GOOD, snap.pending.chem[(0x02, 0x01)]))
        self.assertEqual(view.chem_between(snap, drafts, [0x01], [0x02, 0x04], False), view.GOOD)
        self.assertIsNone(view.chem_between(snap, drafts, [0x01], [0x02, 0x04], True))
        lines = view.chem_change(snap, drafts, [0x01], [0x66], view.BAD, False, 'Luigi', 'New')     # one byte
        self.assertEqual(lines, ['Luigi to New: bad', view.ONE_BYTE_NOTE])
        self.assertEqual((view.shown_chem(snap, drafts, 0x01, 0x66), view.shown_chem(snap, drafts, 0x66, 0x01)),
                         (view.BAD, view.BAD))
        lines = view.chem_change(snap, drafts, [0x66], [0x67], view.GOOD, True, 'A', 'B')
        self.assertEqual(lines, ['A with B: good'])
        self.assertEqual(view.shown_chem(snap, drafts, 0x67, 0x66), view.GOOD)
        self.assertIn((0x02, view.GOOD), view.chem_recap(snap, drafts, [0x01]))
        self.assertEqual(view.chem_self(snap, drafts), ['Everyone chem with themselves'])
        self.assertEqual(view.shown_chem(snap, drafts, 0x66, 0x66), view.GOOD)

    def test_global_chemistry_changes(self):
        snap = self.snap()
        drafts = view.Drafts()
        mii = next(c.id for c in snap.characters if c.mii)
        self.assertEqual(view.chem_everyone(snap, drafts, view.BAD, False), ['Every chemistry (except miis) set to bad'])
        self.assertEqual(view.shown_chem(snap, drafts, 0x01, 0x66), view.BAD)
        self.assertEqual(view.shown_chem(snap, drafts, 0x01, mii), snap.pending.chem[(0x01, mii)])
        self.assertEqual(view.chem_everyone(snap, drafts, view.RESET, False), ['Chemistry reverted to default'])
        self.assertEqual(len(drafts.chem), 0)
        self.assertEqual(view.chem_from(snap, drafts, [0x01], view.GOOD, True, True, 'Luigi'),
                         ['Luigi chemistry with everyone set to good'])
        self.assertEqual((view.shown_chem(snap, drafts, 0x01, mii), view.shown_chem(snap, drafts, mii, 0x01)),
                         (view.GOOD, view.GOOD))
        self.assertEqual(view.chem_to(snap, drafts, [0x02], view.BAD, False, 'DK')[0],
                         'Everyone (except miis) chemistry to DK set to bad')
        self.assertEqual(view.shown_chem(snap, drafts, 0x03, 0x02), view.BAD)
        self.assertEqual(view.chem_from(snap, drafts, [0x01], view.RESET, False, True, 'Luigi')[0],
                         'Luigi chemistry to everyone reverted to default')
        self.assertEqual(view.chem_variants(snap, drafts), ['Every variant chem with each other'])
        self.assertEqual(view.shown_chem(snap, drafts, 0x00, 0x66), view.GOOD)     # 0x66 is on Mario's square

    def test_trajectories_and_handicaps(self):
        self.assertEqual(view.traj_fix([50, 60, 0, 0, 0]), [50, 50, 0, 0, 0])
        self.assertEqual(view.traj_fix([10, 10, 10, 10, 10]), [10, 10, 10, 10, 60])
        self.assertEqual(view.traj_field(1, 2, 3, 4), fields.global_field('traj_heights', '6', '19'))
        snap = self.snap()
        drafts = view.Drafts()
        for height, value in enumerate((40, 40, 40, 0, 0)):
            view.set_global(snap, drafts, view.traj_field(0, 0, 0, height), value)
        view.traj_normalize(snap, drafts, 0)
        self.assertEqual([view.shown_global(snap, drafts, view.traj_field(0, 0, 0, h)) for h in range(5)],
                         [40, 40, 20, 0, 0])
        self.assertEqual(view.handicap_params([1, 3, -1, -3]), [[2, 8, 1], [2, 24, 3]])
        self.assertEqual(view.handicap_params([1, 3, 2, -3]), [[3, 16, 2], [1, 24, 3]])
        self.assertIsNone(view.handicap_order_problem([1, 3, -1, -3]))
        self.assertIn('ordered', view.handicap_order_problem([1, -3, 2, -3]))
        self.assertEqual(view.reset_globals(snap, drafts, view.table_fields('traj_heights', '0')), 7)
        self.assertEqual(len(drafts.globals), 15)                      # the group's other three rows, 5 sets each

    def test_trajectory_groups(self):
        traj = view.TrajGroups()
        self.assertEqual(traj.offered(), [(0, 'Medium'), (1, 'High'), (2, 'Low')])
        self.assertIn('letters', traj.rename(3, 'Lob!'))
        self.assertIn('already', traj.rename(3, 'High'))
        self.assertIsNone(traj.rename(3, 'Lob'))
        traj.used[3] = True
        path = os.path.join(self.tmp, 'gui', 'trajectories.json')
        view.save_traj_groups(path, traj)
        loaded = view.load_traj_groups(path)
        self.assertEqual((loaded.names[3], loaded.offered()[-1]), ('Lob', (3, 'Lob')))
        self.assertEqual(view.TrajGroups.from_json({'names': ['a'] * 6, 'used': [0] * 6}).offered(),
                         view.TrajGroups().offered())                  # doubled names: the defaults; 0-2 stay in use
        self.assertEqual(view.load_traj_groups(os.path.join(self.tmp, 'none.json')).names, view.TrajGroups().names)
        snap = self.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x05, fields.character_field('stats', 'traj'), 3)
        self.assertEqual(view.traj_users(snap, drafts, 3), [0x03, 0x05])     # row 3 holds the byte 3

    def test_the_new_item_takes_the_earlier_ones_place(self):
        snap = self.snap()
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x01, SPEED, 0x40)
        view.set_global(snap, drafts, SINGLE, -5)
        view.set_chem(snap, drafts, 0x01, 0x02, view.GOOD)
        first = self.staged(snap, drafts)
        chemistry = os.path.join(self.staging, 'chemistry.json')        # staged later by the Chemistry tab
        with open(chemistry, 'w', encoding='utf-8') as f:
            json.dump(apply.chemistry_document({(0x01, 0x02): view.BAD}), f)
        items = [apply.STATS_PREFIX + first, apply.CHEMISTRY_PREFIX + chemistry]
        snap = self.snap(items)
        self.assertEqual(snap.pending.chem[(0x01, 0x02)], view.BAD)
        drafts = view.Drafts()
        view.set_value(snap, drafts, 0x03, SPEED, 0x41)
        doc = view.document(snap, drafts, view.read_item(first))
        self.assertEqual(doc['origin'], view.ORIGIN)
        self.assertEqual(doc['characters']['0x01'], {'stats': {'speed': 0x40}, 'chemistry': {'0x02': view.BAD}})
        self.assertEqual(doc['characters']['0x03'], {'stats': {'speed': 0x41}})
        self.assertEqual(doc['globals'], {'team_stars': {'Fireballs': {'single': -5}}})
        second = view.write_item(self.staging, doc)
        self.assertNotEqual(first, second)
        after = self.snap([apply.CHEMISTRY_PREFIX + chemistry, apply.STATS_PREFIX + second])
        self.assertEqual(after.pending.chars, {**snap.pending.chars, 0x03: {**snap.pending.chars[0x03],
                                                                                SPEED: 0x41}})
        self.assertEqual(after.pending.chem, snap.pending.chem)        # the later chemistry edit still wins
        view.prune_staging(self.staging, [second])
        self.assertEqual(sorted(os.listdir(self.staging)), ['chemistry.json', os.path.basename(second)])
        self.assertIsNone(view.read_item(first))

    def test_a_pending_paste_brings_the_sources_values(self):
        snap = self.snap(pastes=[(0x05, 0x02)])
        self.assertEqual(snap.pending.chars[0x05][SPEED], 0x99)
        self.assertEqual(snap.pending.chem[(0x05, 0x07)], snap.current.chem[(0x02, 0x07)])
        self.assertEqual(snap.pending.chem[(0x07, 0x05)], snap.current.chem[(0x07, 0x02)])
        self.assertEqual(snap.pending.chem[(0x05, 0x02)], snap.current.chem[(0x05, 0x02)])
        self.assertEqual(snap.pending.chem[(0x05, 0x05)], snap.current.chem[(0x02, 0x02)])


class GridTests(unittest.TestCase):
    def test_the_third_kind_of_stat_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'stat_values_1.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(stats({0x05: {'stats': {'speed': 1}}, 0x66: {'chemistry': {0x67: 2}}}).doc, f)
            chem = os.path.join(tmp, 'chemistry_1.json')
            edit = gui_grid.stats_edit(path)
            self.assertEqual(edit, {'op': gui_grid.STAT_EDITS, 'id': '0xFF', 'file': 'stats:' + path})
            self.assertTrue(gui_grid.is_stats_item(edit['file']))
            self.assertFalse(gui_grid.is_stats_item(path) or gui_grid.is_chemistry_item(edit['file']))
            self.assertEqual(gui_grid.stats_item_path(edit['file']), path)
            self.assertEqual(gui_grid.stat_file_ids(edit['file']), frozenset({0x05, 0x66}))
            pending = gui_grid.PendingEdits()
            pending.edits = [gui_grid.chemistry_edit(chem), edit, gui_grid.stat_edit(os.path.join(tmp, 'size.json'))]
            self.assertEqual(gui_grid.staged_stat_files(pending), [path, os.path.join(tmp, 'size.json')])
            self.assertEqual(gui_grid.staged_stats_items(pending), [path])
            self.assertEqual(gui_grid.staged_stat_items(pending)[1], 'stats:' + path)
            self.assertTrue(pending.has_stats(0x05))
            self.assertEqual(pending.stat_summary(0x05), ['Pending: stat editor value changes'])
            newer = gui_grid.stats_edit(os.path.join(tmp, 'stat_values_2.json'))
            staging = pending.staging(newer, drop=lambda e: gui_grid.is_stats_item(e.get('file')))
            self.assertEqual([e['file'] for e in staging['edits']],
                             [pending.edits[0]['file'], pending.edits[2]['file'], newer['file']])
            pending.discard_stat_items(chemistry=False)
            self.assertEqual(pending.edits, [gui_grid.chemistry_edit(chem)])

    def test_the_stat_values_dialog(self):
        item = 'stats:values.json'
        section = {'action': gui_grid.STAT_EDITS, 'target': '0xFF', 'edit': {'file': item},
                   'effects': {gui_grid.STAT_EDITS: '3 values on 1 character'},
                   'notes': [f'line {n}' for n in range(20)], 'warnings': ['Mario: stats.weight: 9 is outside']}
        plan = {'edits': [section], 'skipped': [], 'refused': [], 'notes': [], 'warnings': []}
        dialog = gui_grid.stats_dialog(None, plan, 0, '', item)
        self.assertTrue(dialog.can_apply)
        texts = [text for text, _kind in dialog.lines]
        self.assertEqual(texts[0], 'Changes: 3 values on 1 character')
        self.assertIn('- ... and 6 more lines', texts)
        self.assertIn((f'Warning: {section["warnings"][0]}', gui_grid.WARN), dialog.lines)
        nothing = gui_grid.stats_dialog(None, dict(plan, edits=[]), 0, '', item)
        self.assertEqual((nothing.title, nothing.can_apply), ('Stat values: nothing to change', False))
        refused = gui_grid.stats_dialog(None, None, 1, '', item)
        self.assertEqual((refused.title, refused.can_apply), ('Stat values: refused', False))


if __name__ == '__main__':
    unittest.main()
