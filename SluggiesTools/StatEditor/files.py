"""The Stat Editor tab's files (no Dear PyGui): stat set files, the Sluggers Stat Editor's saves, patch notes.

**Stat set files** (``.slgstats``, JSON, format ``sluggies-stat-set`` v1) hold
values by character ID and field key, in the shape of the staged item
(``apply.stats_document``; chemistry per direction)::

    {"format": "sluggies-stat-set", "version": 1,
     "names": {"0x00": "Mario"},                  # for people reading the file, and for messages
     "characters": {"0x00": {"stats": {"speed": 60}, "chemistry": {"0x01": 2}}},
     "globals": {"speed": {"3": {"Fielding": 1.5}}},
     "trajectories": {"names": [...], "used": [...]}}

``save_set`` writes the values the tab shows (draft > pending) that differ from
the unedited roster, or every value; ``load_set`` sets a file's values as
drafts. No game file hash: a character the roster lacks is reported and
skipped. A ``star_boost`` table in a file is skipped with a line (the gameplay
settings own the star boosts).

**The editor's own saves** (``load_editor_save``): the text files the Sluggers
Stat Editor (Philenarion) writes with "Save changes", the full format first
(V4), else the older one (V3: chemistry, stats and trajectories). They list
every value of the 101 stock characters by position, so only the values that
differ from ``1_Input/main.dol`` are taken: loading a save does not undo the
roster's stats sources or other edits. Its star boost rows are skipped.
**This loader is frozen at Sluggers Stat Editor v4.4**: it reads what that
version and earlier ones write and is not updated for later ones.

**Patch notes** (``patch_notes``): the editor's ``patchMaker`` text, for every
character of the roster, with the names the game shows.

Deviations from the editor, on purpose:

* its patch notes never list a changed trajectory (the loop tests ``j==25``
  inside ``range(25)``); here each changed trajectory group is listed by name;
* its V4 check wants a whole number for a star handicap lead, although the
  editor itself writes ``1.0`` once the lead was edited; a decimal is read;
* star boosts are in neither the patch notes nor anything loaded.
"""

import json
import os
import re

try:
    from ..Roster import ids
    from . import apply, carry, fields, gecko, view
except ImportError:
    from Roster import ids
    from StatEditor import apply, carry, fields, gecko, view

EXTENSION = '.slgstats'
FORMAT = 'sluggies-stat-set'
VERSION = 1
GROUPS = fields.CHARACTER_GROUPS + ('chemistry',)
BOOSTS_SKIPPED = 'Star boosts skipped: they are edited in the Gameplay tab'
EDITOR_VERSION = 'v4.4'
SET_LOADED = 'Stat set loaded'
SAVE_LOADED = 'Data loaded'
V3_LOADED = 'V3 data loaded (chem, stats and traj)'


class StatFileError(ValueError):
    pass


def save_path(path: str) -> str:
    """``path`` with the stat set extension, unless it has one."""
    return path if os.path.splitext(path)[1] else path + EXTENSION


def _hex(cid: int) -> str:
    return f'0x{cid:02X}'


def _number(value):
    return fields.short(value) if isinstance(value, float) else value


def _count(n: int, one: str = 'value', many: str = 'values') -> str:
    return f'{n} {one if n == 1 else many}'


# -- stat set files ----------------------------------------------------------------------------------------------------

def set_document(snap: view.Snapshot, drafts: view.Drafts, traj: view.TrajGroups | None = None,
                 everything: bool = False) -> tuple[dict, int]:
    """The stat set document of what the tab shows and the number of values in it."""
    characters: dict[int, dict] = {}
    tables: dict[str, dict] = {}
    count = 0
    for cid in snap.ids:
        base = snap.vanilla.chars.get(cid, {})
        for f in fields.CHARACTER_FIELDS:
            value = view.shown(snap, drafts, cid, f)
            if everything or not view.same(f, value, base.get(f)):
                characters.setdefault(cid, {}).setdefault(f.group, {})[f.name] = _number(value)
                count += 1
    for (a, b) in sorted(snap.pending.chem):
        value = view.shown_chem(snap, drafts, a, b)
        if everything or value != snap.vanilla.chem.get((a, b)):
            characters.setdefault(a, {}).setdefault('chemistry', {})[b] = value
            count += 1
    for g in view.SHOWN_GLOBALS:
        if g not in snap.pending.globals:
            continue
        value = view.shown_global(snap, drafts, g)
        if everything or not view.same(g, value, snap.vanilla.globals.get(g)):
            tables.setdefault(g.table, {}).setdefault(g.row, {})[g.column] = _number(value)
            count += 1
    body = apply.stats_document(characters, tables)
    doc = {'format': FORMAT, 'version': VERSION,
           'names': {_hex(cid): snap.name(cid) for cid in sorted(characters)},
           'characters': body['characters'], 'globals': body['globals'],
           'trajectories': (traj or view.TrajGroups()).to_json()}
    return doc, count


def save_set(path: str, snap: view.Snapshot, drafts: view.Drafts, traj: view.TrajGroups | None = None,
             everything: bool = False) -> int:
    """Write a stat set file (module docstring): the shown values that differ from the unedited roster, or with
    ``everything`` every value. Returns the number of values written."""
    doc, count = set_document(snap, drafts, traj, everything)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return count


def _id(text, where: str) -> int:
    try:
        value = int(text, 16) if isinstance(text, str) and text.lower().startswith('0x') else None
    except ValueError:
        value = None
    if value is None or not 0 <= value <= 0xFE:
        raise StatFileError(f'{where}: {text!r} is not a character ID (e.g. "0x66")')
    return value


def _object(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise StatFileError(f'{where}: not an object')
    return value


def read_set(path: str) -> dict:
    """A stat set file's document, its header checked. Raises ``StatFileError``."""
    label = os.path.basename(path)
    try:
        with open(path, 'r', encoding='utf-8') as f:
            doc = json.load(f)
    except (OSError, ValueError) as exc:
        raise StatFileError(f'could not read {label}: {exc}') from exc
    if not isinstance(doc, dict) or doc.get('format') != FORMAT:
        found = doc.get('format') if isinstance(doc, dict) else None
        raise StatFileError(f'{label} is not a stat set file (format {found!r})')
    if doc.get('version') != VERSION:
        raise StatFileError(f'{label} has format version {doc.get("version")!r}; this Sluggies Tools reads version '
                            f'{VERSION}: update Sluggies Tools')
    return doc


def load_set(path: str, snap: view.Snapshot, drafts: view.Drafts) -> tuple[list[str], view.TrajGroups | None]:
    """Set a stat set file's values as drafts: the lines for the "Changes made" list, and the file's trajectory
    groups (None when it has none). The whole file is checked first: an unknown field or a value that cannot be
    stored raises ``StatFileError`` and sets nothing."""
    label = os.path.basename(path)
    doc = read_set(path)
    names = doc.get('names') if isinstance(doc.get('names'), dict) else {}
    todo: list[tuple] = []                                # ('field', ID, Field, value) / ('chem', a, b, value) / ...
    gone: dict[int, int] = {}
    absent = 0
    boosts = False
    for text, found in _object(doc.get('characters', {}), f'{label}, characters').items():
        where = f'{label}, {text}'
        cid = _id(text, where)
        here = cid in snap.pending.chars
        for group, values in _object(found, where).items():
            if group not in GROUPS:
                raise StatFileError(f'{where}: unknown group {group!r} (known: {", ".join(GROUPS)})')
            for key, value in _object(values, f'{where}, {group}').items():
                at = f'{where}, {group}.{key}'
                if group == 'chemistry':
                    other = _id(key, at)
                    problem = fields.CHEMISTRY.problem(value)
                    if problem:
                        raise StatFileError(f'{at}: {problem}')
                    missing = [c for c in (cid, other) if c not in snap.pending.chars]
                    if missing:
                        gone[missing[0]] = gone.get(missing[0], 0) + 1
                    else:
                        todo.append(('chem', cid, other, value))
                    continue
                try:
                    f = fields.character_field(group, key)
                except fields.FieldError as exc:
                    raise StatFileError(f'{where}: {exc}') from None
                problem = f.problem(value)
                if problem:
                    raise StatFileError(f'{at}: {problem}')
                if here:
                    todo.append(('field', cid, f, value))
                else:
                    gone[cid] = gone.get(cid, 0) + 1
    for table, rows in _object(doc.get('globals', {}), f'{label}, globals').items():
        where = f'{label}, globals.{table}'
        if table in carry.GAMEPLAY_TABLES:
            boosts = True
            continue
        if table not in fields.GLOBALS_BY_KEY:
            raise StatFileError(f'{where}: unknown global table (known: {", ".join(fields.GLOBALS_BY_KEY)})')
        for row, columns in _object(rows, where).items():
            for column, value in _object(columns, f'{where}[{row!r}]').items():
                try:
                    g = fields.global_field(table, row, column)
                except fields.FieldError as exc:
                    raise StatFileError(f'{label}: {exc}') from None
                problem = g.problem(value)
                if problem:
                    raise StatFileError(f'{where}[{row!r}][{column!r}]: {problem}')
                if g in snap.pending.globals:
                    todo.append(('global', g, value))
                else:
                    absent += 1
    forced = False
    for step in todo:
        if step[0] == 'field':
            view.set_value(snap, drafts, step[1], step[2], step[3])
        elif step[0] == 'chem':
            forced |= view.set_chem(snap, drafts, step[1], step[2], step[3])
        else:
            view.set_global(snap, drafts, step[1], step[2])
    lines = [f'{_count(len(todo))} loaded from {label}']
    if forced:
        lines.append(view.ONE_BYTE_NOTE)
    for cid, count in sorted(gone.items()):
        name = names.get(_hex(cid))
        who = f'{name} ({_hex(cid)})' if isinstance(name, str) and name else _hex(cid)
        lines.append(f'{who} is not in this roster: {_count(count)} skipped')
    if absent:
        lines.append(f'{_count(absent)} skipped: this main.dol does not hold {"it" if absent == 1 else "them"}')
    if boosts:
        lines.append(BOOSTS_SKIPPED)
    lines.append(SET_LOADED)
    traj = view.TrajGroups.from_json(doc['trajectories']) if isinstance(doc.get('trajectories'), dict) else None
    return lines, traj


# -- the Sluggers Stat Editor's save files (frozen at v4.4) ------------------------------------------------------------

STOCK = ids.STOCK_IDS                                    # 101 characters, in ID order
TRAJ_ROWS, TRAJ_COLUMNS = fields.TRAJ_ROWS, fields.TRAJ_COLUMNS
_INT = r'[0-9]+'
_FLOAT = r'-?[0-9]*\.?[0-9]+'
_UFLOAT = r'[0-9]*\.?[0-9]+'


def _block(row: str, rows: int) -> re.Pattern:
    return re.compile(f'^({row};){{{rows - 1}}}{row}$')


# The checks of loadChangesV4 / loadChangesV3 (editor.py v4.4), on a block's lines joined with ";", and their messages.
CHEM_CHECK = (_block(r'([012],){100}[012]', STOCK), 'corrupted chem data')
STAT_CHECK = (_block(f'({_INT},){{29}}{_INT}', STOCK), 'corrupted stat data')
TRAJ_CHECK = (_block(f'({_INT},){{24}}{_INT}', TRAJ_ROWS), 'corrupted traj data')
NAME_CHECK = (re.compile(r'^([a-zA-Z0-9\s]+,){5}[a-zA-Z0-9\s]+$'), 'corrupted traj data')
USED_CHECK = (re.compile(r'^([01],){5}[01]$'), 'corrupted traj data')
SIZE_CHECK = (_block(f'({_FLOAT},){{13}}{_FLOAT}', STOCK), 'corrupted size data')
PITCH_CHECK = (_block(f'({_UFLOAT},){{3}}{_FLOAT},{_UFLOAT}', STOCK), 'corrupted pitching data')
SPEED_CHECK = (_block(f'{_UFLOAT},{_UFLOAT}', fields.SPEED_STEPS), 'corrupted speed data')
TEAM_CHECK = (_block(r'(-?[0-9]+,){40}-?[0-9]+', len(fields.TEAM_LIST)), 'corrupted team stars data')
BOOST_CHECK = (_block(r'[^,;]+(,[^,;]+){3}', len(fields.STAR_BOOST_STATS_LIST)), 'corrupted star boost')
HANDICAP_CHECK = (_block(f'{_FLOAT},{_FLOAT}', 4), 'corrupted team stars handicap')        # module docstring
PARAMS_CHECK = (_block(f'({_INT},){{2}}{_INT}', 2), 'corrupted team stars handicap params')
# (key, lines, check) in file order; V3 is the first five.
SAVE_BLOCKS = (('chem', STOCK, CHEM_CHECK), ('stat', STOCK, STAT_CHECK), ('traj', TRAJ_ROWS, TRAJ_CHECK),
               ('name', 1, NAME_CHECK), ('used', 1, USED_CHECK), ('size', STOCK, SIZE_CHECK),
               ('pitch', STOCK, PITCH_CHECK), ('speed', fields.SPEED_STEPS, SPEED_CHECK),
               ('team', len(fields.TEAM_LIST), TEAM_CHECK), ('boost', len(fields.STAR_BOOST_STATS_LIST), BOOST_CHECK),
               ('handicap', 4, HANDICAP_CHECK), ('params', 2, PARAMS_CHECK))
V3_BLOCKS = 5


def _num(text: str):
    try:
        return int(text)
    except ValueError:
        return float(text)


def parse_editor_save(text: str, blocks: int = len(SAVE_BLOCKS)) -> tuple[dict | None, list[str]]:
    """``({block: rows of numbers (names: texts)}, [])`` for a save's text, or ``(None, messages)`` when a block
    fails its check. ``blocks``: ``V3_BLOCKS`` reads the older format."""
    lines = [line.rstrip('\r\n') for line in text.split('\n')]
    found: dict[str, list] = {}
    messages = []
    at = 0
    for key, count, (check, message) in SAVE_BLOCKS[:blocks]:
        rows = lines[at:at + count]
        at += count
        if not check.match(';'.join(rows)):
            messages.append(message)
            continue
        if key == 'name':
            found[key] = rows[0].split(',')
        elif key == 'boost':
            found[key] = [row.split(',') for row in rows]
        else:
            found[key] = [[_num(cell) for cell in row.split(',')] for row in rows]
    return (None, messages) if messages else (found, [])


def _vanilla_value(image, spec, address: int):
    return spec.unpack(image.read(address, spec.size)) if image.is_mapped(address, spec.size) else None


def load_editor_save(path: str, snap: view.Snapshot, drafts: view.Drafts,
                     vanilla_image) -> tuple[list[str], view.TrajGroups | None]:
    """Set the values of a Sluggers Stat Editor save that differ from ``vanilla_image`` (``1_Input/main.dol``) as
    drafts (module docstring): the lines for the "Changes made" list and the save's trajectory groups. Raises
    ``StatFileError`` for a file that is neither a V4 nor a V3 save; nothing is set then."""
    label = os.path.basename(path)
    if vanilla_image is None:
        raise StatFileError('loading a Stat Editor save needs the original main.dol in 1_Input: only the values '
                            'that differ from it are taken')
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError as exc:
        raise StatFileError(f'could not read {label}: {exc}') from exc
    lines = []
    save, problems = parse_editor_save(text)
    old = save is None
    if old:
        save, _older = parse_editor_save(text, V3_BLOCKS)
        if save is None:
            raise StatFileError(f'{label} is not a save file this loader reads ({", ".join(problems)}). It reads the '
                                f'saves of Sluggers Stat Editor {EDITOR_VERSION} and earlier versions only.')
        lines += problems
    taken = same = unfit = absent = 0
    forced = False

    def take(spec, value, base, put) -> None:
        nonlocal taken, same, unfit, absent
        if base is None:
            absent += 1
        elif spec.problem(value):
            unfit += 1
        elif view.same(spec, value, base):
            same += 1
        else:
            put(value)
            taken += 1

    stats = [f for f in fields.CHARACTER_FIELDS if f.group == 'stats']
    sizes = [f for f in fields.CHARACTER_FIELDS if f.group == 'size']
    pitching = [f for f in fields.CHARACTER_FIELDS if f.group == 'pitching']
    blocks = [('stat', stats)] + ([] if old else [('size', sizes), ('pitch', pitching)])
    for cid in range(STOCK):
        if cid not in snap.pending.chars:
            absent += 1
            continue
        for key, group in blocks:
            for f, value in zip(group, save[key][cid]):
                if f.kind != 'f32' and isinstance(value, float):
                    unfit += 1
                    continue
                take(f, value, _vanilla_value(vanilla_image, f, gecko.vanilla_address(cid, f)),
                     lambda v, cid=cid, f=f: view.set_value(snap, drafts, cid, f, v))
        for other, value in enumerate(save['chem'][cid]):
            if (cid, other) not in snap.pending.chem:
                absent += 1
                continue

            def put(v, cid=cid, other=other):
                nonlocal forced
                forced |= view.set_chem(snap, drafts, cid, other, v)
            take(fields.CHEMISTRY, value,
                 _vanilla_value(vanilla_image, fields.CHEMISTRY, gecko.vanilla_chem_address(cid, other)), put)

    def table(key: str, name: str, rows, columns) -> None:
        nonlocal unfit
        for row, values in zip(rows, save[key]):
            for column, value in zip(columns, values):
                g = fields.global_field(name, row, column)
                if g.kind != 'f32' and isinstance(value, float):
                    unfit += 1
                    continue
                base = _vanilla_value(vanilla_image, g, g.address) if g in snap.pending.globals else None
                take(g, value, base, lambda v, g=g: view.set_global(snap, drafts, g, v))

    table('traj', 'traj_heights', fields.numbered(TRAJ_ROWS), fields.numbered(TRAJ_COLUMNS))
    boosts = False
    if not old:
        table('speed', 'speed', fields.numbered(fields.SPEED_STEPS), fields.keys(fields.SPEED_LIST))
        table('team', 'team_stars', fields.keys(fields.TEAM_LIST), fields.keys(fields.STAR_EVENTS_LIST))
        table('handicap', 'star_handicap', fields.numbered(4), fields.numbered(2))
        table('params', 'handicap_params', fields.numbered(2), fields.numbered(3))
        boosts = _boosts_differ(save['boost'], vanilla_image)
    lines.append(f'{_count(taken)} taken from {label}; {_count(same)} left alone (as in the original game)')
    if forced:
        lines.append(view.ONE_BYTE_NOTE)
    if unfit:
        lines.append(f'{_count(unfit, "value does", "values do")} not fit '
                     f'{"its field and was" if unfit == 1 else "their fields and were"} skipped')
    if absent:
        lines.append(f'{_count(absent)} skipped: this main.dol does not hold {"it" if absent == 1 else "them"}')
    if boosts:
        lines.append(BOOSTS_SKIPPED)
    lines.append(V3_LOADED if old else SAVE_LOADED)
    traj = view.TrajGroups.from_json({'names': [name.strip() for name in save['name']],
                                      'used': [bool(u) for u in save['used'][0]]})
    return lines, traj


def _boosts_differ(rows, vanilla_image) -> bool:
    """Whether a save's star boost rows hold anything but the original game's values (unreadable ones count)."""
    for row, cells in zip(fields.keys(fields.STAR_BOOST_STATS_LIST), rows):
        for column, text in zip(fields.keys(fields.STAR_BOOST_LIST), cells):
            g = fields.global_field('star_boost', row, column)
            base = _vanilla_value(vanilla_image, g, g.address)
            try:
                value = _num(text)
                if g.kind != 'f32':
                    value = int(value) if float(value).is_integer() else value
            except ValueError:
                return True
            if base is None or g.problem(value) or not view.same(g, value, base):
                return True
    return False


# -- patch notes -------------------------------------------------------------------------------------------------------

CHEM_WORDS = (' anti-chem ', ' no chem ', ' chem ')


def _arrow(spec, old, new) -> str:
    return f'{fields.value_text(spec, old)} --> {fields.value_text(spec, new)}'


def patch_notes(snap: view.Snapshot, drafts: view.Drafts, traj: view.TrajGroups | None = None) -> str:
    """The patch notes of what the tab shows against the unedited roster, in the editor's ``patchMaker`` layout."""
    traj = traj or view.TrajGroups()
    out = ['Patch Notes']

    def section(title: str, body: list[str]) -> None:
        if body:
            out.extend(['', title, ''] + body)

    body = []
    for a in snap.ids:
        for b in snap.ids:
            value = view.shown_chem(snap, drafts, a, b)
            if value != snap.vanilla.chem.get((a, b), value):
                word = CHEM_WORDS[value] if 0 <= value < len(CHEM_WORDS) else f' chem {value} '
                body.append(f'{snap.name(a)}{word}{snap.name(b)}')
    section('Chem Changes', body)

    body = []
    prefix = {'stats': '', 'size': 'hitbox ', 'pitching': 'pitching '}
    order = [f for group in ('stats', 'size', 'pitching') for f in fields.CHARACTER_FIELDS if f.group == group]
    for cid in snap.ids:
        base = snap.vanilla.chars.get(cid, {})
        changes = []
        for f in order:
            value = view.shown(snap, drafts, cid, f)
            if f in base and not view.same(f, value, base[f]):
                changes.append(f'   {prefix[f.group]}{view.plain(f)} : {_arrow(f, base[f], value)}')
        if changes:
            body += [f'{snap.name(cid)} :'] + changes
    section('Stat Changes', body)

    def differs(g) -> bool:
        return (g in snap.pending.globals and g in snap.vanilla.globals
                and not view.same(g, view.shown_global(snap, drafts, g), snap.vanilla.globals[g]))

    body = [name for group, name in enumerate(traj.names)
            if any(differs(g) for kind in range(len(view.TRAJ_KINDS))
                   for g in view.table_fields('traj_heights', str(group * len(view.TRAJ_KINDS) + kind)))]
    section('Traj Changes', body)

    def rows(table: str, title: str, heads, labels) -> None:
        body = []
        for row, head in zip(fields.GLOBALS_BY_KEY[table].rows, heads):
            changes = [f'   {label} : {_arrow(g, snap.vanilla.globals[g], view.shown_global(snap, drafts, g))}'
                       for g, label in zip(view.table_fields(table, row), labels) if differs(g)]
            if changes:
                body += [f'{head} :'] + changes
        section(title, body)

    rows('speed', 'Speeds Changes', [str(i * 10) for i in range(fields.SPEED_STEPS)], fields.SPEED_LIST)
    rows('team_stars', 'Star Gain Changes', fields.TEAM_LIST, fields.STAR_EVENTS_LIST)
    rows('star_handicap', 'Star Gain Handicap Changes', view.HANDICAP_ROWS, view.HANDICAP_COLUMNS)
    return '\n'.join(out) + '\n'
