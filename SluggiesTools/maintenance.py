"""Maintenance checks: problems in the working folders that make the tools act on the wrong file, records of the
output ``main.dol`` that point at bytes ``dt_na.dat`` does not hold (``broken_routes``), models of the output game
that are too big for the memory the game gives them (``game_memory``), and voice banks of the output sound archive
grown past what is known to work (``Roster/char_voices``).

No Dear PyGui here; the GUI's Maintenance tab (``gui_maintenance``) runs :func:`scan` on a worker thread and
lists what it returns. Each check is a function ``(root_dir) -> list[Problem]`` in :data:`CHECKS`.

Duplicate models: a ``.sluggie`` is one model of the game, named by ``ChunkNumber`` (model directory),
``FileIndex`` and ``ModelOffset`` (archive containers hold several models under one directory file). Two
``.sluggie`` files with the same name and the same three (a copied model folder) leave the patcher guessing: a
bare file name finds several files. Files with the same three but different names are variants (the Blender
export saves a model under a new name, "x - Copy.sluggie" too): the patcher tells them apart by name, and the
folder lookups prefer the exported file, so they are not reported. The export itself writes some blocks twice,
once per directory that shares them (map objects, "Various A/B"): those files share a name and offset but not the
directory, so they are not reported. Slot exports (``Roster/slot_export.py``, "Custom <name> NN" folders) carry the
identity of the model they started from on purpose, with a name of their own and their own donor block: they are
not reported either.
"""

import os
import re
from collections import defaultdict
from dataclasses import dataclass

from binfmt import load_sluggie, read_sluggie_head

MODELS_FOLDER = '2_Output_Assets'

# The export writes these three keys first; reading the head of the file avoids parsing every model in full.
_IDENTITY = re.compile(r'"ChunkNumber"\s*:\s*(-?\d+)\s*,\s*"FileIndex"\s*:\s*(-?\d+)\s*,'
                       r'\s*"ModelOffset"\s*:\s*"([^"]*)"')
_HEAD_BYTES = 4096
# Slot exports write this key right after ModelLength (Roster/slot_export.py META_KEY).
_SLOT_EXPORT = re.compile(r'"ModelLength"\s*:\s*\d+\s*,\s*"SlotExport"\s*:')


@dataclass(frozen=True)
class Problem:
    check: str               # the check's title, e.g. "Duplicate models"
    summary: str             # one line: what is wrong
    paths: tuple             # the files involved, absolute
    advice: str              # what to do about it


def model_identity(path):
    """``(ChunkNumber, FileIndex, ModelOffset)`` of a ``.sluggie``, or None when the file cannot be read or lacks
    them."""
    try:
        match = _IDENTITY.search(read_sluggie_head(path, _HEAD_BYTES))
        if match:
            return int(match.group(1)), int(match.group(2)), match.group(3).lower()
        model = load_sluggie(path)['SluggiesModel']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    chunk, index, offset = model.get('ChunkNumber'), model.get('FileIndex'), model.get('ModelOffset')
    if isinstance(chunk, int) and isinstance(index, int) and isinstance(offset, str):
        return chunk, index, offset.lower()
    return None


def is_slot_export(path):
    """Whether a ``.sluggie`` is a slot export (read from the file head)."""
    try:
        return _SLOT_EXPORT.search(read_sluggie_head(path, _HEAD_BYTES)) is not None
    except (OSError, ValueError):
        return False


def _sluggies(models_dir):
    return sorted(os.path.join(root, f) for root, _dirs, files in os.walk(models_dir)
                  for f in files if f.lower().endswith('.sluggie'))


def duplicate_models(root_dir):
    """One problem per model with more than one ``.sluggie`` of the same name (same name and
    :func:`model_identity`), plus one per name shared with a ``.sluggie`` whose model cannot be read."""
    models_dir = os.path.join(root_dir, MODELS_FOLDER)
    by_model, by_name, unreadable = defaultdict(list), defaultdict(list), []
    for path in _sluggies(models_dir):
        if is_slot_export(path):
            continue
        name = os.path.basename(path)
        by_name[name].append(path)
        identity = model_identity(path)
        if identity is None:
            unreadable.append(path)
        else:
            by_model[(name, identity)].append(path)

    advice = (f'Keep one file: delete the others or move them out of {MODELS_FOLDER} '
              '(a backup folder outside it keeps them safe).')
    problems = []
    for (name, (chunk, index, offset)), paths in sorted(by_model.items()):
        if len(paths) > 1:
            problems.append(Problem(
                'Duplicate models',
                f"{len(paths)} files are named '{name}' (directory {chunk}, file {index}, offset {offset}); "
                'the command line patcher cannot tell them apart by name.',
                tuple(paths), advice))
    for name in sorted({os.path.basename(path) for path in unreadable}):
        paths = by_name[name]
        if len(paths) > 1:
            problems.append(Problem(
                'Duplicate models',
                f"'{name}' exists {len(paths)} times and at least one copy cannot be read.",
                tuple(paths), advice))
    return problems


OUTPUT_FOLDER = '3_Output_Dat'


def _output_game(root_dir):
    """The output ``main.dol`` read for the memory checks, or None when there is none yet."""
    try:                             # here, so the duplicate check works without the game modules
        from SluggiesTools import game_memory
    except ImportError:
        import game_memory
    path = os.path.join(root_dir, OUTPUT_FOLDER, 'main.dol')
    return (game_memory, game_memory.load(path), path) if os.path.isfile(path) else None


def _model_paths(root_dir, names, directory, fallback):
    folder = names.get(directory)
    path = os.path.join(root_dir, MODELS_FOLDER, folder) if folder else None
    return (path,) if path and os.path.isdir(path) else (fallback,)


def player_memory(root_dir):
    """One problem per character whose High + Low + bat/glove don't fit the player memory of the output game."""
    game = _output_game(root_dir)
    if game is None:
        return []
    gm, image, dol_path = game
    heap, names = gm.player_heap(image), gm.folder_names(root_dir)
    problems = []
    for directory, c in sorted(gm.characters(image).items()):
        text = gm.problem_text(c, heap, gm.describe(directory, names))
        if text:
            advice = ('Make its textures smaller (or fewer), or raise the player memory on the Options tab.'
                      if heap.big_size is None else
                      'Play it only in Dolphin with the 128 MB MEM2 override, or make its textures smaller.')
            problems.append(Problem('Player memory', text, _model_paths(root_dir, names, directory, dol_path),
                                    advice))
    return problems


def stadium_memory(root_dir):
    """One problem per stadium file bigger than the largest stock stadium model (untested territory)."""
    game = _output_game(root_dir)
    if game is None:
        return []
    gm, image, dol_path = game
    names = gm.folder_names(root_dir)
    problems = []
    for directory, files in sorted(gm.stadiums(image).items()):
        for index, length in sorted(files.items()):
            if length > gm.STADIUM_TESTED_MAX:
                problems.append(Problem(
                    'Stadium memory',
                    f'{gm.describe(directory, names)} file {index} is {length:,} bytes, '
                    f'{length - gm.STADIUM_TESTED_MAX:,} more than the largest stock stadium model '
                    f'(Wario City, {gm.STADIUM_TESTED_MAX:,}).',
                    _model_paths(root_dir, names, directory, dol_path),
                    'A stadium has no fixed size limit: the extra bytes come out of the game memory every match '
                    'shares (about 4 MB free at the first pitch in Wario City). Sizes past the stock maximum are '
                    'untested; test a full match with several runs scored.'))
    return problems


def sound_memory(root_dir):
    """One problem per voice family file of the output sound archive whose wave data is bigger than the largest
    family file known to work (``char_voices.FAMILY_FILE_TESTED_MAX``): a family file loads whole whenever its
    species plays, so copied character voices grow the match's sound memory."""
    try:
        from SluggiesTools.Dol import dolfile
        from SluggiesTools.Roster import char_voices
        from SluggiesTools.Sound import brsar
    except ImportError:
        from Dol import dolfile
        from Roster import char_voices
        from Sound import brsar
    dol_path = os.path.join(root_dir, OUTPUT_FOLDER, 'main.dol')
    vanilla_path, archive_path = brsar.archive_paths(root_dir)
    if not (os.path.isfile(dol_path) and os.path.isfile(archive_path)):
        return []
    with open(dol_path, 'rb') as handle:
        image = dolfile.DolImage(handle.read())
    archive = brsar.Brsar.from_file(archive_path)
    vanilla = brsar.Brsar.from_file(vanilla_path) if os.path.isfile(vanilla_path) else None
    problems = []
    limit = char_voices.FAMILY_FILE_TESTED_MAX
    seen = set()
    for species, (fid, size) in sorted(char_voices.family_files(image, archive).items()):
        if fid in seen or size <= limit:
            continue
        seen.add(fid)
        was = ''
        if vanilla is not None and fid < len(vanilla.files()):
            parts = vanilla.file_bytes(fid)
            if parts is not None:
                was = f' (vanilla {len(parts[1]):,})'
        problems.append(Problem(
            'Sound memory',
            f'Voice bank file {fid} (species 0x{species:02X}) holds {size:,} bytes of wave data{was}, '
            f'{size - limit:,} more than the largest voice bank known to work ({limit:,}).',
            (archive_path,),
            'Every character voice copied into this bank loads with it whenever that species plays. Give some of '
            "its characters their square's voice back, or spread the voices over other species; test a full "
            'match with that species on both teams.'))
    return problems


INPUT_FOLDER = '1_Input'
_HEAD_PROBE = 64                     # a real block has non-zero bytes in its first 64 (the header's offsets)
_READ_CHUNK = 1 << 20


def _all_zero(handle, offset, length):
    """Whether ``length`` bytes at ``offset`` are all zero; reads past the first non-zero byte only when needed."""
    handle.seek(offset)
    end, pos = offset + length, offset
    size = _HEAD_PROBE
    while pos < end:
        data = handle.read(min(size, end - pos))
        if not data:
            return True                  # past the end of the file: nothing there either
        if any(data):
            return False
        pos += len(data)
        size = _READ_CHUNK
    return True


def _record_slots(dh, image):
    """``{(directory, file index, language): (offset, length)}`` for every non-empty record slot of ``image``."""
    slots = {}
    for chunk, index, _address, words in dh.iter_records(image):
        for lang in dh.LANGS:
            offset, length, _alloc = dh.slot(list(words), lang)
            if length:
                slots[(chunk, index, lang)] = (offset, length)
    return slots


def broken_routes(root_dir):
    """One problem per output file (directory and file index) whose ``main.dol`` record points at bytes of
    ``dt_na.dat`` that are not there: past the end of the file, or a block of zeros where the input game has data
    for that record.

    This happens when ``main.dol`` and ``dt_na.dat`` come from different moments (one of them restored from a
    backup, or copied on its own): the record still names a patched block the DAT never received or lost. The game
    then loads zeros and crashes as soon as it needs the file (a character at character select). The stock game
    has small all-zero files of its own (32 bytes); a zero block only counts when the input game's block for the
    same record holds data, or, for a record the input game lacks (own model directories), when it is longer than
    every all-zero file of the input game."""
    try:
        from SluggiesTools import game_memory
        from SluggiesTools.Roster import dat_hammerspace as dh
    except ImportError:
        import game_memory
        from Roster import dat_hammerspace as dh
    dol_path = os.path.join(root_dir, OUTPUT_FOLDER, 'main.dol')
    dat_path = os.path.join(root_dir, OUTPUT_FOLDER, 'dt_na.dat')
    if not (os.path.isfile(dol_path) and os.path.isfile(dat_path)):
        return []
    out_slots = _record_slots(dh, game_memory.load(dol_path))
    dat_size = os.path.getsize(dat_path)

    in_dol = os.path.join(root_dir, INPUT_FOLDER, 'main.dol')
    in_dat = os.path.join(root_dir, INPUT_FOLDER, 'dt_na.dat')
    in_slots, in_handle = {}, None
    if os.path.isfile(in_dol) and os.path.isfile(in_dat):
        in_slots = _record_slots(dh, game_memory.load(in_dol))
        in_handle = open(in_dat, 'rb')
    try:
        stock_zero_max, in_zero = 32, {}
        if in_handle is not None:
            for key, (offset, length) in in_slots.items():
                if (offset, length) not in in_zero:
                    in_zero[(offset, length)] = _all_zero(in_handle, offset, length)
            stock_zero_max = max((n for (_o, n), zero in in_zero.items() if zero), default=stock_zero_max)

        found = defaultdict(lambda: [None, None, []])      # (chunk, index) -> [offset, length, languages]
        verdicts = {}
        with open(dat_path, 'rb') as handle:
            for (chunk, index, lang), (offset, length) in sorted(out_slots.items()):
                where = (offset, length)
                if where not in verdicts:
                    if offset + length > dat_size:
                        verdicts[where] = 'past'
                    elif not _all_zero(handle, offset, length):
                        verdicts[where] = None
                    else:
                        verdicts[where] = 'zero'
                verdict = verdicts[where]
                if verdict == 'zero':
                    stock = in_slots.get((chunk, index, lang))
                    if stock is not None:
                        if in_zero.get(stock, True):
                            continue                 # the input game's file is empty too
                    elif length <= stock_zero_max:
                        continue
                if verdict:
                    entry = found[(chunk, index)]
                    entry[0], entry[1] = offset, length
                    entry[2].append((lang, verdict))
    finally:
        if in_handle is not None:
            in_handle.close()

    names = game_memory.folder_names(root_dir)
    problems = []
    for (chunk, index), (offset, length, langs) in sorted(found.items()):
        past = any(verdict == 'past' for _lang, verdict in langs)
        where = (f'past the end of dt_na.dat ({dat_size:,} bytes)' if past
                 else 'a block of zeros (no file data there)')
        problems.append(Problem(
            'Broken routes',
            f'{game_memory.describe(chunk, names)} file {index}: main.dol points at {length:,} bytes at '
            f'0x{offset:X}, {where}. The game crashes when it loads this file.',
            _model_paths(root_dir, names, chunk, dat_path),
            'main.dol and dt_na.dat in 3_Output_Dat do not belong together (one was restored or copied on its '
            'own). Patch this file into its slot again, or unpatch it, then copy the game files to Dolphin.'))
    return problems


def gecko_status(root_dir):
    """Whether the output ``main.dol`` still works with Gecko codes made for the stock game
    (``gecko_compat.Status``), None when there is none yet. Shown by the scan, not a problem: many players use
    no Gecko codes, and the roster and game options need the DOL hammerspace."""
    try:
        from SluggiesTools import gecko_compat
    except ImportError:
        import gecko_compat
    return gecko_compat.status_of_file(os.path.join(root_dir, OUTPUT_FOLDER, 'main.dol'))


CHECKS = (
    ('Duplicate models', duplicate_models),
    ('Broken routes', broken_routes),
    ('Player memory', player_memory),
    ('Stadium memory', stadium_memory),
    ('Sound memory', sound_memory),
)


def scan(root_dir):
    """Run every check; returns ``(problems, errors)``, ``errors`` being ``(check title, message)`` for a check
    that failed instead of finishing."""
    problems, errors = [], []
    for title, check in CHECKS:
        try:
            problems.extend(check(root_dir))
        except Exception as exc:             # a broken check must not hide the others' results
            errors.append((title, f'{type(exc).__name__}: {exc}'))
    return problems, errors
