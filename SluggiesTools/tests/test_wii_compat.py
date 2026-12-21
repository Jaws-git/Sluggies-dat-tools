"""Real Wii compatibility (``wii_compat``): the status levels of a ``main.dol``, the warnings' switches, the one
popup shared with the Gecko check, and the guards."""

import os
import tempfile
import unittest
from unittest import mock

from SluggiesTools import gecko_compat, gui_grid, memory_guard, wii_compat
from SluggiesTools.Dol import dolfile
from SluggiesTools.GameOptions import game_options as go
from SluggiesTools.tests.test_game_options import synthetic_dol

STOCK = synthetic_dol()


def with_options(*keys) -> bytes:
    image = dolfile.DolImage(STOCK)
    go.apply(image, list(keys))
    return image.to_bytes()


class Game(unittest.TestCase):
    """A temporary tools folder with an output ``main.dol``; no accept flags, no root in the environment."""

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ))
        for name in (wii_compat.ACCEPT_ENV, wii_compat.ROOT_ENV, gecko_compat.ACCEPT_ENV):
            os.environ.pop(name, None)
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(self.root, wii_compat.OUTPUT_FOLDER))
        self.enterContext(mock.patch.object(wii_compat.slogger, 'info'))
        self.enterContext(mock.patch.object(wii_compat.slogger, 'warning'))

    def write(self, data: bytes):
        with open(os.path.join(self.root, wii_compat.OUTPUT_FOLDER, 'main.dol'), 'wb') as f:
            f.write(data)

    def ask(self, answer='n'):
        return self.enterContext(mock.patch.object(wii_compat.slogger, 'ask', return_value=answer))


class DolReasonTests(unittest.TestCase):
    def levels(self, data: bytes):
        return [r.level for r in wii_compat.dol_reasons(dolfile.DolImage(data))]

    def test_stock_has_none(self):
        self.assertEqual(self.levels(STOCK), [])

    def test_added_code_is_unconfirmed(self):
        reasons = wii_compat.dol_reasons(dolfile.DolImage(with_options('cpu_vs_cpu')))
        self.assertEqual([r.level for r in reasons], [wii_compat.AMBER])
        self.assertIn('game options', reasons[0].text)

    def test_player_memory_levels(self):
        self.assertEqual(len(self.levels(with_options(go.player_heap_key(48)))), 1)     # the sections only
        past = wii_compat.dol_reasons(dolfile.DolImage(with_options(go.player_heap_key(128))))
        self.assertIn('past the stock-memory budget', past[-1].text)
        big = wii_compat.dol_reasons(dolfile.DolImage(with_options(go.big_heap_key(1024))))
        self.assertEqual(big[-1].level, wii_compat.RED)                                 # Dolphin only
        self.assertIn('+1024 KB', big[-1].text)
        self.assertIn('incompatible with a real Wii', big[-1].text)


class StatusTests(Game):
    def test_no_game(self):
        self.assertIsNone(wii_compat.status(self.root))
        self.assertIsNone(wii_compat.level(self.root))
        self.assertIsNone(wii_compat.level(None))
        self.assertIsNone(wii_compat.untested_line(self.root))

    def test_levels(self):
        with (mock.patch.object(wii_compat, 'model_reasons', return_value=[]),
              mock.patch.object(wii_compat, 'sound_reasons', return_value=[])):
            self.write(STOCK)
            self.assertEqual(wii_compat.status(self.root).level, wii_compat.GREEN)
            self.assertEqual(wii_compat.untested_line(self.root), wii_compat.WII_LINE)
            self.write(with_options('cpu_vs_cpu'))
            self.assertEqual(wii_compat.status(self.root).level, wii_compat.AMBER)
            self.assertIsNone(wii_compat.untested_line(self.root))                       # nothing green left to risk
            red = wii_compat.Reason(wii_compat.RED, 'too big')
            with mock.patch.object(wii_compat, 'model_reasons', return_value=[red]):
                status = wii_compat.status(self.root)
            self.assertEqual(status.level, wii_compat.RED)
            self.assertEqual(status.reasons[0], red)                                     # worst first

    def test_a_part_that_fails_is_a_reason(self):
        self.write(STOCK)
        with (mock.patch.object(wii_compat, 'model_reasons', side_effect=ValueError('boom')),
              mock.patch.object(wii_compat, 'sound_reasons', return_value=[])):
            status = wii_compat.status(self.root)
        self.assertEqual(status.level, wii_compat.AMBER)
        self.assertIn('boom', status.reasons[0].text)

    def test_sound_archive_compare(self):
        from SluggiesTools.Sound import brsar
        vanilla, output = brsar.archive_paths(self.root)
        for path, data in ((vanilla, b'abc'), (output, b'abc')):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(data)
        self.assertEqual(wii_compat.sound_reasons(self.root), [])
        with open(output, 'wb') as f:
            f.write(b'abd')
        self.assertEqual([r.level for r in wii_compat.sound_reasons(self.root)], [wii_compat.AMBER])
        os.remove(vanilla)
        self.assertEqual(wii_compat.sound_reasons(self.root), [])                        # nothing to compare with


class WarningSwitchTests(Game):
    def test_default_on_and_saved(self):
        self.assertEqual(wii_compat.warnings(self.root), {wii_compat.WII: True, wii_compat.GECKO: True})
        wii_compat.set_warn(self.root, wii_compat.WII, False)
        self.assertEqual(wii_compat.warnings(self.root), {wii_compat.WII: False, wii_compat.GECKO: True})
        wii_compat.set_warn(self.root, wii_compat.WII, True)
        self.assertTrue(wii_compat.warnings(self.root)[wii_compat.WII])

    def test_without_a_root_everything_is_on_and_nothing_is_saved(self):
        wii_compat.set_warn(None, wii_compat.WII, False)
        self.assertTrue(wii_compat.warnings(None)[wii_compat.WII])

    def test_unreadable_file(self):
        os.makedirs(os.path.dirname(wii_compat.warn_path(self.root)))
        with open(wii_compat.warn_path(self.root), 'w') as f:
            f.write('{')
        self.assertTrue(all(wii_compat.warnings(self.root).values()))


class AskTests(Game):
    def test_one_popup_names_both_and_yes_turns_them_off(self):
        ask = self.ask('y')
        self.assertTrue(wii_compat.ask('x', gecko=True, wii=wii_compat.WII_LINE, root_dir=self.root))
        prompt = ask.call_args.args[0]
        self.assertIn(wii_compat.GECKO_LINE, prompt)
        self.assertIn(wii_compat.WII_LINE, prompt)
        self.assertEqual(ask.call_args.kwargs['kind'], 'danger')
        self.assertEqual(wii_compat.warnings(self.root), {wii_compat.WII: False, wii_compat.GECKO: False})
        self.assertTrue(wii_compat.ask('x', gecko=True, wii=wii_compat.WII_LINE, root_dir=self.root))
        ask.assert_called_once()                                                         # off: not asked again

    def test_no_keeps_the_warnings(self):
        self.ask('n')
        self.assertFalse(wii_compat.ask('x', gecko=True, root_dir=self.root))
        self.assertTrue(wii_compat.warnings(self.root)[wii_compat.GECKO])
        with mock.patch.object(wii_compat.slogger, 'ask', side_effect=EOFError):
            self.assertFalse(wii_compat.ask('x', gecko=True, root_dir=self.root))

    def test_only_the_warnings_still_on_are_shown(self):
        wii_compat.set_warn(self.root, wii_compat.GECKO, False)
        ask = self.ask('y')
        self.assertTrue(wii_compat.ask('x', gecko=True, wii=wii_compat.WII_LINE, root_dir=self.root))
        self.assertNotIn(wii_compat.GECKO_LINE, ask.call_args.args[0])
        self.assertFalse(wii_compat.warnings(self.root)[wii_compat.WII])

    def test_nothing_at_stake(self):
        ask = self.ask('n')
        self.assertTrue(wii_compat.ask('x', root_dir=self.root))
        ask.assert_not_called()


class GuardTests(Game):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(wii_compat, 'model_reasons', return_value=[]))

    def test_models_ask_only_on_a_green_game(self):
        self.write(STOCK)
        ask = self.ask('n')
        self.assertFalse(wii_compat.guard_models('the model patch', self.root))
        ask.assert_called_once()
        self.write(with_options('cpu_vs_cpu'))
        self.assertTrue(wii_compat.guard_models('the model patch', self.root))
        ask.assert_called_once()

    def test_models_accepted_or_off(self):
        self.write(STOCK)
        ask = self.ask('n')
        wii_compat.set_warn(self.root, wii_compat.WII, False)
        self.assertTrue(wii_compat.guard_models('x', self.root))
        wii_compat.set_warn(self.root, wii_compat.WII, True)
        wii_compat.accept()
        self.assertTrue(wii_compat.guard_models('x', self.root))
        ask.assert_not_called()

    def test_chain(self):
        self.write(STOCK)
        ask = self.ask('n')
        quiet = [('--patch', 'a.sluggie', '--target-id', '0x01', '--validate-only'), ('--apply-stat-edits', 'e'),
                 ('--patch', 'inplace.sluggie')]
        self.assertTrue(wii_compat.guard_chain(quiet, 'x', self.root, patch_writes=lambda args: False))
        ask.assert_not_called()
        for command in (('--patch', 'a.sluggie', '--target-id', '0x01'), ('--write-slot-blocks', '0x01', 'h', 'l')):
            self.assertFalse(wii_compat.guard_chain([command], 'x', self.root))
        self.assertFalse(wii_compat.guard_chain([('--patch', 'hs.sluggie')], 'x', self.root,
                                                patch_writes=lambda args: True))

    def test_over_a_consoles_memory(self):
        self.write(with_options('cpu_vs_cpu'))                                           # amber
        ask = self.ask('n')
        self.assertTrue(wii_compat.guard_over([], 'x', self.root))
        self.assertFalse(wii_compat.guard_over(['Mario'], 'x', self.root))
        self.assertIn('Mario', ask.call_args.args[0])
        red = wii_compat.Reason(wii_compat.RED, 'too big')
        with mock.patch.object(wii_compat, 'model_reasons', return_value=[red]):
            self.assertTrue(wii_compat.guard_over(['Luigi'], 'x', self.root))            # red already
        self.write(with_options(go.big_heap_key(1024)))                                  # red: a 128 MB level
        self.assertTrue(wii_compat.guard_over(['Peach'], 'x', self.root))
        ask.assert_called_once()


class GeckoPopupTests(Game):
    """``gecko_compat`` asks through the shared popup and records the lines for the GUI's summaries."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(wii_compat, 'model_reasons', return_value=[]))
        self.enterContext(mock.patch.object(gecko_compat.slogger, 'error', create=True))

    def test_confirm_adds_the_wii_line_on_a_green_game(self):
        self.write(STOCK)
        os.environ[wii_compat.ROOT_ENV] = self.root
        ask = self.ask('y')
        self.assertTrue(gecko_compat.confirm('the game options'))
        self.assertIn(wii_compat.WII_LINE, ask.call_args.args[0])
        self.assertEqual(wii_compat.warnings(self.root), {wii_compat.WII: False, wii_compat.GECKO: False})

    def test_confirm_with_the_warning_off_goes_on(self):
        self.write(with_options('cpu_vs_cpu'))
        os.environ[wii_compat.ROOT_ENV] = self.root
        wii_compat.set_warn(self.root, wii_compat.GECKO, False)
        ask = self.ask('n')
        self.assertTrue(gecko_compat.confirm('the game options'))
        ask.assert_not_called()

    def test_record(self):
        self.write(STOCK)
        gecko_compat.record(self.root, 'the slot edits')
        details = gecko_compat.read_details(self.root)
        self.assertEqual(gecko_compat.warning_lines(details), [wii_compat.GECKO_LINE, wii_compat.WII_LINE])
        self.assertEqual(gecko_compat.warning_kinds(details), [wii_compat.GECKO, wii_compat.WII])
        dialog = gui_grid.with_gecko_warning(gui_grid.SlotDialog('t', [('verdict', gui_grid.TEXT)], True), details)
        self.assertEqual([text for text, _kind in dialog.lines],
                         [wii_compat.GECKO_LINE, wii_compat.WII_LINE, 'verdict'])
        self.assertEqual(dialog.compat_kinds, (wii_compat.GECKO, wii_compat.WII))

    def test_record_with_the_warnings_off(self):
        self.write(with_options('cpu_vs_cpu'))                                           # no Wii line: not green
        wii_compat.set_warn(self.root, wii_compat.GECKO, False)
        gecko_compat.record(self.root, 'the slot edits')
        self.assertEqual(gecko_compat.read_details(self.root), {})

    def test_plain_true_is_the_gecko_line(self):
        self.assertEqual(gecko_compat.warning_lines(True), [gecko_compat.WARNING])
        self.assertEqual(gecko_compat.warning_kinds(True), [wii_compat.GECKO])


class MemoryGuardTests(Game):
    """``memory_guard.guard`` with a 128 MB level: a character over the stock-memory heap but within the level."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(wii_compat, 'model_reasons', return_value=[]))
        self.write(with_options(go.big_heap_key(1024)))
        stock = go.PLAYER_HEAP_STOCK
        self.section = {'0x01': {'name': 'Mario', 'after': {'0': stock + 200 * 1024, '1': 1000, '2': 1000}}}

    def test_a_128_mb_level_does_not_ask_about_the_wii(self):
        # The level itself makes the game incompatible with a console (red), so there is nothing more to warn of.
        ask = self.ask('n')
        self.assertTrue(memory_guard.guard(self.section, 'the slot edits', self.root))
        ask.assert_not_called()

    def test_dry_run_and_small_characters_do_not_ask(self):
        ask = self.ask('n')
        self.assertTrue(memory_guard.guard(self.section, 'the slot edits', self.root, dry_run=True))
        small = {'0x01': {'name': 'Mario', 'after': {'0': 1000, '1': 1000}}}
        self.assertTrue(memory_guard.guard(small, 'the slot edits', self.root))
        ask.assert_not_called()


if __name__ == '__main__':
    unittest.main()
