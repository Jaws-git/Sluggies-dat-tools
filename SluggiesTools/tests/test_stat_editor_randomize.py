"""The Stat Editor tab's randomizers and reverse tools (``StatEditor/randomize.py``).

Synthetic DOLs as in ``test_stat_editor_carry`` (row i of every per-ID table
holds the byte i; new IDs 0x66 on Mario's square and 0x67 on Peach's).
"""

import os
import random
import tempfile
import unittest

from SluggiesTools.StatEditor import fields, groups, randomize, view
from SluggiesTools.tests.test_roster_voice_stats_reassign import build as build_roster
from SluggiesTools.tests.test_stat_editor_carry import EXPANDED, vanilla

STAT = randomize.STAT
SIZE = randomize.SIZE


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, 'out.dol')
        cls.inp = os.path.join(cls.tmp.name, 'in.dol')
        with open(cls.out, 'wb') as f:
            f.write(build_roster(EXPANDED)[0].to_bytes())
        with open(cls.inp, 'wb') as f:
            f.write(vanilla().to_bytes())
        cls.snap = view.snapshot(cls.out, cls.inp)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.drafts = view.Drafts()
        self.rng = random.Random(1234)

    def stat(self, cid, i):
        return view.shown(self.snap, self.drafts, cid, STAT[i])

    def set(self, cid, i, value):
        view.set_value(self.snap, self.drafts, cid, STAT[i], value)

    def chem(self, a, b):
        return view.shown_chem(self.snap, self.drafts, a, b)


class StatTests(Base):
    def run_stats(self, members, everyone=False, **options):
        return randomize.randomize_stats(self.snap, self.drafts, members, randomize.StatOptions(**options), self.rng,
                                         everyone)

    def test_error_lines(self):
        self.assertEqual(self.run_stats([], ticked={10}), ['No characters to randomize'])
        self.assertEqual(self.run_stats([0xFE], ticked={10}), ['No characters to randomize'])
        self.assertEqual(self.run_stats([0]), ['No stat selected to randomize'])
        ranges = {15: (90, 10, 10)}
        self.assertEqual(self.run_stats([0], ticked={10}, ranges=ranges), ['Minimum or range higher than maximum'])
        self.assertEqual(len(self.drafts), 0)

    def test_ranges_are_respected_and_only_ticked_stats_change(self):
        members = list(range(0x20)) + [0x66]
        lines = self.run_stats(members, ticked=set(randomize.STAT_RANGES), distribution=5)
        self.assertEqual(len(lines), 1)
        for cid in members:
            for i, limits in randomize.STAT_RANGES.items():
                self.assertTrue(limits.default_min <= self.stat(cid, i) <= limits.default_max, (cid, i))
        self.assertEqual({f.index for (_cid, f) in self.drafts.chars}, set(randomize.STAT_RANGES))
        self.assertEqual({cid for (cid, _f) in self.drafts.chars}, set(members))

    def test_typed_ranges_are_cut_to_the_inputs_limits(self):
        self.run_stats(list(range(30)), ticked={28}, ranges={28: (0, 5000, 10)})
        self.assertTrue(all(0 <= self.stat(cid, 28) <= 100 for cid in range(30)))

    def test_same_seed_same_result(self):
        self.run_stats(list(range(20)), ticked=set(randomize.RANDOM_STATS))
        first = dict(self.drafts.chars)
        self.drafts.clear()
        self.rng = random.Random(1234)
        self.run_stats(list(range(20)), ticked=set(randomize.RANDOM_STATS))
        self.assertEqual(first, self.drafts.chars)

    def test_line_wording(self):
        self.assertEqual(self.run_stats([0, 1, 2], ticked={15, 14, 0}),
                         [f'Randomized pitching arm, bunting and speed for :\n{self.snap.name(0)}, '
                          f'{self.snap.name(1)} and {self.snap.name(2)}'])
        self.assertEqual(self.run_stats([5], ticked={15}), [f'Randomized speed for :\n{self.snap.name(5)}'])
        self.assertEqual(self.run_stats(self.snap.ids, True, ticked={15, 14}),
                         ['Randomized bunting and speed for everyone'])

    def test_simple_stats_stay_in_their_lists(self):
        members = self.snap.ids
        self.run_stats(members, ticked=set(randomize.SIMPLE_STATS), double_abilities=True)
        for cid in members:
            self.assertIn(self.stat(cid, 0), (0, 1))
            self.assertIn(self.stat(cid, 2), range(4))
            self.assertIn(self.stat(cid, 4), range(5))
            self.assertIn(self.stat(cid, 6), range(13))
            self.assertIn(self.stat(cid, 7), range(13))
            self.assertIn(self.stat(cid, 8), range(1, 13))
            self.assertIn(self.stat(cid, 9), range(1, 8))
            self.assertIn(self.stat(cid, 26), (0, 1, 2))
            self.assertIn(self.stat(cid, 27), (0, 1))
            self.assertIn(self.stat(cid, 29), range(4))

    def test_one_ability_without_double_abilities(self):
        members = self.snap.ids
        self.run_stats(members, ticked={8, 9})
        both = [(self.stat(cid, 8), self.stat(cid, 9)) for cid in members]
        self.assertTrue(all((a == 0) != (b == 0) for a, b in both))
        self.assertTrue(any(a for a, _b in both) and any(b for _a, b in both))

    def test_traj_picks_from_the_used_groups(self):
        self.run_stats(self.snap.ids, ticked={26}, traj_groups=(1, 4))
        self.assertEqual({self.stat(cid, 26) for cid in self.snap.ids}, {1, 4})

    def test_chances(self):
        self.run_stats(self.snap.ids, ticked={6, 7, 27}, chances={6: 100, 7: 0, 27: 100})
        for cid in self.snap.ids:
            self.assertEqual(self.stat(cid, 6), 0)                 # the chance of the standard pitch
            self.assertNotEqual(self.stat(cid, 7), 0)
            self.assertEqual(self.stat(cid, 27), 1)
            self.assertNotEqual(self.stat(cid, 29), 0)             # a standard star pitch needs a type

    def test_only_if_captain_and_force_captain(self):
        for cid in (2, 3):
            self.set(cid, 5, 1 if cid == 2 else 0)
            self.set(cid, 7, 0)
            self.set(cid, 6, 0)
        self.run_stats([2, 3], ticked={6, 7}, chances={6: 0, 7: 0, 27: 50}, swing_only_captain=True,
                       pitch_only_captain=True)
        self.assertNotEqual(self.stat(2, 7), 0)
        self.assertNotEqual(self.stat(2, 6), 0)
        self.assertEqual((self.stat(3, 6), self.stat(3, 7)), (0, 0))
        self.run_stats([3], ticked={7}, chances={6: 0, 7: 0, 27: 50}, force_captain=True)
        self.assertNotEqual(self.stat(3, 7), 0)
        self.assertEqual(self.stat(3, 5), 1)

    def test_linked_star_powers(self):
        self.run_stats(self.snap.ids, ticked={6, 7}, link_star_power=True)
        self.assertTrue(all(self.stat(cid, 6) == self.stat(cid, 7) for cid in self.snap.ids))

    def test_links(self):
        members = list(range(40))
        self.run_stats(members, ticked={22, 23, 10, 11, 12, 13}, link_pitch=0, link_contact=0, link_power=0)
        for cid in members:
            self.assertGreaterEqual(self.stat(cid, 23), self.stat(cid, 22))
            self.assertLessEqual(self.stat(cid, 11), self.stat(cid, 10))
            self.assertGreaterEqual(self.stat(cid, 13), self.stat(cid, 12))
        self.run_stats(members, ticked={22, 23, 12, 13}, link_pitch=15, link_power=25)
        for cid in members:
            curve, charge = self.stat(cid, 22), self.stat(cid, 23)
            self.assertTrue(charge == int(curve * 1.15) or (charge == 175 and curve == int(175 / 1.15)), (curve, charge))
            self.assertEqual(self.stat(cid, 13), self.stat(cid, 12))     # the editor's formula: the slap power itself

    def test_contact_link_uses_the_pitch_percent(self):
        self.run_stats([0], ticked={10, 11}, link_contact=33, ranges={10: (60, 60, 10), 11: (10, 200, 10)})
        self.assertEqual(self.stat(0, 11), int(60 / 0.99))                # pitch link off: -1 percent
        self.run_stats([0], ticked={10, 11}, link_contact=33, link_pitch=50,
                       ranges={10: (60, 60, 10), 11: (10, 200, 10)})
        self.assertEqual(self.stat(0, 11), 40)

    def test_variation_stays_near_the_current_value(self):
        for cid in range(10):
            self.set(cid, 15, 100)
        self.run_stats(list(range(10)), ticked={15}, variation=True, ranges={15: (0, 200, 10)})
        self.assertTrue(all(90 <= self.stat(cid, 15) <= 110 for cid in range(10)))
        self.assertGreater(len({self.stat(cid, 15) for cid in range(10)}), 1)

    def test_bars(self):
        members = list(range(30))
        self.run_stats(members, ticked={10, 11, 12, 13, 15, 17, 22, 23, 24}, update_pitch_bar=True, update_bars=True)
        for cid in members:
            for bar in (18, 19, 20, 21):
                self.assertIn(self.stat(cid, bar), range(1, 10))
            low, high, _spread = randomize.StatOptions().ranges[15]
            self.assertEqual(self.stat(cid, 21), max(1, min(9, round((self.stat(cid, 15) - low) / (high - low) * 10))))
        self.drafts.clear()
        self.run_stats([0], ticked={15}, update_pitch_bar=True, update_bars=True)
        self.assertEqual({f.index for (_c, f) in self.drafts.chars} - {15}, {21})
        self.drafts.clear()
        self.run_stats(members, ticked={15}, random_pitch_bar=True)
        self.assertTrue(all(self.stat(cid, 18) in range(1, 10) for cid in members))
        self.drafts.clear()
        self.run_stats([0], ticked={15, 17}, update_bars=True, ranges={15: (50, 50, 10), 17: (20, 85, 10)})
        self.assertEqual(self.stat(0, 21), 5)                              # no span: the middle


class SizeTests(Base):
    def run_sizes(self, members, ticked, mode='same', link=False, ranges=None, who='Mario'):
        return randomize.randomize_sizes(self.snap, self.drafts, members, ticked, ranges or {}, link, self.rng, who,
                                         mode)

    def size(self, cid, i):
        return view.shown(self.snap, self.drafts, cid, SIZE[i])

    def test_same_value_for_the_selection(self):
        lines = self.run_sizes([0, 0x66], {0, 2, 13})
        self.assertEqual(lines, ["Mario's Gameplay, regular and height randomized"])
        for i in (0, 2, 13):
            low, high = randomize.SIZE_RANGES[i]
            self.assertEqual(self.size(0, i), self.size(0x66, i))
            self.assertTrue(low <= self.size(0, i) <= high)
        self.assertEqual(self.size(0, 2), int(self.size(0, 2)))
        self.assertEqual(round(self.size(0, 0), 2), self.size(0, 0))
        self.assertEqual({f.index for (_c, f) in self.drafts.chars}, {0, 2, 13})
        self.assertEqual(self.run_sizes([0], set()), [])
        self.assertEqual(self.run_sizes([0], {3}, who=view.EVERYONE), ['Everyone facing away randomized'])

    def test_link_scale(self):
        self.assertEqual(self.run_sizes([4], {0, 1}, link=True), ["Mario's Gameplay randomized"])
        self.assertEqual(self.size(4, 0), self.size(4, 1))
        self.drafts.clear()
        self.assertEqual(self.run_sizes([4], {1}, link=True), [])
        self.assertEqual(len(self.drafts), 0)

    def test_each_and_variants(self):
        ids = self.snap.ids
        self.assertEqual(self.run_sizes(ids, {5}, 'each'), ['Everyone height randomized'])
        self.assertGreater(len({self.size(cid, 5) for cid in ids}), 20)
        self.drafts.clear()
        self.assertEqual(self.run_sizes(ids, {5}, 'variants', ranges={5: (0, 100000)}),
                         ['Every variant height randomized'])
        found = groups.variant_groups(self.snap.characters)
        self.assertEqual(groups.group_of(found, 0x66), groups.group_of(found, 0x00))
        self.assertEqual(self.size(0x66, 5), self.size(0x00, 5))
        self.assertEqual(self.size(0x67, 5), self.size(0x04, 5))
        self.assertEqual(len({self.size(cid, 5) for cid in groups.miis(self.snap.characters)}), 1)
        values = {}
        for group in groups.variant_groups(self.snap.characters, with_miis=False):
            self.assertEqual(len({self.size(cid, 5) for cid in group}), 1)
            values[group] = self.size(group[0], 5)
        self.assertGreater(len(set(values.values())), len(values) // 2)


class ChemTests(Base):
    def test_full_random_is_symmetric_with_neutral_self(self):
        lines = randomize.chem_full_random(self.snap, self.drafts, randomize.ChemOptions(separate_variants=True),
                                           self.rng)
        self.assertEqual(lines, ['Chemistry fully randomized'])
        skip = set(groups.miis(self.snap.characters)) | set(groups.unused(self.snap.characters))
        people = [cid for cid in self.snap.ids if cid not in skip]
        self.assertIn(0x66, people)
        seen = set()
        for a in people:
            self.assertEqual(self.chem(a, a), view.NEUTRAL)
            for b in people:
                self.assertEqual(self.chem(a, b), self.chem(b, a))
                seen.add(self.chem(a, b))
        self.assertEqual(seen, {0, 1, 2})
        self.assertFalse(any(a in skip or b in skip for a, b in self.drafts.chem))

    def test_full_random_groups_variants(self):
        randomize.chem_full_random(self.snap, self.drafts, randomize.ChemOptions(), self.rng)
        for other in (0x01, 0x02, 0x05, 0x09):
            self.assertEqual(self.chem(0x00, other), self.chem(0x66, other))
            self.assertEqual(self.chem(other, 0x04), self.chem(other, 0x67))
        self.assertEqual(self.chem(0x00, 0x66), view.NEUTRAL)

    def test_full_random_ratios_and_options(self):
        randomize.chem_full_random(self.snap, self.drafts,
                                   randomize.ChemOptions(bad=0, neutral=0, good=10, self_chem=True, miis=True,
                                                         unused=True), self.rng)
        self.assertTrue(all(self.chem(a, b) == view.GOOD for a in self.snap.ids for b in self.snap.ids))
        self.assertEqual(randomize.chem_full_random(self.snap, self.drafts,
                                                    randomize.ChemOptions(bad=0, neutral=0, good=0), self.rng),
                         ['No chemistry ratio set'])

    def test_asymmetric_keeps_one_byte_pairs_equal(self):
        randomize.chem_full_random(self.snap, self.drafts,
                                   randomize.ChemOptions(asymmetric=True, separate_variants=True), self.rng)
        stock = [cid for cid in range(0x30)]
        self.assertTrue(any(self.chem(a, b) != self.chem(b, a) for a in stock for b in stock))
        self.assertTrue(all(self.chem(0x66, b) == self.chem(b, 0x66) for b in stock))

    def test_colors(self):
        options = randomize.ChemOptions(colors=True, color_min=2, color_max=10)
        miis = [cid for cid in self.snap.ids if groups.mii_colour(cid) is not None]
        skip = set(groups.miis(self.snap.characters)) | set(groups.unused(self.snap.characters))
        for cid in self.snap.ids:                                        # the synthetic chemistry: all neutral first
            for m in miis:
                view.set_chem(self.snap, self.drafts, cid, m, view.NEUTRAL, True)
        self.assertTrue(randomize.chem_colors(self.snap, self.drafts, options, self.rng))
        count = {}
        for cid in self.snap.ids:
            if cid in skip:
                self.assertTrue(all(self.chem(cid, m) == view.NEUTRAL for m in miis))
                continue
            good = {groups.mii_colour(m) for m in miis if self.chem(cid, m) == view.GOOD}
            self.assertEqual(len(good), 1, cid)
            colour = good.pop()
            for m in miis:
                if groups.mii_colour(m) == colour:
                    self.assertEqual((self.chem(cid, m), self.chem(m, cid)), (view.GOOD, view.GOOD))
            count[colour] = count.get(colour, 0) + 1
        self.assertLessEqual(max(count.values()), 10)
        self.assertEqual(sum(count.values()), len(self.snap.ids) - len(skip))
        self.assertIn(0x66, {cid for cid in self.snap.ids if cid not in skip})
        randomize.chem_full_random(self.snap, self.drafts, randomize.ChemOptions(colors=True), self.rng)   # runs

    def test_graph(self):
        options = randomize.ChemOptions(graph_bad=4, graph_good=5, graph_deviation=2)
        lines = randomize.chem_graph_random(self.snap, self.drafts, options, self.rng)
        self.assertEqual(lines, ['Chem Graph Randomized'])
        found = randomize.nodes(self.snap, options)
        self.assertIn((0x00, 0x66), found)
        good, bad = [], []
        for group in found:
            for a in group:
                for b in group:
                    self.assertEqual(self.chem(a, b), view.NEUTRAL)      # no chemistry inside a group or with oneself
            first = group[0]
            row = [self.chem(first, other[0]) for other in found if other is not group]
            good.append(row.count(view.GOOD))
            bad.append(row.count(view.BAD))
            for other in found:
                for a in group:
                    for b in other:
                        self.assertEqual(self.chem(a, b), self.chem(first, other[0]))
                        self.assertEqual(self.chem(a, b), self.chem(b, a))
        self.assertTrue(all(0 <= n <= 8 for n in good), good)
        self.assertTrue(3 <= sum(good) / len(good) <= 6, good)
        self.assertTrue(2 <= sum(bad) / len(bad) <= 5, bad)

    def test_the_graph_maker(self):
        chem = randomize.graph(5, 3, 30, random.Random(7))
        for i, row in enumerate(chem):
            self.assertEqual(row[i], 0)
            self.assertTrue(all(v in (0, 1) for v in row))
            self.assertEqual(row, [chem[j][i] for j in range(len(chem))])
        self.assertTrue(all(row == [0, 0] for row in randomize.graph(0, 0, 2, random.Random(7))))
        randomize.graph(3, 0, 3, random.Random(7))                       # too dense to untangle: no failure

    def test_graph_notes_and_errors(self):
        note_self, note_asym = "Note : Can't enable self chem with graph", "Note : Can't enable assymetric chem with graph"
        lines = randomize.chem_graph_random(self.snap, self.drafts,
                                            randomize.ChemOptions(self_chem=True, asymmetric=True,
                                                                  graph_deviation=6), self.rng)
        self.assertEqual(lines, [note_self, note_asym, 'Error : Impossible to make graph, deviation is too must be '
                                                       'lower then both averages'])
        lines = randomize.chem_graph_random(self.snap, self.drafts,
                                            randomize.ChemOptions(graph_bad=20, graph_good=20, graph_deviation=20),
                                            self.rng)
        self.assertEqual(lines, ['Error : Impossible to make graph, reduce the number of chems/variance'])
        self.assertEqual(len(self.drafts), 0)
        lines = randomize.chem_graph_random(self.snap, self.drafts,
                                            randomize.ChemOptions(self_chem=True, separate_variants=True), self.rng)
        self.assertEqual(lines, [note_self, 'Chem Graph Randomized'])
        self.assertTrue(all(self.chem(cid, cid) == view.NEUTRAL for cid in range(0x40)))


class ReverseTests(Base):
    def test_reverse_chem_twice_is_the_start(self):
        for a in self.snap.ids:                                          # the synthetic chemistry also holds 3
            for b in self.snap.ids:
                if self.chem(a, b) not in (0, 1, 2):
                    view.set_chem(self.snap, self.drafts, a, b, view.GOOD, True)
        before = {pair: self.chem(*pair) for pair in self.snap.pending.chem}
        self.assertEqual(randomize.reverse_chem(self.snap, self.drafts), ['Current chem reversed !'])
        for pair, value in before.items():
            self.assertEqual(self.chem(*pair), 2 - value, pair)
        randomize.reverse_chem(self.snap, self.drafts)
        self.assertEqual({pair: self.chem(*pair) for pair in before}, before)

    def test_reverse_hand(self):
        self.set(2, 0, 1)
        self.set(2, 1, 0)
        self.assertEqual(randomize.reverse_hand(self.snap, self.drafts), ['Current handedness reversed !'])
        self.assertEqual((self.stat(2, 0), self.stat(2, 1)), (0, 1))
        self.assertEqual(self.stat(0x30, 0), 0)                          # 1 - 0x30 does not fit: kept in the storage
        randomize.reverse_hand(self.snap, self.drafts)
        self.assertEqual((self.stat(2, 0), self.stat(2, 1)), (1, 0))

    def test_reverse_stats(self):
        values = {2: 1, 4: 3, 10: 60, 11: 40, 15: 30, 22: 100, 23: 120, 28: 50, 26: 1}
        for cid in (2, 0x0B, 0x66):
            for i, value in values.items():
                self.set(cid, i, value)
        self.assertEqual(randomize.reverse_stats(self.snap, self.drafts), ['Current stats reversed !'])
        for cid in (2, 0x66):
            for i, value in values.items():
                want = (3 - value) % 3 if i == 26 else fields.REVERSE_SUMS[i] - value
                self.assertEqual(self.stat(cid, i), want, (cid, i))
        self.assertEqual(self.stat(0x0B, 11), 1)                         # Waluigi's charge size
        self.assertEqual(self.stat(0x0B, 10), 125 - 60)
        self.assertEqual(self.stat(0x40, 18), 0)                         # 10 - 0x40: kept in the storage
        self.assertEqual(self.stat(2, 5), 2)                             # not a reversed stat
        randomize.reverse_stats(self.snap, self.drafts)
        for i, value in values.items():
            self.assertEqual(self.stat(2, i), value, i)
        self.assertEqual(self.stat(0x00, 26), 0)                         # Medium stays; High and Low swap


if __name__ == '__main__':
    unittest.main()
