"""Reset of the user's sound changes that every roster run applies again: the sound effects of
``_gui/Sound_FX/`` (``Sound/effects``) and the volumes of ``_gui/sound_volumes.json`` (``Sound/volumes``).

A run that starts the game files over drops them, so a new batch does not carry an old one's sounds:

* the export with ``--untangle`` (it replaces ``3_Output_Dat/dt_na.dat`` and ``main.dol`` with 1_Input's): ``reset``
  after a run without errors, which also writes 1_Input's archive to ``3_Output_Dat/sound_NA/MY2.brsar``;
* a roster run that starts fresh (``start.py --roster --config FILE --fresh``, ``Roster/runner --reset-sounds``):
  ``clear_libraries`` after its files are written (the run itself writes the archive, without the libraries).

Replaced music (``3_Output_Dat/sound_NA/stream/``) and the voice packs of ``_gui/Sound_Packs`` are no part of it:
no run applies them by itself.
"""

import os

from Sound import archive_lock, brsar, effects, volumes


def library_counts(root_dir):
    """``(replaced sound effects, set volumes)`` of the libraries; an unreadable library counts as one."""
    try:
        fx = len(effects.load_library(root_dir))
    except effects.EffectError:
        fx = 1
    try:
        vol = len(volumes.load_library(root_dir))
    except volumes.VolumeError:
        vol = 1
    return fx, vol


def clear_libraries(root_dir):
    """Empty both libraries (the effects' ``.rwav`` files included); returns log lines, none when both were
    empty. An unreadable library file is removed as it is."""
    lines = []
    folder = effects.library_dir(root_dir)
    index = os.path.join(folder, effects.LIBRARY_FILE)
    if os.path.isfile(index):
        try:
            entries = effects.load_library(root_dir)
        except effects.EffectError:
            entries = None
        for entry in (entries or {}).values():
            path = effects.entry_path(root_dir, entry)
            if os.path.isfile(path):
                os.remove(path)
        os.remove(index)
        if entries is None:
            lines.append(f'sound effects reset: the unreadable {effects.LIBRARY_DIR}/{effects.LIBRARY_FILE} removed')
        elif entries:
            lines.append(f'sound effects reset: {len(entries)} removed from {effects.LIBRARY_DIR}/ '
                         f'({", ".join(sorted(entries))})')
    path = volumes.library_path(root_dir)
    if os.path.isfile(path):
        try:
            library = volumes.load_library(root_dir)
        except volumes.VolumeError:
            library = None
        os.remove(path)
        if library is None:
            lines.append(f'sound volumes reset: the unreadable {volumes.LIBRARY_FILE} removed')
        elif library:
            lines.append(f'sound volumes reset: {len(library)} removed from {volumes.LIBRARY_FILE} '
                         f'({", ".join(sorted(library))})')
    return lines


def _same_bytes(path, data):
    if os.path.getsize(path) != len(data):
        return False
    with open(path, 'rb') as handle:
        return handle.read() == data


def restore_output(root_dir):
    """Write 1_Input's sound archive to ``3_Output_Dat/sound_NA/MY2.brsar`` unless it is that already; returns
    log lines. Without an input archive nothing is written."""
    input_path, output_path = brsar.archive_paths(root_dir)
    if not os.path.isfile(input_path):
        return []
    with archive_lock.writing():
        with open(input_path, 'rb') as handle:
            stock = handle.read()
        if os.path.isfile(output_path) and _same_bytes(output_path, stock):
            return []
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        temp = archive_lock.temp_path(output_path)
        try:
            with open(temp, 'wb') as handle:
                handle.write(stock)
            os.replace(temp, output_path)
        except OSError:
            if os.path.exists(temp):
                os.remove(temp)
            raise
    return [f'sound archive: 3_Output_Dat/{brsar.ARCHIVE.replace(os.sep, "/")} is the 1_Input archive again']


def reset(root_dir):
    """``clear_libraries`` and ``restore_output``; returns log lines."""
    return clear_libraries(root_dir) + restore_output(root_dir)
