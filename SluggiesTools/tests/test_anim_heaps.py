"""Animation bank heaps (``anim_heaps``): the table a game's banks need, its game heap cost, what is refused."""

import struct
import unittest
from unittest import mock

from SluggiesTools import anim_heaps as ah

FIELDING = 1_046_272             # the bank that crashed on the stock heap and played with a raised one (2026-12-15)
STOCK_LARGEST = {6: 902_800, 7: 1_451_270, 8: 598_712, 9: 647_358, 10: 112_314, 11: 603_508, 12: 1_099_868,
                 13: 53_586}


class FakeImage:
    def __init__(self, table=ah.STOCK):
        self.data = bytearray(struct.pack(f'>{len(ah.FILES)}I', *table))
        self.writes = 0

    def read(self, address, size):
        offset = address - ah.TABLE
        return bytes(self.data[offset:offset + size])

    def write(self, address, blob):
        offset = address - ah.TABLE
        self.data[offset:offset + len(blob)] = blob
        self.writes += 1


def game(largest, tested=ah.TESTED, limit=ah.LIMIT, big=False):
    """Patches for a game whose largest banks and game heap budget are these."""
    return (mock.patch.object(ah, 'largest', lambda image: dict(largest)),
            mock.patch.object(ah, 'budget', lambda image: ah.Budget(tested, limit, big)))


class TableTests(unittest.TestCase):
    def test_the_stock_game_keeps_the_stock_table(self):
        self.assertEqual(ah.wanted(STOCK_LARGEST), ah.STOCK)
        self.assertEqual(ah.wanted({}), ah.STOCK)
        self.assertEqual(ah.cost(ah.STOCK), 0)

    def test_a_bigger_bank_raises_only_its_heap(self):
        table = ah.wanted(STOCK_LARGEST | {6: FIELDING})
        self.assertEqual(table[1:], ah.STOCK[1:])
        self.assertEqual(table[0] % ah.ALIGN, 0)
        self.assertGreaterEqual(table[0], FIELDING + ah.OVERHEAD)
        self.assertLess(table[0], FIELDING + ah.OVERHEAD + ah.ALIGN)
        self.assertEqual(ah.cost(table), 9 * (table[0] - ah.STOCK[0]))

    def test_a_bank_just_past_the_stock_slack_raises(self):
        self.assertTrue(ah.fits_stock(9, ah.STOCK[3] - ah.STOCK_SLACK))
        self.assertFalse(ah.fits_stock(9, ah.STOCK[3] - ah.STOCK_SLACK + 1))
        self.assertGreater(ah.wanted({9: ah.STOCK[3] - ah.STOCK_SLACK + 1})[3], ah.STOCK[3])

    def test_bank_14_has_no_heap(self):
        self.assertTrue(ah.fits_stock(14, 50_000_000))
        self.assertEqual(ah.bank_problem(None, 14, 50_000_000), (None, None))


class SyncTests(unittest.TestCase):
    def test_raises_and_returns_to_stock(self):
        image = FakeImage()
        with game(STOCK_LARGEST | {6: FIELDING})[0]:
            changes = ah.sync(image)
            self.assertEqual([(f, old) for f, old, _new in changes], [(6, ah.STOCK[0])])
            self.assertEqual(ah.sizes(image)[0], changes[0][2])
            self.assertEqual(ah.sync(image), [])
            self.assertEqual(image.writes, 1)                    # a table that is right is not written again
        with game(STOCK_LARGEST)[0]:
            self.assertEqual(ah.sync(image)[0][2], ah.STOCK[0])
            self.assertEqual(ah.sizes(image), ah.STOCK)


class BankProblemTests(unittest.TestCase):
    def check(self, file, length, **kw):
        largest, room = game(kw.pop('largest', STOCK_LARGEST), **kw)
        with largest, room:
            return ah.bank_problem(FakeImage(), file, length)

    def test_a_bank_the_stock_heap_holds_is_silent(self):
        self.assertEqual(self.check(6, 710_018), (None, None))

    def test_a_raised_heap_inside_the_measured_room_is_noted(self):
        error, warning = self.check(10, 150_000)                 # 1 heap, about 38 KB
        self.assertIsNone(error)
        self.assertIn('raises that heap', warning)
        self.assertNotIn('may', warning)

    def test_past_the_measured_room_warns(self):
        error, warning = self.check(6, FIELDING)                 # 9 heaps, about 1.3 MB: played
        self.assertIsNone(error)
        self.assertIn('It may crash in a busy moment', warning)

    def test_past_the_game_heap_is_refused(self):
        error, warning = self.check(6, 1_300_000)                # 9 heaps, about 3.5 MB
        self.assertIsNone(warning)
        self.assertIn('the game would crash in a match', error)

    def test_other_raised_heaps_count(self):
        largest = STOCK_LARGEST | {6: FIELDING}
        self.assertIsNone(self.check(7, 1_600_000, largest=dict(STOCK_LARGEST))[0])
        self.assertIsNotNone(self.check(7, 1_800_000, largest=largest)[0])

    def test_the_memory_override_gives_room(self):
        error, warning = self.check(6, 1_300_000, tested=ah.TESTED + ah.BIG_MEMORY, limit=ah.LIMIT + ah.BIG_MEMORY,
                                    big=True)
        self.assertIsNone(error)
        self.assertIn('128 MB MEM2 override', warning)


if __name__ == '__main__':
    unittest.main()
