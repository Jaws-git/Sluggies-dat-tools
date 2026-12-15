"""The roster expansion (``start.py --roster``, StartTools menu [7], also run by menu [1]).

Runs every roster step (``steps.STEPS``, in order) with one roster
configuration (``--config``, e.g. from ``1_Input/_RosterConfigurations``) on
the files in ``3_Output_Dat`` (the normal pipeline's output).

* It first resets the roster to vanilla (``reset.py``, against ``1_Input``),
  so repeated runs never stack and no record of earlier runs is needed.
* ``--remove`` only resets the roster to vanilla, stat edits included
  (``--keep-stat-edits`` carries them, for a stock roster pack's load); the
  gameplay settings stay.
* ``--state FILE`` instead of ``--config``: a derived config (``derive.py``,
  read -> rebuild) with its portraits in the ``icons`` folder beside it.
* Game options (``GameOptions/``, menu [8]) that are on before the reset are
  applied again afterwards.
  The bad chemistry marker's skull goes into the select layout file last
  (``GameOptions/neg_chem.sync``, after the bench built its part).
* Gameplay settings (``Gameplay/``: CPU behaviour, star boosts, item odds)
  are read before the reset and written back afterwards (``Gameplay/carry.py``),
  ``--remove`` included.
* The custom CPU level (``CustomCpu/``) is read before the reset and rebuilt
  afterwards from its settings record (``CustomCpu/carry.py``), ``--remove``
  included.
* The bench players (``Bench/``) are read before the reset and rebuilt
  afterwards from the header of their section (``Bench/carry.py``), on the
  select layout file the run just built; the custom CPU section follows theirs.
* The added captains (``Captains/``) are read before the reset and written
  back afterwards (``Captains/carry.py``), ``--remove`` included; one whose
  character the new roster lacks is left out.
* Stat edits (values that differ from what the roster itself writes, e.g.
  from the stat editor) are read before the reset and written onto the new
  layout by character ID (``StatEditor/carry.py``); removed IDs lose theirs.
* ``start.py --roster --config`` plans its run first (``migrate.py``): the
  slots' other customisations travel in a merged config given here as
  ``--state``. A ``--config`` given here directly keeps none of them.
* ``--dry-run`` runs everything in memory and writes nothing.
* After the steps it stores a manifest (``manifest.py``) of the facts only
  hook code holds, so ``state.py`` can read the roster back. A run without
  DOL code adds no DOL sections, so the arena start stays stock: it stores
  the manifest as the file's unloaded trailer (e.g. adopted stats of stock
  characters), or none when it records nothing (e.g. stock portraits only).
* The sound archive ``1_Input/sound_NA/MY2.brsar`` (when present) is read
  for the character voices step and written to ``3_Output_Dat/sound_NA/`` on
  every run (``--remove`` included): the input bytes, or those plus the copied
  clips, plus the sound effects of ``_gui/Sound_FX/`` (``Sound/effects``, the GUI's
  Sound FX tab) and the volumes of ``_gui/sound_volumes.json`` (``Sound/volumes``,
  the GUI's Set volume buttons). Like the DOL, the output archive never carries an earlier run.
  ``--reset-sounds`` (a run that starts fresh, ``start.py --roster --config FILE --fresh``) leaves those two
  libraries out and empties them once the files are written (``Sound/library_reset``).
"""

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
    from .. import gecko_compat
    from ..Bench import carry as bench_carry
    from ..Captains import carry as captain_carry
    from ..CustomCpu import carry as custom_cpu_carry
    from ..Dol import dolfile
    from ..GameOptions import game_options, neg_chem
    from ..Gameplay import carry as gameplay_carry
    from ..Sound import brsar, effects, library_reset, volumes
    from ..StatEditor import bridge, carry
    from . import datfile, derive, manifest, model_dirs, reset, steps
except ImportError:
    import gecko_compat
    from Bench import carry as bench_carry
    from Captains import carry as captain_carry
    from CustomCpu import carry as custom_cpu_carry
    from Dol import dolfile
    from GameOptions import game_options, neg_chem
    from Gameplay import carry as gameplay_carry
    from Sound import brsar, effects, library_reset, volumes
    from StatEditor import bridge, carry
    import datfile
    import derive
    import manifest
    import model_dirs
    import reset
    import steps

SOURCE = 'roster'
ROOT = os.path.normpath(os.path.join(_TOOLS_DIR, '..'))
OUTPUT_DIR = os.path.join(ROOT, '3_Output_Dat')
INPUT_DIR = os.path.join(ROOT, '1_Input')
SOUND_ARCHIVE = brsar.ARCHIVE          # under 1_Input (read) and 3_Output_Dat (written)
FST_DAT_SIZE_OFFSET = 1 * 12 + 8       # dt_na.dat is FST entry 1; its size word (as HammerspaceHelper)


class RosterDevError(RuntimeError):
    pass


def load_config(path: str | None) -> tuple[dict, str]:
    if not path:
        raise RosterDevError('no roster configuration given (--config PATH, e.g. a file in 1_Input/_RosterConfigurations)')
    if not os.path.isfile(path):
        raise RosterDevError(f'roster configuration not found: {path}')
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f), path
    except ValueError as exc:
        raise RosterDevError(f'{path} is not valid JSON: {exc}') from exc


def _display_path(path: str) -> str:
    try:
        return os.path.relpath(path, ROOT)
    except ValueError:  # another drive
        return path


def patch_fst(output_dir: str, dat_size: int) -> str:
    """Write the grown ``dt_na.dat`` size into the output ``fst.bin`` (copied from 1_Input first if missing)."""
    fst = os.path.join(output_dir, 'fst.bin')
    if not os.path.isfile(fst):
        input_fst = os.path.join(INPUT_DIR, 'fst.bin')
        if not os.path.isfile(input_fst):
            return f'fst.bin not found: the disc file table still has the old dt_na.dat size (0x{dat_size:X} needed)'
        with open(input_fst, 'rb') as src, open(fst, 'wb') as dst:
            dst.write(src.read())
    with open(fst, 'r+b') as f:
        f.seek(FST_DAT_SIZE_OFFSET)
        old = int.from_bytes(f.read(4), 'big')
        if old >= dat_size:
            return f'fst.bin: dt_na.dat size 0x{old:X} already covers it'
        f.seek(FST_DAT_SIZE_OFFSET)
        f.write(dat_size.to_bytes(4, 'big'))
    return f'fst.bin: dt_na.dat size 0x{old:X} -> 0x{dat_size:X}'


def write_manifest(ctx: steps.RosterContext) -> str:
    """Store the run's hook-only facts (``manifest.py``) in the DOL data section, for the grid reader. When no
    step used the DOL hammerspace, the sections alone would raise the MEM1 arena start (Gecko codes,
    ``gecko_compat``): the manifest then becomes the file's unloaded trailer (e.g. stock characters' adopted
    stats), or nothing when it records nothing (e.g. stock portraits only; ``derive`` reads those without one)."""
    mf = manifest.build(ctx.state, ctx.config)
    hs = ctx.state.get('hammerspace')
    if hs is None and manifest.is_empty(mf):
        return ('[manifest] none: no step needed DOL code or tables, so main.dol keeps its stock sections and '
                'arena start')
    blob = manifest.encode(mf)
    if hs is None:
        at = manifest.put_trailer(ctx.dol, blob)
        return (f'[manifest] roster manifest after the DOL sections at file offset 0x{at:X} (0x{len(blob):X} '
                'bytes, not loaded): no step needed DOL code or tables, so main.dol keeps its stock sections and '
                'arena start')
    at = hs.data.put(blob, 4)
    hs.commit()
    return f'[manifest] roster manifest at 0x{at:08X} (0x{len(blob):X} bytes); DOL hammerspace: {hs.summary()}'


def run(output_dir: str = OUTPUT_DIR, config_path: str | None = None, remove_only: bool = False,
        dry_run: bool = False, input_dir: str = INPUT_DIR, state_path: str | None = None,
        keep_stat_edits: bool = False, reset_sounds: bool = False) -> dict:
    """``state_path``: a derived config (``derive.write``) in place of ``config_path``. ``remove_only`` also clears
    the stat edits unless ``keep_stat_edits``. ``reset_sounds``: the sound effect and volume libraries are not
    applied, and emptied after the files are written (``Sound/library_reset``). ``gecko_break``: the run breaks Gecko code compatibility
    (``gecko_compat``); a real run then asks first and raises RosterDevError when the user cancels. A dry run returns the new ``main.dol`` as ``dol_bytes``."""
    icon_dir = clip_dir = None
    if state_path:
        config_path, icon_dir, clip_dir = state_path, derive.icon_dir_of(state_path), derive.clip_dir_of(state_path)
    elif config_path:
        clip_dir = os.path.dirname(os.path.abspath(config_path))   # a preset's clips lie beside it
    dol_path = os.path.join(output_dir, 'main.dol')
    dat_path = os.path.join(output_dir, 'dt_na.dat')
    vanilla_path = os.path.join(input_dir, 'main.dol')
    if not os.path.isfile(dol_path):
        raise RosterDevError(f'{dol_path} is missing: run the normal pipeline first (menu [1], icons, '
                             'model patches); the roster expansion builds on its output')
    if not os.path.isfile(vanilla_path):
        raise RosterDevError(f'{vanilla_path} is missing: resetting the roster to vanilla needs the original '
                             'main.dol there')
    config = config_source = None
    if not remove_only:
        config, config_source = load_config(config_path)
    with open(dol_path, 'rb') as f:
        current = f.read()
    with open(vanilla_path, 'rb') as f:
        vanilla = f.read()
    dat = datfile.DatFile(dat_path) if os.path.isfile(dat_path) else None
    sound_in_path = os.path.join(input_dir, SOUND_ARCHIVE)
    sound = None
    if os.path.isfile(sound_in_path):
        with open(sound_in_path, 'rb') as f:
            sound = f.read()
    options = game_options.detect(dolfile.DolImage(current))
    gameplay = gameplay_carry.detect(dolfile.DolImage(current), dolfile.DolImage(vanilla))
    stat_log: list[str] = [f'[gameplay] {line}' for line in gameplay_carry.dropped(
        dolfile.DolImage(current), dolfile.DolImage(vanilla))]
    try:
        custom_cpu = custom_cpu_carry.detect(dolfile.DolImage(current))
    except dolfile.DolError as exc:
        custom_cpu = None
        stat_log.append(f'[custom CPU] not carried over: {exc}')
    try:
        captains = captain_carry.detect(dolfile.DolImage(current))
    except dolfile.DolError as exc:
        captains = None
        stat_log.append(f'[captains] not carried over: {exc}')
    try:
        bench = bench_carry.detect(dolfile.DolImage(current))
    except dolfile.DolError as exc:
        bench = None
        stat_log.append(f'[bench] not carried over: {exc}')
    try:
        stat_edits = carry.detect(dolfile.DolImage(current), dolfile.DolImage(vanilla))
    except (bridge.BridgeError, dolfile.DolError) as exc:
        stat_edits = None
        stat_log.append(f'[stat edits] not carried over, the old roster could not be read: {exc}')
    try:
        keep = model_dirs.config_routes(config) if config is not None else []
    except ValueError as exc:
        raise RosterDevError(str(exc)) from exc
    try:
        dol_bytes, log = reset.reset(current, vanilla, dat, keep)
    except reset.ResetError as exc:
        raise RosterDevError(str(exc)) from exc

    result = {'steps': [], 'log': []}
    sound_out = sound                        # the output archive: the input's bytes unless a step grows them
    if not remove_only:
        result['config'] = _display_path(config_source)
        image = dolfile.DolImage(dol_bytes)
        input_dat_path = os.path.join(input_dir, 'dt_na.dat')
        ctx = steps.RosterContext(dol=image, dat=dat, config=config, icon_dir=icon_dir,
                                  input_dol=dolfile.DolImage(vanilla),
                                  input_dat=datfile.DatFile(input_dat_path) if os.path.isfile(input_dat_path) else None,
                                  sound=sound, clip_dir=clip_dir)
        ctx.state[model_dirs.RESERVED_KEY] = list(keep)
        for step in steps.all_steps():
            lines = step.apply(ctx) or []
            result['steps'].append({'key': step.key, 'title': step.title, 'log': list(lines)})
            log += [f'[{step.key}] {line}' for line in lines]
        log.append(write_manifest(ctx))
        dol_bytes = image.to_bytes()
        sound_out = ctx.state.get('sound_out', sound)
    if remove_only and not keep_stat_edits:
        if stat_edits:
            n = len(carry.by_character(stat_edits))
            stat_log.append(f'[stat edits] cleared: {n} character{"s" if n != 1 else ""}, '
                            f'{len(stat_edits.globals)} global values back to 1_Input')
        stat_edits = None
    log += stat_log
    if stat_edits:
        image = dolfile.DolImage(dol_bytes)
        try:
            log += [f'[stat edits] {line}' for line in carry.apply(image, stat_edits)]
        except bridge.BridgeError as exc:
            raise RosterDevError(f'stat edits could not be carried over: {exc}') from exc
        dol_bytes = image.to_bytes()
    if options:
        image = dolfile.DolImage(dol_bytes)
        log += [f'[game options] {line}' for line in game_options.apply(image, options)]
        dol_bytes = image.to_bytes()
    if gameplay:
        image = dolfile.DolImage(dol_bytes)
        log += [f'[gameplay] {line}' for line in gameplay_carry.apply(image, gameplay)]
        dol_bytes = image.to_bytes()
    if captains:                        # with the new roster: a captain without its character is left out
        image = dolfile.DolImage(dol_bytes)
        log += [f'[captains] {line}' for line in captain_carry.apply(image, captains)]
        dol_bytes = image.to_bytes()
    if bench is not None:               # before the custom CPU level: that section is built behind the bench's
        image = dolfile.DolImage(dol_bytes)
        input_dat_path = os.path.join(input_dir, 'dt_na.dat')
        log += [f'[bench] {line}' for line in bench_carry.apply(
            image, dat, bench, dolfile.DolImage(vanilla), keep,
            datfile.DatFile(input_dat_path) if os.path.isfile(input_dat_path) else None)]
        dol_bytes = image.to_bytes()
    if custom_cpu is not None:          # after the options: its swap table follows the outfield dive option
        image = dolfile.DolImage(dol_bytes)
        log += [f'[custom CPU] {line}' for line in custom_cpu_carry.apply(
            image, dat, custom_cpu, dolfile.DolImage(vanilla), keep)]
        dol_bytes = image.to_bytes()
    if neg_chem.KEY in options:         # last: the skull takes the next free row of the select layout as built
        image = dolfile.DolImage(dol_bytes)
        input_dat_path = os.path.join(input_dir, 'dt_na.dat')
        try:
            log += [f'[game options] {line}' for line in neg_chem.sync(
                image, dat, dolfile.DolImage(vanilla), keep,
                datfile.DatFile(input_dat_path) if os.path.isfile(input_dat_path) else None)]
        except game_options.GameOptionError as exc:
            raise RosterDevError(str(exc)) from exc
        dol_bytes = image.to_bytes()
    result['dol_sha1'] = hashlib.sha1(dol_bytes).hexdigest()
    result['gecko_break'] = gecko_compat.breaks(current, dol_bytes)
    if dry_run:
        result['dol_bytes'] = dol_bytes
    elif result['gecko_break'] and not gecko_compat.confirm('the roster run'):
        raise RosterDevError('cancelled: the roster run would break Gecko code compatibility; nothing was written')
    if sound is not None:
        voiced = sound_out is not sound
        user_root = os.path.dirname(os.path.abspath(input_dir))
        fx_log = volume_log = []
        if not reset_sounds:
            sound_out, fx_log = effects.apply_library(sound_out, user_root)
            sound_out, volume_log = volumes.apply(sound_out, user_root)
        log += fx_log + volume_log
        fx_log = fx_log + volume_log
        log.append(f'sound archive: {_display_path(os.path.join(output_dir, SOUND_ARCHIVE))} '
                   + ('rebuilt from 1_Input with the voice edits (character voices, custom clips)' if voiced
                      else 'is the 1_Input archive (no voice edits)')
                   + (' and the sound effects of _gui/Sound_FX/ / volumes of _gui/sound_volumes.json'
                      if sound_out is not sound and fx_log else ''))
    else:
        log.append('no 1_Input/sound_NA/MY2.brsar: the output gets no sound archive (character voices that need '
                   'copied clips, and custom clips, are refused)')

    if not dry_run:
        log += commit(output_dir, dol_bytes, dat, sound_out)
        if reset_sounds:
            log += library_reset.clear_libraries(os.path.dirname(os.path.abspath(input_dir)))
    result['log'] = log
    return result


def _remove_quietly(*paths: str) -> None:
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


def commit(output_dir: str, dol_bytes: bytes, dat, sound_out: bytes | None) -> list[str]:
    """Write the run's files: ``main.dol`` and ``dt_na.dat`` together or not at all, then ``fst.bin`` and the
    sound archive. Returns log lines; raises RosterDevError with what state the files are in.

    The DAT is written in place (it is too large to write twice), so the order is: prove both files can be
    opened for writing, write the new DOL (and sound archive) beside their targets, flush the DAT keeping the
    replaced bytes, replace the DOL. A DAT flush that fails takes itself back; a DOL that cannot be replaced
    takes the DAT flush back. Either way the old DOL still matches the DAT."""
    dol_path = os.path.join(output_dir, 'main.dol')
    sound_path = os.path.join(output_dir, SOUND_ARCHIVE)
    dol_tmp, sound_tmp = dol_path + '.roster_tmp', sound_path + '.roster_tmp'
    unchanged = 'Nothing was changed: main.dol and dt_na.dat are as they were.'
    for path in (dol_path, dat.path if dat is not None else None):
        if path is None:
            continue
        try:
            with open(path, 'r+b'):
                pass
        except OSError as exc:
            raise RosterDevError(f'{_display_path(path)} cannot be written ({exc}). Is it open in Dolphin or '
                                 f'another program, or read-only? {unchanged}') from exc
    try:
        with open(dol_tmp, 'wb') as f:
            f.write(dol_bytes)
        if sound_out is not None:
            os.makedirs(os.path.dirname(sound_path), exist_ok=True)
            with open(sound_tmp, 'wb') as f:
                f.write(sound_out)
    except OSError as exc:
        _remove_quietly(dol_tmp, sound_tmp)
        raise RosterDevError(f'the new files could not be written into {_display_path(output_dir)} ({exc}; disk '
                             f'full?). {unchanged}') from exc

    grown = dat is not None and dat.grown
    try:
        if dat is not None:
            dat.flush(keep_undo=True)
        try:
            os.replace(dol_tmp, dol_path)
        except OSError:
            if dat is not None:
                dat.rollback()
            raise
    except datfile.DatFileError as exc:
        _remove_quietly(dol_tmp, sound_tmp)
        raise RosterDevError(
            f'{exc}. main.dol is still the old one, so main.dol and dt_na.dat do not match now: run the roster '
            'again once the cause is fixed, or put your backup of 3_Output_Dat back.') from exc
    except OSError as exc:
        _remove_quietly(dol_tmp, sound_tmp)
        raise RosterDevError(f'main.dol and dt_na.dat could not be written ({exc}). Is a file open in Dolphin '
                             f'or another program, or the disk full? {unchanged}') from exc

    # From here main.dol and dt_na.dat are the new pair.
    log = []
    try:
        if grown:
            log.append(patch_fst(output_dir, dat.size))
        if sound_out is not None:
            os.replace(sound_tmp, sound_path)
    except OSError as exc:
        _remove_quietly(sound_tmp)
        raise RosterDevError(
            f'main.dol and dt_na.dat were written, but {"fst.bin or " if grown else ""}the sound archive was not '
            f'({exc}). Run the roster again once the file can be written.') from exc
    return log


def main(argv=None) -> int:
    slogger.configure()
    parser = argparse.ArgumentParser(description='Roster expansion (menu [7]).')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--config', help='the roster configuration JSON (e.g. from 1_Input/_RosterConfigurations)')
    source.add_argument('--state', help='a derived roster config (start.py --roster-derive), portraits beside it')
    parser.add_argument('--remove', action='store_true', help='only reset the roster to vanilla (1_Input), stat edits '
                        'included (gameplay settings are kept)')
    parser.add_argument('--keep-stat-edits', action='store_true', help='with --remove: carry the stat edits over')
    parser.add_argument('--dry-run', action='store_true', help='run in memory, write nothing')
    parser.add_argument('--reset-sounds', action='store_true', help='leave the sound effects of _gui/Sound_FX and '
                        'the volumes of _gui/sound_volumes.json out and empty both libraries')
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.keep_stat_edits and not args.remove:
            raise RosterDevError('--keep-stat-edits needs --remove (every other run carries the stat edits)')
        report = run(args.output_dir, args.config, args.remove, args.dry_run, state_path=args.state,
                     keep_stat_edits=args.keep_stat_edits, reset_sounds=args.reset_sounds)
    except (RuntimeError, ValueError) as exc:     # every step's errors (DolError, config errors, ...)
        slogger.error(str(exc), source=SOURCE)
        return 1
    except OSError as exc:                        # a file that could not be read; writes report through commit()
        slogger.error(f'file error, the roster run stopped before it wrote anything: {exc}', source=SOURCE)
        return 1
    for line in report['log']:
        slogger.info(line, source=SOURCE)
    if args.dry_run and report['gecko_break']:
        gecko_compat.record(os.path.dirname(os.path.abspath(args.output_dir)), 'the roster run')
    what = 'reset to vanilla' if args.remove else 'injected'
    slogger.info(f'roster expansion {what}{" (dry run, nothing written)" if args.dry_run else ""}; '
                 f'main.dol sha1 {report["dol_sha1"]}', source=SOURCE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
