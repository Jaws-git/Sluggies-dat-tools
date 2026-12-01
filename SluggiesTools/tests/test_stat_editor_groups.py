"""The Stat Editor tab's characters and groups (``StatEditor/groups.py``).

The stock roster's squares are written out here as the game has them (a
square's head and its members), and checked against the Sluggers Stat
Editor's own hardcoded lists (``getRCGroup``, its dropdown groups): the groups
are derived from the roster, and must come out as the editor's on a stock one.
"""

import unittest

from SluggiesTools.Chemistry import read
from SluggiesTools.StatEditor import groups

# head -> the other members of its square; 0x47-0x4C are the unused characters
SQUARES = {0x06: (0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48), 0x0C: (0x2A, 0x4C),
           0x0D: (0x1D, 0x1E, 0x1F, 0x20, 0x49), 0x10: (0x2C, 0x2D, 0x2E, 0x2F), 0x14: (0x2B,),
           0x15: (0x16, 0x17, 0x4A), 0x18: (0x19, 0x1A), 0x1B: (0x34, 0x35), 0x21: (0x22, 0x23, 0x24),
           0x30: (0x31, 0x32, 0x33), 0x3A: (0x3B, 0x3C, 0x3D, 0x4B)}
# the editor's getRCGroup on a stock game (its variant groups, without the unused characters)
EDITOR_VARIANTS = ([6, 66, 67, 68, 69, 70], [12, 42], [13, 29, 30, 31, 32], [16, 44, 45, 46, 47], [20, 43],
                   [21, 22, 23], [24, 25, 26], [27, 52, 53], [33, 34, 35, 36], [48, 49, 50, 51], [58, 59, 60, 61])
EDITOR_UNUSED = range(71, 77)
EDITOR_MIIS = range(77, 101)


def stock(extra=()) -> list:
    family = {member: head for head, members in SQUARES.items() for member in members}
    out = [read.Character(cid, 'Mii' if cid in read.MII_IDS else f'Name {cid}', family.get(cid, cid), 'stock',
                          cid in read.MII_IDS) for cid in range(0x65)]
    return out + list(extra)


class GroupTests(unittest.TestCase):
    def test_miis_and_unused_characters(self):
        people = stock()
        self.assertEqual(groups.miis(people), list(EDITOR_MIIS))
        self.assertEqual(groups.unused(people), list(EDITOR_UNUSED))
        self.assertEqual(groups.unused(stock([read.Character(0x66, 'New', 0x66, 'new', False)])), list(EDITOR_UNUSED))

    def test_variant_groups_are_the_editors_on_a_stock_roster(self):
        people = stock()
        found = groups.variant_groups(people, with_unused=False, with_miis=False)
        several = [list(g) for g in found if len(g) > 1]
        self.assertEqual(sorted(several), sorted(EDITOR_VARIANTS))
        self.assertEqual(sorted(cid for g in found for cid in g), list(range(71)))
        self.assertEqual(len(found), 41)                              # the editor's graph nodes without variants
        with_all = groups.variant_groups(people)
        self.assertEqual(sorted(cid for g in with_all for cid in g), list(range(0x65)))
        pairs = [g for g in with_all if g[0] in EDITOR_MIIS]
        self.assertEqual(pairs, [(77 + k, 89 + k) for k in range(12)])   # the editor's [i, i + 12]
        self.assertIn((6, 66, 67, 68, 69, 70, 71, 72), with_all)         # an unused Yoshi is a Yoshi
        self.assertEqual(groups.group_of(with_all, 67)[0], 6)
        self.assertEqual(groups.group_of(with_all, 0xF0), (0xF0,))

    def test_new_ids_join_their_square_or_stand_alone(self):
        people = stock([read.Character(0x66, 'Shadow Mario', 0x00, 'new', False),
                        read.Character(0x67, 'Geno', 0x67, 'new', False)])
        found = groups.variant_groups(people)
        self.assertIn((0x00, 0x66), found)
        self.assertIn((0x67,), found)

    def test_entries(self):
        people = stock([read.Character(0x66, 'Shadow Mario', 0x00, 'new', False),
                        read.Character(0x67, 'Name 1', 0x67, 'new', False)])
        found = groups.entries(people)
        labels = groups.labels(found)
        self.assertEqual(len(labels), len(set(labels)))
        named = groups.names(people)
        self.assertEqual((named[0x01], named[0x67]), ('Name 1 (0x01)', 'Name 1 (0x67)'))    # one name twice
        self.assertEqual((named[77], named[100]), ('Red Mii (M)', 'Black Mii (F)'))
        group = groups.find(found, 'Name 0 group')
        self.assertEqual((group.ids, group.group, group.name), ((0x00, 0x66), True, 'Name 0 group'))
        at = labels.index('Name 0 group')
        self.assertEqual(labels[at + 1:at + 3], ['  Name 0', '  Shadow Mario'])
        member = groups.find(found, '  Shadow Mario')
        self.assertEqual((member.ids, member.name, member.group), ((0x66,), 'Shadow Mario', False))
        self.assertEqual(groups.find(found, 'Name 2').ids, (0x02,))                           # alone on its square
        yoshis = groups.find(found, 'Name 6 group')
        self.assertEqual(yoshis.ids, (6, 66, 67, 68, 69, 70, 71, 72))
        miis = [e for e in found if e.group and e.label.endswith(' Miis')]
        self.assertEqual(len(miis), 12)
        self.assertEqual(groups.find(found, 'Red Miis').ids, (77, 89))
        self.assertGreater(labels.index('Black Miis'), labels.index('Name 99' if 'Name 99' in labels else 'Name 9'))
        self.assertIsNone(groups.find(found, groups.PICK))
        self.assertEqual(sorted(cid for e in found if not e.group for cid in e.ids), sorted(c.id for c in people))

    def test_a_group_title_that_is_a_characters_name(self):
        people = [read.Character(0x00, 'A', 0x00, 'stock', False), read.Character(0x01, 'B', 0x00, 'stock', False),
                  read.Character(0x02, 'A group', 0x02, 'stock', False)]
        labels = groups.labels(groups.entries(people))
        self.assertEqual(labels, ['A group+', '  A', '  B', 'A group'])


if __name__ == '__main__':
    unittest.main()
