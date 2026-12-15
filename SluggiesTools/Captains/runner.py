"""Added captains command line (``start.py --captains`` / ``--captains-off``).

  runner.py --set CHARACTER:CAPTAIN [...] [--dry-run]   the added captains, in index order (12 and up): each a
                                                        character id and the id of the stock captain it borrows
                                                        from (logo, emblem, portrait, star gains, chance jingle,
                                                        batting preference), e.g. 0x1C:0x04
  runner.py --off [--dry-run]                           the game's own captain table again
  runner.py                                             list the game's captains

Only ``3_Output_Dat/main.dol`` is written. The list replaces the one in the game; teams name their captain by
character, so reordering it changes no team file. Adding the first captain to a DOL with the stock memory layout
adds the DOL sections, which breaks Gecko code compatibility and asks first.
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
    from ..GameOptions import game_options
    from . import carry, table
except ImportError:
    import gecko_compat
    from Dol import dolfile
    from GameOptions import game_options
    from Captains import carry, table

SOURCE = 'captains'
ROOT = os.path.normpath(os.path.join(_TOOLS_DIR, '..'))
OUTPUT_DIR = os.path.join(ROOT, '3_Output_Dat')
INPUT_DIR = os.path.join(ROOT, '1_Input')
WHAT = 'the added captains'


class CaptainRunError(RuntimeError):
    pass


def _image(path: str) -> dolfile.DolImage | None:
    if not os.path.isfile(path):
        return None
    with open(path, 'rb') as f:
        return dolfile.DolImage(f.read())


def build(image: dolfile.DolImage, added, vanilla: dolfile.DolImage | None = None) -> list[str]:
    """Make ``added`` the added captains of ``image`` (empty: off). In memory; returns log lines. A character the
    game does not have is refused."""
    added = table.check(added)
    _kept, missing = carry.split(image, added)
    if missing:
        raise CaptainRunError('the game has no character ' + ', '.join(f'0x{c.character:02X}' for c in missing)
                              + ' (a Mii cannot be a captain)')
    log = table.apply(image, added)
    if not added:
        log += game_options.remove(image, [], vanilla)       # drops or rebuilds sections that hold no roster
    return log


def run(output_dir: str = OUTPUT_DIR, added=(), dry_run: bool = False,
        input_dir: str = INPUT_DIR) -> tuple[bytes, bytes, list[str]]:
    """``build`` on ``output_dir``'s ``main.dol``, then write it (not with ``dry_run``). Returns ``(main.dol
    before, after, log)``. A change that breaks Gecko code compatibility asks first; cancelled, it raises."""
    dol_path = os.path.join(output_dir, 'main.dol')
    image = _image(dol_path)
    if image is None:
        raise CaptainRunError(f'{dol_path} is missing: run the normal pipeline first (menu [1])')
    current = image.to_bytes()
    log = build(image, added, _image(os.path.join(input_dir, 'main.dol')))
    data = image.to_bytes()
    if dry_run or data == current:
        return current, data, log
    if gecko_compat.breaks(current, data) and not gecko_compat.confirm(WHAT):
        raise CaptainRunError('cancelled: the added captains would break Gecko code compatibility; nothing was '
                              'written')
    tmp = dol_path + '.captains_tmp'
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, dol_path)
    except OSError:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return current, data, log


def status(output_dir: str = OUTPUT_DIR) -> list[str]:
    image = _image(os.path.join(output_dir, 'main.dol'))
    if image is None:
        return [f'{os.path.join(output_dir, "main.dol")} is missing']
    added = table.detect(image) or []
    ids = table.read_table(image)
    lines = [f'captains: {len(ids)} ({len(added)} added)']
    for index, cid in enumerate(ids):
        extra = '' if index < table.STOCK_COUNT else \
            f', borrows from captain {added[index - table.STOCK_COUNT].source} ' \
            f'(0x{ids[added[index - table.STOCK_COUNT].source]:02X})'
        lines.append(f'  {index:2d}: 0x{cid:02X}{extra}')
    return lines


def parse(items) -> list[table.Captain]:
    """``CHARACTER:CAPTAIN`` items (ids, hex or decimal) -> the list; the captain is one of the twelve by id."""
    out = []
    for item in items:
        try:
            character, source = (int(part, 0) for part in item.split(':'))
        except ValueError:
            raise CaptainRunError(f'{item!r}: expected CHARACTER:CAPTAIN, two character ids such as 0x1C:0x04') \
                from None
        if source not in table.STOCK:
            raise CaptainRunError(f'{item!r}: 0x{source:02X} is not one of the game\'s twelve captains ('
                                  + ', '.join(f'0x{c:02X}' for c in table.STOCK) + ')')
        out.append(table.Captain(character, table.STOCK.index(source)))
    return out


def main(argv=None) -> int:
    slogger.configure()
    parser = argparse.ArgumentParser(description='Added captains in 3_Output_Dat/main.dol.')
    parser.add_argument('--set', nargs='+', metavar='CHARACTER:CAPTAIN', help='the added captains, in index order')
    parser.add_argument('--off', action='store_true', help='the game\'s own captain table again')
    parser.add_argument('--dry-run', action='store_true', help='run in memory, write nothing')
    parser.add_argument('--output-dir', default=OUTPUT_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.set and args.off:
            raise CaptainRunError('--set and --off cannot be combined')
        if not args.set and not args.off:
            lines = status(args.output_dir)
        else:
            current, data, lines = run(args.output_dir, parse(args.set or ()), args.dry_run)
            if args.dry_run and gecko_compat.breaks(current, data):
                gecko_compat.record(os.path.dirname(os.path.abspath(args.output_dir)), WHAT)
    except (RuntimeError, ValueError, OSError) as exc:
        slogger.error(str(exc), source=SOURCE)
        return 1
    for line in lines:
        slogger.info(line, source=SOURCE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
