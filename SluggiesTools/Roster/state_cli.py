"""``start.py --roster-state``: read the draft grid from 3_Output_Dat for the GUI's character grid.

Writes ``_gui/roster_state.json`` (``state.read_state``), the
portrait crops it names into ``_gui/icons`` (``state_icons``;
crops already there are kept, so an unchanged bank decodes nothing), and
logs the grid as text, one line per row. Reads only; never writes the game
files.

Every character also gets its ``fingerprint`` (``pack.py``: block and portrait
SHA-1s, name, stats, voice), which roster packs and the GUI's "changed since
load/save" marker compare. ``game_options`` lists the game options that are on
(``GameOptions/game_options.detect``) for the Gameplay tab's CPU vs CPU status, and
the stat edits the game holds (``read_stat_edits``) for the GUI's warnings, every
character's size scale (``read_sizes``) for the grid's Set size..., and the
gameplay settings (``read_gameplay``: as the game holds them and as ``1_Input`` does) for
the Gameplay tab.

``--derive`` (``start.py --roster-derive``) instead writes the derived
config (``derive.py``) to ``_gui/derived/roster.json`` plus its
portraits; ``start.py --roster --state`` that file rebuilds the roster from it.
"""

import struct
import argparse
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS_DIR = os.path.normpath(os.path.join(_HERE, '..'))
for _path in (_TOOLS_DIR, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import slogger  # noqa: E402

try:
    from ..Dol import dolfile
    from ..GameOptions import game_options
    from ..Gameplay import read as gameplay_read
    from ..StatEditor import bridge as stat_bridge, carry, fields
    from ..StatEditor.fields import short
    from . import datfile, derive, pack, state, state_icons
except ImportError:
    from Dol import dolfile
    from GameOptions import game_options
    from Gameplay import read as gameplay_read
    from StatEditor import bridge as stat_bridge, carry, fields
    from StatEditor.fields import short
    import datfile
    import derive
    import pack
    import state
    import state_icons

SOURCE = 'roster.state'
ROOT = os.path.normpath(os.path.join(_TOOLS_DIR, '..'))
OUTPUT_DIR = os.path.join(ROOT, '3_Output_Dat')
GUI_DIR = '_gui'                             # beside 3_Output_Dat, in the repo root
STATE_FILE = 'roster_state.json'
ICON_DIR = 'icons'
DERIVED_DIR = 'derived'


def gui_dir(output_dir: str = OUTPUT_DIR) -> str:
    """``_gui`` beside ``3_Output_Dat``: the GUI's working files."""
    return os.path.join(os.path.dirname(os.path.abspath(output_dir)), GUI_DIR)


def state_path(output_dir: str = OUTPUT_DIR) -> str:
    return os.path.join(gui_dir(output_dir), STATE_FILE)


def derived_dir(output_dir: str = OUTPUT_DIR) -> str:
    return os.path.join(gui_dir(output_dir), DERIVED_DIR)


def _open(output_dir: str):
    dol_path = os.path.join(output_dir, 'main.dol')
    dat_path = os.path.join(output_dir, 'dt_na.dat')
    if not os.path.isfile(dol_path):
        raise state.StateError(f'{dol_path} is missing: run menu [1] (or the All-In-One Export) first')
    with open(dol_path, 'rb') as f:
        image = dolfile.DolImage(f.read())
    return image, datfile.DatFile(dat_path) if os.path.isfile(dat_path) else None


def read_sound(output_dir: str) -> tuple:
    """``(archive, problem, retry)``: the output's sound archive (``Sound.brsar.Brsar``), or None with the reason
    it cannot be read; ``retry``: the file is there but could not be opened (in use), so it is worth trying again."""
    try:
        from Sound import brsar
    except ImportError:
        from SluggiesTools.Sound import brsar
    path = os.path.join(output_dir, brsar.ARCHIVE)
    if not os.path.isfile(path):
        return None, f'{path} is missing', False
    try:
        return brsar.Brsar.from_file(path), None, False
    except OSError as exc:
        return None, f'{path} cannot be opened ({exc})', True
    except (brsar.BrsarError, ValueError, IndexError, struct.error) as exc:
        return None, f'{path} is damaged ({exc})', False


def open_sound(output_dir: str):
    """The output's sound archive (``Sound.brsar.Brsar``), or None when there is none (or it cannot be read)."""
    return read_sound(output_dir)[0]


# Set by the dispatcher (``--drop-voice-clips``) for the planners it runs: unreadable custom clips are dropped
# without asking.
DROP_CLIPS_ENV = 'SLUGGIES_DROP_VOICE_CLIPS'


def derive_for_write(image, dat, output_dir: str, dry_run: bool = False) -> derive.Derived:
    """``derive.derive`` for a planner whose chain rebuilds the roster. The custom voice clips live only in the
    output sound archive, and the rebuild writes a new one from what was read: clips that cannot be read back
    would be gone for good. So: an archive that is in use refuses (``DeriveError``, try again); a missing or
    damaged one, or single unreadable clips, ask first (a ``danger`` prompt, never skipped; no answer counts as
    no) unless ``DROP_CLIPS_ENV`` is set. A dry run writes nothing, so it only puts the notice in front of the
    warnings."""
    archive, problem, retry = read_sound(output_dir)
    derived = derive.derive(image, dat, archive)
    lost = derived.lost_clips
    if not lost:
        return derived
    where = ', '.join(lost[:3]) + (f' and {len(lost) - 3} more' if len(lost) > 3 else '')
    head = (f'{len(lost)} custom voice clip(s) cannot be read back ({where}): '
            + (problem or 'the output sound archive does not hold them') + '.')
    if retry:
        raise derive.DeriveError(head + ' Close the program that has the file open (Dolphin?) and try again.')
    if dry_run:
        derived.warnings.insert(0, head + ' Writing this to the game will ask whether to drop them.')
        return derived
    if os.environ.get(DROP_CLIPS_ENV):
        slogger.warning(head + ' Dropped (--drop-voice-clips).', source=SOURCE)
        return derived
    try:
        answer = slogger.ask(head + ' The roster is rebuilt from what can be read, so going on removes these clips '
                             'from the game for good (the voice packs in _gui/Sound_Packs are not touched). '
                             'Go on without them? (y/n) ', kind='danger')
    except EOFError:
        answer = ''
    if answer.strip().lower() not in ('y', 'yes'):
        raise derive.DeriveError(head + ' Put the sound archive back, or run again with --drop-voice-clips to go '
                                 'on without these clips.')
    slogger.warning(head + ' Dropped (confirmed).', source=SOURCE)
    return derived


def run_derive(output_dir: str = OUTPUT_DIR) -> tuple[derive.Derived, str]:
    """Write the derived config of the output files; returns it and the JSON's path."""
    image, dat = _open(output_dir)
    derived = derive.derive(image, dat, open_sound(output_dir))
    return derived, derive.write(derived, derived_dir(output_dir))


def add_vanilla_flags(result: dict) -> None:
    """``vanilla`` on every character's ``equipment`` entry: a stock directory's file counts as vanilla while it is
    routed to the input DOL's own entry (an untangle export changes texture bytes in place, so bytes would call
    nearly every block modified); an own model directory's while its bytes equal its source's vanilla block; an
    unused character's split route while it holds its own copy with its untangled baseline bytes
    (``UntangledTextures.split_at_baseline``); None when the input files cannot be read. An ``animations`` entry
    (no textures, so the untangle export leaves its bytes alone) counts as vanilla on its input route, else while
    its bytes equal its source's vanilla bank. The Hammerspace modules read the input DOL/DAT, so this is the one
    place the otherwise pure state looks at them."""
    hs_dir = os.path.join(_TOOLS_DIR, 'Hammerspace')
    if hs_dir not in sys.path:
        sys.path.insert(0, hs_dir)
    import DolRecords
    import LodPartnerGuard
    import UntangledTextures
    import UntanglePolicy
    for char in result.get('characters') or []:
        directory = char['model_dir']
        for entry in char.get('animations') or []:
            entry['vanilla'] = None
            try:
                if (entry['offset'], entry['length']) == DolRecords.readDolEntry(directory, entry['file']):
                    entry['vanilla'] = True
                else:
                    block = LodPartnerGuard._vanilla_block(directory, entry['file'])
                    if block is not None:
                        entry['vanilla'] = hashlib.sha1(block).hexdigest() == entry['sha1']
            except (OSError, ValueError, KeyError):
                continue
        for entry in (char.get('equipment') or {}).values():
            entry['vanilla'] = None
            try:
                if char.get('own_model_dir'):
                    block = LodPartnerGuard._vanilla_block(directory, entry['file'])
                    if block is not None:
                        entry['vanilla'] = hashlib.sha1(block).hexdigest() == entry['sha1']
                elif UntanglePolicy.is_split(directory, entry['file']):
                    entry['vanilla'] = UntangledTextures.split_at_baseline(directory, entry['file'])
                else:
                    entry['vanilla'] = (entry['offset'], entry['length']) == DolRecords.readDolEntry(directory, entry['file'])
            except (OSError, ValueError, KeyError):
                continue


def input_dir(output_dir: str) -> str:
    """``1_Input`` beside ``3_Output_Dat``."""
    return os.path.join(os.path.dirname(os.path.abspath(output_dir)), '1_Input')


def detect_stat_edits(image: dolfile.DolImage, input_folder: str) -> carry.StatEdits | None:
    """The game's stat edits (``StatEditor/carry.detect`` against ``input_folder/main.dol``); None when that file or
    the roster cannot be read."""
    path = os.path.join(input_folder, 'main.dol')
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as f:
            vanilla = dolfile.DolImage(f.read())
        return carry.detect(image, vanilla)
    except (OSError, stat_bridge.BridgeError, dolfile.DolError):
        return None


def read_stat_edits(image: dolfile.DolImage, input_folder: str) -> dict | None:
    """The game's stat edits as ``StatEditor/carry.summary`` gives them (per character ID its edited fields and
    chemistry count, plus the global count), for the GUI's warnings; None when they cannot be read."""
    edits = detect_stat_edits(image, input_folder)
    return None if edits is None else carry.summary(edits)


SIZE_FIELDS = (('gameplay', 'Gameplay'), ('select', 'Select Screens'))   # the stat editor's size group, 0-1


def read_sizes(image: dolfile.DolImage, input_folder: str) -> dict | None:
    """The size scale of every character (``sizescale``, the stat editor's size "Gameplay" / "Select Screens"), for
    the grid's Set size...: ``{"main_dol_sha1", "characters": {"0xNN": {"gameplay", "select", "base_gameplay",
    "base_select"}}}``, the values as ``image`` holds them and as the roster writes them without stat edits
    (``bridge.baseline_rows``). The SHA-1 is the one a size edit file names (``StatEditor/apply.py``). None when
    ``input_folder/main.dol`` or the roster cannot be read."""
    path = os.path.join(input_folder, 'main.dol')
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as f:
            vanilla = dolfile.DolImage(f.read())
        place = carry.placement(image) if carry.table_mapped(vanilla, 'sizescale') else None
        if place is None:
            return None
        baseline = stat_bridge.baseline_rows(vanilla, place.roster)['sizescale']
    except (OSError, stat_bridge.BridgeError, dolfile.DolError):
        return None
    layout = place.layouts['sizescale']
    out = {}
    for cid in place.present:
        live = image.read(layout.row_address(cid), layout.row_size)
        sizes = {}
        for key, name in SIZE_FIELDS:
            f = fields.character_field('size', name)
            sizes[key] = short(f.unpack(live[f.offset:f.offset + f.size]))
            sizes['base_' + key] = short(f.unpack(baseline[cid][f.offset:f.offset + f.size]))
        out[f'0x{cid:02X}'] = sizes
    return {'main_dol_sha1': hashlib.sha1(image.data).hexdigest(), 'characters': out}


def read_gameplay(image: dolfile.DolImage, input_folder: str) -> dict:
    """``{"current", "vanilla", "missing"}``: every gameplay value as ``image`` holds it and as
    ``input_folder/main.dol`` does (``{table: {row: {column: value}}}``; vanilla None when that file cannot be read),
    and the tables ``image`` does not map."""
    vanilla = None
    path = os.path.join(input_folder, 'main.dol')
    try:
        if os.path.isfile(path):
            with open(path, 'rb') as f:
                vanilla = gameplay_read.nested(gameplay_read.values(dolfile.DolImage(f.read())), short)
    except (OSError, dolfile.DolError):
        vanilla = None
    return {'current': gameplay_read.nested(gameplay_read.values(image), short), 'vanilla': vanilla,
            'missing': gameplay_read.missing_tables(image)}


def read_bench(image: dolfile.DolImage) -> dict | None:
    """The bench players' settings in ``image`` (``{'slots': N, 'dh': bool}``), None when off or unreadable."""
    try:
        from ..Bench import section as bench_section
    except ImportError:
        from Bench import section as bench_section
    try:
        deployed = bench_section.detect(image)
    except dolfile.DolError:
        return None
    return None if deployed is None else deployed.settings.to_dict()


def run(output_dir: str = OUTPUT_DIR) -> dict:
    image, dat = _open(output_dir)
    result = state.read_state(image, dat)
    add_vanilla_flags(result)
    state.clip_hashes(result, open_sound(output_dir))     # char_clips / clips: the custom clips' SHA-1s
    result['game_options'] = game_options.detect(image)   # keys of the options that are on (GUI status line)
    result['bench'] = read_bench(image)                   # the bench players' settings, None when off
    result['stat_edits'] = read_stat_edits(image, input_dir(output_dir))
    result['sizes'] = read_sizes(image, input_dir(output_dir))
    result['gameplay'] = read_gameplay(image, input_dir(output_dir))
    result['icon_dir'] = ICON_DIR
    result['icon_crops'] = None
    if result['icons_read']:
        crops = [ref for c in result['characters'] for ref in (c['icon'] or {}).values() if ref]
        try:
            decoded, written = state_icons.write_crops(state_icons.read_bank(image, dat), crops,
                                                       os.path.join(gui_dir(output_dir), ICON_DIR))
        except state_icons.IconStateError as exc:
            result['warnings'].append(f'no portraits: {exc}')
            result['icons_read'] = False
            for c in result['characters']:
                c['icon'] = None
        else:
            result['icon_crops'] = {'crops': len({ref['file'] for ref in crops}), 'pages_decoded': decoded,
                                    'written': written}
    pack.add_fingerprints(result, pack.crops_from_dir(os.path.join(gui_dir(output_dir), ICON_DIR)))
    path = state_path(output_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return result


def main(argv=None) -> int:
    slogger.configure()
    parser = argparse.ArgumentParser(description='Read the draft grid from 3_Output_Dat (GUI character grid).')
    parser.add_argument('--derive', action='store_true',
                        help='write the derived config (read -> rebuild) to _gui/derived instead')
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.derive:
        return main_derive(args.output_dir)
    try:
        result = run(args.output_dir)
    except (RuntimeError, ValueError, OSError) as exc:      # OSError: a locked main.dol, a crop or the state file
        slogger.error(str(exc), source=SOURCE)
        return 1
    cols, rows = result['shape']
    slogger.info(f'{result["kind"]} grid {cols}x{rows}: {len(result["squares"])} squares, '
                 f'{len(result["characters"])} characters'
                 + ('' if result['names_read'] else ' (no names: dt_na.dat missing)'), source=SOURCE)
    crops = result.get('icon_crops')
    if crops:
        slogger.info(f'portraits: {crops["crops"]} crops, {crops["written"]} new '
                     f'({crops["pages_decoded"]} pages decoded)', source=SOURCE)
    for line in state.text_grid(result):
        slogger.info(line, source=SOURCE)
    for warning in result['warnings']:
        slogger.warning(warning, source=SOURCE)
    slogger.info(f'state written to {os.path.relpath(state_path(args.output_dir), ROOT)}', source=SOURCE)
    return 0


def main_derive(output_dir: str) -> int:
    try:
        derived, path = run_derive(output_dir)
    except (RuntimeError, ValueError, OSError) as exc:
        slogger.error(str(exc), source=SOURCE)
        return 1
    config = derived.config
    parts = [f'{len(config[k])} {k}' for k in ('ids', 'wheels', 'wheel_order', 'stock_icons') if k in config]
    if 'grid' in config:
        parts.append('grid {}x{} with {} new squares'.format(*config['grid']['shape'], len(config['grid']['squares'])))
    slogger.info('derived config: ' + (', '.join(parts) or 'stock roster (nothing to carry)')
                 + f'; {len(derived.portraits)} portraits', source=SOURCE)
    for warning in derived.warnings:
        slogger.warning(warning, source=SOURCE)
    rel = os.path.relpath(path, ROOT)
    slogger.info(f'written to {rel}; rebuild with: python start.py --roster --state {rel}', source=SOURCE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
