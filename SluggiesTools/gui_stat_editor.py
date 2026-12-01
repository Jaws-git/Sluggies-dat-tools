"""The GUI's "Stat Editor" tab: character stats, sizes, pitching, chemistry tools and the star, speed and
trajectory tables of ``main.dol`` (``StatEditor/``). Based on Philenarion's Sluggers Stat Editor.

The tab is filled from the game files (``StatEditor/view.py``): the values ``3_Output_Dat/main.dol`` holds with
the pending stat edits on top; the roster without stat edits (from ``1_Input/main.dol``) is "unedited". Without an
output game it shows the 1_Input values read-only.

* **Frame:** the patch button row (**Patch Game**, **Discard staged stat edits**, the deploy checkbox the other
  tabs share, and the attribution with its link), the source and status lines, then
  the "Changes made" list on the left and the sub-tabs on the right (``gui_stat_values.StatValuesMixin``,
  ``gui_stat_tools.StatToolsMixin``).
* **Changes** made in a sub-tab are staged by themselves (no Stage button): they are drafts (yellow) for a
  moment, then ``tick`` writes them as one stat values file into ``_gui/stat`` and stages it like a grid edit
  (``CharacterGridTab.offer_stats``: a dialog only for warnings or a refusal). It waits until the drafts have
  stood still for ``AUTO_STAGE_FRAMES`` and no input is being typed in. Drafts whose staging was refused or
  cancelled stay drafts and are not offered again until something changes. The tab keeps one item in the pending
  list: a new one takes the earlier one's place and holds its values too (``view.document``). **Patch Game** runs
  the grid's Patch Game: every pending edit in one chain.
* **Discard staged stat edits** drops the staged stat items (this tab's, sizes, packages) and the changes not
  staged yet; the Chemistry tab's stay.

``tick`` runs every frame: it takes a new snapshot when the game files or the pending list changed, deletes staged
stat files no pending edit uses any more (also the grid's Set size... files, ``editor_install.prune_received``)
and keeps the buttons' state current. While a roster pack load is pending the tab is locked, as the Gameplay tab
is.
"""

import os
import random

import dearpygui.dearpygui as dpg

import gui_grid
from StatEditor import editor_install as ei
from StatEditor import fields, groups, view
from gui_stat_tools import StatToolsMixin
from gui_stat_values import (
    _DIM, _DRAFT, _ERROR, _PENDING, _WARN, MARK_COLORS, STAT_PICKER, StatValuesMixin,
)

_LINK = (110, 170, 255, 255)
LOCK_TEXT = 'A roster pack load is pending: press "Patch Game" (or Discard it) first.'
PATCH_W = 170
RECAP_W = 300
RECAP_LINES = 400                                      # lines the "Changes made" list keeps
AUTO_STAGE_FRAMES = 30                                 # frames the changes stand still before they are staged
AUTO_STAGE_EVERY = 10                                  # frames between two looks at the changes
TRAJ_FILE = 'trajectories.json'                        # in _gui/stat: the trajectory groups' names and use
_CLOSE_DIALOG = 'stat_editor_close_dialog'


class StatEditorTab(StatValuesMixin, StatToolsMixin):
    def __init__(self, app):
        self.app = app                        # gui.SluggiesGui
        self.grid = app.grid_tab
        root = app.root_dir
        self.out_dol = os.path.join(root, '3_Output_Dat', 'main.dol')
        self.in_dol = os.path.join(root, '1_Input', 'main.dol')
        self.out_dat = os.path.join(root, '3_Output_Dat', 'dt_na.dat')
        self.in_dat = os.path.join(root, '1_Input', 'dt_na.dat')
        self.staging_dir = os.path.join(root, ei.STAGING_REL)
        self.traj_path = os.path.join(self.staging_dir, TRAJ_FILE)
        self.snap = view.Snapshot()
        self.drafts = view.Drafts()
        self.entries = []                     # groups.Entry: the character / group dropdowns
        self.traj = view.load_traj_groups(self.traj_path)
        self.dev_mode = False
        self.rng = random.Random()
        self.lines = []                       # the "Changes made" list
        self.slots = []                       # gui_stat_values.Slot: the global tables' inputs
        self.edit_buttons = []                # buttons that need an editable game
        self._scroll = 0                      # frames until the list is scrolled to its end
        self._inputs = None                   # what the snapshot was taken with
        self._files = None
        self._shown = None                    # the button state last applied
        self._pruned = None                   # the kept set the last prune ran with
        self._in_flight = set()               # staged files whose staging check runs (never pruned)
        self._seen = None                     # the drafts' signature at the last look, and the frame it was new
        self._seen_at = 0
        self._tried = None                    # the signature of the drafts last offered for staging
        self.grid.on_state_read.append(self.refresh)
        self.grid.on_pending_changed.append(self.refresh)

    # ------------------------------------------------------------------ build
    def build(self):
        self._build_themes()
        with dpg.tab(label='Stat Editor', tag='stat_tab'):
            with dpg.group(horizontal=True):
                dpg.add_button(label='Patch Game', tag='se_patch', width=PATCH_W, callback=lambda: self._on_patch())
                dpg.bind_item_theme('se_patch', 'primary_theme')
                dpg.add_spacer(width=12)
                dpg.add_button(label='Discard staged stat edits', tag='se_discard',
                               callback=lambda: self._on_discard())
                dpg.add_spacer(width=12)
                # the grid's checkbox value (source): one setting, ticking either ticks both
                dpg.add_checkbox(label=gui_grid.DEPLOY_LABEL, tag='se_deploy', source='grid_deploy',
                                 callback=lambda _sender, value: self.grid._on_deploy_toggle(value))
                dpg.add_spacer(width=12)
                self._attribution()
            with dpg.tooltip('se_discard'):
                dpg.add_text('Drop every change made in this tab that "Patch Game" has not written yet, and the '
                             'sizes and package values staged on the Character grid tab. The Chemistry tab\'s '
                             'edits stay.', wrap=380)
            with dpg.tooltip('se_deploy'):
                dpg.add_text('After a successful Patch Game, copy the game files from 3_Output_Dat into the game '
                             'directory (the same setting as on the Character grid tab).', wrap=420)
            dpg.add_text('', tag='se_source', color=_DIM, wrap=1100)
            dpg.add_text('', tag='se_status', wrap=1100)
            with dpg.group(horizontal=True):
                for mark, label in ((view.DRAFT, 'changed, being staged'), (view.PENDING, 'pending'),
                                    (view.CHANGED, 'differs from the unedited roster')):
                    dpg.add_text('■', color=MARK_COLORS[mark])
                    dpg.add_text(label, color=_DIM)
                    dpg.add_spacer(width=8)
            with dpg.group(horizontal=True):
                with dpg.group(width=RECAP_W):
                    dpg.add_text('Changes made')
                    dpg.add_child_window(tag='se_recap', width=RECAP_W, height=-36, border=True)
                with dpg.child_window(tag='se_body', border=False, height=-36):
                    with dpg.tab_bar(tag='se_tabs'):
                        self._build_chemistry()
                        self._build_stats()
                        self._build_randomizer()
                        self._build_sizes()
                        self._build_speeds()
                        self._build_star_gain()
                        self._build_trajectories()
                        self._build_files()
                        self._build_extras()
                        self._build_credits()

    def _build_themes(self):
        for mark, color in MARK_COLORS.items():
            with dpg.theme(tag=f'se_mark_{mark}'):
                with dpg.theme_component(dpg.mvAll):
                    dpg.add_theme_color(dpg.mvThemeCol_Text, color)
        with dpg.theme(tag='se_link_theme'):
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (60, 70, 90, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, _LINK)

    # ------------------------------------------------------------------ the "Changes made" list
    def say(self, lines):
        """Add lines to the "Changes made" list (a text, or a list of them)."""
        lines = [lines] if isinstance(lines, str) else list(lines or ())
        if not lines:
            return
        self.lines += lines
        del self.lines[:-RECAP_LINES]
        if not dpg.does_item_exist('se_recap'):
            return
        children = dpg.get_item_children('se_recap', 1) or []
        for item in children[:max(0, len(children) + len(lines) - RECAP_LINES)]:
            dpg.delete_item(item)
        for line in lines:
            dpg.add_text(line, parent='se_recap', wrap=RECAP_W - 24)
        self._scroll = 2

    # ------------------------------------------------------------------ reading
    def _snapshot_inputs(self):
        pending = self.grid.pending
        return tuple(gui_grid.staged_stat_items(pending)), tuple(gui_grid.pending_pastes(pending))

    def _file_keys(self):
        out = []
        for path in (self.out_dol, self.in_dol, self.out_dat, self.in_dat):
            try:
                st = os.stat(path)
                out.append((st.st_size, st.st_mtime_ns))
            except OSError:
                out.append(None)
        return tuple(out)

    def refresh(self):
        """Take a new snapshot (a re-read, a pending change) and redraw."""
        if not dpg.does_item_exist('stat_tab'):
            return
        self._inputs = self._snapshot_inputs()
        self._files = self._file_keys()
        items, pastes = self._inputs
        self.snap = view.snapshot(self.out_dol, self.in_dol, list(items), self.out_dat, self.in_dat, pastes)
        view.prune_drafts(self.snap, self.drafts)
        self.entries = groups.entries(self.snap.characters)
        self.redraw()

    def editable(self) -> bool:
        return self.snap.usable and not self.snap.readonly and self.grid.pending.pack is None

    def redraw(self):
        """Every sub-tab from the snapshot and the drafts."""
        if not dpg.does_item_exist('stat_tab'):
            return
        self.stats_form.show()
        self._show_precharge()
        self.sizes_form.show()
        self._show_final_sizes()
        self._show_chemistry()
        self._show_randomizer()
        self._show_files()
        dpg.configure_item('se_traj', items=list(self.traj.names))
        self.redraw_slots()
        self.update_enabled()

    def update_enabled(self):
        """Which inputs and buttons can be used (a tick box, the selection, the captain dropdown or the game
        changed)."""
        editable = self.editable()
        captain = self.stats_form.rows[fields.character_field('stats', fields.CAPTAIN)][1]
        blocked = () if dpg.get_value(captain) == fields.NO_YES[1] else (
            fields.character_field('stats', fields.STAR_SWING),)       # the star swing is a captain's
        self.stats_form.enable(editable, blocked)
        self.sizes_form.enable(editable)
        dpg.configure_item('se_precharge', enabled=editable and self.stats_form.entry() is not None)
        link = bool(dpg.get_value('se_sizes_link'))
        for f, items in self.size_random.items():
            for item in items:
                dpg.configure_item(item, enabled=not (link and f.index == 1))
        for tag in self.edit_buttons:
            dpg.configure_item(tag, enabled=editable)
        dpg.configure_item('se_chem_ec', enabled=editable and not self._both())
        colors = not dpg.get_value('se_chemrand_miis')                 # the Miis' colours make the colour groups
        dpg.configure_item('se_chemrand_colors', enabled=colors)
        self._shown = None

    def save_traj(self):
        try:
            view.save_traj_groups(self.traj_path, self.traj)
        except OSError as exc:
            self.app.log_line(f'[stat editor] could not write {self.traj_path}: {exc}', _WARN)

    # ------------------------------------------------------------------ staging
    def _blocked(self):
        """Why nothing can be staged now, or None."""
        if not self.snap.usable:
            return self.snap.source
        if self.snap.readonly:
            return '3_Output_Dat/main.dol is missing: run the export first.'
        if self.grid.pending.pack is not None:
            return LOCK_TEXT
        if self.app.busy or self.grid.action is not None:
            return 'A command or dialog is open.'
        return None

    def _own_items(self):
        return gui_grid.staged_stats_items(self.grid.pending)

    def _signature(self):
        """What the drafts are now (None without any): staging waits until it stands still."""
        drafts = self.drafts
        if not len(drafts):
            return None
        return hash((frozenset(drafts.chars.items()), frozenset(drafts.globals.items()),
                     frozenset(drafts.chem.items())))

    def _typing(self) -> bool:
        """An input is being typed in: a global table's (its value changes with every key) or a stat's."""
        return (any(dpg.is_item_active(slot.item) for slot in self.slots) or self.stats_form.typing()
                or dpg.does_item_exist(STAT_PICKER))

    def _auto_stage(self):
        """Stage the drafts once they stand still (module docstring)."""
        frame = dpg.get_frame_count()
        if frame % AUTO_STAGE_EVERY:
            return
        signature = self._signature()
        if signature != self._seen:
            self._seen, self._seen_at = signature, frame
            return
        if (signature is None or signature == self._tried or frame - self._seen_at < AUTO_STAGE_FRAMES
                or self._blocked() or self.grid.confirm is not None or self._typing()):
            return
        self._tried = signature
        self._stage()

    def _stage(self):
        if not len(self.drafts) or self._blocked():
            return
        own = self._own_items()
        staged_drafts = view.Drafts(dict(self.drafts.chars), dict(self.drafts.globals), dict(self.drafts.chem))
        try:
            path = view.write_item(self.staging_dir, view.document(self.snap, self.drafts,
                                                                   view.read_item(own[-1]) if own else None))
        except OSError as exc:
            self.app.log_line(f'[stat editor] could not write the staged values: {exc}', _WARN)
            return
        n = len(staged_drafts)

        def staged():
            self._in_flight.discard(path)
            for now, was in ((self.drafts.chars, staged_drafts.chars), (self.drafts.globals, staged_drafts.globals),
                             (self.drafts.chem, staged_drafts.chem)):
                for key, value in was.items():
                    if key in now and now[key] == value:
                        del now[key]
            self.app.log_line(f'[stat editor] staged {n} value{"s" if n != 1 else ""}; "Patch Game" writes '
                              f'{"them" if n != 1 else "it"}.', _PENDING)
            self.refresh()
        self._in_flight.add(path)
        if not self.grid.offer_stats(path, on_staged=staged):
            self._in_flight.discard(path)
            try:
                os.remove(path)
            except OSError:
                pass                         # a leftover file in the staging folder harms nothing

    def _on_discard(self):
        grid = self.grid
        staged = bool(gui_grid.staged_stat_files(grid.pending))
        if self.app.busy or grid.action is not None or not (staged or len(self.drafts)):
            return
        self.drafts.clear()                                  # changes whose staging was refused or cancelled
        self.lines = []                                      # the list starts over: none of its changes is left
        dpg.delete_item('se_recap', children_only=True)
        self.say('Staged stat edits discarded')
        self.app.log_line('[stat editor] the staged stat edits were discarded.', _DIM)
        if staged:
            grid.pending.discard_stat_items(chemistry=False)     # the Chemistry tab's items stay
            grid._pending_changed()                              # re-reads and redraws
        else:
            self.redraw()

    def _on_patch(self):
        self.grid._on_patch_game()

    # ------------------------------------------------------------------ every frame
    def tick(self):
        if not dpg.does_item_exist('stat_tab'):
            return
        if self._inputs is None or (dpg.get_frame_count() % 30 == 0 and not self.app.busy
                                    and (self._file_keys() != self._files
                                         or self._snapshot_inputs() != self._inputs)):
            self.refresh()
        self.stats_form.poll()
        self._auto_stage()
        if self._scroll:
            self._scroll -= 1
            if not self._scroll:
                dpg.set_y_scroll('se_recap', dpg.get_y_scroll_max('se_recap'))
        grid = self.grid
        staged = gui_grid.staged_stat_files(grid.pending)
        keep = frozenset([*staged, *self._in_flight,
                          *([grid.stat_offer] if grid.stat_offer else []),     # the grid's Set size... file
                          *grid.package_stat_files()])                         # a package being checked
        if keep != self._pruned and not self.app.busy:
            ei.prune_received(self.staging_dir, keep)
            view.prune_staging(self.staging_dir, keep)
            self._pruned = keep
        shown = (self._blocked(), self.app.busy, grid.action is not None, len(grid.pending), tuple(staged),
                 len(self.drafts), self.snap.readonly, self.snap.error, self.snap.source, grid._deploying(),
                 tuple(self.snap.warnings), self._tried is not None and self._tried == self._seen,
                 bool(self._in_flight),
                 self.editable())
        if shown != self._shown:
            editable_changed = self._shown is None or self._shown[-1] != shown[-1]
            self._shown = shown
            self._apply(shown)
            if editable_changed:
                self.update_enabled()
                self.redraw_slots(values=False)
                self._shown = shown

    def _apply(self, shown):
        (blocked, busy, acting, count, staged, drafts, _readonly, error, source, deploy, warnings, stuck,
         _staging, _editable) = shown
        free = not busy and not acting
        dpg.set_value('se_source', source)
        if error:
            status, color = error, _ERROR
        elif self.grid.pending.pack is not None:
            status, color = LOCK_TEXT, _WARN
        elif drafts and stuck and not self._in_flight:
            status, color = (f'{drafts} changed value{"s" if drafts != 1 else ""} could not be staged (refused or '
                             'cancelled): change them, or press "Discard staged stat edits".', _WARN)
        elif drafts:
            status, color = (f'{drafts} changed value{"s" if drafts != 1 else ""}: staging '
                             f'{"them" if drafts != 1 else "it"}...' if blocked is None or self._in_flight else
                             f'{drafts} changed value{"s" if drafts != 1 else ""} wait to be staged: {blocked}',
                             _DRAFT)
        elif staged:
            status = (f'{len(staged)} staged stat edit{"s" if len(staged) != 1 else ""}: "Patch Game" writes '
                      f'{"them" if len(staged) != 1 else "it"}.')
            if warnings:
                status += ' ' + ' '.join(warnings[:3]) + (f' (+{len(warnings) - 3} more)' if len(warnings) > 3 else '')
            color = _PENDING
        else:
            status, color = 'No staged stat edits.', _DIM
        dpg.set_value('se_status', status)
        dpg.configure_item('se_status', color=color)
        dpg.configure_item('se_discard', enabled=free and bool(staged or drafts))
        # one width for both labels (the longer one's), so the row does not shift when Deploy is ticked
        size = dpg.get_text_size(gui_grid.patch_label(count, True))
        dpg.configure_item('se_patch', label=gui_grid.patch_label(count, deploy),
                           width=max(PATCH_W, int(size[0]) + 20) if size else PATCH_W,
                           enabled=free and bool(count) and (not drafts or stuck))     # not while a change waits

    # ------------------------------------------------------------------ closing
    def confirm_close(self, then):
        """Closing Sluggies Tools: with changes that are not staged (their staging was refused or cancelled, or
        has not run yet) ask first: they are kept nowhere."""
        if not len(self.drafts) or self.app.skip_confirmations():
            then()
            return
        if dpg.does_item_exist(_CLOSE_DIALOG):
            return

        def proceed():
            dpg.delete_item(_CLOSE_DIALOG)
            then()
        n = len(self.drafts)
        vw = dpg.get_viewport_client_width()
        with dpg.window(tag=_CLOSE_DIALOG, label='Close with unstaged stat changes?', modal=True, no_collapse=True,
                        no_saved_settings=True, autosize=True, pos=(max(0, (vw - 600) // 2), 120),
                        on_close=lambda *_: dpg.delete_item(_CLOSE_DIALOG)):
            dpg.add_text(f'The Stat Editor tab has {n} changed value{"s" if n != 1 else ""} that '
                         f'{"are" if n != 1 else "is"} not staged.')
            dpg.add_text('Closing drops them. To keep them, Cancel and save a stat set in the Files sub-tab.')
            dpg.add_spacer(height=6)
            with dpg.group(horizontal=True):
                ok = dpg.add_button(label='Close anyway', width=130, height=30, callback=proceed)
                dpg.bind_item_theme(ok, 'primary_theme')
                dpg.add_button(label='Cancel', width=110, height=30, callback=lambda: dpg.delete_item(_CLOSE_DIALOG))
