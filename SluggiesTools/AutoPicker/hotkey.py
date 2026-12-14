"""The auto team picker's hotkey: a keyboard key with optional Ctrl / Shift / Alt, caught by the tool.

The game cannot see modifier keys, so the tool watches the keyboard: ``Watcher`` polls the key state
(``GetAsyncKeyState``) on a thread and calls back once per press, only while Dolphin owns the foreground window.
Polling needs no registration and no message loop, takes the key away from nobody, and works whatever way
Dolphin shows its window. Windows only; elsewhere ``Watcher.start`` reports that it cannot run.

Text form: ``Ctrl+Shift+P`` (``parse`` / ``Hotkey.text``): modifiers in any order, then one key of ``KEYS``.
"""

import re
import sys
import threading
import time
from dataclasses import dataclass

MODIFIERS = ('Ctrl', 'Shift', 'Alt')                         # the order of the text form
VK_MODIFIER = {'Ctrl': 0x11, 'Shift': 0x10, 'Alt': 0x12}

KEYS = {**{chr(c): c for c in range(ord('A'), ord('Z') + 1)},
        **{str(d): 0x30 + d for d in range(10)},
        **{f'F{n}': 0x6F + n for n in range(1, 25)},
        **{f'Num{d}': 0x60 + d for d in range(10)},
        'Space': 0x20, 'Tab': 0x09, 'Enter': 0x0D, 'Esc': 0x1B, 'Backspace': 0x08,
        'Insert': 0x2D, 'Delete': 0x2E, 'Home': 0x24, 'End': 0x23, 'PageUp': 0x21, 'PageDown': 0x22,
        'Left': 0x25, 'Up': 0x26, 'Right': 0x27, 'Down': 0x28, 'Pause': 0x13, 'ScrollLock': 0x91,
        'Num*': 0x6A, 'Num+': 0x6B, 'Num-': 0x6D, 'Num.': 0x6E, 'Num/': 0x6F,
        ',': 0xBC, '.': 0xBE, '-': 0xBD, '=': 0xBB, ';': 0xBA, '/': 0xBF, '`': 0xC0, '[': 0xDB, '\\': 0xDC,
        ']': 0xDD, "'": 0xDE}
_BY_FOLD = {name.casefold(): name for name in KEYS}
_ALIASES = {'control': 'Ctrl', 'strg': 'Ctrl', 'ctl': 'Ctrl', 'escape': 'Esc', 'return': 'Enter', 'del': 'Delete',
            'ins': 'Insert', 'pgup': 'PageUp', 'pgdn': 'PageDown', 'spacebar': 'Space'}
POLL = 0.01


class HotkeyError(ValueError):
    pass


@dataclass(frozen=True)
class Hotkey:
    key: str                                 # a name of KEYS
    modifiers: frozenset = frozenset()       # of MODIFIERS

    @property
    def text(self) -> str:
        return '+'.join([m for m in MODIFIERS if m in self.modifiers] + [self.key])

    @property
    def vk(self) -> int:
        return KEYS[self.key]

    def down(self, pressed) -> bool:
        """The combination is held, with no other modifier: ``pressed(vk)`` tells whether a key is down."""
        return pressed(self.vk) and all(pressed(VK_MODIFIER[m]) == (m in self.modifiers) for m in MODIFIERS)


def parse(text: str) -> Hotkey:
    """``'ctrl + shift + p'`` -> Hotkey. A key that is itself ``+`` is not offered (``Num+`` is)."""
    parts = [p.strip() for p in re.sub(r'(?i)num\+', 'Num\0', text).split('+')]
    parts = [p.replace('\0', '+') for p in parts]
    if not parts or not all(parts):
        raise HotkeyError(f'"{text}" is not a hotkey (for example Ctrl+Shift+P)')
    modifiers = set()
    for part in parts[:-1]:
        name = _ALIASES.get(part.casefold(), part).capitalize()
        if name not in MODIFIERS:
            raise HotkeyError(f'"{part}" is not a modifier ({", ".join(MODIFIERS)})')
        modifiers.add(name)
    last = _ALIASES.get(parts[-1].casefold(), parts[-1])
    key = _BY_FOLD.get(last.casefold())
    if key is None:
        if last.capitalize() in MODIFIERS:
            raise HotkeyError(f'"{text}" needs a key besides its modifiers')
        raise HotkeyError(f'"{parts[-1]}" is not a key the hotkey can use')
    return Hotkey(key, frozenset(modifiers))


def held_modifiers(pressed) -> frozenset:
    return frozenset(m for m in MODIFIERS if pressed(VK_MODIFIER[m]))


def captured(pressed, skip=()):
    """The combination being pressed right now, for a field that records a hotkey: the first key of ``KEYS`` that
    is down (not one of ``skip``) with the modifiers held; None while only modifiers, or nothing, are down."""
    for name, vk in KEYS.items():
        if name not in skip and pressed(vk):
            return Hotkey(name, held_modifiers(pressed))
    return None


class Edge:
    """Turns the held combination into single presses: ``step`` is True on the poll the combination goes down
    (a combination already held when watching starts or the window comes to the front does not count)."""

    def __init__(self):
        self.was_down = True

    def step(self, hotkey: Hotkey, pressed, active: bool) -> bool:
        down = hotkey.down(pressed)
        fire = active and down and not self.was_down
        self.was_down = down or not active
        return fire


def _windows():
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    def pressed(vk: int) -> bool:
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def foreground_pid() -> int:
        pid = wintypes.DWORD(0)
        window = user32.GetForegroundWindow()
        if window:
            user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        return pid.value
    return pressed, foreground_pid


def system_keys():
    """``(pressed(vk), foreground_pid())`` of this system, or ``(None, None)`` where the hotkey cannot work."""
    return _windows() if sys.platform == 'win32' else (None, None)


class Watcher:
    """Calls ``on_press()`` (on the watcher's thread) each time the hotkey is pressed while the process
    ``target_pid()`` owns the foreground window. ``hotkey`` may be replaced at any time."""

    def __init__(self, hotkey: Hotkey, on_press, target_pid):
        self.hotkey, self.on_press, self.target_pid = hotkey, on_press, target_pid
        self._stop = threading.Event()
        self._thread = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        if sys.platform != 'win32':
            raise HotkeyError('the hotkey needs Windows')
        pressed, foreground_pid = _windows()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(pressed, foreground_pid), daemon=True,
                                        name='team-picker-hotkey')
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _run(self, pressed, foreground_pid) -> None:
        edge, tick, target = Edge(), 0, 0
        while not self._stop.is_set():
            if tick % 50 == 0:               # the process is looked up twice a second, the keys every poll
                target = self.target_pid()
            tick += 1
            active = bool(target) and foreground_pid() == target
            if edge.step(self.hotkey, pressed, active):
                self.on_press()
            time.sleep(POLL)
