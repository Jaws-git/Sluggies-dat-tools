"""The Stat Editor tab's tool sub-tabs: Chemistry tools, Randomizer, Files, Extras, Credits.

A mixin of ``gui_stat_editor.StatEditorTab``; the logic is in ``StatEditor/``: ``view.py`` (bulk chemistry
changes), ``randomize.py`` (the randomizers and the "reverse" buttons), ``gecko.py`` (Gecko code export and
loader), ``files.py`` (stat set files, the Sluggers Stat Editor's own save files, patch notes).

Everything here only sets drafts, as the value sub-tabs do: the tab stages them by itself, "Patch Game" writes
them. The Gecko export is the one thing that leaves the tab another way: a code for a game with the original
stat tables, shown as text to copy.
"""

import os
import webbrowser

import dearpygui.dearpygui as dpg

from Gameplay.view import load_image
from StatEditor import files, gecko, groups, randomize, view
from gui_stat_values import _DIM, _ERROR, _OK, _ORANGE, _TEXT, _WARN, STAT_LABELS

WEBSITE = 'https://philenarion.github.io/Sluggers-Stat-Editor/'
WEBSITE_LABEL = 'Website'
ATTRIBUTION = "Based on Philenarion's Sluggers Stat Editor"
# The editor's thanks list (v4.4), without its line about the bridge to Sluggies Tools, which no longer exists.
CREDITS = ('Thanks to :',
           'LlamaTrauma, for all their work and amazing website this program is based on',
           'The Fun Guy, for their many, many discoveries diving into the code',
           'lonelyVoxel, for their work on firebro which inspired me to do this',
           'harrhy, for all their help with the github and the executable',
           'Knockoff, Kircher, C², Zpocalypse, JK41 and others for testing and various findings',
           'Becket, for their gathering of knowledge and help finding it',
           "Everyone else I'm forgetting :)")
CHEM_COLORS = {view.BAD: (255, 110, 100, 255), view.NEUTRAL: (120, 170, 255, 255), view.GOOD: (120, 220, 140, 255),
               None: (160, 160, 160, 255)}
DIRECTIONS = ('One-Sided', 'Both Sides')
CHEM_TYPES = ('Negative', 'Neutral', 'Positive')
GLOBAL_CHOICES = ('Reset every chem', 'All bad chem', 'All neutral chem', 'All good chem')
GLOBAL_VALUES = (view.RESET, view.BAD, view.NEUTRAL, view.GOOD)
COLOR_MIN, COLOR_MAX = (0, 1, 2, 3, 4, 5), (6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 99)
SETS_DIR_REL = os.path.join('_gui', 'Stat_Sets')
SETS_DIR_SETTING = 'stat_set_last_dir'
TEXT_DIR_SETTING = 'stat_text_last_dir'
EDITOR_SAVE_HINT = ('Reads save files of the Sluggers Stat Editor up to v4.4 (its "Save Files" folder). Only values '
                    'that differ from the original game are taken; star boosts are skipped (Gameplay tab).')
RANDOM_OTHER = (26, 27, 5, 7, 6, 29)                   # the randomizer's "Other stats" block, in the editor's order
CHANCE_OF = {27: 'Chance (%) :', 7: 'Chance of Standard (%) :', 6: 'Chance of Standard (%) :'}
# StatOptions flag -> the editor's label
RANDOM_FLAGS = (('force_captain', 'Force captain (a star swing makes a captain)'),
                ('swing_only_captain', 'Star swing: only randomize if captain'),
                ('pitch_only_captain', 'Star pitch: only randomize if captain'),
                ('link_star_power', 'Link Captain Star Powers'),
                ('link_only_star_power', 'Only link if both are on'),
                ('random_pitch_bar', 'Randomize Pitching bar'),
                ('update_pitch_bar', 'Update Pitching bar'),
                ('update_bars', 'Update other stat bars'),
                ('double_abilities', 'Allow double abilities'),
                ('variation', 'Modify around current stats'))
RANDOM_LINKS = (('link_pitch', 'Force charge pitch speed XX% higher than curveball speed (0 to only limit):', 15),
                ('link_contact', 'Force charge contact XX% lower than slap contact (0 to only limit):', 33),
                ('link_power', 'Force charge power XX% higher than slap power (0 to only limit):', 25))


class StatToolsMixin:
    """Chemistry tools, Randomizer, Files, Extras and Credits (module docstring)."""

    # ------------------------------------------------------------------ Chemistry tools
    def _build_chemistry(self):
        with dpg.tab(label='Chemistry tools', tag='se_tab_chem'):
            with dpg.group(horizontal=True):
                dpg.add_text('Bulk changes of character chemistry. To edit single pairs and to see the whole '
                             'picture, use the Chemistry tab (it shows staged values).', color=_DIM)
                dpg.add_button(label='Open the Chemistry tab', small=True,
                               callback=lambda: dpg.set_value('main_tab_bar', 'chemistry_tab'))
            with dpg.group(horizontal=True):
                with dpg.group():
                    dpg.add_text('Choose direction', color=_OK)
                    dpg.add_radio_button(items=list(DIRECTIONS), tag='se_chem_dir', default_value=DIRECTIONS[1],
                                         callback=lambda: self._show_chemistry())
                    dpg.add_spacer(height=4)
                    dpg.add_text('Choose Chem Type', color=_OK)
                    dpg.add_radio_button(items=list(CHEM_TYPES), tag='se_chem_type', default_value=CHEM_TYPES[2])
                    dpg.add_spacer(height=4)
                    dpg.add_text('Characters/Groups', color=_OK)
                    dpg.add_combo(items=[], tag='se_chem_from', width=260, default_value=groups.PICK,
                                  callback=lambda: self._show_chemistry())
                    dpg.add_text('with', tag='se_chem_word')
                    dpg.add_combo(items=[], tag='se_chem_to', width=260, default_value=groups.PICK,
                                  callback=lambda: self._show_chemistry())
                    dpg.add_button(label='Change chem', tag='se_chem_change', width=260,
                                   callback=lambda: self._on_chem_change())
                dpg.add_spacer(width=16)
                with dpg.group():
                    dpg.add_text('Global Changes', color=_OK)
                    dpg.add_checkbox(label='Apply to miis', tag='se_chem_miis')
                    dpg.add_radio_button(items=list(GLOBAL_CHOICES), tag='se_chem_global',
                                         default_value=GLOBAL_CHOICES[2])
                    dpg.add_button(label='Everyone with Everyone', tag='se_chem_ee', width=260,
                                   callback=lambda: self._on_chem_global('ee'))
                    dpg.add_button(label='Top choice with Everyone', tag='se_chem_ce', width=260,
                                   callback=lambda: self._on_chem_global('ce'))
                    dpg.add_button(label='Everyone to Top choice', tag='se_chem_ec', width=260,
                                   callback=lambda: self._on_chem_global('ec'))
                    dpg.add_spacer(height=4)
                    dpg.add_text('Extra Options', color=_OK)
                    dpg.add_button(label='Everyone chem with themselves', tag='se_chem_self', width=260,
                                   callback=lambda: self._chem_tool(view.chem_self))
                    dpg.add_button(label='Every variant chem with each other', tag='se_chem_variants', width=260,
                                   callback=lambda: self._chem_tool(view.chem_variants))
                dpg.add_spacer(width=16)
                with dpg.group():
                    dpg.add_text('Selected character/group chems', color=_OK)
                    dpg.add_child_window(tag='se_chem_recap', width=250, height=300, border=True)
            self.edit_buttons += ['se_chem_change', 'se_chem_ee', 'se_chem_ce', 'se_chem_self', 'se_chem_variants']
            dpg.add_separator()
            dpg.add_text('Chemistry Randomizer', color=_OK)
            defaults = randomize.ChemOptions()
            with dpg.group(horizontal=True):
                with dpg.group():
                    dpg.add_text('Fully Random')
                    for key, label in (('bad', 'Bad chem ratio'), ('neutral', 'Neutral chem ratio'),
                                       ('good', 'Good chem ratio')):
                        dpg.add_slider_int(label=label, tag=f'se_chemrand_{key}', min_value=0, max_value=10,
                                           default_value=getattr(defaults, key), width=150)
                    dpg.add_button(label='Randomize each chem', tag='se_chemrand_full', width=260,
                                   callback=lambda: self._on_chem_random(randomize.chem_full_random))
                dpg.add_spacer(width=16)
                with dpg.group():
                    dpg.add_text('Random Graph')
                    for key, label in (('graph_bad', 'Average bad chem'), ('graph_good', 'Average good chem'),
                                       ('graph_deviation', 'Deviation from average')):
                        dpg.add_slider_int(label=label, tag=f'se_chemrand_{key}', min_value=0, max_value=20,
                                           default_value=getattr(defaults, key), width=150)
                    dpg.add_button(label='Create Random Graph', tag='se_chemrand_graph', width=260,
                                   callback=lambda: self._on_chem_random(randomize.chem_graph_random))
                dpg.add_spacer(width=16)
                with dpg.group():
                    for key, label in (('miis', 'Randomize miis'), ('colors', 'Randomize colors'),
                                       ('separate_variants', 'Separate variants'), ('self_chem', 'Allow self chem'),
                                       ('asymmetric', 'Allow assymetric chem'),
                                       ('unused', 'Allow unused characters')):
                        dpg.add_checkbox(label=label, tag=f'se_chemrand_{key}',
                                         callback=lambda: self.update_enabled())
                        if key == 'colors':
                            with dpg.group(horizontal=True):
                                dpg.add_combo(items=[str(v) for v in COLOR_MIN], tag='se_chemrand_color_min',
                                              default_value=str(defaults.color_min), width=60)
                                dpg.add_text('to')
                                dpg.add_combo(items=[str(v) for v in COLOR_MAX], tag='se_chemrand_color_max',
                                              default_value=str(defaults.color_max), width=60)
                                dpg.add_text('character per color')
            self.edit_buttons += ['se_chemrand_full', 'se_chemrand_graph']

    def _chem_entries(self):
        return (groups.find(self.entries, dpg.get_value('se_chem_from')),
                groups.find(self.entries, dpg.get_value('se_chem_to')))

    def _both(self) -> bool:
        return dpg.get_value('se_chem_dir') == DIRECTIONS[1]

    def _show_chemistry(self):
        """The dropdowns, the colour of "to / with" and the selection's chemistry list."""
        both = self._both()
        for tag in ('se_chem_from', 'se_chem_to'):
            dpg.configure_item(tag, items=groups.labels(self.entries))
            if groups.find(self.entries, dpg.get_value(tag)) is None:
                dpg.set_value(tag, groups.PICK)
        start, end = self._chem_entries()
        dpg.set_value('se_chem_word', 'with' if both else 'to')
        dpg.configure_item('se_chem_ce', label='Top choice with Everyone' if both else 'Top choice to Everyone')
        value, known = None, bool(start and end and self.snap.usable)
        if known:
            value = view.chem_between(self.snap, self.drafts, start.ids, end.ids, both)
        dpg.configure_item('se_chem_word', color=CHEM_COLORS[value] if known else _TEXT)
        dpg.delete_item('se_chem_recap', children_only=True)
        for entry in (start, end) if self.snap.usable else ():
            if entry is None:
                continue
            dpg.add_text(f'{entry.name} has chem with:', parent='se_chem_recap', wrap=230)
            for other, found in view.chem_recap(self.snap, self.drafts, entry.ids):
                dpg.add_text(f'   {self.snap.name(other)}', parent='se_chem_recap', color=CHEM_COLORS.get(found,
                                                                                                         CHEM_COLORS[None]))

    def _on_chem_change(self):
        start, end = self._chem_entries()
        if not self.editable():
            return
        if start is None or end is None:
            self.say(groups.PICK)
            return
        value = CHEM_TYPES.index(dpg.get_value('se_chem_type'))
        self.say(view.chem_change(self.snap, self.drafts, start.ids, end.ids, value, self._both(), start.name,
                                  end.name))
        self.redraw()

    def _on_chem_global(self, which: str):
        if not self.editable():
            return
        value = GLOBAL_VALUES[GLOBAL_CHOICES.index(dpg.get_value('se_chem_global'))]
        miis = bool(dpg.get_value('se_chem_miis'))
        start = self._chem_entries()[0]
        if which == 'ee':
            lines = view.chem_everyone(self.snap, self.drafts, value, miis)
        elif start is None:
            lines = [groups.PICK]
        elif which == 'ce':
            lines = view.chem_from(self.snap, self.drafts, start.ids, value, self._both(), miis, start.name)
        else:
            lines = view.chem_to(self.snap, self.drafts, start.ids, value, miis, start.name)
        self.say(lines)
        self.redraw()

    def _chem_tool(self, tool):
        if self.editable():
            self.say(tool(self.snap, self.drafts))
            self.redraw()

    def _chem_options(self) -> 'randomize.ChemOptions':
        options = randomize.ChemOptions()
        for key in ('bad', 'neutral', 'good', 'graph_bad', 'graph_good', 'graph_deviation'):
            setattr(options, key, int(dpg.get_value(f'se_chemrand_{key}')))
        for key in ('miis', 'colors', 'separate_variants', 'self_chem', 'asymmetric', 'unused'):
            setattr(options, key, bool(dpg.get_value(f'se_chemrand_{key}')))
        options.color_min = int(dpg.get_value('se_chemrand_color_min'))
        options.color_max = int(dpg.get_value('se_chemrand_color_max'))
        return options

    def _on_chem_random(self, tool):
        if self.editable():
            self.say(tool(self.snap, self.drafts, self._chem_options(), self.rng))
            self.redraw()

    # ------------------------------------------------------------------ Randomizer
    def _build_randomizer(self):
        self.rand_members = []                         # the IDs added to the randomizer, in the order added
        self.rand_checks = {}                          # {stat index: tick box}
        self.rand_ranges = {}                          # {stat index: (min, max, range inputs)}
        self.rand_chances = {}                         # {stat index: chance input}
        with dpg.tab(label='Randomizer', tag='se_tab_rand'):
            with dpg.group(horizontal=True):
                dpg.add_text('Choose character/group to add :')
                dpg.add_combo(items=[], tag='se_rand_who', width=260, default_value=groups.PICK)
                dpg.add_button(label='Add to randomizer', callback=lambda: self._on_rand_member(True))
                dpg.add_button(label='Remove from randomizer', callback=lambda: self._on_rand_member(False))
                dpg.add_checkbox(label='Randomize everyone', tag='se_rand_everyone')
            dpg.add_text('No character added to randomizer', tag='se_rand_list', wrap=1000, color=_DIM)
            dpg.add_button(label='! ! ! RANDOMIZE ! ! !', tag='se_rand_go', width=260,
                           callback=lambda: self._on_randomize())
            dpg.bind_item_theme('se_rand_go', 'grid_warn_theme')
            self.edit_buttons.append('se_rand_go')
            dpg.add_text('Choose stats to randomize :', color=_OK)
            with dpg.group(horizontal=True):
                with dpg.group():
                    dpg.add_text('Warning : can cause graphical glitches', color=_ORANGE)
                    for index in (0, 1):
                        self._rand_check(index)
                    for index in (2, 4, 8, 9):
                        self._rand_check(index)
                    with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
                        for label in ('', 'Minimum', 'Maximum', 'Range (on each side)'):
                            dpg.add_table_column(label=label)
                        for index in (24, 22, 23, 28, 10, 12, 11, 13, 14, 16, 17, 15):
                            limits = randomize.STAT_RANGES[index]
                            with dpg.table_row():
                                self._rand_check(index, f' ({limits.low}-{limits.high})')
                                self.rand_ranges[index] = tuple(
                                    dpg.add_input_int(width=90, step=0, default_value=value, min_value=low,
                                                      max_value=high, min_clamped=True, max_clamped=True)
                                    for value, low, high in ((limits.default_min, limits.low, limits.high),
                                                             (limits.default_max, limits.low, limits.high),
                                                             (limits.default_range, 0, limits.range_high)))
                    dpg.add_slider_int(label='Distribution (0-Uniform, 10-Normal)', tag='se_rand_distribution',
                                       min_value=0, max_value=10, default_value=0, width=200)
                dpg.add_spacer(width=20)
                with dpg.group():
                    dpg.add_text('Other stats', color=_OK)
                    for index in RANDOM_OTHER:
                        with dpg.group(horizontal=True):
                            self._rand_check(index)
                            if index in CHANCE_OF:
                                dpg.add_text(CHANCE_OF[index], color=_DIM)
                                self.rand_chances[index] = dpg.add_input_int(
                                    width=70, step=0, default_value=50, min_value=0, max_value=100, min_clamped=True,
                                    max_clamped=True)
                    dpg.add_spacer(height=6)
                    dpg.add_text('Options', color=_OK)
                    for key, label in RANDOM_FLAGS:
                        dpg.add_checkbox(label=label, tag=f'se_rand_{key}')
                    dpg.add_spacer(height=6)
                    for key, label, default in RANDOM_LINKS:
                        with dpg.group(horizontal=True):
                            dpg.add_checkbox(tag=f'se_rand_{key}_on')
                            dpg.add_input_int(tag=f'se_rand_{key}', width=60, step=0, default_value=default,
                                              min_value=0, max_value=100, min_clamped=True, max_clamped=True)
                            dpg.add_text(label, wrap=420)

    def _rand_check(self, index: int, suffix: str = ''):
        self.rand_checks[index] = dpg.add_checkbox(label=STAT_LABELS[index] + suffix)

    def _on_rand_member(self, add: bool):
        entry = groups.find(self.entries, dpg.get_value('se_rand_who'))
        if entry is None:
            self.say(groups.PICK)
            return
        for cid in entry.ids:
            if add and cid not in self.rand_members:
                self.rand_members.append(cid)
            elif not add and cid in self.rand_members:
                self.rand_members.remove(cid)
        self._show_randomizer()

    def _show_randomizer(self):
        dpg.configure_item('se_rand_who', items=groups.labels(self.entries))
        if groups.find(self.entries, dpg.get_value('se_rand_who')) is None:
            dpg.set_value('se_rand_who', groups.PICK)
        present = set(self.snap.ids)
        self.rand_members = [cid for cid in self.rand_members if cid in present]
        dpg.set_value('se_rand_list', ', '.join(self.snap.name(cid) for cid in self.rand_members)
                      or 'No character added to randomizer')

    def _on_randomize(self):
        if not self.editable():
            return
        options = randomize.StatOptions()
        options.ticked = {index for index, check in self.rand_checks.items() if dpg.get_value(check)}
        options.ranges = {index: tuple(int(dpg.get_value(item)) for item in items)
                          for index, items in self.rand_ranges.items()}
        options.chances = {index: int(dpg.get_value(item)) for index, item in self.rand_chances.items()}
        options.distribution = int(dpg.get_value('se_rand_distribution'))
        for key, _label in RANDOM_FLAGS:
            setattr(options, key, bool(dpg.get_value(f'se_rand_{key}')))
        for key, _label, _default in RANDOM_LINKS:
            setattr(options, key, int(dpg.get_value(f'se_rand_{key}')) if dpg.get_value(f'se_rand_{key}_on')
                    else None)
        options.traj_groups = tuple(index for index, _name in self.traj.offered())
        everyone = bool(dpg.get_value('se_rand_everyone'))
        members = list(self.snap.ids) if everyone else list(self.rand_members)
        self.say(randomize.randomize_stats(self.snap, self.drafts, members, options, self.rng, everyone))
        self.redraw()

    # ------------------------------------------------------------------ Files
    def _build_files(self):
        self.gecko_members = []                        # the IDs of the Gecko export's selection
        with dpg.tab(label='Files', tag='se_tab_files'):
            dpg.add_text('Stat sets', color=_OK)
            dpg.add_text('A stat set file holds values by character ID and field, so it fits any roster: characters '
                         'a roster does not have are skipped. Loading stages its values; "Patch '
                         'Game" writes them.', color=_DIM, wrap=1000)
            with dpg.group(horizontal=True):
                dpg.add_button(label='Save stat set...', tag='se_set_save', callback=lambda: self._pick_set(True))
                dpg.add_checkbox(label='Every value, not only the changed ones', tag='se_set_all')
                dpg.add_spacer(width=16)
                dpg.add_button(label='Load stat set...', tag='se_set_load', callback=lambda: self._pick_set(False))
                dpg.add_button(label='Load Stat Editor save file...', tag='se_save_load',
                               callback=lambda: self._pick_text('save'))
            with dpg.tooltip('se_save_load'):
                dpg.add_text(EDITOR_SAVE_HINT, wrap=420)
            with dpg.tooltip('se_set_save'):
                dpg.add_text('Saves what the tab shows: the game\'s values with the pending edits.', wrap=380)
            dpg.add_separator()
            dpg.add_text('Patch notes', color=_OK)
            dpg.add_button(label='Save patch notes...', tag='se_notes_save', callback=lambda: self._pick_text('notes'))
            with dpg.tooltip('se_notes_save'):
                dpg.add_text('A text file listing every value the tab shows that differs from the unedited '
                             'roster.', wrap=380)
            dpg.add_separator()
            dpg.add_text('Gecko code', color=_OK)
            dpg.add_text('For a game with the original stat tables: a Gecko code that sets the values this tab '
                         'shows, instead of writing them with "Patch Game". Star boosts are not part of it.',
                         color=_DIM, wrap=1000)
            dpg.add_text('', tag='se_gecko_reason', color=_WARN, wrap=1000)
            with dpg.group(horizontal=True):
                dpg.add_text('Characters selection :')
                dpg.add_combo(items=[], tag='se_gecko_who', width=260, default_value=groups.PICK)
                dpg.add_button(label='Add to selection', callback=lambda: self._on_gecko_member(True))
                dpg.add_button(label='Remove from selection', callback=lambda: self._on_gecko_member(False))
                dpg.add_button(label='Clear selection', callback=lambda: self._on_gecko_member(None))
            dpg.add_text('No character selected', tag='se_gecko_list', wrap=1000, color=_DIM)
            with dpg.group(horizontal=True):
                dpg.add_button(label='Generate entire code', tag='se_gecko_all',
                               callback=lambda: self._on_gecko(None, False))
                dpg.add_button(label='Generate for selection', tag='se_gecko_part',
                               callback=lambda: self._on_gecko(True, False))
                dpg.add_button(label='Generate for selection (rest is vanilla)', tag='se_gecko_rest',
                               callback=lambda: self._on_gecko(True, True))
                dpg.add_button(label='Copy to clipboard', tag='se_gecko_copy',
                               callback=lambda: dpg.set_clipboard_text(dpg.get_value('se_gecko_code')))
            dpg.add_text('', tag='se_gecko_warning', color=_ERROR, wrap=1000)
            dpg.add_input_text(tag='se_gecko_code', multiline=True, readonly=True, width=420, height=200)
            dpg.add_text('Gecko code loader', color=_OK)
            dpg.add_button(label='Load Gecko code file...', tag='se_gecko_load',
                           callback=lambda: self._pick_text('gecko'))
            with dpg.tooltip('se_gecko_load'):
                dpg.add_text('A text file of Gecko code lines (xxxxxxxx xxxxxxxx) for the original stat tables: '
                             'its values become changes in this tab.', wrap=380)
        for tag, extensions, name in (('se_set_save_dialog', (files.EXTENSION,), 'stats'),
                                      ('se_set_load_dialog', (files.EXTENSION, '.*'), ''),
                                      ('se_text_save_dialog', ('.txt',), 'patch_notes'),
                                      ('se_text_load_dialog', ('.txt', '.*'), '')):
            self.app.add_file_dialog(tag, extensions, color=(120, 220, 160, 255), default_filename=name)

    def _file_free(self) -> bool:
        return self.snap.usable and not self.app.busy and self.grid.action is None

    def _pick_set(self, save: bool):
        if not self._file_free() or (not save and not self.editable()):
            return
        folder = os.path.join(self.app.root_dir, SETS_DIR_REL)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            self.app.log_line(f'[stat editor] could not create {folder}: {exc}', _WARN)
        filters = [('Stat sets', '*' + files.EXTENSION), ('All files', '*.*')]
        self.app.pick_files('se_set_save_dialog' if save else 'se_set_load_dialog',
                            'Save the stat set as' if save else 'Load a stat set', filters,
                            self._on_set_save if save else self._on_set_load, initial_dir=folder, save=save,
                            default_ext=files.EXTENSION.lstrip('.'), remember=SETS_DIR_SETTING)

    def _on_set_save(self, paths):
        path = files.save_path(paths[0])
        try:
            count = files.save_set(path, self.snap, self.drafts, self.traj, bool(dpg.get_value('se_set_all')))
        except OSError as exc:
            self.app.log_line(f'[stat editor] could not write {path}: {exc}', _WARN)
            self.app.toast.error('The stat set was not saved.')
            return
        self.say(f'Stat set saved: {os.path.basename(path)} ({count} value{"s" if count != 1 else ""})')
        self.app.toast.ok(f'Stat set saved: {os.path.basename(path)}')

    def _take_file(self, read, path: str, what: str):
        """Run a loader that returns ``(lines, trajectory groups or None)`` and show its result."""
        try:
            lines, traj = read()
        except (files.StatFileError, gecko.GeckoError, OSError, UnicodeError) as exc:
            self.say(f'{os.path.basename(path)}: {exc}')
            self.app.toast.error(f'{what} was not loaded.')
            return
        if traj is not None:
            self.traj = traj
            self.save_traj()
        self.say(lines)
        self.redraw()

    def _on_set_load(self, paths):
        path = paths[0]
        self._take_file(lambda: files.load_set(path, self.snap, self.drafts), path, 'The stat set')

    def _pick_text(self, what: str):
        if not self._file_free() or (what != 'notes' and not self.editable()):
            return
        save = what == 'notes'
        title = {'notes': 'Save the patch notes as', 'save': 'Load a Sluggers Stat Editor save file',
                 'gecko': 'Load a Gecko code file'}[what]
        on_files = {'notes': self._on_notes, 'save': self._on_editor_save, 'gecko': self._on_gecko_file}[what]
        self.app.pick_files('se_text_save_dialog' if save else 'se_text_load_dialog', title,
                            [('Text files', '*.txt'), ('All files', '*.*')], on_files, save=save,
                            default_ext='txt', remember=TEXT_DIR_SETTING,
                            default_name='patch_notes' if save else None)

    def _on_notes(self, paths):
        path = paths[0] if os.path.splitext(paths[0])[1] else paths[0] + '.txt'
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(files.patch_notes(self.snap, self.drafts, self.traj))
        except OSError as exc:
            self.app.log_line(f'[stat editor] could not write {path}: {exc}', _WARN)
            self.app.toast.error('The patch notes were not saved.')
            return
        self.say('Patch Notes Generated')
        self.app.toast.ok(f'Patch notes saved: {os.path.basename(path)}')

    def _on_editor_save(self, paths):
        path, vanilla = paths[0], load_image(self.in_dol)
        if vanilla is None:
            self.say('1_Input/main.dol is missing: a Stat Editor save file is compared with it')
            return
        self._take_file(lambda: files.load_editor_save(path, self.snap, self.drafts, vanilla), path, 'The save file')

    def _on_gecko_file(self, paths):
        path = paths[0]

        def read():
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                return gecko.load(f.read(), self.snap, self.drafts), None
        self._take_file(read, path, 'The Gecko code')

    def _on_gecko_member(self, add):
        if add is None:
            self.gecko_members = []
        else:
            entry = groups.find(self.entries, dpg.get_value('se_gecko_who'))
            if entry is None:
                self.say(groups.PICK)
                return
            for cid in entry.ids:
                if add and cid not in self.gecko_members:
                    self.gecko_members.append(cid)
                elif not add and cid in self.gecko_members:
                    self.gecko_members.remove(cid)
        self._show_files()

    def _gecko_problem(self) -> str | None:
        """Why no Gecko code can be made for this game, or None."""
        if not self.snap.usable:
            return None
        if gecko.refusal(self.snap):
            return f'No Gecko export for this game. {gecko.refusal(self.snap)}'
        if load_image(self.in_dol) is None:
            return 'No Gecko export: 1_Input/main.dol is missing (the code holds the differences from it).'
        return None

    def _show_files(self):
        dpg.configure_item('se_gecko_who', items=groups.labels(self.entries))
        if groups.find(self.entries, dpg.get_value('se_gecko_who')) is None:
            dpg.set_value('se_gecko_who', groups.PICK)
        present = set(self.snap.ids)
        self.gecko_members = sorted(cid for cid in self.gecko_members if cid in present)
        dpg.set_value('se_gecko_list', ', '.join(self.snap.name(cid) for cid in self.gecko_members)
                      or 'No character selected')
        dpg.set_value('se_gecko_reason', self._gecko_problem() or '')

    def _on_gecko(self, selection, rest_vanilla: bool):
        if not self.snap.usable or self._gecko_problem():
            return
        if selection and not self.gecko_members:
            self.say('No characters selected')
            return
        members = list(self.gecko_members) if selection else None
        try:
            code = gecko.generate(self.snap, self.drafts, load_image(self.in_dol), members, rest_vanilla)
        except gecko.GeckoError as exc:
            self.say(f'No Gecko code: {exc}')
            return
        dpg.set_value('se_gecko_code', code)
        too_big = gecko.line_count(code) > gecko.TOO_BIG
        dpg.set_value('se_gecko_warning', 'Warning : gecko code too big, consider selecting only the playing teams'
                      if too_big else '')
        self.say('Code generated for : ' + view.join(self.snap.name(cid) for cid in members) if members
                 else 'Complete code generated')

    # ------------------------------------------------------------------ Extras and Credits
    def _build_extras(self):
        with dpg.tab(label='Extras', tag='se_tab_extras'):
            dpg.add_text('Wacky Stuff', color=_OK)
            for tag, label, tool in (('chem', 'Reverse Chem', randomize.reverse_chem),
                                     ('stats', 'Reverse Stats', randomize.reverse_stats),
                                     ('hand', 'Reverse Handedness', randomize.reverse_hand)):
                dpg.add_button(label=label, tag=f'se_reverse_{tag}', width=260,
                               callback=lambda _s, _a, t: self._chem_tool(t), user_data=tool)
                self.edit_buttons.append(f'se_reverse_{tag}')
            dpg.add_spacer(height=8)
            dpg.add_checkbox(label='Dev Mode (unlock limits on stat edition)', tag='se_dev_mode',
                             callback=lambda _s, value: self._on_dev_mode(value))
            with dpg.tooltip('se_dev_mode'):
                dpg.add_text('The Stats sub-tab then takes any value its field can store. Values outside the usual '
                             'range still get a warning when they are staged.', wrap=380)

    def _on_dev_mode(self, on):
        self.dev_mode = bool(on)
        self.stats_form.relabel()
        self.say('Dev mode activated, at your own risks !' if on else
                 'Dev mode de-activated, edited stats may remain out of safe range')

    def _attribution(self):
        """The attribution text and its link button (in a horizontal group)."""
        dpg.add_text(ATTRIBUTION, color=_DIM)
        link = dpg.add_button(label=WEBSITE_LABEL, small=True, callback=lambda: self._open_url(WEBSITE))
        dpg.bind_item_theme(link, 'se_link_theme')
        with dpg.tooltip(link):
            dpg.add_text(WEBSITE)

    def _open_url(self, url: str):
        try:
            webbrowser.open(url)
        except Exception as exc:              # no browser: say where to go instead
            self.app.log_line(f'[stat editor] could not open a browser ({exc}); the page is {url}', _WARN)

    def _build_credits(self):
        with dpg.tab(label='Credits', tag='se_tab_credits'):
            with dpg.group(horizontal=True):
                self._attribution()
            dpg.add_spacer(height=8)
            for line in CREDITS:
                dpg.add_text(line)
                dpg.add_spacer(height=4)
