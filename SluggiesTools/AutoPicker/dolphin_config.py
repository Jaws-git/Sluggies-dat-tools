"""What the auto team picker reads from Dolphin's user folder (``Config/``, ``GameSettings/``). Reads only.

- ``user_dir``: the user folder of the Dolphin in the Maintenance tab's Paths (``unpack_game.dolphin_user_dirs``).
- ``gecko_codes``: the Gecko codes enabled for the game. The picker's game has DOL hammerspace, where Gecko codes
  written for the stock game miss their addresses or replace our hooks, so any enabled code is worth a warning.
- ``hotkey_clashes``: what else a picker hotkey does: one of Dolphin's own hotkeys (``Config/Hotkeys.ini``, or
  Dolphin's defaults while that file does not exist), or a key of a controller mapping (``WiimoteNew.ini``).
- ``memory_override``: Dolphin's emulated memory size override.

Dolphin's key expressions name keys in backticks or bare (``K``, `` `1` ``, ``RETURN``), combine them with
``&`` / ``|`` / ``+`` and may wrap a combination in ``@(...)``; only the key names are read here.
"""

import configparser
import os
import re

try:
    from .. import unpack_game
    from . import hotkey as H
except ImportError:
    import unpack_game
    from AutoPicker import hotkey as H

GAME_ID = 'RMBE01'

# Dolphin (DInput / generic) key name, lower case -> our key or modifier name
_NAMES = {**{name.casefold(): name for name in H.KEYS},
          'return': 'Enter', 'escape': 'Esc', 'back': 'Backspace', 'prior': 'PageUp', 'next': 'PageDown',
          'pgup': 'PageUp', 'pgdn': 'PageDown', 'scroll': 'ScrollLock',
          **{f'numpad{d}': f'Num{d}' for d in range(10)},
          'multiply': 'Num*', 'add': 'Num+', 'subtract': 'Num-', 'decimal': 'Num.', 'divide': 'Num/',
          'comma': ',', 'period': '.', 'minus': '-', 'equals': '=', 'semicolon': ';', 'slash': '/', 'grave': '`',
          'lbracket': '[', 'backslash': '\\', 'rbracket': ']', 'apostrophe': "'",
          'ctrl': 'Ctrl', 'lcontrol': 'Ctrl', 'rcontrol': 'Ctrl', 'shift': 'Shift', 'lshift': 'Shift',
          'rshift': 'Shift', 'alt': 'Alt', 'lmenu': 'Alt', 'rmenu': 'Alt'}

# Dolphin's hotkeys while Config/Hotkeys.ini does not exist (its built-in defaults on Windows)
DEFAULT_HOTKEYS = {
    'Open': 'Ctrl+O', 'Toggle Pause': 'F10', 'Stop': 'Esc', 'Toggle Fullscreen': 'Alt+Enter',
    'Take Screenshot': 'F9', 'Disable Emulation Speed Limit': 'Tab',
    **{f'Load State Slot {n}': f'F{n}' for n in range(1, 9)},
    **{f'Save State Slot {n}': f'Shift+F{n}' for n in range(1, 9)},
    'Undo Load State': 'F12', 'Undo Save State': 'Shift+F12',
    **{f'Connect Wii Remote {n}': f'Alt+F{n + 4}' for n in range(1, 5)},
}


def user_dir(dolphin_dir: str) -> str:
    """Dolphin's user folder: the first candidate that holds ``Config/Dolphin.ini``; '' when none does."""
    for candidate in unpack_game.dolphin_user_dirs(dolphin_dir):
        if os.path.isfile(os.path.join(candidate, 'Config', 'Dolphin.ini')):
            return candidate
    return ''


def _ini(path: str):
    parser = configparser.ConfigParser(interpolation=None, strict=False, delimiters=('=',), comment_prefixes=('#',))
    parser.optionxform = str
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            parser.read_file(f)
    except (OSError, configparser.Error):
        return None
    return parser


def gecko_codes(user: str, game_id: str = GAME_ID) -> list[str]:
    """The names of the Gecko codes enabled for the game (``GameSettings/<id>.ini``, ``[Gecko_Enabled]``). The
    file is not an ini a parser takes (code lines), so the section is read by hand."""
    names, inside = [], False
    try:
        with open(os.path.join(user, 'GameSettings', game_id + '.ini'), encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if line.startswith('['):
                    inside = line == '[Gecko_Enabled]'
                elif inside and line.startswith('$'):
                    names.append(line[1:].strip())
    except OSError:
        return []
    return names


def cheats_enabled(user: str) -> bool:
    """Dolphin's "Enable Cheats" (without it the enabled Gecko codes do nothing)."""
    parser = _ini(os.path.join(user, 'Config', 'Dolphin.ini'))
    return parser is not None and parser.get('Core', 'EnableCheats', fallback='False').strip().lower() == 'true'


def memory_override(user: str):
    """``(MEM1 bytes, MEM2 bytes)`` of the emulated memory size override, or None while it is off."""
    parser = _ini(os.path.join(user, 'Config', 'Dolphin.ini'))
    if parser is None or parser.get('Core', 'RAMOverrideEnable', fallback='False').strip().lower() != 'true':
        return None
    try:
        return (int(parser.get('Core', 'MEM1Size', fallback='0x01800000'), 0),
                int(parser.get('Core', 'MEM2Size', fallback='0x04000000'), 0))
    except ValueError:
        return None


def keys_of(expression: str) -> set:
    """Our names of the keys and modifiers a Dolphin key expression mentions (unknown names are dropped)."""
    found = re.findall(r'`([^`]*)`', expression)
    found += re.findall(r'[A-Za-z0-9_]+', re.sub(r'`[^`]*`', ' ', expression))
    return {_NAMES[name.casefold()] for name in found if name.casefold() in _NAMES}


def _same(expression: str, hotkey: H.Hotkey) -> bool:
    return keys_of(expression) == {hotkey.key, *hotkey.modifiers}


def hotkey_clashes(user: str, hotkey: H.Hotkey) -> list[str]:
    """What else ``hotkey`` does in this Dolphin, in words; empty when nothing was found."""
    out = []
    path = os.path.join(user, 'Config', 'Hotkeys.ini')
    if os.path.isfile(path):
        parser = _ini(path)
        entries = dict(parser.items('Hotkeys')) if parser is not None and parser.has_section('Hotkeys') else {}
        entries.pop('Device', None)
    else:
        entries = DEFAULT_HOTKEYS
    for name, expression in entries.items():
        if _same(expression, hotkey):
            out.append(f'Dolphin hotkey "{name.split("/")[-1]}"')
    parser = _ini(os.path.join(user, 'Config', 'WiimoteNew.ini'))
    for section in (parser.sections() if parser is not None else []):
        if 'keyboard' not in parser.get(section, 'Device', fallback='').lower():
            continue
        # a controller key reacts whatever modifiers are held, so the hotkey's key alone is enough
        used = sorted(name for name, expression in parser.items(section)
                      if name != 'Device' and hotkey.key in keys_of(expression))
        if used:
            out.append(f'{section} mapping ({", ".join(used)})')
    return out
