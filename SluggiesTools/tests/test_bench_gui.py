"""The Bench Players tab's helpers (grid_game_options through gui_grid) and the planner's bench step."""

import unittest

from SluggiesTools import gui_grid


class BenchTests(unittest.TestCase):
    def test_status_and_buttons(self):
        status, button = gui_grid.bench_status, gui_grid.bench_button
        self.assertEqual(status(None), ('Bench players: unknown', None))
        self.assertEqual(status({'squares': []}), ('Bench players: unknown', None))      # an older reader's state
        self.assertEqual(status({'bench': None}), ('Bench players: disabled', False))
        self.assertEqual(status({'bench': {'slots': 5, 'dh': True}}),
                         ('Bench players: 5 slots per team, with designated hitter', True))
        self.assertEqual(status({'bench': {'slots': 1, 'dh': False}}),
                         ('Bench players: 1 slot per team, no designated hitter', True))
        self.assertEqual(button(None), (gui_grid.BENCH_ENABLE, True))
        self.assertEqual(button({'bench': {'slots': 3, 'dh': True}}), (gui_grid.BENCH_DISABLE, False))
        pending = gui_grid.PendingEdits()
        pending.edits = [gui_grid.bench_edit(7, False)]
        self.assertEqual(status({'bench': None}, pending),
                         ('Bench players: disabled (pending: 7 slots per team, no designated hitter)', False))
        self.assertEqual(button({'bench': None}, pending), (gui_grid.BENCH_DISABLE, False))
        self.assertEqual(gui_grid.staged_bench(pending), {'slots': 7, 'dh': False})
        change, off, on5 = gui_grid.bench_change, {'bench': None}, {'bench': {'slots': 5, 'dh': True}}
        self.assertIsNone(change(off, pending, 7, False))                       # the controls show the staged bench
        self.assertEqual(change(off, pending, 5, True)['file'], 'on:5:dh')     # staged on: the slider restages
        self.assertEqual(change(off, None, 9, True, True)['file'], 'on:7:dh')  # the button turns it on, clamped
        self.assertIsNone(change(off, None, 3, True))                          # off: the slider stages nothing
        self.assertEqual(change(off, pending, 3, True, False), gui_grid.BENCH_DISCARD)    # off again, as the game
        self.assertEqual(change(on5, None, 3, False)['file'], 'on:3:nodh')
        self.assertEqual(change(on5, None, 3, False, False)['file'], 'off')
        self.assertIsNone(change(on5, None, 5, True))                          # what the game has, nothing pending
        self.assertEqual(change(on5, pending, 5, True), gui_grid.BENCH_DISCARD)    # back to the game: dropped
        self.assertEqual(change(None, None, 4, False, True)['file'], 'on:4:nodh')  # an unknown game always stages
        pending.edits = [gui_grid.bench_edit(None)]
        self.assertIsNone(gui_grid.staged_bench(pending))
        self.assertEqual(status({'bench': {'slots': 5, 'dh': True}}, pending),
                         ('Bench players: 5 slots per team, with designated hitter (pending: disabled)', True))
        self.assertEqual(gui_grid._edit_title(gui_grid.bench_edit(5, True)),
                         'Pending: bench players 5 slots, designated hitter')
        self.assertEqual(gui_grid._edit_title(gui_grid.bench_edit(None)), 'Pending: bench players off')
        self.assertEqual(gui_grid.edit_who(None, gui_grid.GAME_WIDE, gui_grid.BENCH), 'Bench players')
        self.assertTrue(gui_grid.chain_writes([('--bench', '5', '--dh')]))
        self.assertTrue(gui_grid.chain_writes([('--bench-off',)]))

    def test_planner(self):
        from SluggiesTools.Bench import layout
        from SluggiesTools.Roster import slot_plan
        self.assertEqual(gui_grid.BENCH, slot_plan.BENCH)
        self.assertEqual((gui_grid.BENCH_MAX_SLOTS, slot_plan.BENCH_MAX_SLOTS), (layout.MAX_BENCH, layout.MAX_BENCH))
        self.assertEqual(gui_grid.BENCH_DEFAULT_SLOTS, layout.DEFAULT_BENCH)
        self.assertIn(gui_grid.BENCH, gui_grid.GAME_OPS)
        self.assertEqual(gui_grid.GAME_OPS, slot_plan.GAME_OPS)

        class Env(slot_plan.Env):
            def bench(self):
                return {'slots': 5, 'dh': True}

        def plan(items):
            return slot_plan.plan_batch({'characters': [], 'squares': []}, {}, slot_plan.parse_edits(items), Env(),
                                        'state.json')
        b = plan([gui_grid.bench_edit(3, False)])
        self.assertTrue(b.ok, b.refused)
        self.assertEqual(b.commands, [('--bench', '3', '--no-dh'), ('--roster-state',)])
        b = plan([gui_grid.bench_edit(3, False), gui_grid.bench_edit(None)])        # the last one wins
        self.assertEqual(b.commands, [('--bench-off',), ('--roster-state',)])
        b = plan([gui_grid.bench_edit(None), gui_grid.bench_edit(5, True)])         # back to what the game has
        self.assertEqual((b.commands, [p.action for _e, p in b.skipped]), ([], ['bench']))
        on = {'op': 'game_option', 'id': '0xFF', 'file': 'on:cpu_vs_cpu'}
        b = plan([gui_grid.bench_edit(2, True), on])
        self.assertEqual(b.commands, [('--game-options', '--on', 'cpu_vs_cpu'), ('--bench', '2', '--dh'),
                                      ('--roster-state',)])
        b = plan([dict(gui_grid.bench_edit(2, True), file='on:9:dh')])
        self.assertTrue(b.refused)
        with self.assertRaises(slot_plan.PlanError):
            slot_plan.parse_edits([{'op': 'bench'}])
        self.assertEqual(slot_plan.parse_bench('on:7:nodh'), {'slots': 7, 'dh': False})
        self.assertIsNone(slot_plan.parse_bench('off'))


if __name__ == '__main__':
    unittest.main()
