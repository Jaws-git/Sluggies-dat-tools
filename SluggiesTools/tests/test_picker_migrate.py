"""Teams of the MSS-AutoTeam autopicker read as ours (``AutoPicker/migrate.py``)."""

import json
import os
import tempfile
import unittest

from SluggiesTools.AutoPicker import migrate
from SluggiesTools.AutoPicker import miis as M
from SluggiesTools.AutoPicker import teams as T

MIIS = [M.Mii(0, 'Guest', bytes.fromhex('4000000011111111'), False, 0),          # not listed by the tool
        M.Mii(1, 'Ann', bytes.fromhex('8000000122222222'), True, 3),
        M.Mii(2, 'Bob', bytes.fromhex('8000000233333333'), False, 5)]


def entries(ids, bats=None):
    bats = bats or range(9)
    return [[cid, bat, k] for k, (cid, bat) in enumerate(zip(ids, bats))]


class ConvertTests(unittest.TestCase):
    def test_batting_order_positions_and_captain(self):
        team, notes = migrate.convert('A', entries([0, 2, 4, 3, 5, 6, 9, 10, 11], [8, 0, 1, 2, 3, 4, 5, 6, 7]))
        self.assertEqual(notes, [])
        self.assertEqual(team.captain, 0)
        self.assertEqual([p.id for p in team.lineup], [2, 4, 3, 5, 6, 9, 10, 11, 0])
        self.assertEqual([p.position for p in team.lineup], [1, 2, 3, 4, 5, 6, 7, 8, 0])
        self.assertEqual(team.problems(), [])
        self.assertEqual((team.bench, team.dh, any(p.star for p in team.lineup)), ([], None, False))

    def test_miis_are_the_listed_ones_by_number(self):
        team, notes = migrate.convert('A', entries([0, 78, 4, 3, 5, 77, 9, 10, 11]), database=MIIS)
        self.assertEqual(notes, [])
        bob, ann = team.lineup[1], team.lineup[5]
        self.assertEqual((ann.mii, ann.mii_id, ann.id), ('Ann', '8000000122222222', MIIS[1].type_id))
        self.assertEqual((bob.mii, bob.id), ('Bob', MIIS[2].type_id))

    def test_a_mii_that_is_not_there_is_left_to_choose(self):
        team, notes = migrate.convert('A', entries([0, 79, 4, 3, 5, 6, 9, 10, 11]), database=MIIS)
        self.assertTrue(team.lineup[1].is_mii)
        self.assertEqual(team.lineup[1].mii, '')
        self.assertIn('Mii number 3', notes[0])

    def test_a_mii_first_gives_the_seat_to_the_next_player(self):
        team, notes = migrate.convert('A', entries([77, 2, 4, 3, 5, 6, 9, 10, 11]), database=MIIS)
        self.assertEqual(team.captain, 2)
        self.assertIn('first player is a Mii', notes[0])

    def test_a_longer_character_list_moves_the_first_mii(self):
        team, _notes = migrate.convert('A', entries([0, 0x66, 4, 3, 5, 6, 9, 10, 0x68]), base=0x68, database=MIIS)
        self.assertEqual(team.lineup[1].id, 0x66)
        self.assertEqual(team.lineup[8].mii, 'Ann')

    def test_bad_teams_are_refused(self):
        for raw in (entries([0] * 8), [[0, 0]] * 9, entries([0] * 9, [9] * 9),
                    [[0x50, k, k] for k in range(9)], [[77, k, k] for k in range(9)]):
            with self.assertRaises(T.TeamError):
                migrate.convert('A', raw)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'teams.json')

    def write(self, doc, name='teams.json'):
        with open(os.path.join(self.tmp.name, name), 'w', encoding='utf-8') as f:
            json.dump(doc, f)

    def test_read_and_add(self):
        ids = [0, 2, 4, 3, 5, 6, 9, 10, 11]
        self.write({'teams': [entries(ids), entries(ids[::-1])], 'team_names': ['Reds', 'Blues']})
        new, notes = migrate.read(self.path)
        self.assertEqual(([t.name for t in new], notes), (['Reds', 'Blues'], []))
        teams = [T.Team('reds', 0)]
        added = migrate.add(teams, new)
        self.assertEqual([t.name for t in teams], ['reds', 'Reds 2', 'Blues'])
        self.assertEqual(len(added), 2)
        out = os.path.join(self.tmp.name, 'out' + T.EXTENSION)
        T.save(out, teams[1:])
        self.assertEqual([t.name for t in T.load(out)], ['Reds 2', 'Blues'])

    def test_the_character_list_beside_the_file_sets_the_first_mii(self):
        self.assertEqual(migrate.mii_base(self.path), migrate.STOCK_CHARACTERS)
        self.write({'characters': ['x'] * 0x68}, 'characters.json')
        self.assertEqual(migrate.mii_base(self.path), 0x68)

    def test_other_files_are_refused(self):
        for doc in ({'format': T.FORMAT, 'version': 1, 'teams': []}, {'teams': [[]], 'team_names': []}, [1, 2]):
            self.write(doc)
            with self.assertRaises(T.TeamError):
                migrate.read(self.path)
        with self.assertRaises(T.TeamError):
            migrate.read(os.path.join(self.tmp.name, 'missing.json'))


if __name__ == '__main__':
    unittest.main()
