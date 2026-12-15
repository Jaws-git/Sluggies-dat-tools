"""The auto team picker's tool side: team files, start check, hotkey, Dolphin's configuration, the link to the
running game (a fake RAM built on a synthetic DOL) and the picker itself."""

import dataclasses
import json
import os
import struct
import tempfile
import unittest
from unittest import mock

from SluggiesTools import unpack_game
from SluggiesTools.AutoPicker import block as B
from SluggiesTools.AutoPicker import check as K
from SluggiesTools.AutoPicker import code as C
from SluggiesTools.AutoPicker import dolphin_config as D
from SluggiesTools.AutoPicker import hotkey as H
from SluggiesTools.AutoPicker import link as L
from SluggiesTools.AutoPicker import miis as M
from SluggiesTools.AutoPicker import picker as P
from SluggiesTools.AutoPicker import session as S
from SluggiesTools.AutoPicker import teams as T
from SluggiesTools.AutoPicker import view as V
from SluggiesTools.Dol import dolfile
from SluggiesTools.GameOptions import game_options as go
from SluggiesTools.tests.test_game_options import synthetic_dol

CAPTAINS = (0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x09, 0x0A, 0x0B, 0x11, 0x13)
MII = 0x4D


def team(name='Away', captain=0x00, others=(0x04, 0x17, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x1C), **changes) -> T.Team:
    lineup = [T.Player(cid, position) for position, cid in enumerate((captain, *others))]
    return dataclasses.replace(T.Team(name, captain, lineup), **changes)


def home(captain=0x01, others=(0x05, 0x34, 0x3F, 0x08, 0x41, 0x39, 0x1D, 0x0F), **changes) -> T.Team:
    return team('Home', captain, others, **changes)


def led_by(side: T.Team, captain: int) -> T.Team:
    """``side`` with another captain, its batting order unchanged."""
    return dataclasses.replace(side, captain=captain)


def match(**changes) -> T.Match:
    return dataclasses.replace(T.Match(team(), home()), **changes)


def game(**changes) -> K.Game:
    characters = {cid: f'Character {cid}' for cid in (*range(0x4D), 0x66, 0x67)}
    return dataclasses.replace(K.Game(characters, CAPTAINS), **changes)


# ---------------------------------------------------------------------------------------------------- teams

class TeamTests(unittest.TestCase):
    def test_a_team_file_reads_back_as_written(self):
        teams = [team(bench=[T.Player(0x10, star=True)], dh=T.DH_PITCHER), home(dh=0x05)]
        teams[0].lineup[3] = T.Player(MII, 3, False, 'Gerno')
        teams[0].lineup[4].star = True
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'x' + T.EXTENSION)
            T.save(path, teams)
            self.assertEqual(T.load(path), teams)
            with open(path, encoding='utf-8') as f:
                doc = json.load(f)
        self.assertEqual((doc['format'], doc['version']), (T.FORMAT, T.VERSION))
        self.assertEqual(doc['teams'][0]['lineup'][3], {'id': MII, 'position': '2B', 'star': False, 'mii': 'Gerno'})
        self.assertEqual(doc['teams'][0]['bench'], [{'id': 0x10, 'star': True}])

    def test_ids_and_positions_are_read_in_both_spellings(self):
        raw = team().to_dict()
        raw['captain'] = '0x00'
        raw['lineup'][1].update(id='0x04', position=1)
        raw['lineup'][2]['position'] = 'c'.replace('c', '1b')
        self.assertEqual(T.Team.from_dict(raw), team())

    def test_what_is_not_a_team_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'x.json')
            for doc, message in (('{', 'cannot be read'), ('{"format": "other"}', 'not a team file'),
                                 (json.dumps({'format': T.FORMAT, 'version': 99, 'teams': []}), 'version 99'),
                                 (json.dumps({'format': T.FORMAT, 'version': 1}), 'no teams')):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(doc)
                with self.assertRaisesRegex(T.TeamError, message):
                    T.load(path)
            T.save(path, [team(), team(name='away')])
            with self.assertRaisesRegex(T.TeamError, 'more than one team'):
                T.load(path)
            with self.assertRaisesRegex(T.TeamError, 'cannot be read'):
                T.load(os.path.join(tmp, 'missing'))

    def test_bad_values_name_their_team(self):
        for change, message in ((lambda r: r['lineup'][0].update(id='Mario'), 'not a character id'),
                                (lambda r: r['lineup'][0].update(id=True), 'not a character id'),
                                (lambda r: r['lineup'][0].update(id=-1), 'out of range'),
                                (lambda r: r['lineup'][0].update(position='DH'), 'fielding position'),
                                (lambda r: r.update(lineup='x'), 'list of players'),
                                (lambda r: r.update(dh='both'), 'designated hitter')):
            raw = team().to_dict()
            change(raw)
            with self.assertRaisesRegex(T.TeamError, 'team "Away".*' + message):
                T.Team.from_dict(raw)
        with self.assertRaisesRegex(T.TeamError, 'needs a name'):
            T.Team.from_dict({'name': ' ', 'captain': 0})

    def test_problems_of_an_unfinished_team(self):
        self.assertEqual(team().problems(), [])
        short = team()
        del short.lineup[8]
        self.assertIn('8 players', short.problems()[0])
        twice = team()
        twice.lineup[8].position = 0
        self.assertEqual(twice.problems(), ['no player at RF'])
        self.assertEqual(led_by(team(), 0x02).problems(), ['the captain is not in the batting order'])
        self.assertEqual(led_by(team(), MII).problems(), ['a Mii cannot be the captain'])
        self.assertEqual(team(bench=[T.Player(MII)]).problems(), [])                 # a Mii may sit on the bench
        self.assertIn('at most 7', team(bench=[T.Player(0x30 + k) for k in range(8)]).problems()[0])
        self.assertIn('designated hitter', team(dh=0x30).problems()[0])
        self.assertEqual(team(dh=0x04).problems(), [])

    def test_roster_is_the_lineup_without_one_captain(self):
        self.assertEqual([p.id for p in team().roster()], [0x04, 0x17, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x1C])
        nine = team(others=(0x00,) * 8)
        self.assertEqual([p.id for p in nine.roster()], [0x00] * 8)
        late = team()
        late.lineup.reverse()                        # the captain bats last
        self.assertEqual([p.id for p in late.roster()], [0x1C, 0x43, 0x0E, 0x19, 0x27, 0x14, 0x17, 0x04])

    def test_match_problems(self):
        self.assertEqual(match().problems(), [])
        self.assertEqual(match(stadium=1).problems(), ['Bowser Castle has no day game'])
        self.assertEqual(match(stadium=1, night=True).problems(), [])
        self.assertEqual(match(stadium=8, night=True).problems(), ['Bowser Jr. Playroom has no night game'])
        self.assertIn('stadium 9', match(stadium=9).problems()[0])
        self.assertIn('4 innings', match(innings=4).problems()[0])
        self.assertIn('controller mode', match(mode='p2').problems()[0])
        self.assertIn('CPU level', match(level='hard').problems()[0])
        self.assertEqual(match(home=led_by(home(), 0x02)).problems(),
                         ['home team "Home": the captain is not in the batting order'])

    def test_settings_round_trip_and_name_their_teams(self):
        settings = T.Settings('teams' + T.EXTENSION, 'away', 'HOME', 'pvp', 3, True, True, 5, False, False, False,
                              'custom', 'Alt+F8')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'settings.json')
            T.save_settings(path, settings)
            self.assertEqual(T.load_settings(path), settings)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({**settings.to_dict(), 'night': 1}, f)
            with self.assertRaisesRegex(T.TeamError, 'night'):
                T.load_settings(path)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'format': 'x'}, f)
            with self.assertRaisesRegex(T.TeamError, 'not a team picker settings'):
                T.load_settings(path)
        m = settings.match([team(), home()])
        self.assertEqual((m.away.name, m.home.name, m.mode, m.stadium, m.night, m.home_bats_first, m.innings,
                          m.mercy, m.stars, m.items, m.level),
                         ('Away', 'Home', 'pvp', 3, True, True, 5, False, False, False, 'custom'))
        with self.assertRaisesRegex(T.TeamError, 'no team called "Third"'):
            dataclasses.replace(settings, home='Third').match([team(), home()])
        with self.assertRaisesRegex(T.TeamError, 'not chosen'):
            T.Settings().match([team()])


# ---------------------------------------------------------------------------------------------- start check

class CheckTests(unittest.TestCase):
    def test_a_stock_match_fits_a_stock_game(self):
        self.assertEqual(K.refusals(match(), game()), [])

    def test_characters_captains_bench_and_dh_must_be_in_the_game(self):
        for m, g, message in (
                (match(away=team(others=(0x04, 0x17, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x70))), game(),
                 'away team "Away": the game has no character 0x70'),
                (match(home=home(captain=0x07)), game(),
                 'home team "Home": Character 7 is not one of the game\'s captains'),
                (match(away=team(bench=[T.Player(0x10)])), game(), 'the game has no bench'),
                (match(away=team(bench=[T.Player(0x10), T.Player(0x11)])), game(bench=1), "the game's bench has 1"),
                (match(away=team(dh=T.DH_PITCHER)), game(bench=2), 'a designated hitter is set, the game has none'),
                (match(level='custom'), game(), 'the custom CPU level is not in the game')):
            self.assertIn(message, ' / '.join(K.refusals(m, g)))
        self.assertEqual(K.refusals(match(away=team(bench=[T.Player(0x10)], dh=T.DH_OFF)), game(bench=1)), [])
        self.assertEqual(K.refusals(match(level='custom'), game(custom_cpu=True)), [])
        self.assertEqual(K.refusals(match(away=team(others=(0x04, 0x17, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x66))),
                                    game()), [])

    def test_the_match_s_own_problems_refuse_it(self):
        self.assertEqual(K.refusals(match(stadium=1), game()), ['Bowser Castle has no day game'])

    def test_duplicates_need_their_game_option(self):
        both = match(home=home(others=(0x05, 0x34, 0x3F, 0x08, 0x41, 0x39, 0x1D, 0x04)))     # 0x04 on both teams
        self.assertEqual(K.refusals(both, game()),
                         ['picked more than once: Character 4 (needs the game option "Duplicate characters")'])
        self.assertEqual(K.refusals(both, game(options=('duplicate_characters',))), [])
        self.assertNotEqual(K.refusals(both, game(options=('duplicate_captains',))), [])
        nine = match(away=team(others=(0x00,) * 8))
        self.assertNotEqual(K.refusals(nine, game()), [])
        self.assertEqual(K.refusals(nine, game(options=('duplicate_captains',))), [])
        bench = match(away=team(bench=[T.Player(0x05)]))                                    # on the other lineup
        self.assertNotEqual(K.refusals(bench, game(bench=1)), [])
        miis = match(away=team(others=(MII, MII, 0x14, 0x27, 0x19, 0x0E, 0x43, 0x1C)))      # two Miis of one type
        self.assertEqual(K.refusals(miis, game()), [])

    def test_the_matchday_sends_its_next_fixture(self):
        teams = [team(), home(), team(name='Third')]
        s = T.Settings(away=teams[0].name, home=teams[1].name, stadium=3, innings=3)
        V.queue_add(s)
        s.away, s.stadium, s.night = 'Third', 1, True
        V.queue_add(s)
        s.away, s.stadium, s.night = teams[1].name, 0, False            # the Match page moved on
        self.assertEqual(s.match(teams).away.name, teams[1].name)        # the matchday is off
        s.queue_on = True
        first = s.match(teams)
        self.assertEqual((first.away.name, first.home.name, first.stadium, first.innings),
                         (teams[0].name, teams[1].name, 3, 3))
        self.assertTrue(V.queue_advance(s))
        second = s.match(teams)
        self.assertEqual((second.away.name, second.stadium, second.night), ('Third', 1, True))
        self.assertEqual([state for _t, state, _p in V.queue_rows(s, teams)], ['played', 'next'])
        self.assertEqual(V.queue_rows(s, teams[:2])[1][2], 'no team called "Third"')
        again = T.Settings.from_dict(json.loads(json.dumps(s.to_dict())))
        self.assertEqual((again.queue, again.queue_on, again.queue_at), (s.queue, True, 1))
        self.assertTrue(V.queue_advance(s))
        self.assertFalse(V.queue_advance(s))
        self.assertIn('matchday is over', V.match_or_reason(s, teams))
        V.queue_move(s, 0, 1)
        self.assertEqual(s.queue[0]['away'], 'Third')
        V.queue_remove(s, 0)
        self.assertEqual((len(s.queue), s.queue_at), (1, 1))
        with self.assertRaisesRegex(T.TeamError, 'matchday entry'):
            T.Settings.from_dict({**s.to_dict(), 'queue': [{'away': 'x'}]})

    def test_matchup_for_the_block(self):
        m = match(mode='p1home', stadium=3, night=True, home_bats_first=True, innings=3, mercy=False, items=False,
                  level='pro')
        m.away.lineup.reverse()
        m.away.lineup[0].star = True
        out = K.matchup(m, game())
        self.assertEqual((out.mode, out.stadium, out.night, out.first_bat, out.mercy, out.innings, out.stars,
                          out.items, out.level, out.stop_roster, out.bench_n),
                         ('p1home', 3, True, 1, False, 3, True, False, 1, False, 0))
        self.assertFalse(out.stop_order)
        m.stop = 'order'
        self.assertTrue(K.matchup(m, game()).stop_order)
        m.stop = 'roster'
        self.assertIn('stop on screen', ' '.join(m.problems()))
        self.assertEqual(T.Settings.from_dict(T.Settings(stop='order').to_dict()).stop, 'order')
        away, home_ = out.teams
        self.assertEqual((away.captain, home_.captain), (0, 1))
        self.assertEqual(away.roster, [0x1C, 0x43, 0x0E, 0x19, 0x27, 0x14, 0x17, 0x04])
        self.assertEqual(away.lineup[0], (0x1C, 8, True))
        self.assertEqual(away.lineup[8], (0x00, 0, False))
        B.body(out)                                  # the block takes it

    def test_the_captain_is_sent_as_its_table_index(self):
        m = match(away=team(captain=0x13), home=home(captain=0x09))
        self.assertEqual([t.captain for t in K.matchup(m, game()).teams], [11, 7])

    def test_bench_and_dh_follow_the_game(self):
        g = game(bench=3, dh=True, bench_ptrs=(0x807DC080, 0x807DC110), dhsel_ptr=0x807DD148)
        plain = K.matchup(match(away=team(bench=[T.Player(0x10, star=True)])), g)
        self.assertEqual((plain.bench_n, plain.bench_ptrs, plain.dhsel_ptr), (3, g.bench_ptrs, 0))
        self.assertEqual(plain.teams[0].bench, [(0x10, True)])
        dh = K.matchup(match(away=team(dh=0x04), home=home()), g)
        self.assertEqual((dh.dhsel_ptr, dh.dhsel), (0x807DD148, (0x04, -2)))        # the other side: the default
        off = K.matchup(match(away=team(dh=T.DH_OFF), home=home(dh=T.DH_PITCHER)), g)
        self.assertEqual(off.dhsel, (-1, -2))
        B.body(dh)

    def test_miis_of_the_database_are_loaded_by_the_hooks(self):
        database = [M.Mii(4, 'Gerno', bytes.fromhex('80000001aabbccdd'), False, 3),
                    M.Mii(9, 'Twin', bytes.fromhex('80000002aabbccdd'), True, 0),
                    M.Mii(10, 'Twin', bytes.fromhex('80000003aabbccdd'), True, 0)]
        m = match()
        m.home.lineup[2] = T.Player(MII, 2, False, 'gerno')                          # by its name
        m.home.lineup[5] = T.Player(MII, 5, True, 'Renamed', '80000003AABBCCDD')     # by its id
        out = K.matchup(m, game(), database)
        home_ = out.teams[1]
        self.assertFalse(out.stop_roster)
        self.assertEqual(home_.miis, [None, 4, None, None, 10, None, None, None])
        self.assertEqual((home_.roster[1], home_.roster[4]), (None, None))
        self.assertEqual((home_.lineup[2], home_.lineup[5]), ((B.MII_ROW + 1, 2, False), (B.MII_ROW + 4, 5, True)))
        self.assertEqual(out.teams[0].miis, [None] * 8)
        B.body(out)
        self.assertEqual(K.notes(m, game(options=('cpu_management',)), database), [])
        m.home.lineup[6] = T.Player(MII, 6, False, 'Twin')                           # two of that name: by hand
        mixed = K.matchup(m, game(), database)
        self.assertTrue(mixed.stop_roster)
        self.assertEqual((mixed.teams[1].miis[5], mixed.teams[1].lineup[6]), (None, (B.EMPTY, 6, False)))
        self.assertIn('pick Twin (LF, batting 7) by hand', K.notes(m, game(options=('cpu_management',)), database)[0])
        B.body(mixed)
        m.away.lineup[3] = T.Player(MII, m.away.lineup[3].position, False, 'Gerno')  # on both teams
        self.assertEqual(K.refusals(m, game(), database), ['a Mii plays once per match, picked more than once: Gerno'])
        self.assertEqual(K.refusals(m, game()), [])                                  # no database: both by hand

    def test_a_team_with_miis_stops_on_the_roster_screen(self):
        m = match()
        m.home.lineup[2] = T.Player(MII, 2, False, 'Gerno')
        out = K.matchup(m, game())
        self.assertTrue(out.stop_roster)
        self.assertEqual(out.teams[1].roster[1], None)
        self.assertEqual(out.teams[1].lineup[2], (B.EMPTY, 2, False))
        B.body(out)
        note = K.notes(m, game(options=('cpu_management',)))
        self.assertEqual(len(note), 1)
        self.assertIn('pick Gerno (1B, batting 3) by hand', note[0])

    def test_cpu_mode_without_management_is_noted(self):
        self.assertIn('CPU vs CPU management', K.notes(match(), game())[0])
        self.assertEqual(K.notes(match(mode='p1away'), game()), [])
        self.assertEqual(K.notes(match(), game(options=('cpu_management',))), [])


# --------------------------------------------------------------------------------------------------- hotkey

class HotkeyTests(unittest.TestCase):
    def test_parse_and_text(self):
        for text, shown in (('ctrl + shift + p', 'Ctrl+Shift+P'), ('P', 'P'), ('Alt+f8', 'Alt+F8'),
                            ('shift+ctrl+alt+num+', 'Ctrl+Shift+Alt+Num+'), ('strg+return', 'Ctrl+Enter'),
                            ('Ctrl+-', 'Ctrl+-'), ('escape', 'Esc')):
            self.assertEqual(H.parse(text).text, shown)
        self.assertEqual(H.parse('Ctrl+Shift+P'), H.Hotkey('P', frozenset({'Ctrl', 'Shift'})))
        self.assertEqual((H.parse('F1').vk, H.parse('A').vk, H.parse('Num0').vk), (0x70, 0x41, 0x60))

    def test_what_is_no_hotkey(self):
        for text in ('', 'Ctrl+', 'Ctrl+Shift', 'Win+P', 'Ctrl+Mouse1', 'P+Ctrl'):
            with self.assertRaises(H.HotkeyError, msg=text):
                H.parse(text)

    def test_down_needs_exactly_its_modifiers(self):
        hotkey = H.parse('Ctrl+P')
        ctrl, shift, p = H.VK_MODIFIER['Ctrl'], H.VK_MODIFIER['Shift'], H.KEYS['P']
        self.assertTrue(hotkey.down({ctrl, p}.__contains__))
        self.assertFalse(hotkey.down({p}.__contains__))
        self.assertFalse(hotkey.down({ctrl, shift, p}.__contains__))
        self.assertFalse(hotkey.down({ctrl}.__contains__))

    def test_captured_is_the_key_with_the_modifiers_held(self):
        ctrl, shift, g = H.VK_MODIFIER['Ctrl'], H.VK_MODIFIER['Shift'], H.KEYS['G']
        self.assertIsNone(H.captured(set().__contains__))
        self.assertIsNone(H.captured({ctrl, shift}.__contains__))            # modifiers alone: keep waiting
        self.assertEqual(H.held_modifiers({ctrl, shift}.__contains__), frozenset({'Ctrl', 'Shift'}))
        self.assertEqual(H.captured({g}.__contains__).text, 'G')
        self.assertEqual(H.captured({ctrl, shift, g}.__contains__).text, 'Ctrl+Shift+G')
        self.assertEqual(H.captured({H.KEYS['Esc']}.__contains__).text, 'Esc')
        self.assertIsNone(H.captured({g}.__contains__, skip=('G',)))

    def test_one_press_fires_once_and_only_in_front(self):
        hotkey, edge = H.parse('P'), H.Edge()
        down, up = {H.KEYS['P']}.__contains__, set().__contains__
        self.assertFalse(edge.step(hotkey, down, True))          # already held when watching starts
        self.assertFalse(edge.step(hotkey, up, True))
        self.assertTrue(edge.step(hotkey, down, True))
        self.assertFalse(edge.step(hotkey, down, True))          # still held
        self.assertFalse(edge.step(hotkey, up, True))
        self.assertFalse(edge.step(hotkey, down, False))         # another window is in front
        self.assertFalse(edge.step(hotkey, down, True))          # held while Dolphin comes to the front
        self.assertFalse(edge.step(hotkey, up, True))
        self.assertTrue(edge.step(hotkey, down, True))


# ------------------------------------------------------------------------------------------- Dolphin config

class DolphinConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user = os.path.join(self.tmp.name, 'User')
        os.makedirs(os.path.join(self.user, 'Config'))
        os.makedirs(os.path.join(self.user, 'GameSettings'))

    def write(self, rel, text):
        with open(os.path.join(self.user, *rel.split('/')), 'w', encoding='utf-8') as f:
            f.write(text)

    def test_user_dir_is_the_first_candidate_with_a_dolphin_ini(self):
        other = os.path.join(self.tmp.name, 'Other')
        with mock.patch.object(unpack_game, 'dolphin_user_dirs', return_value=[other, self.user]):
            self.assertEqual(D.user_dir('x'), '')
            self.write('Config/Dolphin.ini', '[Core]\n')
            self.assertEqual(D.user_dir('x'), self.user)

    def test_enabled_gecko_codes(self):
        self.assertEqual(D.gecko_codes(self.user), [])
        self.write('GameSettings/RMBE01.ini', '[Gecko]\n$Listed [someone]\n04000000 00000000\n[Gecko_Enabled]\n'
                                              '$CPUvsCPU\n$Unused Yoshis\n[ActionReplay_Enabled]\n$Other\n')
        self.assertEqual(D.gecko_codes(self.user), ['CPUvsCPU', 'Unused Yoshis'])
        self.assertFalse(D.cheats_enabled(self.user))
        self.write('Config/Dolphin.ini', '[Core]\nEnableCheats = True\n')
        self.assertTrue(D.cheats_enabled(self.user))

    def test_memory_override(self):
        self.assertIsNone(D.memory_override(self.user))
        self.write('Config/Dolphin.ini', '[Core]\nMEM1Size = 0x04000000\nMEM2Size = 0x08000000\n')
        self.assertIsNone(D.memory_override(self.user))
        self.write('Config/Dolphin.ini', '[Core]\nMEM1Size = 0x04000000\nMEM2Size = 0x08000000\n'
                                         'RAMOverrideEnable = True\n')
        self.assertEqual(D.memory_override(self.user), (0x04000000, 0x08000000))

    def test_keys_of_dolphin_expressions(self):
        for expression, keys in (('K', {'K'}), ('`1`', {'1'}), ('RETURN', {'Enter'}), ('@(Ctrl+O)', {'Ctrl', 'O'}),
                                 ('`LCONTROL` & `F5`', {'Ctrl', 'F5'}), ('`Click 2`', set()),
                                 ('`IR Object 1 X`', set()), ('LMENU | `NUMPAD3`', {'Alt', 'Num3'}), ('', set())):
            self.assertEqual(D.keys_of(expression), keys, expression)

    def test_hotkey_clashes_with_dolphin_s_defaults_and_a_keyboard_mapping(self):
        self.write('Config/WiimoteNew.ini', '[Wiimote1]\nDevice = DInput/0/Keyboard Mouse\nButtons/A = K\n'
                                            'Buttons/Home = RETURN\n[Wiimote2]\nDevice = XInput/0/Gamepad\n'
                                            'Buttons/A = K\n')
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('Ctrl+Shift+P')), [])
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('Shift+F1')), ['Dolphin hotkey "Save State Slot 1"'])
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('F1')), ['Dolphin hotkey "Load State Slot 1"'])
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('Ctrl+K')), ['Wiimote1 mapping (Buttons/A)'])
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('Alt+Enter')),
                         ['Dolphin hotkey "Toggle Fullscreen"', 'Wiimote1 mapping (Buttons/Home)'])

    def test_hotkeys_ini_replaces_the_defaults(self):
        self.write('Config/Hotkeys.ini', '[Hotkeys]\nDevice = DInput/0/Keyboard Mouse\n'
                                         'General/Toggle Pause = @(Ctrl+P)\nGeneral/Stop = ESCAPE\n')
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('Ctrl+P')), ['Dolphin hotkey "Toggle Pause"'])
        self.assertEqual(D.hotkey_clashes(self.user, H.parse('F10')), [])

    def test_user_dirs_take_the_registry_and_the_variable(self):
        if os.name != 'nt':
            self.skipTest('Windows lookup')
        registry = {'LocalUserConfig': '1', 'UserConfigPath': os.path.join(self.tmp.name, 'Reg')}
        env = {'APPDATA': os.path.join(self.tmp.name, 'AppData'),
               'DOLPHIN_EMU_USERPATH': os.path.join(self.tmp.name, 'Env')}
        with mock.patch.object(unpack_game, '_dolphin_registry', return_value=registry), \
                mock.patch.dict(os.environ, env):
            dirs = unpack_game.dolphin_user_dirs(self.tmp.name)
        self.assertEqual(dirs[:4], [os.path.join(self.tmp.name, name) for name in (
            'User', 'Reg', 'Env', os.path.join('AppData', 'Dolphin Emulator'))])
        self.assertEqual(len(dirs), len({os.path.normcase(d) for d in dirs}))       # no folder twice
        with open(os.path.join(self.tmp.name, 'portable.txt'), 'w'):
            pass
        self.assertEqual(unpack_game.dolphin_user_dirs(self.tmp.name), [os.path.join(self.tmp.name, 'User')])


# ----------------------------------------------------------------------------------- the running game (fake)

MANAGER, LISTS, NODES, TASKS, VTABLE, RTTI, NAMES = (0x81000000, 0x81000100, 0x81001000, 0x81002000, 0x806B0000,
                                                     0x806B1000, 0x806B2000)


class FakeRam:
    """Dolphin's RAM for the link: the DOL image as loaded, plus bytes written on top (heap objects, the block)."""

    def __init__(self, image, running=True):
        self.image, self.running, self.over = image, running, {}

    def hook(self):
        pass

    def is_hooked(self):
        return self.running

    def read_bytes(self, address, size):
        if not self.running:
            raise RuntimeError('no running game')
        out = bytearray()
        for a in range(address, address + size):
            if a in self.over:
                out.append(self.over[a])
            elif self.image.is_mapped(a, 1):
                out += self.image.read(a, 1)
            else:
                raise RuntimeError('Address 0x%08X is not valid' % a)
        return bytes(out)

    def write_bytes(self, address, data):
        if not self.running:
            raise RuntimeError('no running game')
        for k, value in enumerate(bytes(data)):
            self.over[address + k] = value

    def u32s(self, address, *words):
        self.write_bytes(address, struct.pack('>%dI' % len(words), *words))

    def open_tasks(self, *names):
        """A task manager whose first extra list holds one task per class name."""
        self.u32s(L.TASK_MANAGER, MANAGER)
        self.u32s(MANAGER, 0, MANAGER + 4, MANAGER + 4, LISTS, 1)        # own list empty; array of 1 list
        entry = LISTS + 0x40
        self.u32s(LISTS, 0, entry if names else LISTS + 4, entry if names else LISTS + 4)
        self.u32s(entry, LISTS + 4, LISTS + 4, NODES if names else 0)
        for k, name in enumerate(names):
            node, task, vtable = NODES + 0x20 * k, TASKS + 0x100 * k, VTABLE + 0x10 * k
            self.u32s(node, 0, node + 0x20 if k + 1 < len(names) else 0, 0, 0, 0, task, 5, 0)
            self.u32s(task, 0, vtable)
            self.u32s(vtable, RTTI + 8 * k)
            self.u32s(RTTI + 8 * k, NAMES + 0x40 * k)
            self.write_bytes(NAMES + 0x40 * k, name.encode().ljust(0x40, b'\0'))


def picker_image() -> dolfile.DolImage:
    image = dolfile.DolImage(synthetic_dol())
    go.apply(image, [go.TEAM_PICKER_KEY])
    return image


def running_game(image=None, *tasks) -> FakeRam:
    ram = FakeRam(image or picker_image())
    ram.write_bytes(0x80000000, b'RMBE01')
    ram.open_tasks(*(tasks or ('Select::CSelectTask', 'Select::CMainSelRootTask', 'Select::CMainSelModeTask')))
    return ram


class LinkTests(unittest.TestCase):
    def test_no_dolphin(self):
        with self.assertRaisesRegex(L.LinkError, 'was not found'):
            L.Link(FakeRam(picker_image(), running=False)).connect()

    def test_block_is_found_through_the_first_hook(self):
        image = picker_image()
        link = L.Link(running_game(image))
        link.connect()
        self.assertTrue(link.is_sluggers())
        self.assertEqual(link.block(), C.block_address(image.u32))

    def test_a_game_without_the_hooks_has_no_block(self):
        link = L.Link(running_game(dolfile.DolImage(synthetic_dol())))
        with self.assertRaisesRegex(L.LinkError, 'no team picker'):
            link.block()

    def test_same_build_ignores_the_block_s_live_bytes_only(self):
        image = picker_image()
        ram = running_game(image)
        link = L.Link(ram)
        self.assertTrue(link.same_build(image))
        ram.write_bytes(link.block() + B.ARMED, bytes(k % 255 + 1 for k in range(B.SIZE - B.ARMED)))     # a block in use
        self.assertTrue(link.same_build(image))
        other = picker_image()
        go.apply(other, ['cpu_vs_cpu'])                                  # the output game moved on
        self.assertFalse(link.same_build(other))
        self.assertFalse(link.same_build(dolfile.DolImage(synthetic_dol())))        # no hammerspace at all
        ram.over[link.block() + B.SIZE + 8] = 0x55                       # a hook's code differs
        self.assertFalse(link.same_build(image))

    def test_main_menu_is_one_of_its_three_tasks(self):
        image = picker_image()
        for tasks, expected in ((('Select::CSelectTask', 'Select::CMainSelModeTask'), True),
                                (('Select::CMainSelStadiumTask',), True), (('Select::CMainSelSetumeiTask',), True),
                                (('Select::CSelectTask', 'Select::CExhiMainTask'), False)):
            link = L.Link(running_game(image, *tasks))
            self.assertEqual(link.tasks(), list(tasks))
            self.assertEqual(link.on_main_menu(), expected, tasks)
        self.assertEqual(L.Link(FakeRam(image)).tasks(), [])             # no task manager yet (game booting)

    def test_send_arms_last_and_disarm_keeps_the_cpu_flag(self):
        image = picker_image()
        ram = running_game(image)
        link = L.Link(ram)
        base = link.block()
        ram.write_bytes(base + B.STATUS, bytes((B.BEGIN_SCREEN, 1)))     # a finished CPU vs CPU pick
        m = K.matchup(match(), game())
        link.send(m)
        self.assertEqual(ram.read_bytes(base, B.SIZE),
                         B.MAGIC + b'\x01\x01\x00\x01' + B.body(m))
        self.assertTrue(link.armed())
        self.assertEqual(link.status(), B.IDLE)
        link.disarm()
        self.assertFalse(link.armed())
        self.assertEqual(ram.read_bytes(base + B.CPU_PENDING, 1), b'\x01')

    def test_game_facts_from_the_file(self):
        image = picker_image()
        roster = {'characters': [{'id': 0, 'name': {'en': 'Mario'}}, {'id': 0x66, 'name': {'en': 'New'}}]}
        with mock.patch.object(L.state, 'read_state', return_value=roster), \
                mock.patch.object(L.state, 'display_name', side_effect=lambda c: c['name']['en']):
            facts = L.game_facts(image)
        self.assertEqual(facts.characters, {0: 'Mario', 0x66: 'New'})
        self.assertEqual(len(facts.captains), 12)
        self.assertEqual(facts.captains, tuple(image.u32(0x806318A8 + 4 * k) for k in range(12)))
        self.assertEqual(facts.captain_sources, ())
        self.assertEqual((facts.bench, facts.dh, facts.custom_cpu), (0, False, False))
        self.assertEqual(facts.options, (go.TEAM_PICKER_KEY,))
        self.assertFalse(facts.picker_outdated)

    def test_a_picker_block_of_an_older_version_is_outdated(self):
        image = picker_image()
        base = C.block_address(image.u32)
        self.assertFalse(go.is_outdated(image, go.TEAM_PICKER_KEY))
        image.write(base + len(B.MAGIC) - 1, bytes([B.MAGIC[-1] - 1]))          # the version byte
        self.assertTrue(go.is_on(image, go.TEAM_PICKER_KEY))
        self.assertTrue(go.is_outdated(image, go.TEAM_PICKER_KEY))
        self.assertFalse(go.is_outdated(dolfile.DolImage(synthetic_dol()), go.TEAM_PICKER_KEY))
        self.assertIn('outdated stub replaced', ' '.join(go.apply(image, [go.TEAM_PICKER_KEY])))
        self.assertFalse(go.is_outdated(image, go.TEAM_PICKER_KEY))


# --------------------------------------------------------------------------------------------------- picker

class PickerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.image = picker_image()
        self.save(self.image)
        self.ram = running_game(self.image)
        self.picker = P.Picker(L.Link(self.ram), self.tmp.name)
        patcher = mock.patch.object(L, 'game_facts', side_effect=lambda image, dat=None: game())
        self.facts = patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, image):
        with open(os.path.join(self.tmp.name, 'main.dol'), 'wb') as f:
            f.write(image.to_bytes())

    def block(self, offset, size):
        return self.ram.read_bytes(self.picker.link.block() + offset, size)

    def test_a_good_match_is_sent(self):
        verdict = self.picker.send(match(mode='p1away'))
        self.assertEqual((verdict.refusals, verdict.notes), ([], []))
        self.assertEqual(self.block(B.ARMED, 2), b'\x01\x01')
        self.assertEqual(self.block(B.STADIUM, 1), b'\x00')

    def test_check_alone_writes_nothing(self):
        before = dict(self.ram.over)
        self.assertTrue(self.picker.check(match()).ok)
        self.assertEqual(self.ram.over, before)

    def test_refusals_in_order_and_nothing_written(self):
        def refusal(m=None):
            verdict = self.picker.send(m or match())
            self.assertFalse(verdict.ok)
            self.assertEqual(len(verdict.refusals), 1)
            return verdict.refusals[0]

        self.assertIn('Bowser Castle has no day game', refusal(match(stadium=1)))
        self.ram.open_tasks('Select::CSelectTask', 'Select::CExhiMainTask')
        self.assertIn('not on the main menu', refusal())
        base = self.picker.link.block()
        self.ram.write_bytes(base + B.ARMED, b'\x01\x01')
        self.assertIn('still running', refusal())
        self.ram.write_bytes(base + B.ARMED, b'\x00\x00')
        self.ram.over[base + B.SIZE + 8] = 0x55
        self.assertIn('not the current output game', refusal())
        del self.ram.over[base + B.SIZE + 8]
        self.ram.write_bytes(0x80000000, b'RSBE01')
        self.assertIn('not Mario Super Sluggers', refusal())
        self.ram.running = False
        self.assertIn('was not found', refusal())
        self.ram.running = True
        self.ram.write_bytes(0x80000000, b'RMBE01')
        self.ram.open_tasks('Select::CMainSelModeTask')
        self.assertTrue(self.picker.check(match()).ok)
        self.assertEqual(self.ram.read_bytes(base, B.SIZE), B.empty())

    def test_the_output_game_needs_the_option_and_is_read_again_when_it_changes(self):
        self.assertTrue(self.picker.check(match()).ok)
        self.assertEqual(self.facts.call_count, 1)
        self.assertTrue(self.picker.check(match()).ok)
        self.assertEqual(self.facts.call_count, 1)                       # the file did not change
        stock = dolfile.DolImage(synthetic_dol())
        self.save(stock)
        os.utime(os.path.join(self.tmp.name, 'main.dol'), ns=(1, 1))
        self.assertIn('is off in the output game', self.picker.check(match()).refusals[0])
        os.remove(os.path.join(self.tmp.name, 'main.dol'))
        self.assertIn('is missing', self.picker.check(match()).refusals[0])

    def test_beep_only_reaches_a_game_that_idles_on_the_main_menu(self):
        base = self.picker.link.block()
        self.picker.beep()
        self.assertEqual(self.ram.read_bytes(base + B.BEEP, 1), b'\x01')
        self.ram.write_bytes(base + B.BEEP, b'\x00')
        self.ram.write_bytes(base + B.ARMED, b'\x01\x01')                 # a pick is running
        self.picker.beep()
        self.assertEqual(self.ram.read_bytes(base + B.BEEP, 1), b'\x00')

    def test_wait_reports_stages_up_to_the_end(self):
        self.picker.send(match())
        base = self.picker.link.block()
        stages, script = [], [B.IDLE, B.IDLE, B.MODE_DONE, B.CAPTAINS_DONE, B.BEGIN_SCREEN]

        def sleep(_seconds):
            if script:
                self.ram.write_bytes(base + B.STATUS, bytes((script.pop(0),)))

        self.assertEqual(self.picker.wait(on_stage=stages.append, sleep=sleep), B.BEGIN_SCREEN)
        self.assertEqual(stages, [B.IDLE, B.MODE_DONE, B.CAPTAINS_DONE, B.BEGIN_SCREEN])

    def test_wait_calls_a_stuck_pick_off(self):
        self.picker.send(match())
        now = [0.0]

        def sleep(seconds):
            now[0] += 1.0

        self.assertIsNone(self.picker.wait(timeout=5.0, clock=lambda: now[0], sleep=sleep))
        self.assertEqual(self.block(B.ARMED, 2), b'\x00\x00')

    def test_wait_ends_when_the_game_goes_away(self):
        self.picker.send(match())
        self.ram.running = False
        self.assertIsNone(self.picker.wait(timeout=5.0))

    def test_a_roster_stop_is_an_end_too(self):
        m = match()
        m.away.lineup[2] = T.Player(MII, 2)
        verdict = self.picker.send(m)
        self.assertTrue(verdict.ok)
        self.assertIn('stops on the roster screen', verdict.notes[0])
        self.assertEqual(self.block(B.STOP_ROSTER, 1), b'\x01')
        self.ram.write_bytes(self.picker.link.block() + B.STATUS, bytes((B.ROSTER_STOP,)))
        self.assertEqual(self.picker.wait(), B.ROSTER_STOP)


# -------------------------------------------------------------------------------------------- the tab's model

class ViewTests(unittest.TestCase):
    def test_labels_tell_namesakes_apart_and_keep_unknown_ids(self):
        c = V.Choices(game(characters={0: 'Mario', 4: 'Yoshi', 0x66: 'Yoshi', 0x67: ''}))
        self.assertEqual(c.players, ['Mario', 'Yoshi (0x04)', 'Yoshi (0x66)', 'Character 0x67'])
        for cid in (0, 4, 0x66, 0x67, 0x30):
            self.assertEqual(c.cid(c.label(cid)), cid)
        self.assertEqual(c.label(0x30), 'Character 0x30 (not in the game)')
        self.assertEqual((c.label(0x50), c.cid(V.MII_LABEL), c.cid(V.MII_LABEL, 0x50)), (V.MII_LABEL, 0x4D, 0x50))
        self.assertIsNone(c.cid('Nobody'))
        self.assertEqual(c.lineup_items(0)[-1], V.MII_LABEL)
        self.assertEqual(c.lineup_items(0x30)[0], 'Character 0x30 (not in the game)')
        self.assertIn(V.MII_LABEL, c.bench_items(0))
        self.assertEqual(c.captain_items(0x66)[0], 'Yoshi (0x66)')       # a captain the game's table lacks

    def test_designated_hitter_choices(self):
        c = V.Choices(game())
        t = team()
        self.assertEqual(c.dh_items(t)[:3], [V.DH_DEFAULT, V.DH_PITCHER, V.DH_OFF])
        for value in (None, T.DH_PITCHER, T.DH_OFF, 0x04):
            t.dh = value
            self.assertEqual(c.dh_value(c.dh_label(t)), value)

    def test_new_team_is_whole_and_named_apart(self):
        teams = []
        for expected in ('New team', 'New team 2', 'New team 3'):
            teams.append(V.new_team(teams, game()))
            self.assertEqual((teams[-1].name, teams[-1].problems()), (expected, []))
        far = home(captain=0x13, others=tuple(range(0x30, 0x38)))
        self.assertEqual(K.refusals(T.Match(teams[0], far), game()), [])
        self.assertEqual(len(V.new_team([], V.NO_GAME).lineup), T.ROWS)          # no game read yet
        copy = V.copy_team(teams, teams[0])
        self.assertEqual((copy.name, copy.lineup), ('New team copy', teams[0].lineup))
        self.assertIsNot(copy.lineup[0], teams[0].lineup[0])

    def test_rename(self):
        teams = [team(), home()]
        self.assertIn('needs a name', V.rename(teams, teams[0], '  '))
        self.assertIn('Another team', V.rename(teams, teams[0], 'home'))
        self.assertEqual((V.rename(teams, teams[0], ' Reds '), teams[0].name), ('', 'Reds'))
        self.assertEqual(V.rename(teams, teams[0], 'reds'), '')                   # its own name, other case

    def test_edits_keep_a_team_whole(self):
        t = team()
        V.set_position(t, 0, 8)                      # the pitcher goes to right field
        self.assertEqual((t.lineup[0].position, t.lineup[8].position, t.problems()), (8, 0, []))
        V.set_captain(t, 0x02)                       # not in the lineup: takes the old captain's row
        self.assertEqual((t.captain, t.lineup[0].id, t.problems()), (0x02, 0x02, []))
        V.set_captain(t, 0x04)                       # already in the lineup: only the role moves
        self.assertEqual((t.captain, [p.id for p in t.lineup][:2], t.problems()), (0x04, [0x02, 0x04], []))
        self.assertEqual((V.move(t, 0, 1), V.move(t, 0, -1), V.move(t, 8, 1)), (1, 0, 8))
        self.assertEqual([p.id for p in t.lineup][:2], [0x04, 0x02])

    def test_bench_miis_are_sent_and_one_to_pick_by_hand_leaves_no_hole(self):
        database = [M.Mii(4, 'Gerno', bytes.fromhex('80000001aabbccdd'), False, 3)]
        g = game(bench=3, bench_ptrs=(0x80810000, 0x80810090))
        m = match(away=team(bench=[T.Player(0x10), T.Player(MII, 0, True, 'Gerno'), T.Player(0x11)]))
        self.assertEqual(K.refusals(m, g, database), [])
        out = K.matchup(m, g, database)
        self.assertEqual((out.teams[0].bench, out.teams[0].bench_miis, out.stop_roster),
                         ([(0x10, False), (MII, True), (0x11, False)], [None, 4, None], False))
        blob = bytes(B.BODY) + B.body(out)
        self.assertEqual((blob[B.MII_N], blob[B.TEAMS + B.T_MII + B.ROSTER_SLOTS + 1]), (1, 4))
        m.away.bench[1].mii = 'Nobody'                                               # not in the database: by hand
        out = K.matchup(m, g, database)
        self.assertEqual((out.teams[0].bench, out.teams[0].bench_miis, out.stop_roster),
                         ([(0x10, False), (0x11, False)], [None, None], True))
        self.assertIn('pick Nobody by hand once the nine are full', K.notes(m, g, database)[0])
        m.away.bench[1].mii = 'Gerno'
        m.home.lineup[2] = T.Player(MII, 2, False, 'Gerno')                          # the same Mii on the field
        self.assertEqual(K.refusals(m, g, database), ['a Mii plays once per match, picked more than once: Gerno'])
        t = team(bench=[T.Player(MII, 0, False, 'Gerno', 'aa')])
        V.set_bench(t, 0, MII + 1)                                                   # Mii to Mii: stays who he was
        self.assertEqual((t.bench[0].id, t.bench[0].mii), (MII, 'Gerno'))
        V.set_bench(t, 0, 0x10)
        self.assertEqual((t.bench[0].id, t.bench[0].mii, t.bench[0].mii_id), (0x10, '', ''))

    def test_a_mii_row_chooses_from_the_database(self):
        database = [M.Mii(0, 'Ann', b'\x80' + bytes(6) + b'\x01', True, 2), M.Mii(1, 'Bob', b'\x80' + bytes(6) + b'\x02', False, 5),
                    M.Mii(2, 'Bob', b'\x80' + bytes(6) + b'\x03', False, 1)]
        self.assertEqual(M.labels(database), ['Ann', 'Bob (#2)', 'Bob (#3)'])
        p = T.Player(MII, 2)
        self.assertEqual(V.mii_items(p, database), ([V.MII_BY_HAND, 'Ann', 'Bob (#2)', 'Bob (#3)'], V.MII_BY_HAND))
        V.set_mii(p, 'Bob (#3)', database)
        self.assertEqual((p.id, p.mii, p.mii_id), (0x4D + 1, 'Bob', '8000000000000003'))
        self.assertEqual(V.mii_items(p, database)[1], 'Bob (#3)')
        self.assertEqual(V.mii_items(p, database[:2])[1], 'Bob')                     # its id is gone: the only Bob
        gone = V.mii_items(p, database[:1])
        self.assertEqual((gone[0][-1], gone[1]), ('Bob (not in the Mii database: by hand)',) * 2)
        V.set_mii(p, gone[1], database[:1])                      # choosing that entry changes nothing
        self.assertEqual(p.mii, 'Bob')
        V.set_mii(p, V.MII_BY_HAND, database)
        self.assertEqual((p.mii, p.mii_id), ('', ''))
        doc = T.Team('A', 0, [T.Player(MII, 2, False, 'Bob', 'aa')]).to_dict()
        self.assertEqual(T.Team.from_dict(doc).lineup[0].mii_id, 'aa')

    def test_set_player_handles_miis_and_the_dh(self):
        t = team(dh=0x17)
        V.set_player(t, 2, 0x50)
        t.lineup[2].mii = 'Gerno'
        V.set_player(t, 2, T.MII_FIRST)              # the Mii entry again: stays the Mii it was
        self.assertEqual((t.lineup[2].id, t.lineup[2].mii, t.dh), (0x50, 'Gerno', None))
        V.set_player(t, 2, 0x17)
        self.assertEqual((t.lineup[2].id, t.lineup[2].mii), (0x17, ''))

    def test_add_bench_takes_the_first_free_character(self):
        t = team()
        self.assertTrue(V.add_bench(t, game()))
        self.assertEqual(t.bench[0].id, 0x01)
        for _ in range(T.MAX_BENCH):
            V.add_bench(t, game())
        self.assertEqual(len(t.bench), T.MAX_BENCH)
        self.assertEqual(len({p.id for p in t.lineup + t.bench}), T.ROWS + T.MAX_BENCH)
        self.assertFalse(V.add_bench(team(), V.NO_GAME))

    def test_night_follows_the_stadium(self):
        s = T.Settings(stadium=1)
        V.fix_night(s)
        self.assertTrue(s.night)                     # Bowser Castle: night only
        s.stadium = 8
        V.fix_night(s)
        self.assertFalse(s.night)                    # Bowser Jr. Playroom: day only
        self.assertEqual(V.night_allowed(0), (True, True))

    def test_match_or_reason_and_summary(self):
        teams = [team(), home()]
        self.assertIsInstance(V.match_or_reason(T.Settings(away='Away', home='Home'), teams), T.Match)
        self.assertIn('not chosen', V.match_or_reason(T.Settings(), teams))
        c = V.Choices(game())
        self.assertEqual(V.team_summary(team(), c), 'captain Character 0')
        self.assertIn('Not ready', V.team_summary(led_by(team(), 0x02), c))
        self.assertIn('1 on the bench', V.team_summary(team(bench=[T.Player(0x10)]), c))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(V.load_settings(os.path.join(tmp, 'none.json')), T.Settings())


# ------------------------------------------------------------------------------------------------ the session

class FakePicker:
    def __init__(self, link):
        self.link, self.sent, self.verdict, self.final = link, [], K.Verdict(), B.BEGIN_SCREEN
        self.beeps = 0

    def check(self, m):
        return self.verdict

    def beep(self):
        self.beeps += 1

    def send(self, m):
        if self.verdict.ok:
            self.sent.append(m)
        return self.verdict

    def wait(self, on_stage=None):
        for status in (B.MODE_DONE, self.final):
            if on_stage is not None and status is not None:
                on_stage(status)
        return self.final


class SessionTests(unittest.TestCase):
    PID = 77

    def setUp(self):
        self.ram = running_game()
        self.picker = FakePicker(L.Link(self.ram))
        self.events, self.keys, self.front, self.now = [], set(), self.PID, [0.0]
        self.reads = 0
        read = self.ram.read_bytes

        def counted(address, size):
            self.reads += 1
            return read(address, size)
        self.ram.read_bytes = counted
        self.session = S.Session(self.picker, lambda name, payload: self.events.append((name, payload)),
                                 self.keys.__contains__, lambda: self.front, lambda: self.PID,
                                 clock=lambda: self.now[0])
        self.hotkey = H.parse('Ctrl+P')
        self.session.configure(self.hotkey, True, match())

    def press(self, down=True):
        combo = {H.VK_MODIFIER['Ctrl'], H.KEYS['P']}
        self.keys |= combo if down else set()
        if not down:
            self.keys -= combo

    def tap(self):
        """Release, press: one key press as two polls see it."""
        self.press(False)
        self.session.step()
        self.press()
        return self.session.step()

    def names(self):
        return [name for name, _ in self.events]

    def test_where_the_game_is(self):
        self.assertEqual(self.session.look(), S.MENU)
        self.ram.open_tasks('Select::CSelectTask', 'Select::CExhiMainTask')
        self.assertEqual(self.session.look(), S.AWAY)
        self.ram.write_bytes(0x80000000, b'RSBE01')
        self.assertEqual(self.session.look(), S.NO_PICKER)
        self.ram.running = False
        self.assertEqual(self.session.look(), S.NO_GAME)
        stock = S.Session(FakePicker(L.Link(running_game(dolfile.DolImage(synthetic_dol())))), lambda *_: None)
        self.assertEqual(stock.look(), S.NO_PICKER)

    def test_a_press_on_the_main_menu_sends_once(self):
        self.assertTrue(self.session.step())                 # the first look: MENU, the hotkey is live
        self.assertEqual(self.events, [('state', S.MENU)])
        self.tap()
        self.assertEqual(len(self.picker.sent), 1)
        self.assertEqual(self.names(), ['state', 'verdict', 'stage', 'stage', 'picked'])
        self.assertEqual(self.events[1][1][0], 'hotkey')
        self.session.step()                                  # still held
        self.assertEqual(len(self.picker.sent), 1)

    def test_no_key_is_read_away_from_the_main_menu(self):
        self.ram.open_tasks('Select::CSelectTask', 'Select::CExhiMainTask')
        polled = []
        self.session.pressed = lambda vk: polled.append(vk) or True
        self.assertFalse(self.session.step())
        self.now[0] += 0.5
        self.assertFalse(self.session.step())
        self.assertEqual((polled, self.picker.sent), ([], []))

    def test_the_game_is_looked_at_rarely(self):
        self.ram.open_tasks('Select::CSelectTask', 'Select::CExhiMainTask')
        self.session.step()
        first = self.reads
        self.assertGreater(first, 0)
        for _ in range(50):                                  # a match running: nothing is read between looks
            self.now[0] += S.GAME_POLL / 100
            self.session.step()
        self.assertEqual(self.reads, first)
        self.now[0] += S.GAME_POLL
        self.session.step()
        self.assertGreater(self.reads, first)

    def test_listening_comes_back_with_the_main_menu_and_tells_the_match_is_over(self):
        self.session.step()
        self.tap()                                           # picked: the game is on the Begin Screen now
        self.assertTrue(self.session.picked)
        self.ram.open_tasks('Select::CSelectTask', 'Select::CExhiMainTask')
        self.now[0] += S.GAME_POLL
        self.assertFalse(self.session.step())
        self.assertEqual(self.session.state, S.AWAY)
        self.press(False)
        self.press()                                         # pressed during the match: ignored
        self.assertFalse(self.session.step())
        self.assertEqual(len(self.picker.sent), 1)
        self.ram.open_tasks('Select::CMainSelModeTask')      # the match is over
        self.now[0] += S.GAME_POLL
        self.session.step()                                  # (the key is still held: does not fire)
        self.assertEqual(self.names()[-2:], ['state', 'match_over'])
        self.assertIs(self.events[-1][1], False)             # "Begin" was not confirmed: backed out
        self.assertFalse(self.session.picked)
        self.session.step()
        self.assertEqual(len(self.picker.sent), 1)
        self.tap()
        self.assertEqual(len(self.picker.sent), 2)

    def test_match_over_tells_a_played_match(self):
        self.session.step()
        self.tap()
        self.ram.open_tasks('Select::CSelectTask')
        self.ram.write_bytes(self.picker.link.block() + B.STATUS, bytes((B.MATCH_STARTED,)))
        self.now[0] += S.GAME_POLL
        self.session.step()
        self.ram.open_tasks('Select::CMainSelModeTask')
        self.now[0] += S.GAME_POLL
        self.session.step()
        self.assertEqual(self.events[-1], ('match_over', True))

    def test_a_closed_game_is_no_match_over(self):
        self.session.step()
        self.tap()
        self.ram.running = False
        self.now[0] += S.GAME_POLL
        self.session.step()
        self.ram.running = True
        self.now[0] += S.GAME_POLL
        self.session.step()
        self.assertNotIn('match_over', self.names())

    def test_the_hotkey_needs_dolphin_in_front_and_listening_on(self):
        self.session.step()
        self.front = 5
        self.tap()
        self.front = self.PID
        self.session.step()                                  # held while Dolphin came to the front
        self.assertEqual(self.picker.sent, [])
        self.session.configure(self.hotkey, False, match())
        self.press(False)
        self.assertFalse(self.session.step())
        self.press()
        self.assertFalse(self.session.step())
        self.assertEqual(self.picker.sent, [])

    def test_requests_from_the_buttons(self):
        self.session.request('check', match())
        self.session.request('send', match())
        self.session.request('send', 'the away or the home team is not chosen')
        self.session.step()
        verdicts = [payload for name, payload in self.events if name == 'verdict']
        self.assertEqual([kind for kind, _ in verdicts], ['check', 'send', 'send'])
        self.assertEqual(verdicts[2][1].refusals, ['the away or the home team is not chosen'])
        self.assertEqual(len(self.picker.sent), 1)

    def test_a_refused_or_stuck_pick_is_no_running_match(self):
        self.picker.verdict = K.Verdict(['the game is not on the main menu'])
        self.session.request('send', match())
        self.session.step()
        self.assertNotIn('picked', self.names())
        self.assertEqual(self.picker.beeps, 1)               # the game's "refused" sound is asked for
        self.picker.verdict, self.picker.final = K.Verdict(), None
        self.session.request('send', match())
        self.session.step()
        self.assertEqual(self.events[-1], ('picked', None))
        self.assertFalse(self.session.picked)

    def test_the_thread_starts_and_stops(self):
        self.session.start()
        self.session.start()
        self.assertTrue(self.session._thread.is_alive())
        self.session.stop()
        self.assertIsNone(self.session._thread)


class MiiDatabase(unittest.TestCase):
    @staticmethod
    def record(name, mii_id, female, colour):
        head = (0x4000 if female else 0) | colour << 1
        rec = struct.pack('>H', head) + name.encode('utf-16-be').ljust(20, b'\0') + bytes(2)
        return (rec + mii_id).ljust(M.SIZE, b'\0')

    def database(self):
        slots = [bytes(M.SIZE)] * M.SLOTS
        slots[0] = self.record('Ann', bytes.fromhex('8000000111223344'), True, 3)
        slots[5] = self.record('Bob', bytes.fromhex('8000000211223344'), False, 11)
        return M.MAGIC + b''.join(slots) + bytes(64)

    def test_filled_slots_in_order_with_type_ids(self):
        found = M.parse(self.database())
        self.assertEqual([(m.slot, m.name, m.type_id) for m in found], [(0, 'Ann', 0x4D + 3 + 12), (5, 'Bob', 0x58)])
        self.assertEqual(found[1].mii_id.hex(), '8000000211223344')

    def test_other_files_are_refused_and_a_missing_one_is_empty(self):
        with self.assertRaises(ValueError):
            M.parse(b'XXXX' + bytes(8000))
        with self.assertRaises(ValueError):
            M.parse(M.MAGIC + bytes(100))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(M.read(tmp), [])
            path = M.database_path(tmp)
            os.makedirs(os.path.dirname(path))
            with open(path, 'wb') as f:
                f.write(self.database())
            self.assertEqual(len(M.read(tmp)), 2)


if __name__ == '__main__':
    unittest.main()
