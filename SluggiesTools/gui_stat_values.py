"""The Stat Editor tab's value sub-tabs: Stats, Sizes & hitboxes, Speeds, Star gain, Trajectories.

A mixin of ``gui_stat_editor.StatEditorTab`` (which holds the snapshot, the drafts and the "Changes made" list);
the logic is ``StatEditor/view.py``.

* **Per-character sub-tabs** (Stats, Sizes & hitboxes): pick a character or a group; a group shows ``low - high``
  where its characters differ. ``FieldForm`` is one such form. **Stats** has no tick boxes: a typed value (Enter,
  or leaving the field) or a picked dropdown entry is a change for the selection at once; "Select stats to apply
  to everyone" and "Select stats to reset" open a dialog with the list of stats to tick. **Sizes & hitboxes**
  works as the Sluggers Stat Editor does (tick the values, type them, press a Change button), because its tick
  boxes also choose what the hitbox randomizer changes.
* **Global tables** (Speeds, Star gain, Trajectories): a typed value is a change at once; the tick boxes only choose
  the rows of the Reset buttons. A cell is a ``Slot``: an input bound to the global field its sub-tab shows now
  (the chosen team, the chosen trajectory group).

Every change is a draft (yellow) until the tab has staged it; pending values are orange, values that differ from the
unedited roster blue.
"""

import dearpygui.dearpygui as dpg

from StatEditor import fields, groups, randomize, view

_TEXT = (220, 220, 220, 255)
_DIM = (170, 170, 170, 255)
_WARN = (255, 210, 90, 255)
_OK = (120, 220, 140, 255)
_ERROR = (255, 120, 110, 255)
_PENDING = (255, 170, 70, 255)
_DRAFT = (255, 230, 120, 255)
_CHANGED = (130, 190, 255, 255)
_ORANGE = (255, 150, 60, 255)
MARK_COLORS = {view.DRAFT: _DRAFT, view.PENDING: _PENDING, view.CHANGED: _CHANGED}
INPUT_W = 170
LABEL_W = 270                                          # the tick box column of a per-character block
NOT_NUMERIC = 'Unexpected non-numerical value(s)'
STAT_PICKER = 'se_stat_picker'                         # the modal list of stats (apply to everyone / reset)

# The editor's own names of the stats (its tick boxes), by statsList / pitchingList / sizeList index.
STAT_LABELS = {0: 'Pitching Stance', 1: 'Batting Stance', 2: 'Character Class', 3: 'Unknown Stat (old traj)',
               4: 'Weight', 5: 'Captain', 6: 'Captain Star Pitch', 7: 'Captain Star Swing', 8: 'Fielding Ability',
               9: 'Baserunning Ability', 10: 'Slap Contact Size', 11: 'Charge Contact Size', 12: 'Slap Hit Power',
               13: 'Charge Hit Power', 14: 'Bunting', 15: 'Speed', 16: 'Outfield Throwing Speed', 17: 'Fielding',
               18: 'Displayed Pitching', 19: 'Displayed Batting', 20: 'Displayed Fielding', 21: 'Displayed Speed',
               22: 'Curveball Speed', 23: 'Charge Pitch Speed', 24: 'Curve', 25: 'Unknown Stat (old stamina)',
               26: 'Hit Trajectory', 27: 'Hit Curve', 28: 'Stamina', 29: 'Standard Star Pitch'}
PITCHING_LABELS = ('Wind up charge', 'Wind up captain star', 'Wind up curve', 'Change up speed', 'Change up height')
SIZE_LABELS = ('Size scale (Gameplay)', 'Size scale (Menus)', 'Regular', 'Facing away', 'Safer catch', 'Height',
               'Reach up threshold', '??? (height)', 'Dive', 'Line drive dive height', 'Jump', '??? (regular)',
               'Width', 'Height')
# The Stats sub-tab's layout (the editor's): the left column's blocks, then the right column's.
STATS_GLITCH, STATS_DANGER = (0, 1), (8, 9)
STATS_LEFT_TOP = (2, 4)
STATS_LEFT = (24, 22, 23, 28, 10, 12, 11, 13, 26, 27, 14, 16, 17, 15, 18, 19, 20, 21)
STATS_RIGHT = (5, 6, 7, 29, 3, 25)
GLITCH_TEXT = 'Warning : modifying can cause graphical glitches'
DANGER_TEXT = 'Warning : giving a character both will crash'
SPEED_SPLIT = 22                                       # the Speeds table's left half (the editor's "low" block)


def stat_field(index: int) -> fields.Field:
    return fields.CHARACTER_FIELDS[index]


STATS_FIELDS = tuple(f for f in fields.CHARACTER_FIELDS if f.group in ('stats', 'pitching'))
SIZE_FIELDS = tuple(f for f in fields.CHARACTER_FIELDS if f.group == 'size')


def field_label(f: fields.Field, dev_mode: bool = False) -> str:
    if f.group == 'size':
        return SIZE_LABELS[f.index]
    name = PITCHING_LABELS[f.index] if f.group == 'pitching' else STAT_LABELS[f.index]
    limits = fields.input_limits(f, dev_mode)
    if fields.choices(f) is None and limits is not None and limits[1] is not None:
        name += f' ({limits[0]}-{limits[1]})'
    return name


class Slot:
    """One input of a global table: ``field()`` is the global field it shows now (None: nothing chosen)."""

    def __init__(self, item, tip, field, kind):
        self.item, self.tip, self.field, self.kind = item, tip, field, kind


class FieldForm:
    """A who dropdown and one input per character field, with a tick box (``ticks``) or a plain label in front
    of it (module docstring). Without tick boxes a changed input goes to ``tab.on_form_value`` at once."""

    def __init__(self, tab, key: str, form_fields, ticks: bool = True):
        self.tab, self.key, self.fields, self.ticks = tab, key, tuple(form_fields), ticks
        self.rows = {}                                 # {Field: (tick box or label, input)}
        self.who = f'se_{key}_who'

    # -- build
    def build_who(self):
        with dpg.group(horizontal=True):
            dpg.add_text('Player(s) :')
            dpg.add_combo(items=[], tag=self.who, width=260, default_value=groups.PICK,
                          callback=lambda: self.tab.redraw())

    def row(self, f: fields.Field, extra=None):
        """A table row: tick box or label, input, and ``extra(f)``'s items in a third cell."""
        with dpg.table_row():
            label = field_label(f, self.tab.dev_mode) + ' :'
            if self.ticks:
                check = dpg.add_checkbox(label=label, callback=lambda: self.tab.update_enabled())
                changed = lambda: self.tab.update_enabled()                     # noqa: E731
            else:
                check = dpg.add_text(label)
                changed = lambda: self.tab.on_form_value(self, f)               # noqa: E731
            names = self.tab.choice_names(f)
            if names is not None:
                item = dpg.add_combo(items=list(names), width=INPUT_W, enabled=False, callback=changed)
            else:
                item = dpg.add_input_text(width=INPUT_W, enabled=False)        # without ticks: see ``poll``
            if extra is not None:
                extra(f)
        self.rows[f] = (check, item)

    def table(self, rows, label_width: int = LABEL_W):
        """A block of rows; every block of a column has the same label width, so the inputs line up."""
        with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
            dpg.add_table_column(width_fixed=True, init_width_or_weight=label_width)
            dpg.add_table_column()
            for f in rows:
                self.row(f)

    # -- state
    def entry(self) -> groups.Entry | None:
        return groups.find(self.tab.entries, dpg.get_value(self.who))

    def ticked(self) -> list[fields.Field]:
        if not self.ticks:
            return []
        return [f for f in self.fields if f in self.rows and dpg.get_value(self.rows[f][0])]

    def poll(self):
        """Every frame, without tick boxes: a text input that was just left (Enter, Tab, a click elsewhere) after
        an edit is a change. A callback would fire on every key, with half-typed numbers."""
        if self.ticks:
            return
        for f, (_label, item) in self.rows.items():
            if self.tab.choice_names(f) is None and dpg.is_item_deactivated_after_edit(item):
                self.tab.on_form_value(self, f)

    def typing(self) -> bool:
        return any(dpg.is_item_active(item) for _label, item in self.rows.values())

    def show(self):
        """Fill the inputs for the chosen character or group."""
        tab, entry = self.tab, self.entry()
        dpg.configure_item(self.who, items=groups.labels(tab.entries))
        if entry is None and dpg.get_value(self.who) != groups.PICK:
            dpg.set_value(self.who, groups.PICK)
        for f, (_check, item) in self.rows.items():
            found = view.group_value(tab.snap, tab.drafts, entry.ids, f) if entry and tab.snap.usable else None
            if tab.choice_names(f) is not None:
                dpg.configure_item(item, items=list(tab.choice_names(f, offered=True)))
            if not dpg.is_item_active(item):           # not under the user's hands
                dpg.set_value(item, tab.value_text(f, found))
            mark = view.mark(tab.snap, tab.drafts, entry.ids, f) if entry and tab.snap.usable else None
            dpg.bind_item_theme(item, f'se_mark_{mark}' if mark else 0)

    def enable(self, editable: bool, blocked=()):
        for f, (check, item) in self.rows.items():
            if self.ticks:
                dpg.configure_item(check, enabled=editable)
                on = bool(dpg.get_value(check))
            else:
                on = self.entry() is not None
            dpg.configure_item(item, enabled=editable and on and f not in blocked)

    def relabel(self):
        for f, (check, _item) in self.rows.items():
            label = field_label(f, self.tab.dev_mode) + ' :'
            if self.ticks:
                dpg.configure_item(check, label=label)
            else:
                dpg.set_value(check, label)

    def parse(self, f: fields.Field):
        """The value typed or picked for ``f`` (kept inside its input limits); None, after saying why, when it
        cannot be read."""
        tab, item = self.tab, self.rows[f][1]
        text = str(dpg.get_value(item)).strip()
        names = tab.choice_names(f)
        if names is not None:
            if text not in names:
                tab.say(f'Unexpected {view.plain(f)} value')
                return None
            return list(names).index(text)
        if f.kind == 'f32':
            if not text.replace('.', '', 1).replace('-', '', 1).isdecimal():
                tab.say(NOT_NUMERIC)
                return None
            value = float(text)
        else:
            if not text.isdecimal():
                tab.say(NOT_NUMERIC)
                return None
            value = int(text)
        limits = fields.input_limits(f, tab.dev_mode)
        if limits is not None:
            low, high = limits
            clamped = max(value, low) if low is not None else value
            clamped = min(clamped, high) if high is not None else clamped
            if clamped != value:
                value = clamped
                dpg.set_value(item, str(fields.short(value)))
        if f.problem(value):
            tab.say(f'{view.plain(f)}: {f.problem(value)}')
            return None
        return value

    def collect(self) -> dict | None:
        """``{Field: value}`` of the ticked rows; None (after saying why) when one cannot be read."""
        out = {}
        for f in self.ticked():
            value = self.parse(f)
            if value is None:
                return None
            out[f] = value
        return out


class StatValuesMixin:
    """Stats, Sizes & hitboxes, Speeds, Star gain and Trajectories (module docstring)."""

    # ------------------------------------------------------------------ shared
    def choice_names(self, f, offered: bool = False):
        """The dropdown names of ``f`` (None for a number). The trajectory groups have the tab's own names;
        ``offered``: only the groups in use."""
        if isinstance(f, fields.Field) and f.group == 'stats' and f.name == 'traj':
            return tuple(name for _i, name in self.traj.offered()) if offered else tuple(self.traj.names)
        return fields.choices(f)

    def value_text(self, f, found) -> str:
        if found is not None and found.single and self.choice_names(f) is not None:
            names = self.choice_names(f)
            return names[found.low] if 0 <= found.low < len(names) else str(found.low)
        return view.group_text(f, found)

    def _slot(self, item, field, kind: str) -> Slot:
        with dpg.tooltip(item):
            tip = dpg.add_text('', wrap=420)
        slot = Slot(item, tip, field, kind)
        dpg.configure_item(item, callback=self._on_slot, user_data=slot)
        self.slots.append(slot)
        return slot

    def _float_slot(self, field, kind: str, width: int = 90, fmt: str = '%.4f') -> Slot:
        return self._slot(dpg.add_input_float(width=width, step=0, format=fmt, on_enter=False), field, kind)

    def _int_slot(self, field, kind: str, low: int, high: int, width: int = 70) -> Slot:
        return self._slot(dpg.add_input_int(width=width, step=0, min_value=low, max_value=high, min_clamped=True,
                                            max_clamped=True), field, kind)

    def _on_slot(self, _sender, value, slot: Slot):
        g = slot.field()
        if g is None or not self.editable():
            self.redraw_slots()
            return
        if slot.kind == 'lead':
            leads = view.handicap_leads(self.snap, self.drafts)
            leads[int(g.row)] = value
            problem = view.handicap_order_problem(leads)
            if problem:
                self.say(problem)
                self.redraw_slots()
                return
        if g.problem(value):
            self.redraw_slots()
            return
        view.set_global(self.snap, self.drafts, g, value)
        if slot.kind == 'lead':
            view.fit_handicap_params(self.snap, self.drafts)
            self.redraw_slots()
        else:
            self.redraw_slots(values=False)

    def redraw_slots(self, values: bool = True):
        """The global tables' inputs: values (not while typing: ``values`` False), marks and tooltips."""
        usable, editable = self.snap.usable, self.editable()
        for slot in self.slots:
            g = slot.field()
            known = usable and g is not None and g in self.snap.pending.globals
            dpg.configure_item(slot.item, enabled=editable and known)
            if not known:
                dpg.bind_item_theme(slot.item, 0)
                dpg.set_value(slot.tip, 'Pick a team or a trajectory first.' if g is None else 'Not in this main.dol.')
                if values:
                    dpg.set_value(slot.item, 0)
                continue
            if values:
                dpg.set_value(slot.item, view.shown_global(self.snap, self.drafts, g))
            mark = view.mark_global(self.snap, self.drafts, g)
            dpg.bind_item_theme(slot.item, f'se_mark_{mark}' if mark else 0)
            dpg.set_value(slot.tip, view.tooltip(self.snap, self.drafts, g))
        self._shown = None

    def _reset_globals(self, chosen, line: str, nothing: str | None = None):
        if not self.editable():
            return
        chosen = list(chosen)
        if not chosen and nothing:
            self.say(nothing)
            return
        view.reset_globals(self.snap, self.drafts, chosen)
        self.say(line)
        self.redraw_slots()

    # ------------------------------------------------------------------ Stats
    def _build_stats(self):
        self.stats_form = form = FieldForm(self, 'stats', STATS_FIELDS, ticks=False)
        self.picked = set()                            # the stats ticked in the stat picker dialog
        with dpg.tab(label='Stats', tag='se_tab_stats'):
            form.build_who()
            with dpg.group(horizontal=True):
                with dpg.group():
                    dpg.add_text(GLITCH_TEXT, color=_ORANGE)
                    form.table(stat_field(i) for i in STATS_GLITCH)
                    form.table(stat_field(i) for i in STATS_LEFT_TOP)
                    dpg.add_text(DANGER_TEXT, color=_ORANGE)
                    form.table(stat_field(i) for i in STATS_DANGER)
                    form.table(stat_field(i) for i in STATS_LEFT)
                dpg.add_spacer(width=24)
                with dpg.group():
                    dpg.add_text('Actions', color=_OK)
                    for tag, label, call in (
                            ('everyone', 'Select stats to apply to everyone', lambda: self._open_stat_picker(True)),
                            ('pick_reset', 'Select stats to reset', lambda: self._open_stat_picker(False)),
                            ('reset_all', 'Reset All Stats', lambda: self._on_reset('stats', True, False)),
                            ('reset_all_every', 'Reset All Stats for everyone',
                             lambda: self._on_reset('stats', True, True))):
                        dpg.add_button(label=label, tag=f'se_stats_{tag}', width=300, callback=call)
                        self.edit_buttons.append(f'se_stats_{tag}')
                    with dpg.tooltip('se_stats_everyone'):
                        dpg.add_text('Tick stats in a list: every other character gets the chosen character\'s '
                                     'values of them.', wrap=340)
                    dpg.add_text('A typed value (Enter, or leaving the field) or a picked entry changes the chosen '
                                 'character or group at once.', color=_DIM, wrap=300)
                    dpg.add_spacer(height=8)
                    form.table(stat_field(i) for i in STATS_RIGHT)
                    dpg.add_spacer(height=8)
                    dpg.add_text('More pitching stats', color=_OK)
                    pitching = [f for f in STATS_FIELDS if f.group == 'pitching']
                    form.table(pitching[:1])
                    with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
                        dpg.add_table_column(width_fixed=True, init_width_or_weight=LABEL_W)
                        dpg.add_table_column()
                        with dpg.table_row():
                            dpg.add_text('    Force precharge :')
                            dpg.add_combo(items=list(fields.NO_YES), tag='se_precharge', width=INPUT_W, enabled=False,
                                          callback=lambda: self._on_precharge())
                    with dpg.tooltip('se_precharge'):
                        dpg.add_text('Picking Yes or No keeps each character\'s own wind up charge and only moves '
                                     f'it to that side where it is on the other: under {fields.PRECHARGE_BELOW} the '
                                     'pitch starts precharged.', wrap=380)
                    form.table(pitching[1:])

    def _actions(self, key: str, noun: str):
        """The editor's six action buttons of a per-character sub-tab."""
        for tag, label, call in (
                ('change', f'Change {noun}', lambda: self._on_change(key, False)),
                ('change_all', f'Change {noun} for everyone', lambda: self._on_change(key, True)),
                ('reset', f'Reset Selected {noun}', lambda: self._on_reset(key, False, False)),
                ('reset_all', f'Reset All {noun}', lambda: self._on_reset(key, True, False)),
                ('reset_every', f'Reset Selected {noun} for everyone', lambda: self._on_reset(key, False, True)),
                ('reset_all_every', f'Reset All {noun} for everyone', lambda: self._on_reset(key, True, True))):
            dpg.add_button(label=label, tag=f'se_{key}_{tag}', width=300, callback=call)
            self.edit_buttons.append(f'se_{key}_{tag}')

    def _form(self, key: str) -> FieldForm:
        return self.stats_form if key == 'stats' else self.sizes_form

    def _members(self, form: FieldForm, everyone: bool):
        """``(IDs, name)`` an action works on, or None after saying that nothing is picked."""
        if everyone:
            return self.snap.ids, view.EVERYONE
        entry = form.entry()
        if entry is None:
            self.say(groups.PICK)
            return None
        return entry.ids, entry.name

    def _on_change(self, key: str, everyone: bool):
        form = self._form(key)
        if not self.editable():
            return
        who = self._members(form, everyone)
        values = form.collect() if who else None
        if not values:
            return
        self.say(view.change(self.snap, self.drafts, who[0], values, who[1]))
        self.redraw()

    def _on_reset(self, key: str, everything: bool, everyone: bool):
        form = self._form(key)
        if not self.editable():
            return
        who = self._members(form, everyone)
        if who is None:
            return
        noun = 'all stats' if key == 'stats' else 'all hitbox'
        chosen = form.fields if everything else form.ticked()
        self.say(view.reset(self.snap, self.drafts, who[0], chosen, who[1], noun if everything else None))
        self.redraw()

    def on_form_value(self, form: FieldForm, f: fields.Field):
        """An input of a form without tick boxes changed: the value goes to the chosen character or group."""
        entry = form.entry()
        if not self.editable() or entry is None:
            if entry is None:
                self.say(groups.PICK)
            form.show()
            return
        value = form.parse(f)
        found = view.group_value(self.snap, self.drafts, entry.ids, f)
        if value is None or (found is not None and found.single and view.same(f, found.low, value)):
            form.show()                                # unreadable (the old text is back), or nothing new
            return
        self.say(view.change(self.snap, self.drafts, entry.ids, {f: value}, entry.name))
        self.redraw()

    def _on_precharge(self):
        """The Force precharge dropdown: every chosen character's wind up charge moves to that side."""
        entry = self.stats_form.entry()
        force = {'Yes': True, 'No': False}.get(dpg.get_value('se_precharge'))
        if not self.editable() or entry is None or force is None:
            if entry is None:
                self.say(groups.PICK)
            self.redraw()
            return
        charge = fields.character_field('pitching', 'charge')
        before = len(self.drafts)
        lines = view.change(self.snap, self.drafts, entry.ids, {charge: 0}, entry.name, force)
        if len(self.drafts) != before:
            self.say(lines)
        self.redraw()

    # -- the stat picker dialog
    def _open_stat_picker(self, apply: bool):
        """The list of stats with tick boxes: ``apply`` gives every character the chosen character's values of
        the ticked ones; else the ticked ones are reset, for the selection or for everyone."""
        entry = self.stats_form.entry()
        if not self.editable():
            return
        if apply and entry is None:
            self.say(groups.PICK)
            return
        if dpg.does_item_exist(STAT_PICKER):
            dpg.delete_item(STAT_PICKER)
        checks = {}

        def ticked():
            self.picked = {f for f, item in checks.items() if dpg.get_value(item)}
            return [f for f in STATS_FIELDS if f in self.picked]

        def tick_all(on):
            for item in checks.values():
                dpg.set_value(item, on)

        def run(action):
            chosen = ticked()
            dpg.delete_item(STAT_PICKER)
            if chosen and self.editable():
                action(chosen)
                self.redraw()

        def apply_to_everyone(chosen):
            values, mixed = {}, []
            for f in chosen:
                found = view.group_value(self.snap, self.drafts, entry.ids, f)
                if found is not None and found.single:
                    values[f] = found.low
                else:
                    mixed.append(view.plain(f))
            self.say(view.change(self.snap, self.drafts, self.snap.ids, values, view.EVERYONE))
            if mixed:
                self.say(f'Not applied, {entry.name} has several values: {view.join(mixed)}')

        def reset_for(everyone):
            members, who = (self.snap.ids, view.EVERYONE) if everyone else (entry.ids, entry.name)
            return lambda chosen: self.say(view.reset(self.snap, self.drafts, members, chosen, who))

        vw = dpg.get_viewport_client_width()
        title = f'Apply stats of {entry.name} to everyone' if apply else 'Select stats to reset'
        with dpg.window(tag=STAT_PICKER, label=title, modal=True, no_collapse=True, no_saved_settings=True,
                        autosize=True, pos=(max(0, (vw - 760) // 2), 80),
                        on_close=lambda *_: dpg.delete_item(STAT_PICKER)):
            dpg.add_text(f'Every other character gets the values {entry.name} has for the ticked stats.' if apply
                         else 'The ticked stats go back to the values of the roster without stat edits.')
            with dpg.group(horizontal=True):
                dpg.add_button(label='Tick all', small=True, callback=lambda: tick_all(True))
                dpg.add_button(label='Tick none', small=True, callback=lambda: tick_all(False))
            dpg.add_spacer(height=4)
            left = [stat_field(i) for i in (*STATS_GLITCH, *STATS_LEFT_TOP, *STATS_DANGER, *STATS_LEFT)]
            right = [stat_field(i) for i in STATS_RIGHT] + [f for f in STATS_FIELDS if f.group == 'pitching']
            with dpg.group(horizontal=True):
                for column in (left[:12], left[12:], right):
                    with dpg.group():
                        for f in column:
                            checks[f] = dpg.add_checkbox(label=field_label(f, self.dev_mode),
                                                         default_value=f in self.picked)
                    dpg.add_spacer(width=16)
            dpg.add_spacer(height=6)
            with dpg.group(horizontal=True):
                if apply:
                    ok = dpg.add_button(label='Apply to everyone', width=170, height=30,
                                        callback=lambda: run(apply_to_everyone))
                    dpg.bind_item_theme(ok, 'primary_theme')
                else:
                    if entry is not None:
                        ok = dpg.add_button(label=f'Reset for {entry.name}', height=30,
                                            callback=lambda: run(reset_for(False)))
                        dpg.bind_item_theme(ok, 'primary_theme')
                    dpg.add_button(label='Reset for everyone', width=170, height=30,
                                   callback=lambda: run(reset_for(True)))
                dpg.add_button(label='Cancel', width=110, height=30,
                               callback=lambda: (ticked(), dpg.delete_item(STAT_PICKER)))

    def _show_precharge(self):
        text = str(dpg.get_value(self.stats_form.rows[fields.character_field('pitching', 'charge')][1]))
        try:
            dpg.set_value('se_precharge', 'Yes' if view.precharge(float(text)) else 'No')
        except ValueError:
            dpg.set_value('se_precharge', '')

    # ------------------------------------------------------------------ Sizes & hitboxes
    def _build_sizes(self):
        self.sizes_form = form = FieldForm(self, 'sizes', SIZE_FIELDS)
        self.size_final = {}                           # {Field: text item} of the "final value" column
        self.size_random = {}                          # {Field: (min input, max input)}

        def extra(f):
            with dpg.group(horizontal=True):
                if f.index >= 2:
                    self.size_final[f] = dpg.add_text('', color=_DIM)
                else:
                    dpg.add_text('')
            low, high = randomize.SIZE_RANGES[f.index]
            step = dict(width=90, step=0, format='%.2f' if f.index < 2 else '%.0f')
            self.size_random[f] = (dpg.add_input_float(default_value=low, **step),
                                   dpg.add_input_float(default_value=high, **step))

        with dpg.tab(label='Sizes & hitboxes', tag='se_tab_sizes'):
            form.build_who()
            with dpg.group(horizontal=True):
                with dpg.group():
                    for title, rows in ((None, (SIZE_FIELDS[1], SIZE_FIELDS[0])), ('Catch Radius', SIZE_FIELDS[2:12]),
                                        ('Hitbox Size', SIZE_FIELDS[12:14])):
                        if title:
                            dpg.add_text(title, color=_OK)
                        with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
                            for label, width in (('', 210), ('Value', INPUT_W), ('Final value', 90),
                                                 ('Random min', 90), ('Random max', 90)):
                                dpg.add_table_column(label=label, width_fixed=True, init_width_or_weight=width)
                            for f in rows:
                                form.row(f, extra)
                    dpg.add_text('Catch radius and hitbox values are percent of the gameplay size scale; "Final '
                                 'value" is what the game works with.', color=_DIM, wrap=560)
                dpg.add_spacer(width=24)
                with dpg.group():
                    dpg.add_text('Actions', color=_OK)
                    self._actions('sizes', 'Hitboxes')
                    dpg.add_spacer(height=10)
                    dpg.add_text('Randomizer (the ticked values, between min and max)', color=_OK)
                    for tag, label, mode in (('one', 'Randomize Hitboxes', 'same'),
                                             ('all', 'Randomize Hitboxes for everyone', 'each'),
                                             ('variant', 'Randomize Hitboxes for every variant', 'variants')):
                        dpg.add_button(label=label, tag=f'se_sizes_rand_{tag}', width=300,
                                       callback=lambda _s, _a, m: self._on_random_sizes(m), user_data=mode)
                        self.edit_buttons.append(f'se_sizes_rand_{tag}')
                    dpg.add_checkbox(label='Link menu scale to gameplay scale', tag='se_sizes_link')

    def _on_random_sizes(self, mode: str):
        form = self.sizes_form
        if not self.editable():
            return
        who = self._members(form, mode != 'same')
        if who is None:
            return
        ticked = {f.index for f in form.ticked()}
        ranges = {f.index: (dpg.get_value(low), dpg.get_value(high)) for f, (low, high) in self.size_random.items()}
        self.say(randomize.randomize_sizes(self.snap, self.drafts, list(who[0]), ticked, ranges,
                                           bool(dpg.get_value('se_sizes_link')), self.rng, who[1], mode))
        self.redraw()

    def _show_final_sizes(self):
        entry = self.sizes_form.entry()
        scale = (view.group_value(self.snap, self.drafts, entry.ids, SIZE_FIELDS[0])
                 if entry and self.snap.usable else None)
        for f, item in self.size_final.items():
            found = view.group_value(self.snap, self.drafts, entry.ids, f) if scale is not None else None
            if found is None:
                dpg.set_value(item, '')
            elif not (scale.single and found.single):
                dpg.set_value(item, 'multiple')
            else:
                dpg.set_value(item, str(view.final_sizes(scale.low, {f: found.low})[f]))

    # ------------------------------------------------------------------ Speeds
    def _build_speeds(self):
        self.speed_checks = {}                         # {row key: tick box}
        speed = fields.GLOBALS_BY_KEY['speed']
        with dpg.tab(label='Speeds', tag='se_tab_speeds'):
            dpg.add_text('Running speed by speed stat (the stat in steps of 10). A typed value is a change at once; '
                         'the tick boxes choose the rows "Reset Selected Speeds" puts back.', color=_DIM, wrap=900)
            with dpg.group(horizontal=True):
                for rows in (speed.rows[:SPEED_SPLIT], speed.rows[SPEED_SPLIT:]):
                    with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True, borders_innerH=True):
                        for label in ('Speed stat', *speed.columns):
                            dpg.add_table_column(label=label)
                        for row in rows:
                            with dpg.table_row():
                                self.speed_checks[row] = dpg.add_checkbox(label=f'{int(row) * 10} :')
                                for column in speed.columns:
                                    self._float_slot(lambda g=fields.global_field('speed', row, column): g, 'speed')
                    dpg.add_spacer(width=24)
                with dpg.group():
                    dpg.add_text('Actions', color=_OK)
                    dpg.add_button(label='Reset Selected Speeds', tag='se_speed_reset', width=220,
                                   callback=lambda: self._on_reset_speeds(False))
                    dpg.add_button(label='Reset All Speeds', tag='se_speed_reset_all', width=220,
                                   callback=lambda: self._on_reset_speeds(True))
                    self.edit_buttons += ['se_speed_reset', 'se_speed_reset_all']

    def _on_reset_speeds(self, everything: bool):
        rows = [row for row, check in self.speed_checks.items() if everything or dpg.get_value(check)]
        self._reset_globals([g for row in rows for g in view.table_fields('speed', row)],
                            'Reset all speed values' if everything else 'Reset selected speed values',
                            'No speed value selected')

    # ------------------------------------------------------------------ Star gain
    def _team(self) -> str | None:
        team = dpg.get_value('se_team') if dpg.does_item_exist('se_team') else None
        return team if team in fields.GLOBALS_BY_KEY['team_stars'].rows else None

    def _build_star_gain(self):
        self.event_checks = {}                         # {event key: tick box}
        stars = fields.GLOBALS_BY_KEY['team_stars']
        half = (len(stars.columns) + 1) // 2

        def team_field(event):
            return lambda: fields.global_field('team_stars', self._team(), event) if self._team() else None

        with dpg.tab(label='Star gain', tag='se_tab_stars'):
            with dpg.group(horizontal=True):
                with dpg.group():
                    dpg.add_text('Team Stars', color=_OK)
                    with dpg.group(horizontal=True):
                        dpg.add_text('Team :')
                        dpg.add_combo(items=list(stars.rows), tag='se_team', width=150, default_value='Pick a team',
                                      callback=lambda: self.redraw_slots())
                    with dpg.group(horizontal=True):
                        for events in (list(enumerate(stars.columns))[:half], list(enumerate(stars.columns))[half:]):
                            with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
                                dpg.add_table_column()
                                dpg.add_table_column()
                                for index, event in events:
                                    with dpg.table_row():
                                        name = fields.STAR_EVENTS_LIST[index]
                                        self.event_checks[event] = dpg.add_checkbox(
                                            label=(f'??? ({index})' if name == '???' else name) + ' :')
                                        self._int_slot(team_field(event), 'stars', -0x8000, 0x7FFF, 80)
                            dpg.add_spacer(width=12)
                with dpg.group():
                    dpg.add_text('Actions', color=_OK)
                    for tag, label, call in (
                            ('every', 'Change Star Gains for every team', lambda: self._on_stars_every()),
                            ('reset', 'Reset Selected Star Gains', lambda: self._on_stars_reset(False, False)),
                            ('reset_all', 'Reset All Star Gains', lambda: self._on_stars_reset(True, False)),
                            ('reset_every', 'Reset Selected Star Gains for every team',
                             lambda: self._on_stars_reset(False, True)),
                            ('reset_all_every', 'Reset All Star Gains for every team',
                             lambda: self._on_stars_reset(True, True))):
                        dpg.add_button(label=label, tag=f'se_stars_{tag}', width=300, callback=call)
                        self.edit_buttons.append(f'se_stars_{tag}')
                    with dpg.tooltip('se_stars_every'):
                        dpg.add_text('Give every team the chosen team\'s values of the ticked events.', wrap=320)
                    dpg.add_spacer(height=12)
                    dpg.add_text('Handicap', color=_OK)
                    with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
                        for label in ('', *view.HANDICAP_COLUMNS):
                            dpg.add_table_column(label=label)
                        for i, place in enumerate(view.HANDICAP_ROWS):
                            with dpg.table_row():
                                dpg.add_text(place)
                                self._float_slot(lambda g=fields.global_field('star_handicap', str(i), '0'): g, 'lead',
                                                 fmt='%.0f')
                                self._float_slot(lambda g=fields.global_field('star_handicap', str(i), '1'): g,
                                                 'handicap', fmt='%.2f')
                    dpg.add_text('Leads go positive first, then negative. The six code parameters below follow the '
                                 'leads (how many are positive, how many negative).', color=_DIM, wrap=320)
                    with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True):
                        for _ in range(4):
                            dpg.add_table_column()
                        for i, label in enumerate(('Positive leads', 'Negative leads')):
                            with dpg.table_row():
                                dpg.add_text(label)
                                for j in range(3):
                                    self._int_slot(lambda g=fields.global_field('handicap_params', str(i), str(j)): g,
                                                   'params', 0, 0xFF, 60)
                    dpg.add_button(label='Reset All Star Gain Handicaps', tag='se_handicap_reset', width=300,
                                   callback=lambda: self._reset_globals(
                                       view.table_fields('star_handicap') + view.table_fields('handicap_params'),
                                       'Reset all star gain handicaps'))
                    self.edit_buttons.append('se_handicap_reset')

    def _ticked_events(self) -> list[str]:
        return [event for event, check in self.event_checks.items() if dpg.get_value(check)]

    def _event_names(self, events) -> str:
        return view.join(e.split('#', 1)[0] for e in events)

    def _on_stars_every(self):
        team, events = self._team(), self._ticked_events()
        if not self.editable():
            return
        if team is None:
            self.say('Pick a team')
            return
        if not events:
            return
        for event in events:
            value = view.shown_global(self.snap, self.drafts, fields.global_field('team_stars', team, event))
            for g in view.table_fields('team_stars', column=event):
                view.set_global(self.snap, self.drafts, g, value)
        self.say(f'Every team {self._event_names(events)} star gains changed')
        self.redraw_slots()

    def _on_stars_reset(self, everything: bool, every_team: bool):
        team, events = self._team(), self._ticked_events()
        if not every_team and team is None:
            self.say('Pick a team')
            return
        if not everything and not events:
            return
        chosen = [g for g in view.table_fields('team_stars', None if every_team else team)
                  if everything or g.column in events]
        who = 'Every team' if every_team else view.possessive(team)
        self._reset_globals(chosen, f'{who} {"all" if everything else self._event_names(events)} star gains reset')

    # ------------------------------------------------------------------ Trajectories
    def _traj_group(self) -> int | None:
        name = dpg.get_value('se_traj') if dpg.does_item_exist('se_traj') else None
        return self.traj.names.index(name) if name in self.traj.names else None

    def _build_trajectories(self):
        def cell(kind, side, height):
            def field():
                group = self._traj_group()
                return view.traj_field(group, kind, side, height) if group is not None else None
            return field

        with dpg.tab(label='Trajectories', tag='se_tab_traj'):
            with dpg.group(horizontal=True):
                dpg.add_text('Select a trajectory to edit :')
                dpg.add_combo(items=list(self.traj.names), tag='se_traj', width=170, default_value='Pick a trajectory',
                              callback=lambda: self._show_traj())
                dpg.add_checkbox(label='Use traj group ?', tag='se_traj_used', enabled=False,
                                 callback=lambda: self._on_traj_used())
                dpg.add_spacer(width=16)
                dpg.add_text('Change trajectory name :')
                dpg.add_input_text(tag='se_traj_name', width=170)
                dpg.add_button(label='Change Name', tag='se_traj_rename', callback=lambda: self._on_traj_rename())
            with dpg.tooltip('se_traj_used'):
                dpg.add_text('The game uses the first three groups. A spare group that is in use can be picked as a '
                             'character\'s Hit Trajectory in the Stats sub-tab. The groups\' names are kept by '
                             'Sluggies Tools only (the game stores none).', wrap=380)
            for kind, title in enumerate(view.TRAJ_KINDS):
                dpg.add_text(title, color=_OK)
                with dpg.table(header_row=True, policy=dpg.mvTable_SizingFixedFit, no_host_extendX=True, borders_innerH=True):
                    for label in ('', *view.TRAJ_SETS):
                        dpg.add_table_column(label=label)
                    for height, name in enumerate(view.TRAJ_HEIGHTS):
                        with dpg.table_row():
                            dpg.add_text(name)
                            for side in range(len(view.TRAJ_SETS)):
                                self._int_slot(cell(kind, side, height), 'traj', 0, 100, 90)
            with dpg.group(horizontal=True):
                dpg.add_button(label='Modify Trajectory', tag='se_traj_fix', callback=lambda: self._on_traj_fix())
                dpg.add_button(label='Reset Trajectory', tag='se_traj_reset', callback=lambda: self._on_traj_reset())
                self.edit_buttons += ['se_traj_fix', 'se_traj_reset']
            dpg.add_text('The five heights of a set (one column of a table) are chances that sum to 100. A typed '
                         'value is a change at once; "Modify Trajectory" updates sets that do not sum to 100 to '
                         'reflect how the game would interpret them.', color=_DIM, wrap=900)

    def _show_traj(self):
        group = self._traj_group()
        dpg.configure_item('se_traj', items=list(self.traj.names))
        dpg.configure_item('se_traj_used', enabled=group is not None and group >= fields.TRAJ_GROUPS_USED)
        dpg.set_value('se_traj_used', group is None or bool(self.traj.used[group]))
        self.redraw_slots()

    def _picked_traj(self) -> int | None:
        group = self._traj_group()
        if group is None:
            self.say('No trajectory picked')
        return group

    def _on_traj_used(self):
        group = self._picked_traj()
        if group is None or group < fields.TRAJ_GROUPS_USED:
            return
        self.traj.used[group] = bool(dpg.get_value('se_traj_used'))
        self.save_traj()
        users = [] if self.traj.used[group] else view.traj_users(self.snap, self.drafts, group)
        if users:
            self.say(f'Warning : {view.join(self.snap.name(cid) for cid in users)} used {self.traj.names[group]} '
                     'trajectory')
        self.redraw()

    def _on_traj_rename(self):
        group = self._picked_traj()
        if group is None:
            return
        old = self.traj.names[group]
        problem = self.traj.rename(group, dpg.get_value('se_traj_name'))
        if problem:
            self.say(problem)
            return
        self.save_traj()
        dpg.configure_item('se_traj', items=list(self.traj.names))
        dpg.set_value('se_traj', self.traj.names[group])
        self.say(f'{old} changed to {self.traj.names[group]}')
        self.redraw()

    def _on_traj_fix(self):
        group = self._picked_traj()
        if group is None or not self.editable():
            return
        view.traj_normalize(self.snap, self.drafts, group)
        self.say(f'{self.traj.names[group]} trajectory heights changed')
        self.redraw_slots()

    def _on_traj_reset(self):
        group = self._picked_traj()
        if group is None:
            return
        rows = {str(group * len(view.TRAJ_KINDS) + kind) for kind in range(len(view.TRAJ_KINDS))}
        self._reset_globals([g for g in view.table_fields('traj_heights') if g.row in rows],
                            f'{self.traj.names[group]} trajectory heights reset')
