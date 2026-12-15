"""The GUI's "Team Picker" tab: send a match to the game running in Dolphin (``AutoPicker/``; its model without
Dear PyGui is ``AutoPicker/view.py``, the thread that talks to the game ``AutoPicker/session.py``).

* The top rows: the **team picker game option** (the hooks in ``main.dol``; its button writes right away, like
  the Options tab's), where the running game is, and warnings from Dolphin's configuration.
* **Match**: away and home team, stadium, controllers, the matchday's CPU level, rules, the hotkey and "Listen for
  the hotkey". "Send to game" checks the match and sends it; the menus then pass by themselves up to the Begin
  Screen. "Check" only checks. Refusals are listed in red, nothing is written to the game then.
* **Teams**: the teams of the team file (``.sluggiesteams``): batting order, positions, stars, bench, designated
  hitter. Every edit is saved to the file at once.
* **Matchday**: a list of fixtures (teams, stadium, day / night) sent one after the other with the Match page's
  rules; the next one is up when the game is back on the main menu after a played match (``match_over``).
* **Captains**: the game's captain table. The twelve stock captains are fixed; more characters can be added as
  captains (``Captains/``), each borrowing logo, portrait and star gains from a stock captain. The list is a
  draft until "Write to game" writes it to ``main.dol`` (right away, like the game option's button).

The hotkey is live only while the game is on the main menu and Dolphin's window is in front; during a match the
keyboard is not read. The settings are kept in ``_gui/team_picker/settings.json``.
"""

import os

import dearpygui.dearpygui as dpg

import gui_unpack
from AutoPicker import block as B, dolphin_config, dolphin_ram, hotkey as H, link as L, picker as P
from AutoPicker import migrate, miis as M, session as S, teams as T, view
from GameOptions import game_options

_TEXT = (220, 220, 220, 255)
_DIM = (170, 170, 170, 255)
_OFF = (115, 115, 115, 255)
_WARN = (255, 210, 90, 255)
_OK = (120, 220, 140, 255)
_ERROR = (255, 120, 110, 255)
ENABLE, DISABLE, UPDATE = 'Enable team picker', 'Disable team picker', 'Update team picker'
STATE_COLORS = {S.NO_GAME: _DIM, S.NO_PICKER: _WARN, S.MENU: _OK, S.AWAY: _DIM}
NAME_W, COMBO_W = 300, 260
# Fixed heights (the panes scroll): a pane that fills the window would take the room the console gets when
# "Show console" makes the window taller.
LIST_H, EDITOR_H = 420, 456
CAPTURE_TEXT = 'Press the key combination...'


class TeamPickerTab:
    def __init__(self, app):
        self.app = app
        self.grid = app.grid_tab
        root = app.root_dir
        self.settings_path = os.path.join(root, view.SETTINGS_REL)
        self.default_teams = os.path.join(root, view.TEAMS_REL)
        self.settings = view.load_settings(self.settings_path)
        self.teams = []
        self.teams_error = ''
        self.team = None                       # the team the Teams page edits
        self.game = view.NO_GAME
        self.game_error = ''
        self.choices = view.Choices(self.game)
        self.picker = P.Picker(L.Link(dolphin_ram), os.path.join(root, '3_Output_Dat'), self._miis)
        self.pressed, self.foreground = H.system_keys()
        self.session = S.Session(self.picker, self._emit, self.pressed, self.foreground, dolphin_ram.pid)
        self.capturing = False                 # the hotkey field records the next key combination
        self.capture_armed = False             # ... once every key is up
        self.state = None
        self.hotkey = None
        self.hotkey_error = ''
        self._shown = None
        self._dol = None
        self.captain_draft = []                # the Captains page's list: [character, source] per added captain
        self.captain_base = []                 # ... as the output game has it
        self.grid.on_state_read.append(self.refresh)

    # ------------------------------------------------------------------ build
    def build(self):
        with dpg.tab(label='Team Picker', tag='team_picker_tab'):
            dpg.add_text('Sends a match (teams, batting orders, stadium, rules) to the game running in Dolphin. '
                         'The menus pass by themselves and stop on the last screen before the match, where you '
                         'press "Begin". The game must be the patched game with the team picker enabled, idle on '
                         'the main menu. Dolphin only.', wrap=1200)
            with dpg.group(horizontal=True):
                dpg.add_button(label=ENABLE, tag='tp_option', width=200, callback=lambda: self._on_option())
                dpg.add_text('', tag='tp_option_status')
            with dpg.tooltip('tp_option'):
                dpg.add_text('Adds the picker\'s code to main.dol in 3_Output_Dat right away (like the Options '
                             'tab\'s buttons). Without a match sent by this tab the menus behave as before. It '
                             'adds a code area, so Gecko codes made for the stock game stop working; keep them '
                             'off in Dolphin. Deploy the files and restart the game afterwards.', wrap=420)
            dpg.add_text('', tag='tp_state')
            dpg.add_text('', tag='tp_warnings', color=_WARN, wrap=1200)
            with dpg.tab_bar(tag='tp_pages'):
                with dpg.tab(label='Match', tag='tp_match_page'):
                    self._build_match()
                with dpg.tab(label='Matchday', tag='tp_matchday_page'):
                    self._build_matchday()
                with dpg.tab(label='Teams', tag='tp_teams_page'):
                    self._build_teams()
                with dpg.tab(label='Captains', tag='tp_captains_page'):
                    self._build_captains()
        with dpg.theme(tag='tp_off_theme'):                  # the hotkey field while "Listen" is off
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_Text, _OFF)
                for col in (dpg.mvThemeCol_FrameBg, dpg.mvThemeCol_FrameBgHovered, dpg.mvThemeCol_FrameBgActive):
                    dpg.add_theme_color(col, (45, 46, 50, 255))
        self.app.add_file_dialog('tp_open_dialog', (T.EXTENSION, '.*'), color=(120, 220, 160, 255))
        self.app.add_file_dialog('tp_save_dialog', (T.EXTENSION,), color=(120, 220, 160, 255),
                                 default_filename='teams')
        self._load_teams()
        self._parse_hotkey()
        self._configure_session()
        if self.settings.listen:
            self.session.start()               # the hotkey works without the tab having been opened

    def _build_match(self):
        with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit):
            dpg.add_table_column(width_fixed=True, init_width_or_weight=150)
            dpg.add_table_column(width_fixed=True, init_width_or_weight=COMBO_W + 20)
            dpg.add_table_column()
            for side, label in (('away', 'Away team'), ('home', 'Home team')):
                with dpg.table_row():
                    dpg.add_text(label)
                    dpg.add_combo(tag=f'tp_{side}', width=COMBO_W, user_data=side,
                                  callback=lambda _s, v, key: self._on_setting(key, v))
                    dpg.add_text('', tag=f'tp_{side}_note', color=_DIM, wrap=700)
            with dpg.table_row():
                dpg.add_text('Stadium')
                dpg.add_combo(tag='tp_stadium', items=list(view.STADIUM_NAMES), width=COMBO_W,
                              callback=lambda _s, v: self._on_setting('stadium', view.STADIUM_NAMES.index(v)))
                dpg.add_checkbox(label='Night game', tag='tp_night',
                                 callback=lambda _s, v: self._on_setting('night', bool(v)))
            with dpg.table_row():
                dpg.add_text('Controllers')
                dpg.add_combo(tag='tp_mode', items=list(view.MODE_LABELS), width=COMBO_W,
                              callback=lambda _s, v: self._on_setting(
                                  'mode', list(T.MODES)[view.MODE_LABELS.index(v)]))
                dpg.add_text('Player 1 is controller 1, player 2 controller 2.', color=_DIM)
            with dpg.table_row():
                dpg.add_text('CPU level')
                dpg.add_combo(tag='tp_level', items=list(view.LEVEL_LABELS), width=COMBO_W,
                              callback=lambda _s, v: self._on_setting(
                                  'level', list(T.LEVELS)[view.LEVEL_LABELS.index(v)]))
                dpg.add_text('One level for the whole matchday.', color=_DIM)
            with dpg.table_row():
                dpg.add_text('Stop on screen')
                dpg.add_combo(tag='tp_stop', items=list(view.STOP_LABELS), width=COMBO_W,
                              callback=lambda _s, v: self._on_setting(
                                  'stop', list(T.STOPS)[view.STOP_LABELS.index(v)]))
                dpg.add_text('Where the pick hands over to you. The rules are set either way.', color=_DIM)
            with dpg.table_row():
                dpg.add_text('Innings')
                dpg.add_combo(tag='tp_innings', items=list(view.INNINGS_LABELS), width=80,
                              callback=lambda _s, v: self._on_setting('innings', int(v)))
                with dpg.group(horizontal=True):
                    for key, label in (('mercy', 'Mercy rule'), ('stars', 'Star skills'), ('items', 'Items'),
                                       ('home_bats_first', 'Home team bats first')):
                        dpg.add_checkbox(label=label, tag=f'tp_{key}', user_data=key,
                                         callback=lambda _s, v, k: self._on_setting(k, bool(v)))
                        dpg.add_spacer(width=10)
            with dpg.table_row():
                dpg.add_text('Hotkey', tag='tp_hotkey_label')
                dpg.add_button(tag='tp_hotkey', width=COMBO_W, callback=lambda: self._on_hotkey_click())
                with dpg.group(horizontal=True):
                    dpg.add_checkbox(label='Listen for the hotkey', tag='tp_listen',
                                     callback=lambda _s, v: self._on_listen(bool(v)))
                    dpg.add_text('', tag='tp_hotkey_note', color=_DIM)
        with dpg.tooltip('tp_hotkey'):
            dpg.add_text('Click, then press the combination: a key alone or with Ctrl, Shift and Alt, for '
                         'example Ctrl+Shift+T or Alt+F8. Esc or a click elsewhere keeps the old one. Pick one that '
                         'does nothing else in Dolphin or the game.', wrap=420)
        with dpg.tooltip('tp_listen'):
            dpg.add_text('While ticked, pressing the hotkey in Dolphin sends the match, as "Send to game" does. '
                         'It is live only while the game is on the main menu and Dolphin\'s window is in front; '
                         'during a match the keyboard is not read. Sluggies Tools must stay open.', wrap=420)
        dpg.add_spacer(height=6)
        with dpg.group(horizontal=True):
            dpg.add_button(label='Send to game', tag='tp_send', width=170, height=44,
                           callback=lambda: self._on_act('send'))
            dpg.bind_item_theme('tp_send', 'primary_theme')
            dpg.add_button(label='Check', tag='tp_check', width=110, height=44,
                           callback=lambda: self._on_act('check'))
            dpg.add_text('', tag='tp_progress', color=_DIM)
        dpg.add_text('', tag='tp_queue_note', color=_OK, wrap=1100)
        with dpg.tooltip('tp_check'):
            dpg.add_text('Runs the same check as "Send to game" and lists what would refuse the match. Nothing '
                         'is written to the game.', wrap=380)
        dpg.add_text('', tag='tp_refusals', color=_ERROR, wrap=1200)
        dpg.add_text('', tag='tp_notes', color=_WARN, wrap=1200)

    def _build_matchday(self):
        dpg.add_text('A matchday is a list of matches played one after the other. Set a match up on the Match page '
                     '(teams, stadium, day or night) and add it here. While the matchday is on, "Send to game" and '
                     'the hotkey send its next match; rules, controllers, CPU level and "Stop on screen" are the '
                     'Match page\'s, the same for every match.', color=_DIM, wrap=1100)
        with dpg.group(horizontal=True):
            dpg.add_checkbox(label='Play the matchday', tag='tp_queue_on',
                             callback=lambda _s, v: self._on_queue('on', bool(v)))
            dpg.add_button(label='Add the match of the Match page', tag='tp_queue_add',
                           callback=lambda: self._on_queue('add'))
            dpg.add_button(label='Start over', tag='tp_queue_restart', callback=lambda: self._on_queue('restart'))
            dpg.add_button(label='Clear', tag='tp_queue_clear', callback=lambda: self._on_queue('clear'))
        dpg.add_text('', tag='tp_queue_status', color=_DIM, wrap=1100)
        with dpg.child_window(tag='tp_queue', height=EDITOR_H - 90, border=False):
            pass

    def _draw_matchday(self):
        s = self.settings
        dpg.set_value('tp_queue_on', s.queue_on)
        dpg.set_value('tp_queue_status', view.queue_status(s))
        note = ''
        if s.queued:
            note = ('The matchday is on: every match of it was played.' if s.queue_at >= len(s.queue) else
                    f'The matchday is on: match {s.queue_at + 1} of {len(s.queue)} is sent ('
                    + view.fixture_text(s.queue[s.queue_at]) + '), not the teams and stadium chosen above.')
        dpg.set_value('tp_queue_note', note)
        dpg.configure_item('tp_queue_status', color=_OK if s.queued and s.queue_at < len(s.queue) else _DIM)
        dpg.configure_item('tp_queue_add', enabled=bool(s.away and s.home))
        dpg.delete_item('tp_queue', children_only=True)
        rows = view.queue_rows(s, self.teams)
        if not rows:
            return
        with dpg.table(parent='tp_queue', header_row=True, policy=dpg.mvTable_SizingFixedFit, borders_innerH=True):
            for label in ('', 'Match', '', 'Order', ''):
                dpg.add_table_column(label=label)
            for k, (text, state, problem) in enumerate(rows):
                colour = _OFF if state == 'played' else _TEXT
                with dpg.table_row():
                    dpg.add_text(f'{k + 1}', color=colour)
                    dpg.add_text(text, color=_WARN if problem else colour)
                    dpg.add_text(problem or {'played': 'played', 'next': 'next', 'later': ''}[state],
                                 color=_WARN if problem else _OK if state == 'next' else _OFF)
                    with dpg.group(horizontal=True):
                        dpg.add_button(label='Up', small=True, user_data=k, enabled=k > 0,
                                       callback=lambda _s, _a, n: self._on_queue('up', n))
                        dpg.add_button(label='Down', small=True, user_data=k, enabled=k < len(rows) - 1,
                                       callback=lambda _s, _a, n: self._on_queue('down', n))
                    with dpg.group(horizontal=True):
                        dpg.add_button(label='Play next', small=True, user_data=k, enabled=state != 'next',
                                       callback=lambda _s, _a, n: self._on_queue('next', n))
                        dpg.add_button(label='Remove', small=True, user_data=k,
                                       callback=lambda _s, _a, n: self._on_queue('remove', n))

    def _on_queue(self, what, value=None):
        s = self.settings
        if what == 'on':
            s.queue_on = value
        elif what == 'add':
            view.queue_add(s)
        elif what == 'restart':
            s.queue_at = 0
        elif what == 'clear':
            s.queue, s.queue_at = [], 0
        elif what in ('up', 'down'):
            view.queue_move(s, value, -1 if what == 'up' else 1)
        elif what == 'next':
            s.queue_at = value
        elif what == 'remove':
            view.queue_remove(s, value)
        self._queue_changed()

    def _queue_changed(self):
        self._clear_verdict()
        self._save_settings()
        self._configure_session()
        self._draw_matchday()

    def _build_teams(self):
        with dpg.group(horizontal=True):
            dpg.add_button(label='Open team file...', tag='tp_file_open', callback=lambda: self._pick_file('open'))
            dpg.add_button(label='New team file...', tag='tp_file_new', callback=lambda: self._pick_file('new'))
            dpg.add_button(label='Save a copy as...', tag='tp_file_copy', callback=lambda: self._pick_file('copy'))
            for tag, text in (('tp_file_open', 'Use another team file: its teams replace the list below.'),
                              ('tp_file_new', 'Start an empty team file and use it from now on.'),
                              ('tp_file_copy', 'Save these teams to a second file, as a backup or to share. '
                                               'The tab keeps working on the current file.')):
                with dpg.tooltip(tag):
                    dpg.add_text(text, wrap=420)
            dpg.add_button(label='Import MSS-AutoTeam teams...', tag='tp_file_import',
                           callback=lambda: self._pick_file('import'))
            with dpg.tooltip('tp_file_import'):
                dpg.add_text('Adds the teams of an MSS-AutoTeam teams.json to this team file (that file is only '
                             'read). Batting order and positions are kept; stars, bench and designated hitter '
                             'start empty. Miis are looked up in the Mii database of the Dolphin in Maintenance.',
                             wrap=420)
            dpg.add_text('', tag='tp_file', color=_DIM)
        dpg.add_text('', tag='tp_file_error', color=_ERROR, wrap=1200)
        with dpg.group(horizontal=True):
            with dpg.group():
                with dpg.child_window(tag='tp_team_list', width=240, height=LIST_H, border=True):
                    pass
                with dpg.group(horizontal=True):
                    dpg.add_button(label='New', tag='tp_team_new', callback=lambda: self._on_team_new())
                    dpg.add_button(label='Duplicate', tag='tp_team_copy', callback=lambda: self._on_team_copy())
                    dpg.add_button(label='Delete', tag='tp_team_delete', callback=lambda: self._on_team_delete())
            with dpg.child_window(tag='tp_editor', height=EDITOR_H, border=False):
                pass

    def _build_captains(self):
        dpg.add_text('The game knows a team by its captain. Its twelve captains are fixed; here more characters '
                     'become captains, so the picker can send a team led by any of them. An added captain is not '
                     'on the game\'s own captain select screen (only the picker reaches it), and it borrows the '
                     'team logo, emblem, portrait, star gains and chance jingle of one of the twelve. Its star '
                     'moves are its own stats ("captain", star pitch and star swing in the Stat Editor).',
                     color=_DIM, wrap=1100)
        with dpg.child_window(tag='tp_captains', height=EDITOR_H - 40, border=False):
            pass
        with dpg.group(horizontal=True):
            dpg.add_button(label='Write to game', tag='tp_captains_write', width=170, height=36,
                           callback=lambda: self._on_captains_write())
            dpg.bind_item_theme('tp_captains_write', 'primary_theme')
            dpg.add_button(label='Undo changes', tag='tp_captains_undo', height=36,
                           callback=lambda: self._on_captains_undo())
            dpg.add_text('', tag='tp_captains_status', color=_DIM)
        with dpg.tooltip('tp_captains_write'):
            dpg.add_text('Writes the captain list to main.dol in 3_Output_Dat right away. Adding the first captain '
                         'adds a code area, so Gecko codes made for the stock game stop working. Deploy the files '
                         'and restart the game afterwards.', wrap=420)

    # ------------------------------------------------------------------ files
    def _teams_path(self):
        path = self.settings.teams_file or self.default_teams
        return path if os.path.isabs(path) else os.path.join(os.path.dirname(self.settings_path), path)

    def _load_teams(self):
        """Read the team file of the settings (the default file does not have to exist yet)."""
        path = self._teams_path()
        self.teams, self.teams_error = [], ''
        if os.path.isfile(path):
            try:
                self.teams = T.load(path)
            except T.TeamError as exc:
                self.teams_error = str(exc)
        elif self.settings.teams_file:
            self.teams_error = f'{path} is missing.'
        if self.team is not None:
            self.team = next((t for t in self.teams if t.name == self.team.name), None)
        if self.team is None and self.teams:
            self.team = self.teams[0]

    def _save_teams(self):
        if self.teams_error:
            return False                       # never write over a file that could not be read
        path = self._teams_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            T.save(path, self.teams)
        except OSError as exc:
            self.app.log_line(f'[team picker] the team file was not saved: {exc}', _WARN)
            self.app.toast.error('The team file was not saved.')
            return False
        return True

    def _save_settings(self):
        try:
            os.makedirs(os.path.dirname(self.settings_path), exist_ok=True)
            T.save_settings(self.settings_path, self.settings)
        except OSError as exc:
            self.app.log_line(f'[team picker] the settings were not saved: {exc}', _WARN)

    def _pick_file(self, what):
        folder = os.path.dirname(self._teams_path())
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
        filters = [('Team files', '*' + T.EXTENSION), ('All files', '*.*')]
        if what == 'open':
            self.app.pick_files('tp_open_dialog', 'Open a team file', filters, self._on_open_file,
                                initial_dir=folder, remember=view.DIR_SETTING)
            return
        if what == 'import':
            self.app.pick_files('tp_open_dialog', 'Import teams from an MSS-AutoTeam teams.json',
                                [('MSS-AutoTeam teams', '*.json'), ('All files', '*.*')], self._on_import_file)
            return
        title = 'New team file' if what == 'new' else 'Save a copy of the teams as'
        self.app.pick_files('tp_save_dialog', title, filters,
                            self._on_new_file if what == 'new' else self._on_copy_file, initial_dir=folder,
                            save=True, default_ext=T.EXTENSION.lstrip('.'), remember=view.DIR_SETTING)

    def _use_file(self, path):
        self.settings.teams_file = path
        self.team = None
        self._load_teams()
        self._save_settings()
        self._teams_changed(save=False)

    def _on_open_file(self, paths):
        path = next((p for p in paths if p and os.path.isfile(p)), None)
        if path is None:
            return
        self._use_file(path)
        if self.teams_error:
            self.app.toast.error('The team file was not read.', hint=None)
        else:
            self.app.toast.ok(f'Team file opened: {os.path.basename(path)}')

    def _on_import_file(self, paths):
        path = next((p for p in paths if p and os.path.isfile(p)), None)
        if path is None or self.teams_error:
            return
        try:
            new, notes = migrate.read(path, self._miis())
        except T.TeamError as exc:
            self.app.log_line(f'[team picker] {exc}', _WARN)
            self.app.toast.error('The teams were not imported.')
            return
        added = migrate.add(self.teams, new)
        for line in notes:
            self.app.log_line(f'[team picker] {line}', _WARN)
        if added:
            self.team = added[0]
        self._teams_changed()
        count = f'{len(added)} team{"" if len(added) == 1 else "s"} imported'
        if notes:
            self.app.toast.warn(count + ': see the log for what to check.')
        else:
            self.app.toast.ok(count + '.')

    def _on_new_file(self, paths):
        if not paths or not paths[0]:
            return
        try:
            T.save(paths[0], [])
        except OSError as exc:
            self.app.log_line(f'[team picker] {paths[0]} was not written: {exc}', _WARN)
            self.app.toast.error('The team file was not created.')
            return
        self._use_file(paths[0])
        self.app.toast.ok(f'New team file: {os.path.basename(paths[0])}')

    def _on_copy_file(self, paths):
        if not paths or not paths[0]:
            return
        try:
            T.save(paths[0], self.teams)
        except OSError as exc:
            self.app.log_line(f'[team picker] {paths[0]} was not written: {exc}', _WARN)
            self.app.toast.error('The copy was not saved.')
            return
        self.app.toast.ok(f'Teams saved to {os.path.basename(paths[0])}')

    # ------------------------------------------------------------------ reading the game
    def _dol_key(self):
        try:
            st = os.stat(os.path.join(self.picker.output_dir, 'main.dol'))
            return st.st_size, st.st_mtime_ns
        except OSError:
            return None

    def refresh(self):
        """Read the output game again (characters, captains, bench, options) and redraw."""
        if not dpg.does_item_exist('team_picker_tab'):
            return
        self._dol = self._dol_key()
        try:
            self.game, self.game_error = self.picker.game()[1], ''
        except L.LinkError as exc:
            self.game, self.game_error = view.NO_GAME, str(exc)
        self.choices = view.Choices(self.game)
        base = view.added_captains(self.game)
        if self.captain_draft == self.captain_base or self.game_error:
            self.captain_draft = [list(row) for row in base]       # no unwritten changes: follow the game
        self.captain_base = base
        self._redraw()

    def on_open(self):
        self.session.start()
        self.refresh()

    def stop(self):
        self.session.stop()

    # ------------------------------------------------------------------ drawing
    def _redraw(self):
        self._draw_match()
        self._draw_team_list()
        self._draw_editor()
        self._draw_matchday()
        self._draw_captains()
        self._draw_top()
        self._shown = None

    def _draw_captains(self):
        dpg.delete_item('tp_captains', children_only=True)
        game, c, draft = self.game, self.choices, self.captain_draft
        stock = list(game.captains[:view.STOCK_CAPTAINS])
        if len(stock) < view.STOCK_CAPTAINS:
            dpg.add_text(self.game_error or 'The output game could not be read.', parent='tp_captains', color=_DIM)
            return
        sources = [c.label(cid) for cid in stock]
        with dpg.group(parent='tp_captains'):
            with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, borders_innerH=True):
                for label in ('Index', 'Captain', 'Borrows from', 'Order', ''):
                    dpg.add_table_column(label=label)
                for index, cid in enumerate(stock):
                    with dpg.table_row():
                        dpg.add_text(str(index), color=_DIM)
                        dpg.add_text(c.label(cid), color=_DIM)
                        dpg.add_text('the game\'s own captain', color=_OFF)
                        dpg.add_text('')
                        dpg.add_text('')
                for k, (cid, source) in enumerate(draft):
                    with dpg.table_row():
                        dpg.add_text(str(view.STOCK_CAPTAINS + k))
                        dpg.add_text(c.label(cid))
                        dpg.add_combo(items=sources, default_value=sources[source], width=COMBO_W, user_data=k,
                                      callback=lambda _s, v, n: self._set_captain_source(n, sources.index(v)))
                        with dpg.group(horizontal=True):
                            dpg.add_button(label='Up', small=True, user_data=k, enabled=k > 0,
                                           callback=lambda _s, _a, n: self._move_captain(n, -1))
                            dpg.add_button(label='Down', small=True, user_data=k, enabled=k < len(draft) - 1,
                                           callback=lambda _s, _a, n: self._move_captain(n, 1))
                        dpg.add_button(label='Remove', small=True, user_data=k,
                                       callback=lambda _s, _a, n: self._remove_captain(n))
            candidates = [c.label(cid) for cid in view.captain_candidates(game, draft)]
            with dpg.group(horizontal=True):
                dpg.add_combo(tag='tp_captain_new', items=candidates, width=COMBO_W,
                              default_value=candidates[0] if candidates else '')
                dpg.add_button(label='Add captain',
                               enabled=bool(candidates) and view.STOCK_CAPTAINS + len(draft) < view.MAX_CAPTAINS,
                               callback=lambda: self._add_captain(dpg.get_value('tp_captain_new')))
            notes = view.captain_notes(game, draft, self.teams)
            dpg.add_text('\n'.join(notes), color=_WARN, show=bool(notes), wrap=1000)

    def _captains_edited(self):
        self._draw_captains()
        self._shown = None

    def _set_captain_source(self, index, source):
        self.captain_draft[index][1] = source
        self._captains_edited()

    def _move_captain(self, index, delta):
        view.move_captain(self.captain_draft, index, delta)
        self._captains_edited()

    def _remove_captain(self, index):
        del self.captain_draft[index]
        self._captains_edited()

    def _add_captain(self, label):
        cid = self.choices.cid(label) if label else None
        if cid is not None and view.add_captain(self.game, self.captain_draft, cid):
            self._captains_edited()

    def _on_captains_undo(self):
        self.captain_draft = [list(row) for row in self.captain_base]
        self._captains_edited()

    def _on_captains_write(self):
        if self.grid._options_locked() or self.game_error:
            self.app.toast.warn('Not now: a command is running or edits are pending on the Character grid tab.')
            return
        command = view.captain_command(self.game, self.captain_draft)

        def done(code, _output):
            if code == 0:
                self.captain_draft = [list(row) for row in self.captain_base]      # follow the game again
            self.refresh()
            if code != 0:
                self.app.log_line('[team picker] the captains were not written: see the log above.', _WARN)
                self.app.toast.error('The captains were not written.')
                return
            self.app.toast.ok('Captains written. Deploy the files and restart the game.')
            if self.grid._deploying():
                self.grid._deploy(patched=True)
        if not self.app.run_chain([command], on_done=done):
            self.app.toast.warn('Not started: another command is running. Try again when it is done.')

    def _draw_top(self):
        on = game_options.TEAM_PICKER_KEY in self.game.options
        outdated = on and self.game.picker_outdated
        dpg.configure_item('tp_option', label=UPDATE if outdated else DISABLE if on else ENABLE)
        if self.game_error:
            text, color = self.game_error, _WARN
        elif outdated:
            text, color = ('Team picker: the one in 3_Output_Dat is from an older version of the tool and cannot '
                           'be used. Update it, deploy the files and restart the game.'), _WARN
        elif on:
            text, color = 'Team picker: on in 3_Output_Dat (deploy the files and restart the game to use it)', _OK
        else:
            text, color = 'Team picker: off in 3_Output_Dat', _DIM
        dpg.set_value('tp_option_status', text)
        dpg.configure_item('tp_option_status', color=color)
        warnings = []
        user = dolphin_config.user_dir(str(self.app.settings.get(gui_unpack.DOLPHIN_SETTING, '') or ''))
        if user:
            codes = dolphin_config.gecko_codes(user)
            if codes and dolphin_config.cheats_enabled(user):
                warnings.append('Gecko codes are enabled in Dolphin and can break the picker: ' + ', '.join(codes))
            if self.hotkey is not None:
                clashes = dolphin_config.hotkey_clashes(user, self.hotkey)
                if clashes:
                    warnings.append(f'The hotkey {self.hotkey.text} is also: ' + '; '.join(clashes))
        dpg.set_value('tp_warnings', '\n'.join(warnings))
        dpg.configure_item('tp_warnings', show=bool(warnings))

    def _draw_match(self):
        s = self.settings
        names = [t.name for t in self.teams]
        for side in ('away', 'home'):
            chosen = getattr(s, side)
            dpg.configure_item(f'tp_{side}', items=names)
            dpg.set_value(f'tp_{side}', chosen if chosen in names else '')
            team = next((t for t in self.teams if t.name == chosen), None)
            note = view.team_summary(team, self.choices) if team else (
                'No teams yet: make one on the Teams page.' if not names else 'Choose a team.')
            dpg.set_value(f'tp_{side}_note', note)
            dpg.configure_item(f'tp_{side}_note', color=_WARN if team and team.problems() else _DIM)
        view.fix_night(s)
        day, night = view.night_allowed(s.stadium)
        dpg.set_value('tp_stadium', view.STADIUM_NAMES[s.stadium])
        dpg.set_value('tp_night', s.night)
        dpg.configure_item('tp_night', enabled=day and night)
        dpg.set_value('tp_mode', T.MODES.get(s.mode, view.MODE_LABELS[0]))
        dpg.set_value('tp_level', T.LEVEL_NAMES.get(s.level, view.LEVEL_LABELS[1]))
        dpg.set_value('tp_stop', T.STOPS.get(s.stop, view.STOP_LABELS[0]))
        dpg.set_value('tp_innings', str(s.innings))
        for key in ('mercy', 'stars', 'items', 'home_bats_first'):
            dpg.set_value(f'tp_{key}', getattr(s, key))
        self._show_hotkey()
        dpg.set_value('tp_listen', s.listen)
        dpg.set_value('tp_hotkey_note', self.hotkey_error)
        dpg.configure_item('tp_hotkey_note', color=_ERROR)
        dpg.configure_item('tp_hotkey', enabled=s.listen)
        dpg.configure_item('tp_hotkey_label', color=_TEXT if s.listen else _OFF)
        dpg.bind_item_theme('tp_hotkey', 0 if s.listen else 'tp_off_theme')

    def _draw_team_list(self):
        dpg.set_value('tp_file', self._teams_path())
        dpg.set_value('tp_file_error', self.teams_error)
        dpg.configure_item('tp_file_error', show=bool(self.teams_error))
        dpg.delete_item('tp_team_list', children_only=True)
        for n, team in enumerate(self.teams):
            label = team.name + ('  (not ready)' if team.problems() else '')
            dpg.add_selectable(label=label, parent='tp_team_list', default_value=team is self.team, user_data=n,
                               callback=lambda _s, _a, index: self._on_team_select(index))

    def _miis(self):
        """The Mii database of the Dolphin in the settings (also called from the session's thread)."""
        user = dolphin_config.user_dir(str(self.app.settings.get(gui_unpack.DOLPHIN_SETTING, '') or ''))
        return M.read(user) if user else []

    def _draw_editor(self):
        dpg.delete_item('tp_editor', children_only=True)
        team = self.team
        miis = self._miis()
        if team is None:
            dpg.add_text('Press "New" to make a team.' if not self.teams_error else '', parent='tp_editor',
                         color=_DIM)
            return
        c = self.choices
        with dpg.group(parent='tp_editor'):
            with dpg.group(horizontal=True):
                dpg.add_text('Name')
                dpg.add_input_text(default_value=team.name, width=NAME_W, on_enter=True,
                                   callback=lambda s, v: self._on_rename(s, v))
                dpg.add_spacer(width=12)
                dpg.add_text('Captain')
                dpg.add_combo(items=c.captain_items(team.captain), default_value=c.label(team.captain),
                              width=COMBO_W, callback=lambda _s, v: self._edit(view.set_captain, c.cid(v)))
            dpg.add_text('Batting order, top to bottom. A Mii is chosen from Dolphin\'s Mii database'
                         + ('' if miis else ' (none found: check the Dolphin folder in the settings)')
                         + '. With a Mii to pick by hand the picker stops on the roster screen, and the batting '
                         'order and positions are yours to set in the game.', color=_DIM, wrap=900)
            with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, borders_innerH=True):
                for label in ('#', 'Player', 'Position', 'Star', 'Order', 'Mii'):
                    dpg.add_table_column(label=label)
                for row, player in enumerate(team.lineup):
                    with dpg.table_row():
                        dpg.add_text(str(row + 1) + ('  C' if player.id == team.captain else ''))
                        dpg.add_combo(items=c.lineup_items(player.id), default_value=c.label(player.id),
                                      width=COMBO_W, user_data=row,
                                      callback=lambda _s, v, r: self._edit(
                                          view.set_player, r, c.cid(v, self.team.lineup[r].id if
                                                                    self.team.lineup[r].is_mii else T.MII_FIRST)))
                        dpg.add_combo(items=list(T.POSITIONS), default_value=T.POSITIONS[player.position], width=70,
                                      user_data=row, callback=lambda _s, v, r: self._edit(
                                          view.set_position, r, T.POSITIONS.index(v)))
                        dpg.add_checkbox(default_value=player.star, user_data=row,
                                         callback=lambda _s, v, r: self._set_star(self.team.lineup[r], v))
                        with dpg.group(horizontal=True):
                            dpg.add_button(label='Up', small=True, user_data=row, enabled=row > 0,
                                           callback=lambda _s, _a, r: self._edit(view.move, r, -1))
                            dpg.add_button(label='Down', small=True, user_data=row,
                                           enabled=row < len(team.lineup) - 1,
                                           callback=lambda _s, _a, r: self._edit(view.move, r, 1))
                        if player.is_mii and miis:
                            items, current = view.mii_items(player, miis)
                            dpg.add_combo(items=items, default_value=current, width=COMBO_W, user_data=row,
                                          callback=lambda _s, v, r: self._choose_mii(self.team.lineup[r], v))
                        elif player.is_mii:
                            dpg.add_input_text(default_value=player.mii, width=160, user_data=row,
                                               hint='the Mii\'s name',
                                               callback=lambda _s, v, r: self._set_mii(self.team.lineup[r], v))
                        else:
                            dpg.add_text('')
            if len(team.lineup) < T.ROWS:
                dpg.add_button(label='Add player', callback=lambda: self._add_row())
            dpg.add_spacer(height=4)
            bench_note = (f'the game\'s bench has {self.game.bench} per team' if self.game.bench
                          else 'the game has no bench: a team with bench players is refused')
            dpg.add_text(f'Bench ({bench_note})')
            for k, player in enumerate(team.bench):
                with dpg.group(horizontal=True):
                    dpg.add_combo(items=c.bench_items(player.id), default_value=c.label(player.id), width=COMBO_W,
                                  user_data=k, callback=lambda _s, v, n: self._edit(
                                      view.set_bench, n, c.cid(v, self.team.bench[n].id if
                                                               self.team.bench[n].is_mii else T.MII_FIRST)))
                    dpg.add_checkbox(label='Star', default_value=player.star, user_data=k,
                                     callback=lambda _s, v, n: self._set_star(self.team.bench[n], v))
                    if player.is_mii and miis:
                        items, current = view.mii_items(player, miis)
                        dpg.add_combo(items=items, default_value=current, width=COMBO_W, user_data=k,
                                      callback=lambda _s, v, n: self._choose_mii(self.team.bench[n], v))
                    elif player.is_mii:
                        dpg.add_input_text(default_value=player.mii, width=160, user_data=k,
                                           hint='the Mii\'s name',
                                           callback=lambda _s, v, n: self._set_mii(self.team.bench[n], v))
                    dpg.add_button(label='Remove', small=True, user_data=k,
                                   callback=lambda _s, _a, n: self._remove_bench(n))
            with dpg.group(horizontal=True):
                dpg.add_button(label='Add bench player', enabled=len(team.bench) < T.MAX_BENCH,
                               callback=lambda: self._edit_game(view.add_bench))
                dpg.add_spacer(width=12)
                dpg.add_text('Designated hitter')
                dpg.add_combo(items=c.dh_items(team), default_value=c.dh_label(team), width=COMBO_W,
                              callback=lambda _s, v: self._set_dh(c.dh_value(v)))
            problems = team.problems()
            dpg.add_text('\n'.join(problems), color=_ERROR, show=bool(problems), wrap=900)

    # ------------------------------------------------------------------ editing
    def _teams_changed(self, save=True):
        if save:
            self._save_teams()
        names = [t.name for t in self.teams]
        changed = False
        for side in ('away', 'home'):
            if getattr(self.settings, side) and getattr(self.settings, side) not in names:
                setattr(self.settings, side, '')
                changed = True
        if changed:
            self._save_settings()
        self._clear_verdict()
        self._configure_session()
        self._redraw()

    def _edit(self, change, *args):
        if self.team is None or any(a is None for a in args):
            return
        change(self.team, *args)
        self._teams_changed()

    def _edit_game(self, change):
        if self.team is not None:
            change(self.team, self.game)
            self._teams_changed()

    def _quiet_edit(self):
        """An edit that leaves every combo as it is: saved without rebuilding the page (a typed field keeps its
        focus)."""
        self._save_teams()
        self._clear_verdict()
        self._configure_session()

    def _set_star(self, player, value):
        player.star = bool(value)
        self._quiet_edit()

    def _set_mii(self, player, value):
        player.mii, player.mii_id = value.strip(), ''
        self._quiet_edit()

    def _choose_mii(self, player, label):
        view.set_mii(player, label, self._miis())
        self._quiet_edit()

    def _add_row(self):
        used = {p.position for p in self.team.lineup}
        free = next((p for p in range(T.ROWS) if p not in used), 0)
        ids = [cid for cid in sorted(self.game.characters) if not T.is_mii(cid)] or [self.team.captain]
        self.team.lineup.append(T.Player(ids[0], free))
        self._teams_changed()

    def _remove_bench(self, index):
        del self.team.bench[index]
        self._teams_changed()

    def _set_dh(self, value):
        self.team.dh = value
        self._teams_changed()

    def _on_rename(self, item, value):
        old = self.team.name
        problem = view.rename(self.teams, self.team, value)
        if problem:
            dpg.set_value(item, old)
            self.app.toast.warn(problem)
            return
        for side in ('away', 'home'):
            if getattr(self.settings, side) == old:
                setattr(self.settings, side, self.team.name)
        self._save_settings()
        self._teams_changed()

    def _on_team_select(self, index):
        self.team = self.teams[index]
        self._draw_team_list()
        self._draw_editor()

    def _on_team_new(self):
        if self.teams_error:
            return
        self.team = view.new_team(self.teams, self.game)
        self.teams.append(self.team)
        self._teams_changed()

    def _on_team_copy(self):
        if self.team is None:
            return
        self.team = view.copy_team(self.teams, self.team)
        self.teams.append(self.team)
        self._teams_changed()

    def _on_team_delete(self):
        team = self.team
        if team is None:
            return

        def delete():
            self.teams.remove(team)
            self.team = self.teams[0] if self.teams else None
            self._teams_changed()
        self.app.confirm('Delete team', f'Delete the team "{team.name}" from the team file?', delete)

    # ------------------------------------------------------------------ match settings
    def _on_setting(self, key, value):
        setattr(self.settings, key, value)
        view.fix_night(self.settings)
        self._clear_verdict()
        self._save_settings()
        self._configure_session()
        self._draw_match()
        self._draw_matchday()

    def _parse_hotkey(self):
        try:
            self.hotkey, self.hotkey_error = H.parse(self.settings.hotkey), ''
        except H.HotkeyError as exc:
            self.hotkey, self.hotkey_error = None, str(exc)

    def _show_hotkey(self, held=None):
        """The hotkey field's caption: the hotkey, or while it records, the modifiers held so far."""
        if not self.capturing:
            label = self.settings.hotkey
        elif held:
            label = '+'.join(m for m in H.MODIFIERS if m in held) + '+...'
        else:
            label = CAPTURE_TEXT
        if dpg.get_item_label('tp_hotkey') != label:
            dpg.configure_item('tp_hotkey', label=label)

    def _on_hotkey_click(self):
        """The field records the next key combination pressed in this window."""
        if self.pressed is None:
            self.app.toast.warn('The hotkey needs Windows.')
            return
        if H.captured(self.pressed) is not None:
            return                               # "clicked" by Space or Enter: the key just recorded, not a click
        self.capturing = not self.capturing
        self.capture_armed = False
        self._show_hotkey()

    def _capture_tick(self):
        """While the field records: take the first key pressed with the modifiers held then. Esc, a click
        elsewhere or another window in front ends it without a change."""
        if not self.capturing:
            return
        if self.foreground() != os.getpid() or (dpg.is_mouse_button_clicked(dpg.mvMouseButton_Left)
                                               and not dpg.is_item_hovered('tp_hotkey')):
            self.capturing = False
            self._show_hotkey()
            return
        combo = H.captured(self.pressed)
        if not self.capture_armed:               # a key still down from before the click is not the answer
            self.capture_armed = combo is None
            return
        if combo is None:
            self._show_hotkey(H.held_modifiers(self.pressed))
            return
        self.capturing = False
        if combo.key != 'Esc' or combo.modifiers:
            self.settings.hotkey = combo.text
            self._parse_hotkey()
            self._save_settings()
            self._configure_session()
            self._draw_top()
            self._shown = None
        self._show_hotkey()

    def _on_listen(self, value):
        if value and (self.hotkey is None or H.system_keys()[0] is None):
            dpg.set_value('tp_listen', False)
            self.app.toast.warn('The hotkey needs Windows and a valid key combination.')
            return
        self.settings.listen = value
        self.capturing = False
        self._save_settings()
        self._configure_session()
        self._draw_match()
        if value:
            self.session.start()

    def _match(self):
        if self.teams_error:
            return self.teams_error
        return view.match_or_reason(self.settings, self.teams)

    def _configure_session(self):
        self.session.configure(self.hotkey, self.settings.listen, self._match())

    def _clear_verdict(self):
        """The lines under the buttons judged the match as it was: gone once the match changes."""
        for tag in ('tp_progress', 'tp_refusals', 'tp_notes'):
            if dpg.does_item_exist(tag):
                dpg.set_value(tag, '')

    def _on_act(self, kind):
        self.session.start()
        dpg.set_value('tp_progress', 'Checking...' if kind == 'check' else 'Sending...')
        self.session.request(kind, self._match())

    # ------------------------------------------------------------------ the game option
    def _on_option(self):
        if self.grid._options_locked() or self.game_error:
            self.app.toast.warn('Not now: a command is running or edits are pending on the Character grid tab.')
            return
        enable = game_options.TEAM_PICKER_KEY not in self.game.options or self.game.picker_outdated
        command = ('--game-options', '--on' if enable else '--off', game_options.TEAM_PICKER_KEY)

        def done(code, _output):
            self.refresh()
            if code != 0:
                self.app.log_line('[team picker] the game option was not changed: see the log above.', _WARN)
                self.app.toast.error('The team picker was not ' + ('enabled.' if enable else 'disabled.'))
                return
            self.app.toast.ok('Team picker enabled. Deploy the files and restart the game.' if enable
                              else 'Team picker disabled.')
            if self.grid._deploying():
                self.grid._deploy(patched=True)
        if not self.app.run_chain([command], on_done=done):
            self.app.toast.warn('Not started: another command is running. Try again when it is done.')

    # ------------------------------------------------------------------ session events
    def _emit(self, name, payload):
        """Called on the session's thread: hand the event to the GUI thread."""
        self.app.output_queue.put(('call', self._on_event, name, payload))

    def _on_event(self, name, payload):
        if not dpg.does_item_exist('team_picker_tab'):
            return
        if name == 'state':
            self.state = payload
            self._shown = None
        elif name == 'verdict':
            kind, verdict = payload
            dpg.set_value('tp_refusals', '\n'.join(verdict.refusals))
            dpg.set_value('tp_notes', '\n'.join(verdict.notes))
            if not verdict.ok:
                dpg.set_value('tp_progress', 'Not sent.' if kind != 'check' else 'The match cannot be sent.')
                if kind != 'check':
                    self.app.toast.error('Match not sent: ' + verdict.refusals[0], hint=None)
                for line in verdict.refusals:
                    self.app.log_line(f'[team picker] refused: {line}', _WARN)
            elif kind == 'check':
                dpg.set_value('tp_progress', 'The match can be sent.')
            else:
                dpg.set_value('tp_progress', 'Sent.')
        elif name == 'stage':
            dpg.set_value('tp_progress', B.STAGES.get(payload, '').capitalize() + '...')
        elif name == 'picked':
            if payload is None:
                dpg.set_value('tp_progress', 'The pick did not reach its end and was called off.')
                self.app.toast.warn('The pick did not reach its end and was called off.')
            else:
                text = B.STAGES.get(payload, '').capitalize() + '.'
                dpg.set_value('tp_progress', text)
                self.app.toast.ok(text)
        elif name == 'match_over':
            self.app.log_line('[team picker] the game is back on the main menu'
                              + (' after the match.' if payload else ' (the match was not started).'), _DIM)
            if payload and view.queue_advance(self.settings):
                self._queue_changed()
                s = self.settings
                if s.queue_at < len(s.queue):
                    self.app.toast.ok(f'Matchday: match {s.queue_at + 1} of {len(s.queue)} is next.')
                else:
                    self.app.toast.ok('Matchday: every match was played.')
        elif name == 'error':
            self.app.log_line(f'[team picker] {payload}', _WARN)

    # ------------------------------------------------------------------ every frame
    def tick(self):
        if not dpg.does_item_exist('team_picker_tab'):
            return
        self._capture_tick()
        if dpg.get_frame_count() % 30 == 0 and not self.app.busy and self._dol_key() != self._dol:
            self.refresh()
        shown = (self.state, self.settings.listen, self.hotkey is not None, self.app.busy,
                 bool(self.teams_error), self.team is not None, self.captain_draft != self.captain_base)
        if shown == self._shown:
            return
        self._shown = shown
        state, listening, has_hotkey, busy, file_bad, has_team, captains_changed = shown
        dpg.configure_item('tp_captains_write', enabled=captains_changed and not busy)
        dpg.configure_item('tp_captains_undo', enabled=captains_changed)
        dpg.set_value('tp_captains_status', 'Changes not written to the game yet.' if captains_changed
                      else f'{len(self.captain_base)} added captain{"" if len(self.captain_base) == 1 else "s"} '
                           'in 3_Output_Dat.')
        dpg.configure_item('tp_captains_status', color=_WARN if captains_changed else _DIM)
        text = S.STATE_TEXT.get(state, 'Open this tab or tick "Listen for the hotkey" to look for the game.')
        if listening and has_hotkey:
            text += (f'  Hotkey {self.hotkey.text}: ' + ('listening.' if state == S.MENU else 'paused.'))
        dpg.set_value('tp_state', text)
        dpg.configure_item('tp_state', color=STATE_COLORS.get(state, _DIM))
        dpg.configure_item('tp_option', enabled=not busy)
        for tag in ('tp_team_new', 'tp_file_copy', 'tp_file_import'):
            dpg.configure_item(tag, enabled=not file_bad)
        for tag in ('tp_team_copy', 'tp_team_delete'):
            dpg.configure_item(tag, enabled=has_team and not file_bad)
