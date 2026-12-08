"""Game options (``start.py --game-options``, StartTools menu [8]): turn options on or off in 3_Output_Dat/main.dol.

  runner.py --on cpu_vs_cpu      turn an option on
  runner.py --off cpu_vs_cpu     turn it off (stock instructions back)
  runner.py                      list the options and whether each is on

The options survive roster runs (menu [7]); menu [1]'s untangle export copies
a fresh ``main.dol`` from 1_Input, so options have to be turned on again after it.

One option also needs a file of ``dt_na.dat``: the bad chemistry marker's skull in the select layout
(``neg_chem.sync``). While it is on, or turned on or off, the output ``dt_na.dat`` is opened too and both files
are written together (``Roster/runner.commit``).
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
    from .. import game_memory, gecko_compat, memory_guard
    from ..Dol import dolfile
    from ..Roster import datfile
    from ..Roster import runner as roster_runner
    from . import game_options, neg_chem
except ImportError:
    import game_memory
    import gecko_compat
    import memory_guard
    from Dol import dolfile
    import datfile
    import runner as roster_runner
    from GameOptions import game_options, neg_chem

SOURCE = 'game-options'
ROOT = os.path.normpath(os.path.join(_TOOLS_DIR, '..'))
OUTPUT_DIR = os.path.join(ROOT, '3_Output_Dat')


class GameOptionsRunError(RuntimeError):
    pass


def build(output_dir: str = OUTPUT_DIR, on=(), off=(), input_dir: str | None = None,
          opened: list | None = None) -> tuple[bytes, bytes, list[str]]:
    """``(current, new, log)``: ``main.dol`` before and after the change, built in memory. ``input_dir`` (default:
    ``1_Input`` beside ``output_dir``) holds the stock ``main.dol`` that turning a floor option off reads.
    ``opened``: a list that gets the output ``dt_na.dat`` (a ``DatFile`` with its changes pending) when the bad
    chemistry marker opened it; the caller writes it with the DOL."""
    dol_path = os.path.join(output_dir, 'main.dol')
    if not os.path.isfile(dol_path):
        raise GameOptionsRunError(f'{dol_path} is missing: run the normal pipeline first (menu [1])')
    both = set(on) & set(off)
    if both:
        raise GameOptionsRunError(f'turned both on and off: {", ".join(sorted(both))}')
    with open(dol_path, 'rb') as f:
        current = f.read()
    image = dolfile.DolImage(current)
    input_dir = input_dir or os.path.join(os.path.dirname(os.path.abspath(output_dir)), '1_Input')
    vanilla_path = os.path.join(input_dir, 'main.dol')
    vanilla = None
    if os.path.isfile(vanilla_path):
        with open(vanilla_path, 'rb') as f:
            vanilla = dolfile.DolImage(f.read())
    log = game_options.remove(image, off, vanilla) + game_options.apply(image, on)
    if 'outfield_dives' in set(on) | set(off):
        log += game_options.refresh_custom_cpu(image, vanilla)
    if neg_chem.KEY in set(on) | set(off) or game_options.is_on(image, neg_chem.KEY):
        dat_path, input_dat_path = os.path.join(output_dir, 'dt_na.dat'), os.path.join(input_dir, 'dt_na.dat')
        dat = datfile.DatFile(dat_path) if os.path.isfile(dat_path) else None
        input_dat = datfile.DatFile(input_dat_path) if os.path.isfile(input_dat_path) else None
        log += neg_chem.sync(image, dat, vanilla, input_dat=input_dat)
        if dat is not None and opened is not None:
            opened.append(dat)
    on_now = game_options.detect(image)
    for option in game_options.OPTIONS:          # a group's levels: only the one that is on, or one line
        if option.group is None or option.key in on_now:
            log.append(f'{option.key}: {"on" if option.key in on_now else "off"} - {option.title}')
    off_groups = {o.group for o in game_options.OPTIONS if o.group} - {game_options.BY_KEY[k].group for k in on_now}
    log += [f'{group}: off (every level)' for group in sorted(off_groups)]
    return current, image.to_bytes(), log


def memory_problems(output_dir: str, current: bytes, data: bytes) -> list[str]:
    """Lines for the characters a lower player memory level leaves without room (``memory_guard``)."""
    return memory_guard.option_problems(current, data, game_memory.folder_names(os.path.dirname(
        os.path.abspath(output_dir))))


def run(output_dir: str = OUTPUT_DIR, on=(), off=(), dry_run: bool = False, input_dir: str | None = None) -> list[str]:
    """Turn options on / off. A change that breaks Gecko code compatibility (``gecko_compat``), or a lower player
    memory level some character no longer fits (``memory_guard``), asks first; cancelled, it raises
    GameOptionsRunError and writes nothing."""
    return _run(output_dir, on, off, dry_run, input_dir)[2]


def _run(output_dir, on, off, dry_run, input_dir=None) -> tuple[bytes, bytes, list[str]]:
    """:func:`run`, returning :func:`build`'s ``(current, new, log)`` (a dry run records from it)."""
    opened: list = []
    current, data, log = build(output_dir, on, off, input_dir, opened)
    dat = opened[0] if opened else None
    if not dry_run and gecko_compat.breaks(current, data) and not gecko_compat.confirm('the game options'):
        raise GameOptionsRunError('cancelled: the game options would break Gecko code compatibility; '
                                      'nothing was written')
    over = memory_problems(output_dir, current, data) if data != current else []
    if over and not dry_run and not memory_guard.confirm('the player memory level', over):
        raise GameOptionsRunError('cancelled: a character would not fit the lower player memory; nothing was '
                                  'written')
    if dat is not None and (dat.pending or dat.grown) and not dry_run:
        try:
            log += roster_runner.commit(output_dir, data, dat, None)
        except roster_runner.RosterDevError as exc:
            raise GameOptionsRunError(str(exc)) from exc
    elif data != current and not dry_run:
        dol_path = os.path.join(output_dir, 'main.dol')
        tmp = dol_path + '.options_tmp'
        try:
            with open(tmp, 'wb') as f:
                f.write(data)
            os.replace(tmp, dol_path)
        except OSError:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    return current, data, log


def main(argv=None) -> int:
    slogger.configure()
    parser = argparse.ArgumentParser(description='Game options in 3_Output_Dat/main.dol (menu [8]).')
    parser.add_argument('--on', nargs='+', default=[], metavar='OPTION', help='turn these options on')
    parser.add_argument('--off', nargs='+', default=[], metavar='OPTION', help='turn these options off')
    parser.add_argument('--dry-run', action='store_true', help='run in memory, write nothing')
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        current, data, log = _run(args.output_dir, args.on, args.off, args.dry_run)
        if args.dry_run:
            root = os.path.dirname(os.path.abspath(args.output_dir))
            if gecko_compat.breaks(current, data):
                gecko_compat.record(root, 'the game options')
            over = memory_problems(args.output_dir, current, data)
            if over:
                memory_guard.record(root, 'the player memory level', [{'text': line} for line in over])
    except (RuntimeError, ValueError, OSError) as exc:
        slogger.error(str(exc), source=SOURCE)
        return 1
    for line in log:
        slogger.info(line, source=SOURCE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
