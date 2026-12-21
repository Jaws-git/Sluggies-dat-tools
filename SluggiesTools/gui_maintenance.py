"""The GUI's "Maintenance" tab: problems in the working folders, found by ``maintenance.scan``.

**Scan** runs every check in ``maintenance.CHECKS`` on a worker thread (read-only, no child process) and lists
the problems it finds, each with its files (relative to the tools folder) and what to do. On Windows every file
has a **Show** button that opens Explorer on it. The scan changes and deletes nothing.

The **Compatibility** section at the top has two lights for the output game (``refresh_compat``, read on a
worker thread when the tab opens, after a scan and on Refresh): "Wii compatible" (``wii_compat.status``: green
yes, amber unconfirmed, red no, with one line per reason) and "Gecko codes" (``gecko_compat``: green or red).
Each has a checkbox for its warning popup (``wii_compat.warnings``): confirming a popup unticks it, ticking it
here turns the warning back on.

The **Sound** section says whether ffmpeg is installed (``Sound/ffmpeg``) and, when it isn't
and winget is, offers to install it.

The **Hammerspace** section shows how much of the output ``dt_na.dat`` past the stock end is gaps
(``Hammerspace/Defrag.analyze``, read-only) and offers **Defragment** (``start.py --defrag-hammerspace``, run
through the command runner), which reports the file size before and after.

**Dolphin texture name** encodes an image (picked, or on Windows dropped onto its field from Explorer: ``file_drop``) in the chosen GX format the way the patchers do
(``texture_helper.dolphin_texture_name``: wimgt) and shows the file name Dolphin's texture dump would give it,
in a read-only field with a Copy button. An image already named like a Dolphin dump uses the format in its name.

**Paths** (at the end) edits the Dolphin folder and game image of the export tabs' unpack panel (``gui_unpack``:
the same GUI settings) and the deployment directory, ``3_Output_Dat/sluggiespath`` (read by the deploy step and
``CopyFilesToGameDir.bat``). A deployment directory that is no unpacked game is refused; a cleared one removes the
file, so the next deploy asks again. The checks run on a worker thread (DolphinTool) when the tab opens and after
each change. The **Modded image target** (GUI setting ``repack_target``; empty: ``repack_game.default_output``,
the game image's name + ``_Modded``) is where **Repack game image** writes: it deploys the patched files
(``--deploy-game-files``), then packs the deployment directory into the image (``--repack-game``, ``repack_game``).
"""

import os
import platform
import re
import subprocess
import threading

import dearpygui.dearpygui as dpg

import gui_audio
import gui_grid
import maintenance
import gui_unpack
import repack_game
import texture_helper
import unpack_game
import wii_compat
from Hammerspace import Defrag
from Sound import ffmpeg

# GX image formats by their wimgt names, and the palette formats indexed ones need (texture_helper)
_FORMATS = {name.removeprefix('TPL.'): code for code, name in texture_helper.WIMGT_IMAGE_TARGETS.items()}
_PALETTES = {name.removeprefix('P-'): code for code, name in texture_helper.WIMGT_PALETTE_TOKENS.items()}
_INDEXED = (0x8, 0x9, 0xA)
DOLPHIN_DIR_SETTING = 'maintenance_last_dolphin_image_dir'   # the GUI settings key: the folder the last image came from

_DIM = (170, 170, 170, 255)
_WARN = (255, 210, 90, 255)
_OK = (120, 220, 140, 255)
_ERROR = (255, 120, 110, 255)
_OFF = (90, 90, 90, 255)
_LED = {wii_compat.GREEN: (60, 200, 90, 255), wii_compat.AMBER: (240, 170, 40, 255),
        wii_compat.RED: (225, 60, 55, 255)}
_REASON = {wii_compat.GREEN: _OK, wii_compat.AMBER: _WARN, wii_compat.RED: _ERROR}
_WINDOWS = os.name == 'nt'
_MOVED = re.compile(r'moved (\d+) block')
_PATH_FOLDER_DIALOG = 'maintenance_path_folder_dialog'
_PATH_IMAGE_DIALOG = 'maintenance_path_image_dialog'
_PATH_NAMES = ('dolphin', 'image', 'deploy', 'repack')
REPACK_SETTING = 'repack_target'      # only a target the user typed or picked; else the default is shown


def _same_file(a, b):
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _mb(n):
    return f'{n / (1024 * 1024):,.2f} MB'


class MaintenanceTab:
    def __init__(self, app):
        self.app = app                       # gui.SluggiesGui
        self.scanning = False
        self.dat_size_before = None          # dt_na.dat size when Defragment started
        self.ffmpeg_install_failed = None    # why the last winget install did not finish, until it is shown
        self.picks = gui_audio.FilePicks(app)
        self._paths_lock = threading.Lock()
        self._paths_wanted = None            # the path values the worker checks next
        self._paths_checking = False
        self.repack_problem = 'the paths are being checked'   # why Repack cannot start now (None: it can)

    def build(self):
        with dpg.tab(label='Maintenance', tag='maintenance_tab'):
            self._build_compat()
            dpg.add_separator()
            dpg.add_text('Sound')
            with dpg.group(horizontal=True):
                dpg.add_text('ffmpeg: checking...', tag='maintenance_ffmpeg', color=_DIM)
                dpg.add_button(label='Install ffmpeg (winget)', tag='maintenance_ffmpeg_install', show=False,
                               callback=lambda: self.install_ffmpeg())
            dpg.add_text('ffmpeg lets the sound tools read files that aren\'t WAVs (MP3, OGG, FLAC, ...). '
                         'Installing runs "winget install Gyan.FFmpeg"; Windows may ask for permission.',
                         color=_DIM, wrap=1300)
            dpg.add_separator()
            dpg.add_text('Hammerspace')
            dpg.add_text('', tag='maintenance_hs', color=_DIM, wrap=1300)
            with dpg.group(horizontal=True):
                button = dpg.add_button(label='Defragment', tag='maintenance_defrag', width=170,
                                        callback=lambda: self.confirm_defrag())
                self.app.action_buttons.append(button)
                dpg.add_button(label='Refresh', callback=lambda: self.check_hammerspace())
            dpg.add_text('', tag='maintenance_defrag_report', wrap=1300)
            dpg.add_separator()
            self._build_dolphin_name()
            dpg.add_separator()
            dpg.add_text('Checks the working folders for problems that make the tools act on the wrong file, and '
                         'the output game for players and stadiums too big for the game\'s memory.', wrap=900)
            dpg.add_text(f'Checks: {", ".join(title for title, _check in maintenance.CHECKS)}.', color=_DIM)
            dpg.add_spacer(height=4)
            with dpg.group(horizontal=True):
                dpg.add_button(label='Scan', tag='maintenance_scan', width=170, height=44,
                               callback=lambda: self.scan())
                dpg.bind_item_theme('maintenance_scan', 'primary_theme')
                dpg.add_text('', tag='maintenance_status')
            dpg.add_separator()
            dpg.add_group(tag='maintenance_results')    # a group, not a filling child window: Paths follows
            dpg.add_separator()
            self._build_paths()
        self.picks.add_dialog('maintenance_dolphin_dialog', gui_grid.IMAGE_EXTENSIONS)
        self.app.add_folder_dialog(_PATH_FOLDER_DIALOG)
        self.app.add_file_dialog(_PATH_IMAGE_DIALOG, ('Game images{' + ','.join(unpack_game.IMAGE_EXTENSIONS) + '}',
                                                      '.*'))
        self.refresh_paths()
        self.check_ffmpeg()
        self.check_hammerspace()
        self.refresh_compat()

    # ------------------------------------------------------------------------------------------------ compatibility

    def _build_compat(self):
        dpg.add_text('Compatibility')
        for kind, label in ((wii_compat.WII, 'Warn about Wii compatibility changes'),
                            (wii_compat.GECKO, 'Warn about Gecko code compatibility changes')):
            with dpg.group(horizontal=True):
                with dpg.drawlist(width=20, height=20):
                    dpg.draw_circle((10, 11), 7, color=(20, 20, 20, 255), fill=_OFF, tag=f'maintenance_{kind}_led')
                dpg.add_text('checking...', tag=f'maintenance_{kind}_text', color=_DIM)
                dpg.add_spacer(width=24)
                dpg.add_checkbox(label=label, tag=f'maintenance_{kind}_warn', default_value=True, user_data=kind,
                                 callback=lambda _s, on, which: wii_compat.set_warn(self.app.root_dir, which, on))
            dpg.add_group(tag=f'maintenance_{kind}_reasons', indent=28)
        dpg.add_text('The Wii light is an estimate from Dolphin tests: nothing here is tested on a console yet. '
                     + wii_compat.DOLPHIN_ONLY_NOTE + ' A warning popup appears before a change that risks either '
                     'compatibility; confirming it unticks its box.', color=_DIM, wrap=1300)
        dpg.add_button(label='Refresh', callback=lambda: self.refresh_compat())

    def refresh_compat(self):
        """Read both compatibility states of the output game on a worker thread (the sound archive is compared
        whole), and the warning checkboxes from their file."""
        for kind, on in wii_compat.warnings(self.app.root_dir).items():
            if dpg.does_item_exist(f'maintenance_{kind}_warn'):
                dpg.set_value(f'maintenance_{kind}_warn', on)

        def work():
            results = []
            for read in (wii_compat.status, maintenance.gecko_status):
                try:
                    results.append(read(self.app.root_dir))
                except Exception as exc:     # noqa: BLE001 - shown as the line's text
                    results.append(f'{type(exc).__name__}: {exc}')
            self.app.output_queue.put(('call', self._compat_read, *results))
        threading.Thread(target=work, daemon=True).start()

    def _compat_read(self, wii, gecko):
        if wii is None:
            self._compat_line(wii_compat.WII, _OFF, 'Wii compatible: no 3_Output_Dat/main.dol yet.', _DIM)
        elif isinstance(wii, str):
            self._compat_line(wii_compat.WII, _OFF, f'Wii compatible: the check failed ({wii})', _ERROR)
        else:
            text = {wii_compat.GREEN: 'yes (nothing known or suspected to break it)',
                    wii_compat.AMBER: 'unconfirmed (untested on a console)',
                    wii_compat.RED: 'no (incompatible with a console)'}[wii.level]
            self._compat_line(wii_compat.WII, _LED[wii.level], f'Wii compatible: {text}', _REASON[wii.level],
                              [(reason.text, _REASON[reason.level]) for reason in wii.reasons])
        if gecko is None:
            self._compat_line(wii_compat.GECKO, _OFF, 'Gecko codes (Dolphin): no 3_Output_Dat/main.dol yet.', _DIM)
        elif isinstance(gecko, str):
            self._compat_line(wii_compat.GECKO, _OFF, f'Gecko codes (Dolphin): the check failed ({gecko})', _ERROR)
        elif gecko.compatible:
            self._compat_line(wii_compat.GECKO, _LED[wii_compat.GREEN], 'Gecko codes (Dolphin): compatible', _OK,
                              [(gecko.detail[:1].upper() + gecko.detail[1:] + '.', _DIM)])
        else:
            self._compat_line(wii_compat.GECKO, _LED[wii_compat.RED], 'Gecko codes (Dolphin): not compatible',
                              _ERROR, [(f'{gecko.detail[:1].upper() + gecko.detail[1:]}. Gecko codes made for the '
                                        'stock game (e.g. CPU vs CPU) may not work with these files.', _ERROR)])

    def _compat_line(self, kind, led, text, color, reasons=()):
        dpg.configure_item(f'maintenance_{kind}_led', fill=led)
        dpg.set_value(f'maintenance_{kind}_text', text)
        dpg.configure_item(f'maintenance_{kind}_text', color=color)
        dpg.delete_item(f'maintenance_{kind}_reasons', children_only=True)
        for line, line_color in reasons:
            dpg.add_text(line, parent=f'maintenance_{kind}_reasons', color=line_color, wrap=1250)

    # ------------------------------------------------------------------------------------------------ ffmpeg

    def check_ffmpeg(self):
        """Look for ffmpeg on a worker thread (running ``ffmpeg -version`` takes a moment)."""
        def work():
            path = ffmpeg.find()
            found = (path, ffmpeg.version(path)) if path else None
            self.app.output_queue.put(('call', self._ffmpeg_checked, found, ffmpeg.winget() is not None))
        threading.Thread(target=work, daemon=True).start()

    def _ffmpeg_checked(self, found, has_winget):
        if found is not None:
            path, version = found
            self._ffmpeg_status(f'ffmpeg: found, {version or "version unknown"} ({path})', _OK)
            dpg.configure_item('maintenance_ffmpeg_install', show=False)
        elif has_winget:
            failed, self.ffmpeg_install_failed = self.ffmpeg_install_failed, None
            self._ffmpeg_status('ffmpeg: not found.' + (f' The winget install did not finish: {failed} (the '
                                                        'console has winget\'s output).' if failed else ''),
                                _ERROR if failed else _WARN)
            dpg.configure_item('maintenance_ffmpeg_install', show=True, enabled=True)
        else:
            self._ffmpeg_status('ffmpeg: not found, and winget isn\'t available to install it (get "App Installer" '
                                'from the Microsoft Store, or install ffmpeg by hand and put it on PATH).', _WARN)
            dpg.configure_item('maintenance_ffmpeg_install', show=False)

    def install_ffmpeg(self):
        dpg.configure_item('maintenance_ffmpeg_install', enabled=False)
        self._ffmpeg_status('ffmpeg: installing with winget (this can take a minute)...', _DIM)
        self.app.log_line('Installing ffmpeg: winget install Gyan.FFmpeg')

        def work():
            ok, output = ffmpeg.winget_install()
            self.app.output_queue.put(('call', self._ffmpeg_installed, ok, output))
        threading.Thread(target=work, daemon=True).start()

    def _ffmpeg_installed(self, ok, output):
        # winget redraws progress bars with \r; log only the lines that settled
        lines = [line.rsplit('\r', 1)[-1].strip() for line in output.splitlines()]
        settled = [line for line in lines if line and not set(line) <= set('-\\|/ █▒')]
        for line in settled:
            self.app.log_line('  ' + line)
        if not ok:
            self.app.log_line('winget did not finish the install (see above).', _WARN)
            # winget's last line is its reason; the status line shows it once the check below finds no ffmpeg
            self.ffmpeg_install_failed = settled[-1] if settled else 'winget gave no reason'
            self.app.toast.error('ffmpeg was not installed.')
        self.check_ffmpeg()

    def _ffmpeg_status(self, text, color):
        dpg.set_value('maintenance_ffmpeg', text)
        dpg.configure_item('maintenance_ffmpeg', color=color)

    # ------------------------------------------------------------------------------------------------ hammerspace

    def _dat_path(self):
        return os.path.join(self.app.root_dir, maintenance.OUTPUT_FOLDER, 'dt_na.dat')

    def check_hammerspace(self):
        """Measure the gaps on a worker thread (reads the whole hammerspace once)."""
        self._hs_status('Hammerspace: checking...', _DIM)

        def work():
            try:
                result, error = (Defrag.analyze(), Defrag.backup_pending()), None
            except Exception as exc:
                result, error = None, f'{type(exc).__name__}: {exc}'
            self.app.output_queue.put(('call', self._hammerspace_checked, result, error))
        threading.Thread(target=work, daemon=True).start()

    def _hammerspace_checked(self, result, error):
        if error is not None:
            self._hs_status(f'Hammerspace: could not be read ({error}).', _WARN)
            return
        layout, pending = result
        if pending:
            self._hs_status('An interrupted defragmentation left a backup: Defragment puts the files back from it '
                            'first.', _WARN)
            return
        text = (f'dt_na.dat {_mb(layout.dat_size)}: {len(layout.extents)} hammerspace block(s), '
                f'{_mb(layout.live_bytes)} in use of {_mb(layout.hammerspace_bytes)}')
        if layout.leftover_bytes:
            text += f', {_mb(layout.leftover_bytes)} unused leftovers'
        if layout.compact:
            self._hs_status(text + '. Already compact.', _OK)
        else:
            self._hs_status(f'{text}. Defragmenting moves {len(layout.moved)} block(s) and saves '
                            f'{_mb(layout.saved)}.', _WARN if layout.saved >= 1024 * 1024 else _DIM)

    def _hs_status(self, text, color):
        dpg.set_value('maintenance_hs', text)
        dpg.configure_item('maintenance_hs', color=color)

    def confirm_defrag(self):
        if self.app.busy:
            return
        self.app.confirm(
            'Defragment hammerspace?',
            'Moves the hammerspace blocks of 3_Output_Dat/dt_na.dat together, repoints main.dol and shrinks the '
            'file. A backup is kept until every block checks out, and put back if anything fails. Copy '
            'dt_na.dat, main.dol and fst.bin to the game together afterwards.',
            self.defrag)

    def defrag(self):
        path = self._dat_path()
        self.dat_size_before = os.path.getsize(path) if os.path.isfile(path) else None
        self._report('', _DIM)
        if not self.app.run_chain([('--defrag-hammerspace',)], on_done=self._defrag_done):
            self._report('Not started: another command or a sound write is running. Try again when it is done.',
                         _WARN)

    def _defrag_done(self, code, output):
        path = self._dat_path()
        before, after = self.dat_size_before, os.path.getsize(path) if os.path.isfile(path) else None
        if code != 0:
            self._report('Defragmentation failed or was refused; the files are as they were (see the log).', _ERROR)
        elif Defrag.RESTORED_TEXT in output:
            self._report('An interrupted defragmentation was undone: the files are back as they were before it. '
                         'Click Defragment again.', _WARN)
        elif before is None or after is None:
            self._report('Defragmentation finished (see the log).', _OK)
        elif before == after and Defrag.COMPACT_TEXT in output:
            self._report(f'Already compact: dt_na.dat stays {before:,} bytes ({_mb(before)}).', _OK)
        else:
            moved = _MOVED.findall(output)
            self._report('\n'.join((
                f'Defragmented{f", {moved[-1]} block(s) moved" if moved else ""}.',
                f'  Before: {before:,} bytes ({_mb(before)})',
                f'  After:  {after:,} bytes ({_mb(after)})',
                f'  Saved:  {before - after:,} bytes ({_mb(before - after)})',
                'Copy dt_na.dat, main.dol and fst.bin to the game together.')), _OK)
        self.check_hammerspace()

    def _report(self, text, color):
        dpg.set_value('maintenance_defrag_report', text)
        dpg.configure_item('maintenance_defrag_report', color=color)

    # ------------------------------------------------------------------------------------------------ dolphin name

    def _build_dolphin_name(self):
        dpg.add_text('Dolphin texture name')
        with dpg.group(horizontal=True):
            if platform.system() == 'Windows':
                # also the drop field: an image dropped onto it from Explorer is used (on_files_dropped)
                dpg.add_button(label='Drop an image here, or click to pick one', tag='maintenance_dolphin',
                               width=400, height=60, callback=lambda: self.pick_dolphin_image())
            else:                            # file_drop is Windows-only: a plain picker button
                dpg.add_button(label='Calculate Dolphin texture name', tag='maintenance_dolphin',
                               callback=lambda: self.pick_dolphin_image())
            dpg.add_text('Format:')
            dpg.add_combo(list(_FORMATS), default_value='CMPR', tag='maintenance_dolphin_format', width=100,
                          callback=lambda: self._dolphin_palette_shown())
            dpg.add_text('Palette:', tag='maintenance_dolphin_palette_label', show=False)
            dpg.add_combo(list(_PALETTES), default_value='RGB5A3', tag='maintenance_dolphin_palette', width=100,
                          show=False)
        dpg.add_text('Encodes an image the way the patchers write it into the game (wimgt, in the format chosen '
                     'here) and gives the name Dolphin\'s texture dump would give it, e.g. for a texture pack. '
                     'A file already named like a Dolphin dump keeps the format in its name.',
                     color=_DIM, wrap=1300)
        with dpg.group(horizontal=True):
            dpg.add_input_text(tag='maintenance_dolphin_name', readonly=True, width=640, show=False)
            dpg.add_button(label='Copy', tag='maintenance_dolphin_copy', show=False,
                           callback=lambda: dpg.set_clipboard_text(dpg.get_value('maintenance_dolphin_name')))
        dpg.add_text('', tag='maintenance_dolphin_status', color=_DIM, wrap=1300)

    def _dolphin_palette_shown(self):
        indexed = _FORMATS[dpg.get_value('maintenance_dolphin_format')] in _INDEXED
        dpg.configure_item('maintenance_dolphin_palette_label', show=indexed)
        dpg.configure_item('maintenance_dolphin_palette', show=indexed)

    def pick_dolphin_image(self):
        self.picks.pick_one('maintenance_dolphin_dialog', 'Select an image to name for Dolphin',
                            gui_grid.IMAGE_FILTERS, DOLPHIN_DIR_SETTING, (), self._on_dolphin_path)

    def on_files_dropped(self, paths, point):
        """Files dropped onto the window (``file_drop``) at client ``point``: on the drop field, name the image."""
        tab_bar = dpg.get_value('main_tab_bar')
        if tab_bar not in ('maintenance_tab', dpg.get_alias_id('maintenance_tab')):
            return
        (left, top), (right, bottom) = (dpg.get_item_rect_min('maintenance_dolphin'),
                                        dpg.get_item_rect_max('maintenance_dolphin'))
        if not (left <= point[0] <= right and top <= point[1] <= bottom):
            return
        if not dpg.get_item_configuration('maintenance_dolphin')['enabled']:
            return                           # still encoding the last one
        images = [path for path in paths if path.lower().endswith(gui_grid.IMAGE_EXTENSIONS)]
        if not images:
            self._dolphin_status(f'{os.path.basename(paths[0])} is not an image '
                                 f'({", ".join(gui_grid.IMAGE_EXTENSIONS)}).', _ERROR)
            return
        if len(paths) > 1:
            self.app.log_line(f'[maintenance] {len(paths)} files dropped; naming the first image only.')
        self._on_dolphin_path(images[0])

    def _on_dolphin_path(self, path):
        gx_format = texture_helper.gx_format_from_dolphin_name(path)
        from_name = gx_format is not None
        if not from_name:
            gx_format = _FORMATS[dpg.get_value('maintenance_dolphin_format')]
        palette = _PALETTES[dpg.get_value('maintenance_dolphin_palette')] if gx_format in _INDEXED else None
        format_name = next(name for name, code in _FORMATS.items() if code == gx_format)
        if palette is not None:
            format_name += f' ({dpg.get_value("maintenance_dolphin_palette")} palette)'
        dpg.configure_item('maintenance_dolphin', enabled=False)
        self._dolphin_status(f'Encoding {os.path.basename(path)} as {format_name}...', _DIM)

        def work():
            try:
                result, error = texture_helper.dolphin_texture_name(path, gx_format, palette), None
            except Exception as exc:
                result, error = None, f'{type(exc).__name__}: {exc}'
            self.app.output_queue.put(('call', self._dolphin_done, path, format_name, from_name, result, error))
        threading.Thread(target=work, daemon=True).start()

    def _dolphin_done(self, path, format_name, from_name, name, error):
        dpg.configure_item('maintenance_dolphin', enabled=True)
        shown = error is None
        dpg.configure_item('maintenance_dolphin_name', show=shown)
        dpg.configure_item('maintenance_dolphin_copy', show=shown)
        if error is not None:
            self._dolphin_status(f'{os.path.basename(path)}: could not be encoded ({error}).', _ERROR)
            return
        dpg.set_value('maintenance_dolphin_name', name)
        source = 'the format in its file name' if from_name else 'the format chosen above'
        self._dolphin_status(f'{os.path.basename(path)} as {format_name} ({source}).', _OK)

    def _dolphin_status(self, text, color):
        dpg.set_value('maintenance_dolphin_status', text)
        dpg.configure_item('maintenance_dolphin_status', color=color)

    # ------------------------------------------------------------------------------------------------ scan

    def scan(self):
        if self.scanning:
            return
        self.scanning = True
        dpg.configure_item('maintenance_scan', enabled=False)
        dpg.set_value('maintenance_status', 'Scanning...')
        dpg.configure_item('maintenance_status', color=_DIM)
        self.refresh_compat()

        def work():
            try:
                result, error = maintenance.scan(self.app.root_dir), None
            except Exception as exc:
                result, error = None, f'{type(exc).__name__}: {exc}'
            self.app.output_queue.put(('call', self._scan_done, result, error))
        threading.Thread(target=work, daemon=True).start()

    def _scan_done(self, result, error):
        self.scanning = False
        dpg.configure_item('maintenance_scan', enabled=True)
        dpg.delete_item('maintenance_results', children_only=True)
        if error is not None:
            self._status(f'The scan failed: {error}', _ERROR)
            return
        problems, failed = result
        for title, message in failed:
            dpg.add_text(f'{title}: the check failed ({message})', parent='maintenance_results', color=_ERROR,
                         wrap=1300)
        if not problems:
            self._status('No problems found.' if not failed else 'No problems found by the checks that ran.',
                         _OK if not failed else _WARN)
            return
        self._status(f'{len(problems)} problem{"s" if len(problems) != 1 else ""} found.', _WARN)
        for problem in problems:
            self._add_problem(problem)

    def _status(self, text, color):
        dpg.set_value('maintenance_status', text)
        dpg.configure_item('maintenance_status', color=color)

    def _add_problem(self, problem):
        parent = 'maintenance_results'
        dpg.add_text(f'{problem.check}: {problem.summary}', parent=parent, color=_WARN, wrap=1300)
        for path in problem.paths:
            with dpg.group(horizontal=True, parent=parent):
                if _WINDOWS:
                    dpg.add_button(label='Show', small=True, user_data=path,
                                   callback=lambda _s, _a, target: self._show(target))
                dpg.add_text('  ' + self._relative(path))
        dpg.add_text(problem.advice, parent=parent, color=_DIM, wrap=1300)
        dpg.add_spacer(height=6, parent=parent)

    # ------------------------------------------------------------------------------------------------ paths

    def _build_paths(self):
        dpg.add_text('Paths')
        dpg.add_text('The Dolphin folder and game image are the ones the export tabs ask for when 1_Input has no '
                     'game files. The deployment directory is the unpacked game the patched files are copied into: '
                     f'it is kept in {gui_grid.GAME_DIR_FILE_REL}, which CopyFilesToGameDir.bat reads too.',
                     color=_DIM, wrap=1300)
        rows = (('dolphin', 'Dolphin folder', self._browse_dolphin,
                 "Dolphin's main folder, the one with Dolphin.exe and DolphinTool.exe"),
                ('image', 'Game image', self._browse_image,
                 'Mario Super Sluggers (US) as ISO, WBFS, RVZ, WIA, GCZ or CISO'),
                ('deploy', 'Deployment directory', self._browse_deploy,
                 f'The unpacked game\'s main folder (the one holding {" and ".join(gui_grid.GAME_SUBDIRS)}); '
                 'cleared, the folder is asked for at the next deploy'),
                ('repack', 'Modded image target', self._browse_repack,
                 'The image Repack writes: by default the game image\'s name + "_Modded". It may be the original '
                 'image itself (replaced once the new one is complete). ISO, WBFS, CISO, WIA and WDF are written '
                 'by wit; RVZ and GCZ are converted from a temporary ISO by DolphinTool (needs the Dolphin '
                 'folder). Cleared, the default comes back.'))
        with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit, borders_innerH=False):
            dpg.add_table_column(width_fixed=True, init_width_or_weight=150)
            dpg.add_table_column(width_fixed=True, init_width_or_weight=760)
            dpg.add_table_column(width_fixed=True)
            for name, label, browse, tip in rows:
                with dpg.table_row():
                    text = dpg.add_text(label)
                    field = dpg.add_input_text(tag=f'maintenance_path_{name}', width=760, on_enter=True,
                                               callback=lambda _s, value, n=name: self._set_path(n, value))
                    dpg.add_button(label='Browse...', callback=lambda *_, b=browse: b())
                for item in (text, field):
                    with dpg.tooltip(item):
                        dpg.add_text(tip)
                with dpg.table_row():
                    dpg.add_text('')
                    dpg.add_text('', tag=f'maintenance_path_{name}_status', wrap=760)
                    dpg.add_text('')
        dpg.add_text('Press Enter in a field to apply what you typed.', color=_DIM)
        dpg.add_spacer(height=4)
        with dpg.group(horizontal=True):
            button = dpg.add_button(label='Repack game image', tag='maintenance_repack', width=170, height=44,
                                    callback=lambda: self.confirm_repack())
            dpg.bind_item_theme(button, 'primary_theme')
            self.app.action_buttons.append(button)
            dpg.add_text('', tag='maintenance_repack_status', wrap=1100)
        dpg.add_text('Copies the patched files from 3_Output_Dat into the deployment directory first (as '
                     '"Deploy patched files" does), then packs that whole game into the modded image target.',
                     color=_DIM, wrap=1300)

    def _path_file(self):
        return os.path.join(self.app.root_dir, gui_grid.GAME_DIR_FILE_REL)

    def _path_values(self):
        """(Dolphin folder, game image, deployment directory, modded image target) as stored now; the target
        is the default beside the game image while the user gave none."""
        def setting(key):
            value = self.app.settings.get(key, '')
            return gui_grid.clean_game_dir(value if isinstance(value, str) else '')
        image = setting(gui_unpack.IMAGE_SETTING)
        return (setting(gui_unpack.DOLPHIN_SETTING), image, gui_grid.read_game_dir(self._path_file()),
                setting(REPACK_SETTING) or repack_game.default_output(image))

    def refresh_paths(self):
        """Show the stored paths (they also change in the export tabs and by an unpack) and check them."""
        if not dpg.does_item_exist('maintenance_path_dolphin'):
            return
        values = self._path_values()
        for name, value in zip(_PATH_NAMES, values):
            tag = f'maintenance_path_{name}'
            if not dpg.is_item_active(tag) and dpg.get_value(tag) != value:
                dpg.set_value(tag, value)
        with self._paths_lock:
            self._paths_wanted = values
            if self._paths_checking:
                return
            self._paths_checking = True
        threading.Thread(target=self._paths_worker, daemon=True).start()

    def _paths_worker(self):
        """Check the paths (DolphinTool runs for the first two, hence the thread); a stale result is dropped."""
        while True:
            with self._paths_lock:
                wanted, self._paths_wanted = self._paths_wanted, None
                if wanted is None:
                    self._paths_checking = False
                    return
            dolphin, image, deploy, repack = wanted
            try:
                dolphin_problem = unpack_game.dolphin_problem(dolphin) if dolphin else None
                tool = unpack_game.dolphin_tool(dolphin) if dolphin and dolphin_problem is None else None
                image_problem = unpack_game.image_problem(tool, image) if image else None
                deploy_problem = gui_grid.game_dir_problem(deploy) if deploy else None
                repack_status, repack_problem = self._repack_check(dolphin, dolphin_problem, image, deploy,
                                                                   deploy_problem, repack)
            except Exception as exc:          # noqa: BLE001 - a check must never end the worker silently
                dolphin_problem = image_problem = deploy_problem = f'the check failed: {exc}'
                tool = None
                repack_status, repack_problem = (dolphin_problem, _ERROR), dolphin_problem
            result = {
                'dolphin': ((dolphin_problem, _ERROR) if dolphin_problem else ('OK', _OK)) if dolphin
                else ('Not set', _DIM),
                'image': ((image_problem, _ERROR) if image_problem
                          else ('OK: Mario Super Sluggers (US)', _OK) if tool
                          else ('The file exists (its game is checked once the Dolphin folder is valid)', _DIM))
                if image else ('Not set', _DIM),
                'deploy': ((deploy_problem, _ERROR) if deploy_problem else ('OK', _OK)) if deploy
                else ('Not set: asked for at the next deploy', _DIM),
                'repack': repack_status,
                'repack_problem': repack_problem,
            }
            self.app.output_queue.put(('call', self._paths_checked, wanted, result))

    def _paths_checked(self, checked, result):
        if checked != self._path_values():
            return                            # changed meanwhile: a newer check follows
        for name in _PATH_NAMES:
            text, color = result[name]
            dpg.configure_item(f'maintenance_path_{name}_status', default_value=text[:1].upper() + text[1:],
                               color=color)
        self.repack_problem = result['repack_problem']
        if self.repack_problem is None:
            self._repack_status('Ready.', _OK)
        else:
            self._repack_status(f'Not ready: {self.repack_problem}.', _DIM)

    def _set_path(self, name, value):
        value = gui_grid.clean_game_dir(value)
        if name == 'deploy':
            if not self._store_deploy_dir(value):
                return
        elif name == 'repack':
            if value == repack_game.default_output(self._path_values()[1]):
                value = ''                    # the default: it follows the game image again
            try:
                self.app.settings.set(REPACK_SETTING, value)
            except OSError as exc:
                self.app.log_line(f'[maintenance] the {REPACK_SETTING} setting could not be saved: {exc}', _WARN)
        else:
            key = gui_unpack.DOLPHIN_SETTING if name == 'dolphin' else gui_unpack.IMAGE_SETTING
            try:
                self.app.settings.set(key, value)
            except OSError as exc:
                self.app.log_line(f'[maintenance] the {key} setting could not be saved: {exc}', _WARN)
            self.app.unpack_panel.refresh()   # the export tabs' fields show the same setting
        self.refresh_paths()

    def _store_deploy_dir(self, game_dir):
        """Write (or, cleared, remove) 3_Output_Dat/sluggiespath. A folder that is no unpacked game is refused,
        so the file never holds one the copy would reject."""
        path_file = self._path_file()
        problem = gui_grid.game_dir_problem(game_dir) if game_dir else None
        try:
            if problem is not None:
                dpg.set_value('maintenance_path_deploy', gui_grid.read_game_dir(path_file))
                self.app.toast.error(f'Deployment directory not changed: {problem}', hint=None)
                return False
            if game_dir:
                os.makedirs(os.path.dirname(path_file), exist_ok=True)
                gui_grid.write_game_dir(path_file, game_dir)
            elif os.path.exists(path_file):
                os.remove(path_file)
        except (OSError, UnicodeError) as exc:
            self.app.log_line(f'[maintenance] could not write {path_file}: {exc}', _WARN)
            self.app.toast.error('The deployment directory could not be stored (see the console).')
            return False
        self.app.log_line(f'[maintenance] deployment directory: {game_dir or "(cleared)"}', _OK)
        return True

    def _browse_dolphin(self):
        self.app.pick_folder(_PATH_FOLDER_DIALOG, "Choose Dolphin's main folder (the one with Dolphin.exe)",
                             lambda folder: self._set_path('dolphin', folder), initial_dir=self._path_values()[0])

    def _browse_image(self):
        image = self._path_values()[1]
        self.app.pick_files(_PATH_IMAGE_DIALOG, 'Choose the game image',
                            [('Game images', ';'.join('*' + ext for ext in unpack_game.IMAGE_EXTENSIONS)),
                             ('All files', '*.*')],
                            lambda paths: self._set_path('image', paths[0]),
                            initial_dir=os.path.dirname(image) if image else unpack_game.input_dir(self.app.root_dir))

    def _browse_deploy(self):
        self.app.pick_folder(_PATH_FOLDER_DIALOG, "Choose the unpacked game's main folder (the one with DATA)",
                             lambda folder: self._set_path('deploy', folder), initial_dir=self._path_values()[2])

    def _browse_repack(self):
        target = self._path_values()[3]
        exts = ';'.join('*' + ext for ext in repack_game.EXTENSIONS)
        self.app.pick_files(_PATH_IMAGE_DIALOG, 'Choose where to write the modded image',
                            [('Game images', exts), ('All files', '*.*')],
                            lambda paths: self._set_path('repack', paths[0]), save=True,
                            default_ext=os.path.splitext(target)[1].lstrip('.') or 'iso',
                            initial_dir=os.path.dirname(target) if target else None,
                            default_name=os.path.basename(target) if target else None)

    # ------------------------------------------------------------------------------------------------ repack

    @staticmethod
    def _repack_check(dolphin, dolphin_problem, image, deploy, deploy_problem, repack):
        """((status text, color) of the target row, why Repack cannot start or None). Worker thread."""
        problem = repack_game.output_problem(repack) if repack else 'no target: set a game image or choose one'
        if problem is not None:
            return (problem, _ERROR if repack else _DIM), problem
        if repack_game.needs_dolphin(repack) and (not dolphin or dolphin_problem):
            problem = (f'{os.path.splitext(repack)[1][1:].upper()} images are converted by DolphinTool: set a '
                       'valid Dolphin folder (or pick .iso / .wbfs)')
            return (problem, _ERROR), problem
        if _same_file(repack, image):
            status = ('OK: replaces the original game image', _WARN)
        elif os.path.exists(repack):
            status = ('OK: the existing file is replaced', _WARN)
        else:
            status = ('OK', _OK)
        if not deploy or deploy_problem:
            return status, 'set a valid deployment directory (the unpacked game that is packed)'
        if repack_game.find_wit()[0] is None:
            return status, 'wit (Wiimms ISO Tools) was not found'
        return status, None

    def _repack_status(self, text, color):
        dpg.set_value('maintenance_repack_status', text)
        dpg.configure_item('maintenance_repack_status', color=color)

    def confirm_repack(self):
        if self.app.busy:
            return
        if self.repack_problem is not None:
            self._repack_status(f'Not started: {self.repack_problem}.', _ERROR)
            return
        dolphin, image, deploy, target = self._path_values()
        if _same_file(target, image):
            replaces = '\n\nIt REPLACES the original game image.'
        elif os.path.exists(target):
            replaces = '\n\nThe existing file is replaced.'
        else:
            replaces = ''
        self.app.confirm('Repack game image?',
                         f'Copies the patched files from 3_Output_Dat into\n{deploy}\nthen packs that game into\n'
                         f'{target}{replaces}\n\nThis takes a few minutes.',
                         lambda: self.repack(dolphin, target))

    def repack(self, dolphin, target):
        repack_args = ('--repack-game', target)
        if dolphin and repack_game.needs_dolphin(target):
            repack_args += ('--dolphin', dolphin)
        self.app.show_console(True)          # wit's progress shows in the console
        if not self.app.run_chain([gui_grid.DEPLOY_ARGS, repack_args], self._repack_done):
            self._repack_status('Not started: another command or a sound write is running.', _WARN)
            return
        self._repack_status('Deploying and packing...', _WARN)

    def _repack_done(self, code, _output):
        if code == 0:
            self._repack_status('Image written.', _OK)
            self.app.toast.ok('Modded game image written.')
        else:
            self._repack_status('Failed: see the console.', _ERROR)
            self.app.toast.error('The game image was not written: see the console.')
        self.refresh_paths()

    def _relative(self, path):
        try:
            return os.path.relpath(path, self.app.root_dir)
        except ValueError:                   # another drive (Windows)
            return path

    def _show(self, path):
        """Open the file manager: on Windows Explorer with the file selected (its folder when the file is
        gone), elsewhere the file's folder."""
        folder = os.path.dirname(path)
        try:
            if not _WINDOWS:
                subprocess.Popen(['open' if platform.system() == 'Darwin' else 'xdg-open', folder])
            elif os.path.exists(path):
                subprocess.Popen(['explorer', '/select,', os.path.normpath(path)])
            else:
                os.startfile(folder)
        except OSError as exc:
            self.app.log_line(f'Could not open the folder {folder}: {exc}')
