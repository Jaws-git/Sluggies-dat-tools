"""Dear PyGui front end for start.py.

Every button runs the same ``start.py`` command line a user would type, as a
child process, so the GUI, the CLI and StartTools.bat share one code path and
one set of logs. Child output is shown in the log pane and echoed to the
console window. The child's stdin is a pipe: an interactive prompt (y/n,
value, file name, ...) announced by ``slogger.ask`` opens a popup that sends
the answer, so the console never has to be shown; the console's input row can
answer too.

The "Character grid" tab (``gui_character_grid``, logic in ``gui_grid``)
shows the draft grid of 3_Output_Dat. It reads it with ``start.py
--roster-state`` in the background at start, when the tab is opened, on
Refresh and after every command chain that can change the game files.

The "Stat Editor" tab (``gui_stat_editor``, based on Philenarion's Sluggers
Stat Editor) edits character stats, sizes, chemistry and the star, speed and
trajectory tables, and stages the changes as a pending edit of the character
grid.

The "Voices" tab (``gui_sounds``) lists the game's voice packs (one per stock
voice) and the custom packs in ``_gui/Sound_Packs/``: clips of a game pack are
staged for replacement on the character grid, custom packs are built from
WAV files and assigned to slots by the grid's slot-level Voice... button.

The "Sound FX" tab (``gui_effects``) lists the game's other wave sounds (bat,
ball, menus, stadiums, minigames) with Play, Stop, Replace... and Reset; the
replacements live in ``_gui/Sound_FX/`` and go into the output sound archive.

The "Music" tab (``gui_music``) lists the game's stream sounds (music,
jingles) with Play and Stop buttons.

The "Maintenance" tab (``gui_maintenance``, checks in ``maintenance``) lists
problems in the working folders, such as duplicate model files, on Scan.

Fonts: on Windows the GUI upgrades to the system Segoe UI when present;
otherwise it uses the Open Sans TTF already bundled with the release (the same
one the roster name plates are drawn with). When neither file is available it
keeps Dear PyGui's built-in ProggyClean font.
"""

import collections
import ntpath
import os
import platform
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import traceback

import dearpygui.dearpygui as dpg
import file_drop
import gui_character_grid
import gui_custom_cpu
import gui_team_picker
import gui_sounds
import gui_effects
import gui_chemistry
import gui_gameplay
import gui_music
import gui_grid
import gui_maintenance
import gui_settings
import gui_unpack
import gui_toast
import native_dialog
import slogger
import gui_stat_editor as stat_editor_tab

_MAX_LOG_LINES = 3000
_LOG_FLUSH_INTERVAL = 0.1          # seconds between console text updates (a long run prints thousands of lines)
_LOG_COLOR = (220, 220, 220, 255)
_DANGER_COLOR = (255, 120, 110, 255)             # gecko_compat warnings, like the grid's error lines
_PROMPT_COLOR = (255, 210, 90, 255)
_SEVERITY_OF_COLOR = {_PROMPT_COLOR: 'Warning', _DANGER_COLOR: 'Error'}   # the tabs' _WARN and _ERROR (log_line)
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_PRIMARY_SIZE = (170, 44)
_VIEWPORT_TITLE = 'Sluggies Tools'
_VIEWPORT_SIZE = (1440, 800)    # fits the 12x5 grid, a grid note line and the "Show console" checkbox unscrolled
_CONSOLE_HEIGHT = 240           # the window grows by this when the console is shown
_CLOSE_DIALOG = 'close_running_dialog'
_PROMPT_DIALOG = 'prompt_dialog'
_PROMPT_FIELD = 'prompt_dialog_field'
_MARKER_LINE = re.compile(re.escape(slogger.PROMPT_MARKER) + r'[^\n]*\n')
_EXTENSION_COLOR = (120, 220, 120, 255)    # the built-in file dialogs' highlighted file types
PROMPT_DIR_SETTING = 'prompt_last_dir'     # the GUI settings key: the folder the prompt's last Browse... came from

# Font sizes for the UI. 16pt matches Dear PyGui's default at 1x DPI. Open
# Sans is slightly wider than the built-in ProggyClean at the same point
# size, so it is registered one size smaller to keep labels and the 24px
# quick-send buttons fitting.
_FONT_SIZE_SEGOE_UI = 16
_FONT_SIZE_OPEN_SANS = 15
_WINDOWS = platform.system() == 'Windows'
_FONT_TAG = 'ui_font'
# Relative to the directory that holds SluggiesTools/ -- both the repo root and
# the portable release carry the TTF at this path.
_BUNDLED_FONT_REL = os.path.join('SluggiesTools', 'Roster', 'fonts', 'OpenSans.ttf')


def _app_icon_path():
    """The window icon: bundled into _internal/icons/ by the PyInstaller spec in
    frozen builds, read from SluggiesTools/_build/ in source builds. None when missing."""
    if getattr(sys, 'frozen', False):
        path = os.path.join(getattr(sys, '_MEIPASS', ''), 'icons', 'sluggies-dat-tools.ico')
    else:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_build', 'sluggies-dat-tools.ico')
    return path if os.path.isfile(path) else None


def _app_base_dir():
    """Directory that holds SluggiesTools/: the repo in source builds, the
    application folder next to the executable in frozen builds (the same ROOT
    start.py uses)."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bundled_font_path():
    return os.path.join(_app_base_dir(), _BUNDLED_FONT_REL)


# The system font candidate is a Windows path, so it is built and inspected
# with ntpath (not os.path) to behave the same when tests run on Linux CI.
def _system_fonts_dir():
    if not _WINDOWS:
        return ''
    return ntpath.join(os.environ.get('SystemRoot', r'C:\Windows'), 'Fonts')


def _font_candidates():
    """(path, label) pairs in preference order: system Segoe UI, then the
    bundled Open Sans."""
    candidates = []
    system_dir = _system_fonts_dir()
    if system_dir:
        candidates.append((ntpath.join(system_dir, 'segoeui.ttf'), 'Segoe UI'))
    candidates.append((_bundled_font_path(), 'Open Sans'))
    return candidates


def _existing_font_paths(exists=os.path.isfile):
    """Every candidate that exists, in preference order; empty keeps Dear
    PyGui's built-in ProggyClean. The existence check is injectable so the
    strategy is testable without touching the filesystem."""
    return [path for path, _label in _font_candidates() if path and exists(path)]


def _font_size_for(path):
    # ntpath.basename splits on both '\' and '/'.
    if path and ntpath.basename(path).lower() == 'segoeui.ttf':
        return _FONT_SIZE_SEGOE_UI
    return _FONT_SIZE_OPEN_SANS


def _resets_sounds(steps) -> bool:
    """Whether a command chain resets the sound effects and volumes (``Sound/library_reset``): an untangle export
    or a roster injection that starts fresh."""
    return any(('--export' in step and '--untangle' in step) or ('--roster' in step and '--fresh' in step)
               for step in steps if '--dry-run' not in step)


class _ProcessJob:
    """Windows job object holding a command and every process it starts (children join their parent's job), so
    Stop ends exactly those. Unlike ``taskkill /T``, which follows recorded parent PIDs, it cannot reach an
    unrelated process whose long-gone parent once had the same PID."""

    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001
    _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000

    def __init__(self, kernel32, handle):
        self.kernel32, self.handle = kernel32, handle

    @classmethod
    def attach(cls, process):
        """The job for a just-started ``process``, or None when Windows refuses (Stop then ends only the
        process itself). Children started before this call stay outside; start.py imports for far longer than
        that before it starts any."""
        import ctypes
        from ctypes import wintypes
        try:
            kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        except OSError:
            return None
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        cls._kill_on_close(kernel32, job)
        # the PID is still ours: Popen holds a handle to the process, so Windows cannot reuse it yet
        handle = kernel32.OpenProcess(cls._PROCESS_SET_QUOTA | cls._PROCESS_TERMINATE, False, process.pid)
        assigned = bool(handle) and kernel32.AssignProcessToJobObject(job, handle)
        if handle:
            kernel32.CloseHandle(handle)
        if not assigned:
            kernel32.CloseHandle(job)
            return None
        return cls(kernel32, job)

    @classmethod
    def _kill_on_close(cls, kernel32, job):
        """Make Windows end the job's processes when its last handle closes: if the window dies without
        ``stop_command`` (killed, crashed), a patch must not go on writing ``3_Output_Dat`` unattended. Best effort:
        a job without the limit still works for Stop."""
        import ctypes
        from ctypes import wintypes

        class _Basic(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                        ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                        ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD),
                        ('SchedulingClass', wintypes.DWORD)]

        class _Extended(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', _Basic), ('IoInfo', ctypes.c_uint64 * 6),
                        ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                        ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

        info = _Extended()
        info.BasicLimitInformation.LimitFlags = cls._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        return bool(kernel32.SetInformationJobObject(job, cls._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                                     ctypes.byref(info), ctypes.sizeof(info)))

    def terminate(self):
        return bool(self.handle) and bool(self.kernel32.TerminateJobObject(self.handle, 1))

    def wait_empty(self, timeout):
        """Wait up to ``timeout`` s until no process of the job runs; True when none does. ``TerminateJobObject``
        only starts ending them: a child can still hold its files (and its working directory) for a moment."""
        import ctypes
        from ctypes import wintypes

        class _Accounting(ctypes.Structure):
            _fields_ = [('TotalUserTime', ctypes.c_int64), ('TotalKernelTime', ctypes.c_int64),
                        ('ThisPeriodTotalUserTime', ctypes.c_int64), ('ThisPeriodTotalKernelTime', ctypes.c_int64),
                        ('TotalPageFaultCount', wintypes.DWORD), ('TotalProcesses', wintypes.DWORD),
                        ('ActiveProcesses', wintypes.DWORD), ('TotalTerminatedProcesses', wintypes.DWORD)]

        if not self.handle:
            return False
        query = self.kernel32.QueryInformationJobObject
        query.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
        info = _Accounting()
        deadline = time.monotonic() + timeout
        while True:
            if not query(self.handle, self._JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION, ctypes.byref(info),
                         ctypes.sizeof(info), None):
                return False
            if info.ActiveProcesses == 0:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)

    def close(self):
        if self.handle:
            self.kernel32.CloseHandle(self.handle)
            self.handle = None


class SluggiesGui:
    ROSTER_SKIP = '(no roster changes)'
    ROSTER_RESET = '(reset roster to vanilla)'

    def __init__(self, command_prefix, root_dir):
        self.command_prefix = list(command_prefix)
        self.root_dir = root_dir
        self.config_dir = os.path.join(root_dir, '1_Input', '_RosterConfigurations')
        self.models_dir = os.path.join(root_dir, '2_Output_Assets')
        self.sound_input_dir = os.path.join(root_dir, '1_Input', 'sound_NA')   # the game's sound folder, copied by the user
        self.output_queue = queue.Queue()
        self.process = None
        self.job = None                    # Windows: the _ProcessJob holding the running step and its children
        self.stopping = False             # Stop was pressed: the chain ends with the current step
        self.partial = ''
        self.log_lines = collections.deque(maxlen=_MAX_LOG_LINES)
        self.log_dirty = False             # log_lines changed since the console text was last set
        self.console_visible = False       # the console area is shown (hidden: its text is not rebuilt)
        self.log_flushed_at = 0.0          # time.monotonic() of the last console text update
        # Buttons run on Dear PyGui's callback thread, results on the main thread: the chain's state
        # (process, pending, chain, on_chain_done, chain_output) changes only under this lock.
        self.chain_lock = threading.RLock()
        self.toast = gui_toast.Toast()     # every tab's short notes (gui_toast)
        self.pending = []
        self.chain = []
        self.current = None                # the running step's arguments
        self.on_chain_done = None          # run_chain's callback: (exit code, the chain's output)
        self.chain_output = []
        self.action_buttons = []
        self.picking = False               # a native file dialog is open
        self.fallback_pick = None          # (on_files, on_cancel, save) of the pick a built-in file dialog serves
        self.folder_pick = None            # on_folder of the pick the built-in folder dialog serves
        self.prompt_request = None         # ask_text's popup, waiting to be shown (_show_prompt_request)
        self.prompt_closed_frame = -2      # frame the last popup was deleted in
        self.last_error = None             # (what, traceback) last reported by _report_exception
        self.console_grow = 0              # px the window grew when the console was shown
        self.settings = gui_settings.Settings(os.path.join(root_dir, gui_settings.SETTINGS_REL))   # one for every tab
        self.grid_tab = gui_character_grid.CharacterGridTab(self)
        self.chemistry_tab = gui_chemistry.ChemistryTab(self)
        self.stat_tab = stat_editor_tab.StatEditorTab(self)
        self.gameplay_tab = gui_gameplay.GameplayTab(self)
        self.custom_cpu_tab = gui_custom_cpu.CustomCpuTab(self)
        self.team_picker_tab = gui_team_picker.TeamPickerTab(self)
        self.sounds_tab = gui_sounds.SoundsTab(self)
        self.effects_tab = gui_effects.EffectsTab(self)
        self.music_tab = gui_music.MusicTab(self)
        self.maintenance_tab = gui_maintenance.MaintenanceTab(self)
        self.unpack_panel = gui_unpack.UnpackPanel(self)   # All-In-One / Export 3D while 1_Input lacks the game files

    # ------------------------------------------------------------------ run
    def run_command(self, *args):
        self.run_chain([args])

    @property
    def busy(self):
        """A command runs, or the next step of its chain is about to start."""
        return self.process is not None or bool(self.pending)

    def writing(self):
        """A chain that can change the game files runs: nothing should read them meanwhile."""
        return self.busy and gui_grid.chain_writes(self.chain)

    @staticmethod
    def _sound_write_running():
        """A Sound FX or Set volume write of this window runs (``Sound/archive_lock``)."""
        try:
            from Sound import archive_lock
        except ImportError:
            return False
        return archive_lock.busy()

    def skip_confirmations(self):
        """Options tab, "Skip confirmation popups": confirmations go on as if OK was clicked."""
        return bool(self.settings.get(gui_grid.SKIP_CONFIRM_SETTING, False))

    def run_chain(self, steps, on_done=None):
        """Run several commands in order, stopping at the first failure. ``on_done(code, output)`` runs after the
        last step (or the failed one) with the whole chain's output. False when a command already runs."""
        with self.chain_lock:
            if self.busy:
                self._log_line('A command is already running.', _PROMPT_COLOR)
                return False
            if gui_grid.chain_writes(steps) and self._sound_write_running():
                # Both rewrite MY2.brsar whole: the later one would drop the other's change.
                self._log_line('A sound is still being written to MY2.brsar: try again in a moment.', _PROMPT_COLOR)
                self.toast.warn('A sound is still being written: try again in a moment.')
                return False
            self.pending = [tuple(step) for step in steps]
            self.chain = list(self.pending)
            self.on_chain_done, self.chain_output = on_done, []
            self._start_next()
            return True

    def _start_next(self):
        args = self.current = self.pending.pop(0)
        command = [*self.command_prefix, *args]
        self._log_line('> ' + ' '.join(args), _PROMPT_COLOR)
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8', **{slogger.PROMPT_ENV: '1'})
        try:
            self.process = subprocess.Popen(
                command,
                cwd=self.root_dir,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=_NO_WINDOW,
                start_new_session=not _WINDOWS,       # stop_command ends the whole process group
            )
        except OSError as exc:
            self._log_line(f'Could not start command: {exc}', _PROMPT_COLOR)
            self.pending = []
            self._set_busy(False)
            self._chain_done(1)
            return
        if _WINDOWS:
            self.job = _ProcessJob.attach(self.process)
        self._set_busy(True)
        threading.Thread(target=self._pump_output, args=(self.process,), daemon=True).start()

    @staticmethod
    def attach_job(process):
        """A ``_ProcessJob`` for a process started outside the command chain (Windows; None elsewhere or when
        Windows refuses). Start that process with ``start_new_session=not _WINDOWS`` for ``end_process_tree``."""
        return _ProcessJob.attach(process) if _WINDOWS else None

    @staticmethod
    def end_process_tree(process, job):
        """End ``process`` and every process it started (its job on Windows, its process group elsewhere)."""
        if job is not None:
            job.terminate()
        elif not _WINDOWS:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except OSError:
                pass
        if process.poll() is None:
            process.kill()

    def _pump_output(self, process):
        stream = process.stdout
        while True:
            chunk = stream.read1(4096) if hasattr(stream, 'read1') else stream.read(1)
            if not chunk:
                break
            text = chunk.decode('utf-8', errors='replace')
            try:
                sys.stdout.write(_MARKER_LINE.sub('', text))
                sys.stdout.flush()
            except (OSError, ValueError, UnicodeEncodeError):
                pass
            self.output_queue.put(text)
        self.output_queue.put(('exit', process.wait()))

    def stop_command(self):
        """End the running step and every process it started: start.py runs each tool as its own child, which
        ``terminate()`` alone would leave running (still writing files and holding the output pipe open)."""
        process = self.process
        if process is None or process.poll() is not None:
            return
        if not self.stopping:
            self.stopping = True
            self._log_line('Stopping the command...', _PROMPT_COLOR)
        if _WINDOWS:
            if self.job is None or not self.job.terminate():
                self._log_line('Could not end the processes the command started; only start.py is stopped.',
                               _PROMPT_COLOR)
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)    # the child leads its own session (_start_next)
            except OSError:
                pass
        if process.poll() is None:
            process.kill()

    def send_input(self, text):
        process = self.process
        if process is None or process.stdin is None:
            return
        self._log_line(f'< {text}', _PROMPT_COLOR)
        self._close_prompt()                       # answered, from the popup or the console's input row
        try:
            process.stdin.write((text + '\n').encode('utf-8'))
            process.stdin.flush()
        except OSError:
            pass

    # ------------------------------------------------------------------ prompt
    def _open_prompt(self, kind, prompt):
        """A command waits for an answer (``slogger.ask``): ask in a modal popup so the console need not be shown.
        ``kind`` is one of ``slogger.PROMPT_KINDS``; Stop command (or the popup's close button) ends the command."""
        step = ' '.join(os.path.basename(a) if os.path.isabs(a) else a for a in self.current or ())
        self.ask_text(f'Input needed: {step}' if step else 'Input needed',
                      prompt.strip() or 'The command waits for an answer.', self.send_input, self.stop_command,
                      kind=kind, cancel_label='Stop command')

    def ask_text(self, title, text, on_answer, on_cancel, kind='text', initial='', cancel_label='Cancel'):
        """A modal popup asking for an answer; ``kind`` (``slogger.PROMPT_KINDS``) picks Yes / No, Continue or a
        field with OK (file / save: plus Browse...). The popup closes first, then ``on_answer(text)`` or, for
        ``cancel_label`` and the close button, ``on_cancel()`` runs. One at a time: a new one replaces it. With
        "Skip confirmation popups" on, Yes / No and Continue popups are answered Yes / Continue at once; ``danger``
        (a red Confirm, ``gecko_compat``) and ``overwrite`` (an export replacing files: Yes / No) always ask."""
        self._close_prompt()
        if kind in ('yesno', 'key') and self.skip_confirmations():
            answer = 'y' if kind == 'yesno' else ''
            self._log_line(f'{title}: {text.strip()} -> {"Yes" if answer else "Continue"} (popup skipped)',
                           _PROMPT_COLOR)
            on_answer(answer)
            return
        self.prompt_request = (title, text, on_answer, on_cancel, kind, initial, cancel_label)
        self._show_prompt_request()

    def confirm(self, title, text, on_yes, kind='yesno'):
        """A Yes / No (or ``danger``) popup that runs ``on_yes()`` only on Yes; No, Cancel and the close box do
        nothing. Use it instead of ``ask_text`` for confirmations, so no caller can forget to check the answer."""
        def answer(value):
            if str(value).strip().lower() in ('y', 'yes'):
                on_yes()
        self.ask_text(title, text, answer, lambda: None, kind=kind)

    def _show_prompt_request(self):
        """Open the popup ``ask_text`` asked for, once the previous one is gone for a frame (run calls this every
        frame): a modal created in the frame another was deleted gets an instant on_close from Dear PyGui (every
        second time, measured 2026-10-09), which would cancel it. Two frames: answers delete from the callback thread."""
        if self.prompt_request is None or dpg.get_frame_count() < self.prompt_closed_frame + 2:
            return
        (title, text, on_answer, on_cancel, kind, initial, cancel_label), self.prompt_request = self.prompt_request, None

        def answer(value):
            self._close_prompt()
            on_answer(value)

        def cancel():
            self._close_prompt()
            on_cancel()
        vw = dpg.get_viewport_client_width()
        with dpg.window(tag=_PROMPT_DIALOG, label=title, modal=True, no_collapse=True, no_saved_settings=True,
                        autosize=True, pos=(max(0, (vw - 620) // 2), 120), on_close=lambda *_: cancel()):
            if kind == 'danger':                   # the terminal's answer hint means nothing here
                dpg.add_text(text.replace('(y/n)', '').strip(), wrap=600, color=_DANGER_COLOR)
            else:
                dpg.add_text(text, wrap=600)
            dpg.add_spacer(height=6)
            if kind in ('text', 'file', 'save'):
                with dpg.group(horizontal=True):
                    dpg.add_input_text(tag=_PROMPT_FIELD, default_value=initial, width=500 if kind == 'text' else 420,
                                       on_enter=True, callback=lambda: answer(dpg.get_value(_PROMPT_FIELD)))
                    if kind != 'text' and native_dialog.enabled():
                        dpg.add_button(label='Browse...', callback=lambda: self._prompt_browse(kind == 'save'))
                dpg.add_spacer(height=6)
            with dpg.group(horizontal=True):
                if kind in ('yesno', 'overwrite'):
                    yes = dpg.add_button(label='Yes', width=110, height=30, callback=lambda: answer('y'))
                    dpg.add_button(label='No', width=110, height=30, callback=lambda: answer('n'))
                elif kind == 'key':
                    yes = dpg.add_button(label='Continue', width=110, height=30, callback=lambda: answer(''))
                elif kind == 'danger':
                    yes = dpg.add_button(label='Confirm', width=110, height=30, callback=lambda: answer('y'))
                    dpg.add_button(label='Cancel', width=110, height=30, callback=lambda: answer('n'))
                else:
                    yes = dpg.add_button(label='OK', width=110, height=30,
                                         callback=lambda: answer(dpg.get_value(_PROMPT_FIELD)))
                dpg.bind_item_theme(yes, 'danger_theme' if kind == 'danger' else 'primary_theme')
                if kind != 'danger':
                    dpg.add_button(label=cancel_label, height=30, callback=cancel)
        if dpg.does_item_exist(_PROMPT_FIELD):
            dpg.focus_item(_PROMPT_FIELD)

    def _close_prompt(self):
        self.prompt_request = None                 # a popup not shown yet is dropped too
        if dpg.does_item_exist(_PROMPT_DIALOG):
            dpg.delete_item(_PROMPT_DIALOG)
            self.prompt_closed_frame = dpg.get_frame_count()

    def _prompt_browse(self, save):
        """Fill the prompt's field from the Windows "Open" / "Save As" dialog, started in the field's folder, else
        where the last Browse... came from."""
        if self.picking:
            return
        self.picking = True
        current = dpg.get_value(_PROMPT_FIELD).strip().strip('"')
        initial = self.start_dir(os.path.dirname(current), self.settings.get(PROMPT_DIR_SETTING), self.root_dir)
        owner = native_dialog.find_owner_window(_VIEWPORT_TITLE)

        def work():
            try:
                result = native_dialog.ask_open_files('Choose a file', initial, [('All files', '*.*')],
                                                      owner=owner, save=save)
            except Exception as exc:          # no dialog: the path is typed into the field instead
                result = None
                self.output_queue.put(('call', self._log_line, f'Windows file dialog failed ({exc}).', _PROMPT_COLOR))
            self.output_queue.put(('call', self._browse_done, result))
        threading.Thread(target=work, daemon=True).start()

    def _browse_done(self, result):
        self.picking = False
        if result and dpg.does_item_exist(_PROMPT_FIELD):
            self.remember_dir(PROMPT_DIR_SETTING, result[0])
            dpg.set_value(_PROMPT_FIELD, result[0])

    # ------------------------------------------------------------------ files
    def start_dir(self, *dirs):
        """The first existing folder of ``dirs`` (None / '' skipped), else 2_Output_Assets, else the repo root."""
        return next((d for d in (*dirs, self.models_dir) if d and os.path.isdir(d)), self.root_dir)

    def remember_dir(self, setting, path):
        """Store the folder of ``path`` under GUI settings key ``setting`` (a failed write is ignored: the
        folder is just not remembered)."""
        folder = os.path.dirname(os.path.abspath(path))
        if os.path.isdir(folder):
            try:
                self.settings.set(setting, folder)
            except OSError:
                pass

    def add_file_dialog(self, tag, extensions, color=_EXTENSION_COLOR, default_filename=''):
        """A hidden built-in file dialog ``tag`` listing ``extensions`` (Dear PyGui filter strings, '.*' for every
        file): ``pick_files``' fallback, whose result goes to that pick's callbacks."""
        with dpg.file_dialog(directory_selector=False, show=False, modal=True, tag=tag, width=760, height=460,
                             callback=self._fallback_chosen, cancel_callback=lambda *_: self._fallback_done(None),
                             default_path=self.start_dir(), default_filename=default_filename):
            for ext in extensions:
                dpg.add_file_extension(ext, color=color)

    def _fallback_chosen(self, _sender, app_data):
        """A save takes the typed name; an open takes the selected files first, as ``file_path_name`` can end in
        the '.*' filter instead of the file's extension."""
        app_data = app_data or {}
        save = self.fallback_pick is not None and self.fallback_pick[2]
        selected = [] if save else list(app_data.get('selections', {}).values())
        self._fallback_done(selected or [app_data.get('file_path_name')])

    def _fallback_done(self, paths):
        pick, self.fallback_pick = self.fallback_pick, None
        if pick is not None:
            self._files_done(None, *pick[:2], [p for p in paths or () if p], None)

    def pick_files(self, fallback_tag, title, filters, on_files, on_cancel=None, multi=False, initial_dir=None,
                   save=False, default_ext=None, remember=None, default_name=None):
        """Ask for files: the Windows "Open" dialog (``save``: "Save As") when available (``native_dialog``),
        else the built-in dialog ``fallback_tag`` (``add_file_dialog``). ``on_files(paths)`` (never empty) /
        ``on_cancel()`` run on the GUI thread. It starts in the folder the last pick came from (GUI settings key
        ``remember``, updated by each pick), else in ``initial_dir``, else in 2_Output_Assets. ``default_name``: the
        file name filled in. False when a native dialog is already open."""
        if self.picking:
            return False
        initial = self.start_dir(self.settings.get(remember) if remember else None, initial_dir)
        if remember:
            def on_files(paths, _on_files=on_files):
                self.remember_dir(remember, paths[0])
                _on_files(paths)
        if not native_dialog.enabled():
            self._show_fallback(fallback_tag, initial, save, on_files, on_cancel, default_name)
            return True
        self.picking = True
        owner = native_dialog.find_owner_window(_VIEWPORT_TITLE)

        def work():
            try:
                result, error = native_dialog.ask_open_files(title, initial, filters, multi, owner, save,
                                                             default_ext, default_name), None
            except Exception as exc:          # any failure: the built-in dialog takes over
                result, error = None, str(exc)
            self.output_queue.put(('files', (fallback_tag, initial, save, default_name), on_files, on_cancel, result,
                                   error))
        threading.Thread(target=work, daemon=True).start()
        return True

    def add_folder_dialog(self, tag):
        """A hidden built-in folder dialog ``tag``: ``pick_folder``'s fallback."""
        with dpg.file_dialog(directory_selector=True, show=False, modal=True, tag=tag, width=760, height=460,
                             callback=lambda _s, app_data: self._folder_fallback_done(
                                 (app_data or {}).get('file_path_name')),
                             cancel_callback=lambda *_: self._folder_fallback_done(None),
                             default_path=self.start_dir()):
            pass

    def _folder_fallback_done(self, folder):
        on_folder, self.folder_pick = self.folder_pick, None
        if on_folder is not None and folder:
            on_folder(folder)

    def pick_folder(self, fallback_tag, title, on_folder, initial_dir=None):
        """Ask for a folder: the Windows "Browse For Folder" dialog when available (``native_dialog``), else the
        built-in dialog ``fallback_tag`` (``add_folder_dialog``). ``on_folder(path)`` runs on the GUI thread, not
        on cancel. False when a native dialog is already open."""
        if self.picking:
            return False
        initial = self.start_dir(initial_dir)

        def fallback():
            self.folder_pick = on_folder
            dpg.configure_item(fallback_tag, default_path=initial)
            dpg.show_item(fallback_tag)
        if not native_dialog.enabled():
            fallback()
            return True
        self.picking = True
        owner = native_dialog.find_owner_window(_VIEWPORT_TITLE)

        def done(folder, error):
            self.picking = False
            if error is not None:
                self._log_line(f'Windows folder dialog failed ({error}); using the built-in one.', _PROMPT_COLOR)
                fallback()
            elif folder:
                on_folder(folder)

        def work():
            try:
                folder, error = native_dialog.ask_folder(title, initial, owner), None
            except Exception as exc:          # any failure: the built-in dialog takes over
                folder, error = None, str(exc)
            self.output_queue.put(('call', done, folder, error))
        threading.Thread(target=work, daemon=True).start()
        return True

    def _show_fallback(self, tag, initial, save, on_files, on_cancel, default_name=None):
        self.fallback_pick = (on_files, on_cancel, save)
        dpg.configure_item(tag, default_path=initial)
        if default_name:
            dpg.configure_item(tag, default_filename=os.path.splitext(default_name)[0])
        dpg.show_item(tag)

    def _files_done(self, fallback, on_files, on_cancel, result, error):
        """A pick's result: ``fallback`` is (built-in dialog tag, start folder, save, default name) to try when the
        native dialog failed (``error``)."""
        self.picking = False
        if error is not None:
            self._log_line(f'Windows file dialog failed ({error}); using the built-in one.', _PROMPT_COLOR)
            self._show_fallback(*fallback[:3], on_files, on_cancel, *fallback[3:])
        elif result:
            on_files(result)
        elif on_cancel is not None:
            on_cancel()

    # ------------------------------------------------------------------ log
    def _drain_queue(self):
        while True:
            try:
                item = self.output_queue.get_nowait()
            except queue.Empty:
                return
            try:
                self._handle_queue_item(item)
            except Exception:                      # one failed handler must not end the window (and its chain)
                self._report_exception('A result handler failed')

    def _handle_queue_item(self, item):
        if isinstance(item, tuple) and item[0] == 'grid_state':
            self.grid_tab.on_read_done(item[1], item[2])
        elif isinstance(item, tuple) and item[0] == 'files':
            self._files_done(*item[1:])
        elif isinstance(item, tuple) and item[0] == 'call':         # a worker thread's result, run on the GUI thread
            item[1](*item[2:])
        elif isinstance(item, tuple):
            self._finish_process(item[1])
        else:
            if self.on_chain_done is not None:
                self.chain_output.append(item)
            self._append_text(item)

    def _report_exception(self, what):
        """Log the current exception's traceback to the console and the log file and show an error toast; the
        same error repeated (a per-frame call failing every frame) is reported once."""
        text = traceback.format_exc()
        key = (what, text)
        if key == self.last_error:
            return
        self.last_error = key
        for line in text.rstrip().splitlines():
            self._log_line(line)
        try:
            slogger.error(f'{what}:\n{text}', source='gui')
        except Exception:
            pass
        try:
            self.toast.error(f'{what} ({sys.exc_info()[0].__name__}).')
        except Exception:
            pass

    def _guarded(self, what, call):
        try:
            call()
        except Exception:
            self._report_exception(what)

    def _append_text(self, text):
        text = text.replace('\r\n', '\n')
        buffer = self.partial + text
        *lines, self.partial = buffer.split('\n')
        for line in lines:
            request = slogger.parse_prompt_marker(line)
            if request is not None:
                self._open_prompt(*request)        # the command waits for an answer
                continue
            self._log_line(line.rsplit('\r', 1)[-1])
        self.partial = self.partial.rsplit('\r', 1)[-1]
        self.log_dirty = True

    def log_line(self, line, color=_LOG_COLOR):
        """A tab's line for the console. The console cannot colour a line (``_log_line``), so the two colours
        the tabs use for trouble become a word in front of it, as in the log file: ``[Warning]``, ``[Error]``."""
        severity = _SEVERITY_OF_COLOR.get(tuple(color)) if color is not None else None
        self._log_line(f'[{severity}] {line}' if severity else line, color)

    def _log_line(self, line, color=_LOG_COLOR):
        """Add a line to the console. ``color`` is kept for the callers; the console is one read-only text field
        (selectable, Ctrl+C copies), so every line shows in the same color."""
        self.log_lines.append(line)
        self.log_dirty = True

    def _flush_log(self):
        """Show the new console lines: once per frame, not per line, as a long run prints thousands. The field is
        as tall as its text so the console window (not the field) scrolls, and it follows the newest line."""
        if not self.log_dirty or not self.console_visible:
            return                                 # hidden: stays dirty, shown again by the first frame after
        now = time.monotonic()
        if now - self.log_flushed_at < _LOG_FLUSH_INTERVAL:
            return
        self.log_flushed_at = now
        self.log_dirty = False
        lines = list(self.log_lines)
        if self.partial:
            lines.append(self.partial)
        dpg.set_value('log_text', '\n'.join(lines))
        line_height = (dpg.get_text_size('Ag') or (0, 0))[1] or 16
        dpg.configure_item('log_text', height=int((len(lines) + 1) * line_height) + 8)
        dpg.set_y_scroll('log_window', 1.0e9)

    def show_console(self, show=True):
        """Show or hide the console (log, input row and its buttons); the checkbox follows. The GUI window grows
        down by _CONSOLE_HEIGHT to make room and shrinks back by what it grew when the console is hidden."""
        dpg.set_value('show_console', show)
        if show == dpg.get_item_configuration('console_area')['show']:
            return
        dpg.configure_item('console_area', show=show)
        self.console_visible = bool(show)
        if show:
            self.console_grow = self._grow_for_console()
            dpg.set_y_scroll('log_window', 1.0e9)
        elif self.console_grow:
            dpg.set_viewport_height(max(_VIEWPORT_SIZE[1], dpg.get_viewport_height() - self.console_grow))
            self.console_grow = 0

    @staticmethod
    def _grow_for_console():
        """Make the GUI window _CONSOLE_HEIGHT taller; returns the px gained. Without room below it first moves up
        (never above the screen top). Nothing for a maximized window (Windows: ``room_below`` gives None)."""
        hwnd = native_dialog.find_owner_window(_VIEWPORT_TITLE)
        if hwnd:
            room = native_dialog.room_below(hwnd)
            if room is None:
                return 0
            if room < _CONSOLE_HEIGHT:
                x, y = dpg.get_viewport_pos()
                up = min(_CONSOLE_HEIGHT - room, max(0, int(y)))
                dpg.set_viewport_pos([x, y - up])
                room += up
            grow = min(_CONSOLE_HEIGHT, room)
        else:
            grow = _CONSOLE_HEIGHT
        dpg.set_viewport_height(dpg.get_viewport_height() + grow)
        return grow

    def clear_console(self):
        """Empty the console view only; log files are untouched. The pending partial line (an open prompt) stays."""
        self.log_lines.clear()
        self.log_dirty = True

    def _finish_process(self, code):
        self._close_prompt()                       # an unanswered prompt dies with its command
        with self.chain_lock:
            if self.partial:
                self._log_line(self.partial)
                self.partial = ''
            stopped, self.stopping = self.stopping, False
            self._log_line('[stopped]' if stopped else f'[finished, exit code {code}]', _PROMPT_COLOR)
            self.process = None
            if self.job is not None:
                self.job.close()
                self.job = None
            if stopped and code == 0:
                code = 1                           # stopped after its last line: still not a finished chain
            if code == 0 and self.pending:
                self._start_next()
                return
            if self.pending:
                self._log_line('Remaining steps skipped because the command was stopped.' if stopped else
                               'Remaining steps skipped because a step failed.', _PROMPT_COLOR)
                self.pending = []
            self._set_busy(False)
            chain = list(self.chain)
            wrote = gui_grid.chain_writes(chain)
            # This chain's callback and output are taken here: a chain a button starts from now on has its own.
            callback, self.on_chain_done = self.on_chain_done, None
            output, self.chain_output = ''.join(self.chain_output), []
        if wrote:
            self.grid_tab.request_read()          # the game files may have changed: re-read the grid
        if _resets_sounds(chain):
            self._reread_sound_tabs()
        if callback is not None:
            callback(code, output)

    def _reread_sound_tabs(self):
        """A run reset the sound effects and volumes (``Sound/library_reset``): the sound tabs that were read show
        the game's own sounds again."""
        if self.effects_tab.effects is not None:
            self.effects_tab.refresh()
        if self.music_tab.tracks is not None:
            self.music_tab.refresh()
        if self.sounds_tab.archive is not None:
            self.sounds_tab.refresh()

    def _chain_done(self, code):
        callback, self.on_chain_done = self.on_chain_done, None
        output, self.chain_output = ''.join(self.chain_output), []
        if callback is not None:
            callback(code, output)

    def _set_busy(self, busy):
        for button in self.action_buttons:
            dpg.configure_item(button, enabled=not busy)
        dpg.configure_item('stop_button', enabled=busy)
        dpg.configure_item('roster_spinner', show=busy)
        step = ' '.join(os.path.basename(a) if os.path.isabs(a) else a for a in self.current or ())
        dpg.set_value('roster_status', f'Running: {step}' if busy else '')
        self.grid_tab.set_busy(busy)
        self.unpack_panel.set_busy(busy)

    # ------------------------------------------------------------------ ui
    def _action(self, label, callback, tip=None, primary=False):
        if primary:
            button = dpg.add_button(label=label, callback=callback, width=_PRIMARY_SIZE[0], height=_PRIMARY_SIZE[1])
            dpg.bind_item_theme(button, 'primary_theme')
        else:
            button = dpg.add_button(label=label, callback=callback)
        self.action_buttons.append(button)
        if tip:
            with dpg.tooltip(button):
                dpg.add_text(tip)
        return button

    def _build_themes(self):
        with dpg.theme() as global_theme:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (60, 255, 90, 255))
            with dpg.theme_component(dpg.mvText):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 8, gui_character_grid.TEXT_SPACING_Y)
            # disabled items look disabled (Dear PyGui keeps the enabled colors unless a theme says otherwise)
            for item_type in (dpg.mvButton, dpg.mvCheckbox, dpg.mvCombo):
                with dpg.theme_component(item_type, enabled_state=False):
                    for col in (dpg.mvThemeCol_Button, dpg.mvThemeCol_ButtonHovered, dpg.mvThemeCol_ButtonActive,
                                dpg.mvThemeCol_FrameBg, dpg.mvThemeCol_FrameBgHovered, dpg.mvThemeCol_FrameBgActive):
                        dpg.add_theme_color(col, (45, 46, 50, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_Text, (115, 115, 115, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (115, 115, 115, 255))
        dpg.bind_theme(global_theme)
        for tag, enabled, disabled in (
            ('primary_theme', ((46, 140, 64), (60, 170, 80), (36, 110, 50)), (70, 80, 72)),
            ('danger_theme', ((170, 50, 50), (200, 65, 65), (135, 35, 35)), (80, 66, 66)),   # Discard all, Gecko
        ):
            with dpg.theme(tag=tag):
                for state, colors in (
                    (True, ((dpg.mvThemeCol_Button, (*enabled[0], 255)),
                            (dpg.mvThemeCol_ButtonHovered, (*enabled[1], 255)),
                            (dpg.mvThemeCol_ButtonActive, (*enabled[2], 255)))),
                    (False, ((dpg.mvThemeCol_Button, (*disabled, 255)),
                             (dpg.mvThemeCol_Text, (150, 150, 150, 255)))),
                ):
                    with dpg.theme_component(dpg.mvButton, enabled_state=state):
                        for col, value in colors:
                            dpg.add_theme_color(col, value)
                        dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, 4)
        with dpg.theme(tag='log_theme'):                # the console's text field looks like plain text
            with dpg.theme_component(dpg.mvInputText):
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Text, _LOG_COLOR)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 0, 0)

    def _build_full_tab(self):
        with dpg.tab(label='All-In-One Export', tag='full_tab'):
            self.unpack_panel.build('full')         # shown instead while 1_Input lacks the game files
            with dpg.group(tag=gui_unpack.normal_tag('full')):
                dpg.add_text('1) Export all models with untangled textures, plus .glb models and animations '
                             '(overwrites 3_Output_Dat/dt_na.dat and main.dol, resets replaced sound effects and '
                             'set volumes)')
                dpg.add_text('2) Apply the chosen roster preset')
                dpg.add_text('3) Export the character icons')
                dpg.add_text('4) Export voices, effects and music into /2_Output_Assets/_SOUNDS '
                             '(requires /1_Input/sound_NA)')
                dpg.add_spacer(height=6)
                with dpg.group(horizontal=True):
                    self._action('Start', self._on_full_export, primary=True)
                    dpg.add_text('Roster preset:')
                    dpg.add_combo([], tag='full_roster', width=420)
                    dpg.add_button(label='Refresh', callback=self._refresh_configs)
                dpg.add_text('', tag='full_roster_hint', color=_PROMPT_COLOR, wrap=700)

    def _on_full_export(self):
        choice = dpg.get_value('full_roster')
        steps = [('--export', '--untangle', '--glb', '--anim-glb')]
        if choice == self.ROSTER_RESET:
            steps.append(('--roster', '--remove'))
        elif choice and choice != self.ROSTER_SKIP:
            steps.append(('--roster', '--config', os.path.join(self.config_dir, choice), '--fresh'))
        steps.append(('--export-icons', '--use-output'))
        if os.path.isdir(self.sound_input_dir):
            steps.append(('--export-sounds',))

        def start():
            self.show_console(True)          # a long run: its progress shows in the console
            self.run_chain(steps)
        self._config_guard(start, 'Start the all-in-one export and lose the configuration?',
                           'The all-in-one export', stats_lost=True, sounds_lost=True)

    def _build_export_tab(self):
        with dpg.tab(label='Export 3D', tag='export_tab'):
            self.unpack_panel.build('export')       # shown instead while 1_Input lacks the game files
            with dpg.group(tag=gui_unpack.normal_tag('export')):
                with dpg.group(horizontal=True):
                    dpg.add_text('Export the models, icons and sounds from 1_Input to 2_Output_Assets.')
                    dpg.add_loading_indicator(tag='export_spinner', style=1, radius=1.6, show=False,
                                              color=(90, 200, 120, 255), secondary_color=(60, 120, 80, 255))
                models = dpg.add_checkbox(label='Export .sluggies', tag='exp_models', default_value=True,
                                          callback=lambda *_: self._export_options())
                dpg.add_checkbox(label='Also Write .glb files', tag='exp_glb', default_value=True,
                                             callback=lambda *_: self._export_options())
                untangle = dpg.add_checkbox(label='Untangle Textures (overwrites 3_Output_Dat/dt_na.dat and main.dol)',
                                            tag='exp_untangle', callback=lambda *_: self._export_options())
                keep_stadiums = dpg.add_checkbox(label='Do not untangle stadium textures', tag='exp_keep_stadiums',
                                                 default_value=True, enabled=False, indent=24)
                icons = dpg.add_checkbox(label='Export Icons', tag='exp_icons', default_value=True)
                anims = dpg.add_checkbox(label='Export Animations', tag='exp_anim_glb', default_value=True)
                sounds = dpg.add_checkbox(label='Export Sound Files', tag='exp_sounds',
                                          default_value=os.path.isdir(self.sound_input_dir))
                dpg.add_checkbox(label='Skip Textures', tag='exp_notex')
                dpg.add_checkbox(label='Debug (uncompressed .sluggie, byte arrays instead of xz)', tag='exp_debug')

                with dpg.tooltip(untangle):
                    dpg.add_text('The game files in 3_Output_Dat start over from 1_Input.\nReplaced sound effects and '
                                 'set volumes (Sound FX, Set volume) are reset to the game\'s own too: their files '
                                 'in _gui are removed and 3_Output_Dat/sound_NA/MY2.brsar is 1_Input\'s again.')
                with dpg.tooltip(models):
                    dpg.add_text('Export every 3D model as a .sluggie file (the Blender add-on\'s format) into '
                                 '2_Output_Assets.\nOff: no models are exported; untangling, .glb files and the '
                                 'texture and debug options need it.')
                with dpg.tooltip(keep_stadiums):
                    dpg.add_text('On (the default): the textures of the ten stadiums keep their original bytes and '
                                 'names.\nOff: stadium textures that share a name with another texture are changed '
                                 'and renamed too, like those of every other model.')
                with dpg.tooltip(icons):
                    dpg.add_text('Write FrontIcon.png and SideIcon.png (plus SideIconAlt.png where a character has an '
                                 'alternate side portrait) into each character model folder.')
                with dpg.tooltip(anims):
                    dpg.add_text('Write each character\'s raw animation files (anm/*.anm).\n'
                                 'With "Also write .glb files" on, also a .glb of each next to them, '
                                 'one animation per sequence on the character\'s skeleton.')
                with dpg.tooltip(sounds):
                    dpg.add_text('Decode the voices, effects and music into 2_Output_Assets/_SOUNDS as WAV files, one '
                                 'folder per sound group.\nNeeds the game\'s files/sound_NA folder (MY2.brsar and '
                                 'stream/) copied into 1_Input/sound_NA.')
                self._action('Export', self._on_export, primary=True)

    def _export_options(self):
        """The model options (animations included) are available only with "Export .sluggies" on."""
        models = dpg.get_value('exp_models')
        for tag in ('exp_untangle', 'exp_glb', 'exp_anim_glb', 'exp_notex', 'exp_debug'):
            dpg.configure_item(tag, enabled=models)
        dpg.configure_item('exp_keep_stadiums', enabled=models and dpg.get_value('exp_untangle'))

    def _on_export(self):
        steps = []
        if dpg.get_value('exp_models'):
            args = ['--export']
            for tag, flag in (('exp_untangle', '--untangle'), ('exp_glb', '--glb'),
                              ('exp_notex', '--notex'), ('exp_debug', '--debug')):
                if dpg.get_value(tag):
                    args.append(flag)
            if dpg.get_value('exp_untangle') and not dpg.get_value('exp_keep_stadiums'):
                args.append('--untangle-stadiums')
            if dpg.get_value('exp_anim_glb'):
                args.append('--anim-glb')
            steps.append(tuple(args))
        if dpg.get_value('exp_icons'):
            steps.append(('--export-icons',))
        if dpg.get_value('exp_sounds'):
            steps.append(('--export-sounds',))
        if not steps:
            self.log_line('Nothing to export: tick "Export .sluggies", "Export Icons" or "Export sound files".',
                          _PROMPT_COLOR)
            self.toast.warn('Nothing to export: tick "Export .sluggies", "Export Icons" or "Export sound files".')
            return
        self.show_console(True)              # a long run: its progress shows in the console
        # the spinner runs while this export does (not for other tabs' commands)
        dpg.configure_item('export_spinner', show=True)
        if not self.run_chain(steps, lambda *_: dpg.configure_item('export_spinner', show=False)):
            dpg.configure_item('export_spinner', show=False)

    def _build_roster_tab(self):
        with dpg.tab(label='Roster Size'):
            dpg.add_text('Inject a roster configuration into 3_Output_Dat.')
            with dpg.group(horizontal=True):
                dpg.add_combo([], tag='roster_config', width=420)
                dpg.add_button(label='Refresh', callback=self._refresh_configs)
            dpg.add_text('', tag='roster_hint', color=_PROMPT_COLOR, wrap=700)
            dpg.add_text('Slots on both the old and the new grid keep their customisations (models, equipment, '
                         'names, portraits, stats, voices, stat edits); slots leaving the grid are reset; new '
                         'slots are empty.', wrap=700)
            fresh = dpg.add_checkbox(label='Start fresh (keep no slot customisations)', tag='roster_fresh')
            with dpg.tooltip(fresh):
                dpg.add_text('Inject the preset as it is: new IDs lose their models, names and portraits; stock '
                             'slots keep patched models and stat edits.\nReplaced sound effects and set volumes '
                             '(Sound FX, Set volume) are reset to the game\'s own.')
            dpg.add_checkbox(label='Dry run (validate without writing)', tag='roster_dry')
            # the grid's checkbox value: build() links it (source='grid_deploy') once the grid tab exists
            dpg.add_checkbox(label=gui_grid.DEPLOY_LABEL, tag='roster_deploy',
                             callback=lambda _sender, value: self.grid_tab._on_deploy_toggle(value))
            with dpg.tooltip('roster_deploy'):
                dpg.add_text('After a successful Inject roster, Reset to vanilla or Repair, copy the game files from '
                             '3_Output_Dat into the game directory (the same setting as on the Character grid tab). '
                             'A dry run copies nothing.', wrap=420)
            self._action('Inject roster', self._on_roster, primary=True)
            self._action('Reset to vanilla',
                         lambda: self._config_guard(lambda: self._run_and_deploy('--roster', '--remove'),
                                                       'Reset to vanilla and lose the configuration?',
                                                       'Resetting to vanilla', stats_lost=True,
                                                       stats_reason=gui_grid.STATS_RESET),
                         'Grid, new IDs, names, portraits, voices, stats sources and stat edits back to 1_Input; '
                         'models patched into stock slots stay.')
            self._action('Repair unused characters', lambda: self._run_and_deploy('--resplit-unused'),
                         'Repair: give unused-character routes (dirs 89-94) their own block copies again.')
            with dpg.group(horizontal=True):
                dpg.add_loading_indicator(tag='roster_spinner', style=1, radius=1.6, show=False,
                                          color=(90, 200, 120, 255), secondary_color=(60, 120, 80, 255))
                dpg.add_text('', tag='roster_status')
        self._refresh_configs()

    def _refresh_configs(self):
        try:
            names = sorted(n for n in os.listdir(self.config_dir) if n.lower().endswith('.json'))
        except OSError:
            names = []
        missing = '' if names else f'No roster .json files found in {self.config_dir}'
        for tag in ('roster_hint', 'full_roster_hint'):
            if dpg.does_item_exist(tag):
                dpg.set_value(tag, missing)
        dpg.configure_item('roster_config', items=names)
        if names and dpg.get_value('roster_config') not in names:
            dpg.set_value('roster_config', names[0])
        if dpg.does_item_exist('full_roster'):
            full_items = [self.ROSTER_SKIP, self.ROSTER_RESET, *names]
            dpg.configure_item('full_roster', items=full_items)
            if dpg.get_value('full_roster') not in full_items:
                default = '02_Stock_and_Unused.json'
                dpg.set_value('full_roster', default if default in names else self.ROSTER_SKIP)

    def _on_roster(self):
        name = dpg.get_value('roster_config')
        if not name:
            self._log_line('No roster configuration selected.', _PROMPT_COLOR)
            self.toast.warn('No roster configuration selected.')
            return
        path = os.path.join(self.config_dir, name)
        fresh = dpg.get_value('roster_fresh')
        if dpg.get_value('roster_dry'):
            self.run_command(*gui_grid.switch_command(path, dry_run=True, fresh=fresh))
        elif fresh:
            self._config_guard(lambda: self._run_and_deploy(*gui_grid.switch_command(path, fresh=True)),
                               'Inject the roster and lose the configuration?', 'Injecting a roster (start fresh)',
                               sounds_lost=True)
        else:
            self.grid_tab.switch_roster(path)

    def _run_and_deploy(self, *args):
        """Roster Size tab: run a writing command; with "Deploy patched files to game directory" ticked, copy the
        game files once it succeeds (the Character grid's copy, which ends in a toast)."""
        def done(code, _output):
            if code == 0 and self.grid_tab._deploying():
                self.grid_tab._deploy(patched=True)
        self.run_chain([args], done)

    def _config_guard(self, then, title, action, stats_lost=False, stats_reason=gui_grid.STATS_REPLACED,
                      sounds_lost=False):
        """Export / injection replace the game files: asks first when the configuration is not vanilla, the
        grid has pending edits or stat edits are at risk (OK / Save Configuration / Cancel). ``stats_lost``: every
        stat edit goes (``stats_reason`` says why). ``sounds_lost``: the run resets the replaced sound effects and
        set volumes."""
        self.grid_tab.config_guard(then, title, action, stats_lost, stats_reason, sounds_lost)

    def _on_close_request(self, *_):
        """The window's close button: while a command runs ask first (closing stops it), then with pending grid
        edits, then with changes in the Stat Editor tab that are not staged."""
        def close():
            def stop():
                self.stop_command()                  # only once every question is answered with OK
                dpg.stop_dearpygui()
            self.grid_tab.confirm_discard(lambda: self.stat_tab.confirm_close(stop),
                                          'Close and discard the pending edits?',
                                          'There are edits that "Patch Game" has not written yet.')
        if not self.busy or self.skip_confirmations():
            close()
            return
        if dpg.does_item_exist(_CLOSE_DIALOG):
            return                                   # already asking

        def proceed():
            dpg.delete_item(_CLOSE_DIALOG)
            close()
        steps = len(self.pending) + 1
        lines = ['A command is still running:',
                 '  ' + ' '.join(self.current or ()),
                 *([f'  ({steps - 1} more step{"s" if steps != 2 else ""} queued after it)'] if steps > 1 else []),
                 'Closing stops it now. Files it is writing (2_Output_Assets, 3_Output_Dat) may be left',
                 'incomplete; run it again afterwards.']
        vw = dpg.get_viewport_client_width()
        with dpg.window(tag=_CLOSE_DIALOG, label='Close while a command is running?', modal=True, no_collapse=True,
                        no_saved_settings=True, autosize=True, pos=(max(0, (vw - 560) // 2), 120),
                        on_close=lambda *_: dpg.delete_item(_CLOSE_DIALOG)):
            for i, line in enumerate(lines):
                dpg.add_text(line, color=_PROMPT_COLOR if i == 1 else _LOG_COLOR)
            dpg.add_spacer(height=6)
            with dpg.group(horizontal=True):
                ok = dpg.add_button(label='OK', width=110, height=30, callback=proceed)
                dpg.bind_item_theme(ok, 'primary_theme')
                dpg.add_button(label='Cancel', width=110, height=30,
                               callback=lambda: dpg.delete_item(_CLOSE_DIALOG))

    def _on_tab(self, _sender, tab):
        self.grid_tab.forget_copy()
        if (dpg.get_item_alias(tab) in ('grid_tab', 'options_tab', 'gameplay_tab', 'chemistry_tab', 'stat_tab',
                                        'sounds_tab')
                and self.grid_tab.loader.status != gui_grid.StateLoader.RUNNING):
            self.grid_tab.request_read(if_changed=True)    # only when the game files differ from the last read
        if dpg.get_item_alias(tab) == 'options_tab':
            self.grid_tab.show_start_dolphin()         # the Dolphin folder may have been set in another tab
        if dpg.get_item_alias(tab) in ('full_tab', 'export_tab'):
            self.unpack_panel.refresh()                # the game files may have been copied in by hand
        if dpg.get_item_alias(tab) == 'maintenance_tab':
            self.maintenance_tab.refresh_compat()
            self.maintenance_tab.refresh_paths()       # an unpack or the export tabs may have changed them
        if dpg.get_item_alias(tab) == 'sounds_tab':
            self.sounds_tab.on_open()
        if dpg.get_item_alias(tab) == 'effects_tab':
            self.effects_tab.on_open()
        if dpg.get_item_alias(tab) == 'music_tab':
            self.music_tab.on_open()
        if dpg.get_item_alias(tab) == 'gameplay_tab':
            self.gameplay_tab.refresh()
        if dpg.get_item_alias(tab) == 'chemistry_tab':
            self.chemistry_tab.refresh()
        if dpg.get_item_alias(tab) == 'stat_tab':
            self.stat_tab.refresh()
        if dpg.get_item_alias(tab) == 'custom_cpu_tab':
            self.custom_cpu_tab.refresh()
        if dpg.get_item_alias(tab) == 'team_picker_tab':
            self.team_picker_tab.on_open()

    def _on_send(self, *_):
        text = dpg.get_value('stdin_field')
        dpg.set_value('stdin_field', '')
        self.send_input(text)

    def _setup_fonts(self):
        """Register the UI font (Segoe UI on Windows, else bundled Open Sans);
        without a file the built-in ProggyClean stays the default. Must run
        inside a font registry before setup_dearpygui(); a failed registration
        moves on to the next font (Segoe UI -> Open Sans -> ProggyClean)
        instead of killing the window."""
        paths = _existing_font_paths()
        if not paths:
            slogger.info('No UI font found; using the built-in ProggyClean font',
                         source='gui')
            return
        for path in paths:
            try:
                with dpg.font_registry():
                    dpg.add_font(path, _font_size_for(path), tag=_FONT_TAG)
                if dpg.does_item_exist(_FONT_TAG):
                    dpg.bind_font(_FONT_TAG)
                    name = os.path.basename(path)
                    slogger.info(f'UI font registered: {name} at {_font_size_for(path)}pt',
                                 source='gui')
                    return
            except Exception:
                pass
            slogger.warning(f'Could not register UI font {path}', source='gui')
        slogger.warning('No UI font could be registered; '
                        'falling back to the built-in ProggyClean font',
                        source='gui')

    def build(self):
        dpg.create_context()
        self._build_themes()
        self._setup_fonts()
        with dpg.window(tag='main_window'):
            with dpg.tab_bar(tag='main_tab_bar', callback=self._on_tab):
                self._build_full_tab()
                self._build_export_tab()
                self._build_roster_tab()
                self.grid_tab.build()
                dpg.configure_item('roster_deploy', source='grid_deploy')   # one setting with the grid's checkbox
                self.chemistry_tab.build()
                self.stat_tab.build()
                self.gameplay_tab.build()
                self.custom_cpu_tab.build()
                self.team_picker_tab.build()
                self.sounds_tab.build()
                self.effects_tab.build()
                self.music_tab.build()
                self.maintenance_tab.build()
                self.grid_tab.build_options()
            self.unpack_panel.build_dialogs()
            dpg.add_separator()
            # hidden by default; a command that waits for an answer asks in a popup instead (_open_prompt)
            dpg.add_checkbox(label='Show console', tag='show_console', default_value=False,
                             callback=lambda _sender, value: self.show_console(value))
            with dpg.group(tag='console_area', show=False):
                with dpg.child_window(tag='log_window', height=-34, border=True):
                    # read-only text field instead of text items: lines can be selected and copied with Ctrl+C
                    dpg.add_input_text(tag='log_text', multiline=True, readonly=True, width=-1, height=24)
                    dpg.bind_item_theme('log_text', 'log_theme')
                with dpg.group(horizontal=True):
                    dpg.add_input_text(tag='stdin_field', width=-250, hint='Answer to a prompt (y/n, value, ...)',
                                       on_enter=True, callback=self._on_send)
                    dpg.add_button(label='Send', callback=self._on_send)
                    dpg.add_button(label='y', width=24, callback=lambda: self.send_input('y'))
                    dpg.add_button(label='n', width=24, callback=lambda: self.send_input('n'))
                    dpg.add_button(label='Stop', tag='stop_button', enabled=False, callback=self.stop_command)
                    dpg.add_button(label='Clear', callback=self.clear_console)
        # the close button asks first while a command runs or grid edits are pending
        icon = _app_icon_path() or ''
        dpg.create_viewport(title=_VIEWPORT_TITLE, width=_VIEWPORT_SIZE[0], height=_VIEWPORT_SIZE[1],
                            disable_close=True, small_icon=icon, large_icon=icon)
        dpg.set_exit_callback(self._on_close_request)
        dpg.set_primary_window('main_window', True)
        dpg.set_viewport_resize_callback(lambda *_: self.grid_tab.on_viewport_resize())
        dpg.setup_dearpygui()
        dpg.show_viewport()
        # files dropped from Explorer: handed to the GUI thread, which finds the field they landed on
        file_drop.install(native_dialog.find_owner_window(_VIEWPORT_TITLE),
                          lambda paths, point: self.output_queue.put(('call', self._on_files_dropped, paths, point)))
        self.grid_tab.request_read()
        self.unpack_panel.refresh()

    def _on_files_dropped(self, paths, point):
        """Files dropped from Explorer: the open tab decides (the character grid's open slot, the Maintenance tab's
        Dolphin texture field)."""
        if self.grid_tab.on_files_dropped(paths, point):
            return
        open_tab = dpg.get_value('main_tab_bar')
        on_export = open_tab in ('full_tab', 'export_tab') or open_tab in (dpg.get_alias_id('full_tab'),
                                                                          dpg.get_alias_id('export_tab'))
        if on_export and self.unpack_panel.on_files_dropped(paths):     # a game image while the panel shows
            return
        self.maintenance_tab.on_files_dropped(paths, point)

    def run(self):
        self.build()
        try:
            while dpg.is_dearpygui_running():
                self._drain_queue()
                self._guarded('The console update failed', self._flush_log)
                self._guarded('A popup failed to open', self._show_prompt_request)
                self._guarded('The stat editor failed', self.stat_tab.tick)
                self._guarded('The gameplay tab failed', self.gameplay_tab.tick)
                self._guarded('The chemistry tab failed', self.chemistry_tab.tick)
                self._guarded('The custom CPU tab failed', self.custom_cpu_tab.tick)
                self._guarded('The team picker tab failed', self.team_picker_tab.tick)
                self._guarded('A notification failed', self.toast.tick)
                dpg.render_dearpygui_frame()
        finally:
            self.stop_command()                    # never leave a patch running unattended
            self._guarded('Stopping the grid reader failed', self.grid_tab.stop_reader)
            self._guarded('Stopping the team picker failed', self.team_picker_tab.stop)
            dpg.destroy_context()


def run_gui(command_prefix, root_dir):
    """Open the window and block until it is closed."""
    SluggiesGui(command_prefix, root_dir).run()
