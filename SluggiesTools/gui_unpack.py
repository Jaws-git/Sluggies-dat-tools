"""The "unpack the game" layout of the All-In-One Export and Export 3D tabs (``unpack_game``).

While the game files Sluggies needs are not in 1_Input (``unpack_game.input_ready``: dt_na.dat and main.dol),
both tabs show this panel instead of their usual layout: the game image, Dolphin's main folder and the target
folder, a status line under each, and "Unpack game files", enabled once all three are valid. The unpack runs
as ``start.py --unpack-game`` through the GUI's command chain; afterwards the tabs switch back.

Dear PyGui tags are unique, so the panel is built once per tab (``PREFIXES``); both copies show the same values
(GUI settings ``unpack_image``, ``dolphin_dir``, ``unpack_target``). The checks start DolphinTool, so they run
on a worker thread; a result for values that changed meanwhile is dropped.
"""

import os
import threading

import dearpygui.dearpygui as dpg

import unpack_game

IMAGE_SETTING = 'unpack_image'
DOLPHIN_SETTING = 'dolphin_dir'
TARGET_SETTING = 'unpack_target'        # only a target the user typed or picked; else the default is shown
PREFIXES = ('full', 'export')           # the All-In-One Export and Export 3D tabs
_FOLDER_DIALOG = 'unpack_folder_dialog'
_IMAGE_DIALOG = 'unpack_image_dialog'
_LABEL_WIDTH = 120
_FIELD_WIDTH = 760
_PRIMARY_SIZE = (170, 44)               # gui._PRIMARY_SIZE (the other tabs' primary buttons)

_DIM = (170, 170, 170, 255)
_WARN = (255, 210, 90, 255)
_OK = (120, 220, 140, 255)
_ERROR = (255, 120, 110, 255)


def normal_tag(prefix):
    """The group holding a tab's usual layout."""
    return f'{prefix}_normal'


def panel_tag(prefix):
    return f'{prefix}_unpack'


class UnpackPanel:
    def __init__(self, app):
        self.app = app                       # gui.SluggiesGui
        self.ready = None                    # unpack_game.input_ready at the last refresh (None: not yet)
        self.valid = False                   # the last check passed for the values shown
        self.unpacking = False
        self.target_default = ''             # the target shown when the user gave none
        self._lock = threading.Lock()
        self._wanted = None                  # the values the worker checks next
        self._checking = False
        self._built = False

    # ------------------------------------------------------------------ values
    def _setting(self, key):
        value = self.app.settings.get(key, '')
        return value if isinstance(value, str) else ''

    def _store(self, key, value):
        try:
            self.app.settings.set(key, value)
        except OSError:
            pass                              # not remembered; the fields keep the value

    def values(self):
        """(image, Dolphin folder, target as typed, target to use)."""
        image = unpack_game.grid_commands.clean_game_dir(self._setting(IMAGE_SETTING))
        dolphin = unpack_game.grid_commands.clean_game_dir(self._setting(DOLPHIN_SETTING))
        typed = unpack_game.grid_commands.clean_game_dir(self._setting(TARGET_SETTING))
        return image, dolphin, typed, typed or self.target_default

    def _show_values(self):
        """Put the values into both copies of the fields; a field the user is typing in is left alone."""
        image, dolphin, _typed, target = self.values()
        for prefix in PREFIXES:
            for name, value in (('image', image), ('dolphin', dolphin), ('target', target)):
                tag = f'{prefix}_unpack_{name}'
                if not dpg.is_item_active(tag) and dpg.get_value(tag) != value:
                    dpg.set_value(tag, value)

    def _on_field(self, key, value):
        """A typed change: stored (a cleared target brings the default back once the field is left)."""
        self._store(key, unpack_game.grid_commands.clean_game_dir(value) and value)
        self._show_values()
        self.request_check()

    # ------------------------------------------------------------------ ui
    def build_dialogs(self):
        """The built-in pickers (the fallbacks of the Windows dialogs); once, not per tab."""
        self.app.add_folder_dialog(_FOLDER_DIALOG)
        self.app.add_file_dialog(_IMAGE_DIALOG, ('Game images{' + ','.join(unpack_game.IMAGE_EXTENSIONS) + '}',
                                                 '.*'))

    def build(self, prefix):
        """The panel of one tab, hidden until ``refresh`` shows it."""
        with dpg.group(tag=panel_tag(prefix), show=False):
            dpg.add_text('The game files are not in 1_Input yet (dt_na.dat and main.dol are needed).',
                         color=_WARN)
            dpg.add_text('Sluggies can unpack them from your game image with Dolphin:', wrap=900)
            dpg.add_text('1) the whole game is unpacked into the target folder: Dolphin starts the modded game '
                         'from there, and patched files are deployed into it', wrap=900, indent=12)
            dpg.add_text('2) the files Sluggies reads (dt_na.dat, main.dol, fst.bin, sound_NA) are copied into '
                         '1_Input; files already there are kept', wrap=900, indent=12)
            dpg.add_spacer(height=6)
            with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit, borders_innerH=False):
                dpg.add_table_column(width_fixed=True, init_width_or_weight=_LABEL_WIDTH)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=_FIELD_WIDTH)
                dpg.add_table_column(width_fixed=True)
                self._row(prefix, 'image', 'Game image', IMAGE_SETTING, self._browse_image,
                          'Mario Super Sluggers (US) as ISO, WBFS, RVZ, WIA, GCZ or CISO; you can also drop it '
                          'onto the window')
                self._row(prefix, 'dolphin', 'Dolphin folder', DOLPHIN_SETTING, self._browse_dolphin,
                          "Dolphin's main folder, the one with Dolphin.exe and DolphinTool.exe")
                self._row(prefix, 'target', 'Game target folder', TARGET_SETTING, self._browse_target,
                          'An empty or new folder for the unpacked game (nothing is overwritten); by default '
                          "SluggersModded in Dolphin's first game folder")
            dpg.add_spacer(height=6)
            with dpg.group(horizontal=True):
                button = dpg.add_button(label='Unpack game files', tag=f'{prefix}_unpack_button', enabled=False,
                                        width=_PRIMARY_SIZE[0], height=_PRIMARY_SIZE[1],
                                        callback=lambda *_: self.start())
                dpg.bind_item_theme(button, 'primary_theme')
                dpg.add_button(label='Check again', callback=lambda *_: self.refresh(force=True))
            dpg.add_spacer(height=6)
            dpg.add_text('Unpacked the game yourself already? Copy dt_na.dat (from files/) and main.dol (from '
                         'sys/) into 1_Input and press Check again.', color=_DIM, wrap=900)
        self._built = True

    def _row(self, prefix, name, label, key, browse, tip):
        """One input: label, field and Browse in a table row, its status line in the row below."""
        with dpg.table_row():
            text = dpg.add_text(label)
            field = dpg.add_input_text(tag=f'{prefix}_unpack_{name}', width=_FIELD_WIDTH,
                                       callback=lambda _s, value, k=key: self._on_field(k, value))
            dpg.add_button(label='Browse...', callback=lambda *_: browse())
        for item in (text, field):
            with dpg.tooltip(item):
                dpg.add_text(tip)
        with dpg.table_row():
            dpg.add_text('')
            dpg.add_text('', tag=f'{prefix}_unpack_{name}_status', wrap=_FIELD_WIDTH)
            dpg.add_text('')

    def _browse_image(self):
        image = self.values()[0]
        self.app.pick_files(_IMAGE_DIALOG, 'Choose the game image',
                            [('Game images', ';'.join('*' + ext for ext in unpack_game.IMAGE_EXTENSIONS)),
                             ('All files', '*.*')],
                            lambda paths: self._set(IMAGE_SETTING, paths[0]),
                            initial_dir=os.path.dirname(image) if image else unpack_game.input_dir(self.app.root_dir))

    def _browse_dolphin(self):
        self.app.pick_folder(_FOLDER_DIALOG, "Choose Dolphin's main folder (the one with Dolphin.exe)",
                             lambda folder: self._set(DOLPHIN_SETTING, folder), initial_dir=self.values()[1])

    def _browse_target(self):
        target = self.values()[3]
        start = target if os.path.isdir(target) else os.path.dirname(target)
        self.app.pick_folder(_FOLDER_DIALOG, 'Choose an empty or new folder for the unpacked game',
                             lambda folder: self._set(TARGET_SETTING, folder), initial_dir=start)

    def _set(self, key, value):
        self._store(key, value)
        self._show_values()
        self.request_check()

    def on_files_dropped(self, paths):
        """A game image dropped onto the window while the panel shows: it becomes the game image."""
        if self.ready is not False:
            return False
        images = [p for p in paths if p.lower().endswith(unpack_game.IMAGE_EXTENSIONS)]
        if not images:
            return False
        self._set(IMAGE_SETTING, images[0])
        return True

    # ------------------------------------------------------------------ state
    def refresh(self, force=False):
        """Show the usual layouts or the panel, whichever fits 1_Input now; check the panel's values."""
        if not self._built:
            return
        ready = unpack_game.input_ready(self.app.root_dir)
        if ready != self.ready or force:
            if ready and self.ready is False:
                # built before the files came: the sound export is offered once sound_NA is there
                dpg.set_value('exp_sounds', os.path.isdir(self.app.sound_input_dir))
            self.ready = ready
            for prefix in PREFIXES:
                dpg.configure_item(normal_tag(prefix), show=ready)
                dpg.configure_item(panel_tag(prefix), show=not ready)
        if ready:
            return
        if not self._setting(IMAGE_SETTING):
            found = unpack_game.images_in_input(self.app.root_dir)
            if len(found) == 1:
                self._store(IMAGE_SETTING, found[0])
        self._show_values()
        self.request_check()

    def set_busy(self, _busy):
        self._update_button()

    def _update_button(self):
        if not self._built:
            return
        enabled = self.valid and not self.unpacking and not self.app.busy
        for prefix in PREFIXES:
            dpg.configure_item(f'{prefix}_unpack_button', enabled=enabled)

    def request_check(self):
        image, dolphin, typed, _target = self.values()
        self.valid = False
        self._update_button()
        with self._lock:
            self._wanted = (image, dolphin, typed)
            if self._checking:
                return
            self._checking = True
        threading.Thread(target=self._check_worker, daemon=True).start()

    def _check_worker(self):
        while True:
            with self._lock:
                wanted, self._wanted = self._wanted, None
                if wanted is None:
                    self._checking = False
                    return
            try:
                result = self._check(*wanted)
            except Exception as exc:          # noqa: BLE001 - a check must never end the worker silently
                result = {'image': (f'the check failed: {exc}', _ERROR), 'dolphin': ('', _DIM),
                          'target': ('', _DIM), 'default': '', 'valid': False}
            self.app.output_queue.put(('call', self._apply, wanted, result))

    def _check(self, image, dolphin, typed):
        """The status lines for these values (runs on the worker thread: no Dear PyGui here)."""
        root = self.app.root_dir
        dolphin_problem = unpack_game.dolphin_problem(dolphin)
        tool = unpack_game.dolphin_tool(dolphin) if dolphin_problem is None else None
        image_problem = unpack_game.image_problem(tool, image)
        default = unpack_game.default_target(dolphin) if dolphin_problem is None else ''
        target = typed or default
        if not target:
            target_problem = ('Dolphin has no game folder: pick a target folder' if dolphin_problem is None
                              else 'no target folder given')
        else:
            target_problem = unpack_game.target_problem(target, root)
        result = {'default': default}
        if image_problem:
            result['image'] = (image_problem, _ERROR)
        elif tool is None:
            result['image'] = ('the image is checked once the Dolphin folder is valid', _DIM)
        else:
            result['image'] = ('OK: Mario Super Sluggers (US)', _OK)
        result['dolphin'] = (dolphin_problem, _ERROR) if dolphin_problem else ('OK', _OK)
        if target_problem:
            result['target'] = (target_problem, _ERROR)
        else:
            hint = unpack_game.game_list_hint(target, dolphin) if dolphin_problem is None else None
            result['target'] = (f'OK. {hint}', _WARN) if hint else ('OK', _OK)
        result['valid'] = not (image_problem or dolphin_problem or target_problem) and tool is not None
        return result

    def _apply(self, checked, result):
        image, dolphin, typed, _target = self.values()
        if checked != (image, dolphin, typed):
            return                            # the values changed meanwhile: a newer check follows
        self.target_default = result['default']
        self._show_values()
        for prefix in PREFIXES:
            for name in ('image', 'dolphin', 'target'):
                text, color = result[name]
                text = text[:1].upper() + text[1:]
                dpg.configure_item(f'{prefix}_unpack_{name}_status', default_value=text, color=color)
        self.valid = result['valid']
        self._update_button()

    # ------------------------------------------------------------------ unpack
    def start(self):
        image, dolphin, _typed, target = self.values()
        if not self.valid:
            return
        steps = [('--unpack-game', image, '--dolphin', dolphin, '--target', target)]
        self.app.show_console(True)          # the unpack's progress shows in the console
        if not self.app.run_chain(steps, self._done):
            return
        self.unpacking = True
        self._update_button()
        for prefix in PREFIXES:
            dpg.configure_item(f'{prefix}_unpack_target_status', default_value='Unpacking...', color=_WARN)

    def _done(self, code, _output):
        self.unpacking = False
        if code == 0:
            self._store(TARGET_SETTING, '')    # used: the next unpack (if any) gets a fresh default
            self.app.toast.ok('Game unpacked: the game files are in 1_Input.')
        else:
            self.app.toast.error('The game was not unpacked: see the console.')
        self.refresh(force=True)
