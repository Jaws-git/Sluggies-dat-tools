"""Bench players command line (``start.py --bench`` / ``--bench-off``).

  runner.py --apply N [--dh | --no-dh] [--dry-run]   N bench slots per team (1..7), with / without the designated
                                                     hitter (default: on); on, or new settings
  runner.py --off [--dry-run]                        turn it off (stock words, files back)
  runner.py                                          say whether it is on, and its settings

``main.dol`` and ``dt_na.dat`` are written together (``Roster/runner.commit``). On a game without a roster the
bench moves the stock select layout copies itself and owns them, so on / off / a change all start from stock. On
a roster-built game the select layout is the roster's: turning the bench on edits those copies; changing it or
turning it off while it is on needs the file without the bench's nodes, so the runner writes the new settings
into the DOL (or takes the section out) and then **runs the roster again** from the game's own state
(``Roster/state_cli.derive_for_write`` -> ``Roster/runner.run``), whose carry rebuilds the bench on the fresh
file. A deploy that adds the DOL sections to a stock-layout DOL breaks Gecko code compatibility and asks first.
"""

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS_DIR = os.path.normpath(os.path.join(_HERE, '..'))
for _path in (_TOOLS_DIR, os.path.join(_TOOLS_DIR, 'Roster')):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import slogger  # noqa: E402

try:
    from .. import gecko_compat
    from ..Dol import dolfile
    from ..GameOptions import game_options, neg_chem
    from ..Roster import datfile, derive, dol_hammerspace, state_cli
    from ..Roster import runner as roster_runner
    from . import section
except ImportError:
    import gecko_compat
    from Dol import dolfile
    from GameOptions import game_options, neg_chem
    import datfile
    import derive
    import dol_hammerspace
    import state_cli
    import runner as roster_runner
    from Bench import section

SOURCE = 'bench'
ROOT = os.path.normpath(os.path.join(_TOOLS_DIR, '..'))
OUTPUT_DIR = os.path.join(ROOT, '3_Output_Dat')
INPUT_DIR = os.path.join(ROOT, '1_Input')
WHAT = 'the bench players'


class BenchRunError(RuntimeError):
    pass


def _image(path: str) -> dolfile.DolImage | None:
    if not os.path.isfile(path):
        return None
    with open(path, 'rb') as f:
        return dolfile.DolImage(f.read())


def _files(output_dir: str, input_dir: str):
    dol_path = os.path.join(output_dir, 'main.dol')
    image = _image(dol_path)
    if image is None:
        raise BenchRunError(f'{dol_path} is missing: run the normal pipeline first (menu [1])')
    vanilla = _image(os.path.join(input_dir, 'main.dol'))
    if vanilla is None:
        raise BenchRunError(f'{os.path.join(input_dir, "main.dol")} is missing: the bench players need the original '
                            'main.dol there')
    dat_path = os.path.join(output_dir, 'dt_na.dat')
    if not os.path.isfile(dat_path):
        raise BenchRunError(f'{dat_path} is missing: run the normal pipeline first (menu [1])')
    input_dat_path = os.path.join(input_dir, 'dt_na.dat')
    input_dat = datfile.DatFile(input_dat_path) if os.path.isfile(input_dat_path) else None
    return image, vanilla, datfile.DatFile(dat_path), input_dat


def has_roster(image: dolfile.DolImage) -> bool:
    hs = dol_hammerspace.DolHammerspace.open(image)
    return hs is not None and hs.has_data


def build(image: dolfile.DolImage, vanilla: dolfile.DolImage, dat, settings: section.Settings | None,
          input_dat=None) -> tuple[list[str], bool]:
    """Deploy ``settings`` on ``image`` / ``dat`` (None: turn the bench off), in memory. Returns (log lines,
    whether a roster re-run must follow: the roster's select layout already carries the bench's nodes)."""
    deployed = section.detect(image)
    if settings is None:
        if deployed is not None and has_roster(image) and not deployed.owns_layout:
            log = ['bench players: off (the roster is rebuilt next, which puts the select layout back)']
            section.unhook(image)
            return log, True
        log = section.remove(image, dat, vanilla)
        log += game_options.remove(image, [])                   # drops sections that hold no roster
        return log + neg_chem.sync(image, dat, vanilla, input_dat=input_dat), False     # the layout is stock again
    if deployed is not None and deployed.settings == settings:
        return [f'bench players: already on, {settings.describe()}'], False
    if deployed is not None and has_roster(image) and not deployed.owns_layout:
        log = section.apply_dol(image, settings, deployed.elements, deployed.message, False)
        log.append('bench players: the roster is rebuilt next, which lays the new bench out')
        return log, True
    log = section.apply(image, dat, vanilla, settings, input_dat=input_dat)
    return log + neg_chem.sync(image, dat, vanilla, input_dat=input_dat), False     # the bench built the layout anew


def rerun_roster(output_dir: str, input_dir: str, dry_run: bool) -> list[str]:
    """The roster run from the game's own state (``state_cli.derive_for_write``): its carry rebuilds the bench."""
    image, dat = state_cli._open(output_dir)
    derived = state_cli.derive_for_write(image, dat, output_dir, dry_run)
    path = derive.write(derived, state_cli.derived_dir(output_dir))
    report = roster_runner.run(output_dir, state_path=path, dry_run=dry_run, input_dir=input_dir)
    return [f'[roster] {line}' for line in report['log']]


def run(output_dir: str = OUTPUT_DIR, settings: section.Settings | None = None, dry_run: bool = False,
        input_dir: str = INPUT_DIR) -> tuple[bytes, bytes, list[str]]:
    """``build`` on the files of ``output_dir``, then write them (not with ``dry_run``), then the roster re-run
    when one is needed. Returns ``(main.dol before, after, log)``. A change that breaks Gecko code compatibility
    asks first; cancelled, it raises."""
    image, vanilla, dat, input_dat = _files(output_dir, input_dir)
    current = image.to_bytes()
    log, rerun = build(image, vanilla, dat, settings, input_dat)
    data = image.to_bytes()
    if dry_run:
        if rerun:
            log.append('bench players: a dry run; the roster re-run is skipped')
        return current, data, log
    if gecko_compat.breaks(current, data) and not gecko_compat.confirm(WHAT):
        raise BenchRunError('cancelled: the bench players would break Gecko code compatibility; nothing was written')
    if data != current or dat.pending or dat.grown:
        try:
            log += roster_runner.commit(output_dir, data, dat, None)
        except roster_runner.RosterDevError as exc:
            raise BenchRunError(str(exc)) from exc
    if rerun:
        try:
            log += rerun_roster(output_dir, input_dir, dry_run)
        except (roster_runner.RosterDevError, derive.DeriveError) as exc:
            raise BenchRunError(f'the bench settings are in main.dol, but the roster re-run that lays the bench out '
                                f'failed: {exc}. Run the roster again (menu [7], or "Patch Game" after any slot '
                                'edit).') from exc
        image = _image(os.path.join(output_dir, 'main.dol'))
        data = image.to_bytes() if image is not None else data
    return current, data, log


def status(output_dir: str = OUTPUT_DIR) -> list[str]:
    image = _image(os.path.join(output_dir, 'main.dol'))
    if image is None:
        return [f'{os.path.join(output_dir, "main.dol")} is missing']
    deployed = section.detect(image)
    if deployed is None:
        return ['bench players: off']
    return [f'bench players: on, {deployed.settings.describe()}']


def main(argv=None) -> int:
    slogger.configure()
    parser = argparse.ArgumentParser(description='Bench players of 3_Output_Dat (substitutes and a designated hitter).')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', type=int, metavar='N', help='turn the bench on with N slots per team (1..7)')
    mode.add_argument('--off', action='store_true', help='turn the bench off')
    dh = parser.add_mutually_exclusive_group()
    dh.add_argument('--dh', action='store_true', help='--apply: with the designated hitter (default)')
    dh.add_argument('--no-dh', action='store_true', help='--apply: without the designated hitter')
    parser.add_argument('--dry-run', action='store_true', help='run in memory, write nothing')
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help=argparse.SUPPRESS)
    parser.add_argument('--input-dir', default=INPUT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if (args.dh or args.no_dh) and args.apply is None:
        parser.error('--dh and --no-dh go with --apply')
    try:
        if args.apply is None and not args.off:
            for line in status(args.output_dir):
                slogger.info(line, source=SOURCE)
            return 0
        settings = None if args.off else section.Settings(args.apply, not args.no_dh)
        current, data, log = run(args.output_dir, settings, args.dry_run, args.input_dir)
        if args.dry_run and gecko_compat.breaks(current, data):
            gecko_compat.record(os.path.dirname(os.path.abspath(args.output_dir)), WHAT)
    except (RuntimeError, ValueError, OSError) as exc:
        slogger.error(f'refused, nothing written: {exc}', source=SOURCE)
        return 1
    for line in log:
        slogger.info(line, source=SOURCE)
    if args.dry_run:
        slogger.info('dry run: nothing written', source=SOURCE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
