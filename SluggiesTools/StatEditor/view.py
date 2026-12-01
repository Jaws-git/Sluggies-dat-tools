"""What the GUI's Stat Editor tab shows (no Dear PyGui): values, marks, drafts, bulk edits and the staged item.

A ``Snapshot`` holds the roster's characters (``Chemistry/read.Character``)
and three ``Layer``s, all read from the game files (no built-in values):

* ``current``: ``3_Output_Dat/main.dol`` (without it the tab shows
  ``1_Input`` read-only, ``readonly``);
* ``vanilla``: what the roster holds without stat edits (``layout``'s
  baseline rows from ``1_Input/main.dol`` for the characters, ``1_Input`` for
  the global tables): the reset target and the "changed" mark;
* ``pending``: ``current`` with the pending stat items written on top
  (``apply.prepare`` in staging order), then the pending pastes.

A ``Layer`` has the per-character values by ``fields.Field``, the global
values by ``fields.GlobalField`` (without the tables the gameplay settings own,
``carry.GAMEPLAY_TABLES``: the star boosts) and the chemistry per direction,
``{(a, b): a towards b}``, a character's chemistry with itself included.

On top of them the tab keeps ``Drafts``: values changed in the tab but not
staged. A cell shows draft > pending > current; its mark is ``DRAFT``,
``PENDING`` (Patch Game will change it) or ``CHANGED`` (differs from the
unedited roster).

Every bulk edit only sets drafts and returns the lines for the tab's "Changes
made" list, worded as the Sluggers Stat Editor words them. The chemistry
between a stock and a new character is one byte in the game
(``carry.chem_address``): setting one direction sets both, and the edit says
so.

``document`` turns the drafts into the staged item (``apply.stats_document``,
item ``stats:<file>``). The tab keeps one such item in the pending list: a new
one also holds the earlier one's keys, each with the value the tab shows now,
so that it can take the earlier one's place at the end of the staging order.

Deviations from the editor, on purpose: "Force precharge" works (the editor
compares a method with a text there, so it never applies), and the handicap
parameters are computed for both rows (the editor writes the first row twice).
"""

import json
import os
import re
from dataclasses import dataclass, field

try:
    from ..Chemistry import read
    from ..Dol import dolfile
    from ..Gameplay.view import load_image
    from ..Roster import datfile, ids
    from . import apply, bridge, carry, fields, groups
except ImportError:
    from Chemistry import read
    from Dol import dolfile
    from Gameplay.view import load_image
    from Roster import datfile, ids
    from StatEditor import apply, bridge, carry, fields, groups

DRAFT, PENDING, CHANGED = 'draft', 'pending', 'changed'
SHOWN_GLOBALS = tuple(g for g in fields.GLOBAL_FIELDS if g.table not in carry.GAMEPLAY_TABLES)
ORIGIN = 'stat_editor_tab'                             # the staged document's "origin"
ITEM_STEM = 'stat_values'                              # the staged files: _gui/stat/stat_values_<n>.json
EVERYONE = 'Everyone'
BAD, NEUTRAL, GOOD = read.BAD, read.NEUTRAL, read.GOOD
RESET = 'reset'                                        # a global chemistry change's "back to the unedited roster"
ONE_BYTE_NOTE = ('Note: chemistry between a stock and a new character is one value in the game, so both directions '
                 'were set')


@dataclass
class Layer:
    chars: dict = field(default_factory=dict)          # {ID: {Field: value}}
    globals: dict = field(default_factory=dict)        # {GlobalField: value}
    chem: dict = field(default_factory=dict)           # {(a, b): the byte of a towards b}


@dataclass
class Snapshot:
    characters: list = field(default_factory=list)     # read.Character, in ID order
    current: Layer = field(default_factory=Layer)
    vanilla: Layer = field(default_factory=Layer)
    pending: Layer = field(default_factory=Layer)
    readonly: bool = True
    source: str = ''                                    # what the values come from (the tab's status line)
    error: str | None = None                            # the pending items could not be read / checked
    warnings: list = field(default_factory=list)        # of the pending items' check
    moved: bool = False                                 # a roster run moved the per-ID tables (no Gecko export)

    @property
    def usable(self) -> bool:
        return bool(self.characters)

    @property
    def ids(self) -> list[int]:
        return [c.id for c in self.characters]

    def names(self) -> dict[int, str]:
        if getattr(self, '_names_for', None) != len(self.characters):
            self._names, self._names_for = groups.names(self.characters), len(self.characters)
        return self._names

    def name(self, cid: int) -> str:
        return self.names().get(cid, f'0x{cid:02X}')


@dataclass
class Drafts:
    chars: dict = field(default_factory=dict)          # {(ID, Field): value}
    globals: dict = field(default_factory=dict)        # {GlobalField: value}
    chem: dict = field(default_factory=dict)           # {(a, b): value}

    def __len__(self) -> int:
        return len(self.chars) + len(self.globals) + len(self.chem)

    def clear(self) -> None:
        self.chars.clear()
        self.globals.clear()
        self.chem.clear()


# -- reading -----------------------------------------------------------------------------------------------------------

def _dat(path: str | None):
    try:
        return datfile.DatFile(path) if path and os.path.isfile(path) else None
    except OSError:
        return None


def _values(row_of) -> dict:
    """``{Field: value}`` of one character; ``row_of(table)``: its row's bytes."""
    rows: dict[str, bytes] = {}
    out = {}
    for f in fields.CHARACTER_FIELDS:
        if f.table not in rows:
            rows[f.table] = row_of(f.table)
        out[f] = f.unpack(rows[f.table][f.offset:f.offset + f.size])
    return out


def _globals(image: dolfile.DolImage) -> dict:
    return {g: g.unpack(image.read(g.address, g.size)) for g in SHOWN_GLOBALS if image.is_mapped(g.address, g.size)}


def read_layer(image: dolfile.DolImage, place: carry.Placement) -> Layer:
    """The values ``image`` holds."""
    layer = Layer(globals=_globals(image), chem=read.directional(image, place))
    for cid in place.present:
        layer.chars[cid] = _values(lambda table, cid=cid: image.read(place.layouts[table].row_address(cid),
                                                                     place.layouts[table].row_size))
        layer.chem[(cid, cid)] = image.read(carry.chem_address(cid, cid, place.layouts, place.matrix), 1)[0]
    return layer


def baseline_layer(vanilla: dolfile.DolImage, place: carry.Placement) -> Layer:
    """The values the roster of ``place`` holds without stat edits (``vanilla``: ``1_Input/main.dol``)."""
    rows = bridge.baseline_rows(vanilla, place.roster)
    matrix = bridge.new_by_new_baseline(vanilla, place.roster) if place.roster.new else None
    layer = Layer(globals=_globals(vanilla), chem=read.baseline(vanilla, place))
    for cid in place.present:
        layer.chars[cid] = _values(lambda table, cid=cid: rows[table][cid])
        if cid < ids.STOCK_IDS:
            layer.chem[(cid, cid)] = rows['stats'][cid][fields.chemistry_offset(cid)]
        else:
            layer.chem[(cid, cid)] = matrix[(cid - ids.FIRST_NEW) * (carry.NEW_X_NEW + 1)]
    return layer


def copy_layer(layer: Layer) -> Layer:
    return Layer({cid: dict(values) for cid, values in layer.chars.items()}, dict(layer.globals), dict(layer.chem))


def apply_pastes(pending: Layer, current: Layer, pastes) -> None:
    """Write the pending pastes onto ``pending``: the target gets its source's fields and its chemistry with every
    other character, both directions (``apply``'s ``Copy``: the pair of target and source stays, the source's
    chemistry with itself becomes the target's)."""
    for target, source in pastes:
        if target == source or target not in current.chars or source not in current.chars:
            continue
        pending.chars[target] = dict(current.chars[source])
        for other in current.chars:
            if other == target:
                continue
            if other == source:
                pending.chem[(target, target)] = current.chem[(source, source)]
                continue
            pending.chem[(target, other)] = current.chem[(source, other)]
            pending.chem[(other, target)] = current.chem[(other, source)]


def item_label(item: str) -> str:
    parsed = apply.parse_item(item)
    if isinstance(parsed, apply.Reset):
        return f'clearing the stat edits of 0x{parsed.cid:02X}'
    if isinstance(parsed, apply.Chemistry):
        return f'the chemistry edits ({os.path.basename(parsed.path)})'
    if isinstance(parsed, apply.Copy):
        return f'the pasted stat values ({os.path.basename(parsed.path)})'
    if isinstance(parsed, apply.Stats):
        return f'the stat values ({os.path.basename(parsed.path)})'
    return os.path.basename(parsed)


def snapshot(output_dol: str, input_dol: str, items=(), output_dat: str | None = None,
             input_dat: str | None = None, pastes=()) -> Snapshot:
    """The layers for the tab (module docstring). ``items``: the pending ``--apply-stat-edits`` items in staging
    order; ``pastes``: the pending pastes as ``(target, source)``. The DAT paths give the names (optional)."""
    out, vanilla = load_image(output_dol), load_image(input_dol)
    snap = Snapshot()
    shown, dat_path = (out, output_dat) if out is not None else (vanilla, input_dat)
    if shown is None:
        snap.source = 'No main.dol in 3_Output_Dat or 1_Input: nothing to show.'
        return snap
    try:
        place = carry.placement(shown)
        if place is None:
            snap.source = 'main.dol does not hold the stat tables where Sluggies Tools expects them.'
            return snap
        try:
            snap.characters = read.characters(shown, _dat(dat_path), place)
        except (datfile.DatFileError, OSError, ValueError, KeyError, IndexError):
            snap.characters = read.characters(shown, None, place)     # a DAT without the names where expected
        snap.current = read_layer(shown, place)
    except (bridge.BridgeError, dolfile.DolError) as exc:
        snap.characters = []
        snap.source = f'The roster of main.dol cannot be read: {exc}'
        return snap
    snap.moved = any(t.moved for t in place.layouts.values())
    snap.vanilla = copy_layer(snap.current)
    if vanilla is not None:
        try:
            snap.vanilla = baseline_layer(vanilla, place)
        except (bridge.BridgeError, dolfile.DolError, ValueError, IndexError):
            pass                                          # a 1_Input DOL that is not the stock game: no "changed" marks
    snap.pending = copy_layer(snap.current)
    if out is None:
        snap.source = '3_Output_Dat/main.dol is missing: showing 1_Input/main.dol read-only. Run the export first.'
        return snap
    snap.readonly = False
    snap.source = 'Values as 3_Output_Dat/main.dol holds them.'
    if items:
        try:
            names = snap.names()
            documents = [apply.load_item(item) for item in items]
            staged = dolfile.DolImage(out.to_bytes())
            prepared = apply.prepare(out, documents, [item_label(i) for i in items], names, vanilla)
            apply.write(staged, prepared)
            snap.pending = read_layer(staged, place)
            snap.warnings = list(prepared.warnings)
        except (apply.EditFileError, bridge.BridgeError, OSError, ValueError) as exc:
            snap.error = f'The pending stat edits cannot be read: {exc}'
    apply_pastes(snap.pending, snap.current, pastes)
    return snap


# -- values and marks --------------------------------------------------------------------------------------------------

def same(spec: fields.Value, a, b) -> bool:
    """Whether ``a`` and ``b`` store the same bytes (an f32 typed as 1.1 is the stored 1.1)."""
    if a is None or b is None:
        return a is b
    try:
        return spec.pack(a) == spec.pack(b)
    except (ValueError, OverflowError):
        return False


def shown(snap: Snapshot, drafts: Drafts, cid: int, f: fields.Field):
    key = (cid, f)
    return drafts.chars[key] if key in drafts.chars else snap.pending.chars[cid][f]


def set_value(snap: Snapshot, drafts: Drafts, cid: int, f: fields.Field, value) -> None:
    """A changed value: a draft unless the cell shows it already without one."""
    if cid not in snap.pending.chars:
        return
    if same(f, value, snap.pending.chars[cid][f]):
        drafts.chars.pop((cid, f), None)
    else:
        drafts.chars[(cid, f)] = value


def shown_global(snap: Snapshot, drafts: Drafts, g: fields.GlobalField):
    return drafts.globals[g] if g in drafts.globals else snap.pending.globals.get(g)


def set_global(snap: Snapshot, drafts: Drafts, g: fields.GlobalField, value) -> None:
    if g not in snap.pending.globals:
        return
    if same(g, value, snap.pending.globals[g]):
        drafts.globals.pop(g, None)
    else:
        drafts.globals[g] = value


def shown_chem(snap: Snapshot, drafts: Drafts, a: int, b: int) -> int:
    return drafts.chem[(a, b)] if (a, b) in drafts.chem else snap.pending.chem.get((a, b), NEUTRAL)


def one_byte(a: int, b: int) -> bool:
    """The chemistry of ``a`` and ``b`` is one byte for both directions (a stock and a new character)."""
    return (a < ids.STOCK_IDS) != (b < ids.STOCK_IDS)


def set_chem(snap: Snapshot, drafts: Drafts, a: int, b: int, value: int, both: bool = False) -> bool:
    """``a`` towards ``b`` (with ``both`` also ``b`` towards ``a``) becomes ``value``; True when the other direction
    was set although ``both`` is False (``one_byte``)."""
    forced = not both and a != b and one_byte(a, b)
    for pair in ((a, b), (b, a)) if (both or forced) and a != b else ((a, b),):
        if pair not in snap.pending.chem:
            continue
        if snap.pending.chem[pair] == value:
            drafts.chem.pop(pair, None)
        else:
            drafts.chem[pair] = value
    return forced


def _mark(spec, draft: bool, later, now, unedited) -> str | None:
    if draft:
        return DRAFT
    if not same(spec, later, now):
        return PENDING
    if unedited is not None and not same(spec, later, unedited):
        return CHANGED
    return None


_STRENGTH = {DRAFT: 3, PENDING: 2, CHANGED: 1, None: 0}


def mark(snap: Snapshot, drafts: Drafts, members, f: fields.Field) -> str | None:
    """The strongest mark of ``f`` among the characters ``members``."""
    best = None
    for cid in members:
        if cid not in snap.pending.chars:
            continue
        found = _mark(f, (cid, f) in drafts.chars, snap.pending.chars[cid][f], snap.current.chars[cid][f],
                      snap.vanilla.chars.get(cid, {}).get(f))
        if _STRENGTH[found] > _STRENGTH[best]:
            best = found
    return best


def mark_global(snap: Snapshot, drafts: Drafts, g: fields.GlobalField) -> str | None:
    if g not in snap.pending.globals:
        return None
    return _mark(g, g in drafts.globals, snap.pending.globals[g], snap.current.globals[g], snap.vanilla.globals.get(g))


def tooltip(snap: Snapshot, drafts: Drafts, g: fields.GlobalField) -> str:
    """``unedited: 95 / game: 50 / pending: 60 / changed, not staged: 70`` (only the layers that differ)."""
    def text(value):
        return str(fields.short(value))
    now, later, base = snap.current.globals.get(g), snap.pending.globals.get(g), snap.vanilla.globals.get(g)
    parts = [f'unedited: {text(base)}' if base is not None else 'unedited: ?']
    if now is not None and not same(g, now, base):
        parts.append(f'game: {text(now)}')
    if later is not None and not same(g, later, now):
        parts.append(f'pending: {text(later)}')
    if g in drafts.globals:
        parts.append(f'changed, not staged: {text(drafts.globals[g])}')
    return '  /  '.join(parts)


def prune_drafts(snap: Snapshot, drafts: Drafts) -> None:
    """Drop drafts the game or the pending edits hold already, and those of IDs the roster no longer has."""
    for key in [k for k, v in drafts.chars.items()
                if k[0] not in snap.pending.chars or same(k[1], v, snap.pending.chars[k[0]][k[1]])]:
        del drafts.chars[key]
    for g in [g for g, v in drafts.globals.items()
              if g not in snap.pending.globals or same(g, v, snap.pending.globals[g])]:
        del drafts.globals[g]
    for pair in [p for p, v in drafts.chem.items() if snap.pending.chem.get(p) in (None, v)]:
        del drafts.chem[pair]


# -- group reads -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class GroupValue:
    """One field over several characters: its lowest and highest value, or ``mixed`` for a dropdown field whose
    values differ."""
    low: object = None
    high: object = None
    mixed: bool = False

    @property
    def single(self) -> bool:
        return not self.mixed and self.low == self.high


def group_value(snap: Snapshot, drafts: Drafts, members, f: fields.Field) -> GroupValue | None:
    values = [shown(snap, drafts, cid, f) for cid in members if cid in snap.pending.chars]
    if not values:
        return None
    if fields.choices(f) is not None and len(set(values)) > 1:
        return GroupValue(mixed=True)
    return GroupValue(min(values), max(values))


def group_text(f: fields.Field, value: GroupValue | None) -> str:
    """What the tab's input shows: the value, ``low - high`` for a number that differs, nothing for a dropdown that
    differs (the editor's ``statDisplay``)."""
    if value is None or value.mixed:
        return ''
    if value.single:
        return fields.value_text(f, value.low)
    return f'{fields.short(value.low)} - {fields.short(value.high)}'


def is_captain(snap: Snapshot, drafts: Drafts, members) -> bool:
    """Every one of ``members`` is a captain (the star swing is only offered then)."""
    found = group_value(snap, drafts, members, fields.character_field('stats', fields.CAPTAIN))
    return found is not None and found.single and found.low == 1


def precharge(value) -> bool | None:
    """Whether a pitching "charge" value starts the pitch precharged; None for no single value."""
    return None if value is None else value < fields.PRECHARGE_BELOW


def final_sizes(scale, percents: dict) -> dict:
    """The catch ranges and hitbox sizes in game units (the editor's "Final Value"): the gameplay size scale times
    the field's percent; the line drive dive height is at least 2.5. ``percents``: ``{size field: value}``."""
    out = {}
    for f, percent in percents.items():
        value = round(float(scale) * float(percent) * 0.01, 4)
        out[f] = max(value, 2.5) if f.index == 9 else value
    return out


# -- wording -----------------------------------------------------------------------------------------------------------

def join(words) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    words = list(words)
    return words[0] if len(words) == 1 else ', '.join(words[:-1]) + ' and ' + words[-1] if words else ''


def possessive(name: str) -> str:
    """``Mario's``, ``Yoshis'``."""
    return name + "'" if name.endswith('s') else name + "'s"


def plain(f) -> str:
    """A field's name as the editor's lists have it (without the ``#index`` of a repeated one)."""
    return f.name.split('#', 1)[0]


def _who(who: str) -> str:
    return who if who == EVERYONE else possessive(who)


# -- per-character edits -----------------------------------------------------------------------------------------------

def change(snap: Snapshot, drafts: Drafts, members, values: dict, who: str, force_precharge: bool | None = None,
           verb: str = 'changed') -> list[str]:
    """Set ``values`` (``{Field: value}``) for every one of ``members``. ``force_precharge`` (with the pitching
    "charge" among them): each character keeps its own charge, lowered to 7 (True) or raised to 8 (False) where it
    is on the other side."""
    if not values:
        return []
    for cid in members:
        for f, value in values.items():
            if force_precharge is not None and f.group == 'pitching' and f.name == 'charge':
                own = shown(snap, drafts, cid, f)
                value = (min(own, fields.PRECHARGE_BELOW - 1) if force_precharge
                         else max(own, fields.PRECHARGE_BELOW))
            set_value(snap, drafts, cid, f, value)
    return [f'{_who(who)} {join(plain(f) for f in values)} {verb}']


def reset(snap: Snapshot, drafts: Drafts, members, chosen, who: str, what: str | None = None) -> list[str]:
    """Put ``chosen`` (fields) of ``members`` back to the unedited roster's values. ``what``: the line's wording for
    a whole group of fields (``all stats``), instead of the list of names."""
    chosen = list(chosen)
    if not chosen:
        return []
    for cid in members:
        base = snap.vanilla.chars.get(cid)
        if base is None:
            continue
        for f in chosen:
            set_value(snap, drafts, cid, f, base[f])
    return [f'{_who(who)} {what or join(plain(f) for f in chosen)} reset']


def fields_of(*names: str) -> list[fields.Field]:
    """The fields of the groups ``names`` (``stats``, ``pitching``, ``size``), in the editor's order."""
    return [f for f in fields.CHARACTER_FIELDS if f.group in names]


# -- global tables -----------------------------------------------------------------------------------------------------

def table_fields(table: str, row: str | None = None, column: str | None = None) -> list[fields.GlobalField]:
    return [g for g in SHOWN_GLOBALS if g.table == table and row in (None, g.row) and column in (None, g.column)]


def reset_globals(snap: Snapshot, drafts: Drafts, chosen) -> int:
    """Put the global fields ``chosen`` back to ``1_Input``'s values; how many the tab showed differently."""
    count = 0
    for g in chosen:
        if g in snap.vanilla.globals and g in snap.pending.globals:
            count += not same(g, shown_global(snap, drafts, g), snap.vanilla.globals[g])
            set_global(snap, drafts, g, snap.vanilla.globals[g])
    return count


TRAJ_SETS = ('Far Inside', 'Inside', 'Sweet Spot', 'Outside', 'Far Outside')       # five heights each
TRAJ_HEIGHTS = ('Highest', 'High', 'Middle', 'Low', 'Lowest')
TRAJ_KINDS = ('Human Slap', 'AI Slap', 'Human Charge', 'AI Charge')               # a group's four rows
TRAJ_NAME = re.compile(r'^[a-zA-Z\s0-9]+$')


def traj_field(group: int, kind: int, side: int, height: int) -> fields.GlobalField:
    return fields.global_field('traj_heights', str(group * len(TRAJ_KINDS) + kind),
                               str(side * len(TRAJ_HEIGHTS) + height))


def traj_fix(values) -> list[int]:
    """A set of five heights as the game reads it: the chances count up to 100, what goes past it is cut, and the
    last one takes what is missing (the editor's ``changeTraj``)."""
    out, total = [], 0
    for value in values:
        value = max(0, min(int(value), 100 - total))
        out.append(value)
        total += value
    if total < 100:
        out[-1] += 100 - total
    return out


def traj_normalize(snap: Snapshot, drafts: Drafts, group: int) -> int:
    """``traj_fix`` on every set of a trajectory group; how many values it changed."""
    changed = 0
    for kind in range(len(TRAJ_KINDS)):
        for side in range(len(TRAJ_SETS)):
            cells = [traj_field(group, kind, side, h) for h in range(len(TRAJ_HEIGHTS))]
            now = [shown_global(snap, drafts, g) for g in cells]
            if None in now:
                continue
            for g, old, new in zip(cells, now, traj_fix(now)):
                if old != new:
                    set_global(snap, drafts, g, new)
                    changed += 1
    return changed


@dataclass
class TrajGroups:
    """The trajectory groups' names and which of them the Stats sub-tab offers. The game stores neither: they are
    kept in ``_gui/stat/trajectories.json`` and in stat set files."""
    names: list = field(default_factory=lambda: list(fields.TRAJ_GROUP_LIST))
    used: list = field(default_factory=lambda: [i < fields.TRAJ_GROUPS_USED for i in range(len(fields.TRAJ_GROUP_LIST))])

    def offered(self) -> list[tuple[int, str]]:
        return [(i, name) for i, name in enumerate(self.names) if self.used[i]]

    def rename(self, index: int, name: str) -> str | None:
        """Rename a group; the reason it is refused, or None."""
        name = name.strip()
        if not TRAJ_NAME.match(name):
            return 'Name can only contain letters, numbers and spaces'
        if name in self.names:
            return 'There is already a trajectory with that name'
        self.names[index] = name
        return None

    def to_json(self) -> dict:
        return {'names': list(self.names), 'used': [bool(u) for u in self.used]}

    @classmethod
    def from_json(cls, doc) -> 'TrajGroups':
        out = cls()
        count = len(out.names)
        if isinstance(doc, dict):
            named, used = doc.get('names'), doc.get('used')
            if (isinstance(named, list) and len(named) == count and len(set(named)) == count
                    and all(isinstance(n, str) and TRAJ_NAME.match(n) for n in named)):
                out.names = list(named)
            if isinstance(used, list) and len(used) == count:
                out.used = [i < fields.TRAJ_GROUPS_USED or bool(u) for i, u in enumerate(used)]
        return out


def load_traj_groups(path: str) -> TrajGroups:
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return TrajGroups.from_json(json.load(f))
    except (OSError, ValueError):
        return TrajGroups()


def save_traj_groups(path: str, traj: TrajGroups) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(traj.to_json(), f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def traj_users(snap: Snapshot, drafts: Drafts, group: int) -> list[int]:
    """The characters whose trajectory is ``group`` (a group that is switched off should have none)."""
    f = fields.character_field('stats', 'traj')
    return [cid for cid in snap.ids if shown(snap, drafts, cid, f) == group]


HANDICAP_ROWS = ('1st', '2nd', '3rd', '4th')
HANDICAP_COLUMNS = ('Lead By', 'Multiply By')


def handicap_leads(snap: Snapshot, drafts: Drafts) -> list:
    return [shown_global(snap, drafts, fields.global_field('star_handicap', str(i), '0'))
            for i in range(len(HANDICAP_ROWS))]


def handicap_order_problem(leads) -> str | None:
    """The star handicap leads must come as the positive ones first, then the negative ones."""
    negative = False
    for lead in leads:
        if lead is None:
            continue
        if lead < 0:
            negative = True
        elif lead > 0 and negative:
            return 'Handicaps need to be ordered, positive then negative'
    return None


def handicap_params(leads) -> list[list[int]]:
    """The six code parameters for a set of leads: how many are not negative, and how many are (module docstring:
    both rows, unlike the editor)."""
    positive = sum(1 for lead in leads if lead is not None and lead >= 0)
    negative = len(leads) - positive
    last = max(positive + negative - 1, 0)
    return [[positive, max(positive - 1, 0) * 8, max(positive - 1, 0)], [negative, last * 8, last]]


def fit_handicap_params(snap: Snapshot, drafts: Drafts) -> None:
    for i, row in enumerate(handicap_params(handicap_leads(snap, drafts))):
        for j, value in enumerate(row):
            set_global(snap, drafts, fields.global_field('handicap_params', str(i), str(j)), value)


# -- chemistry tools ---------------------------------------------------------------------------------------------------

CHEM_NAMES = {BAD: 'bad', NEUTRAL: 'neutral', GOOD: 'good'}


def chem_between(snap: Snapshot, drafts: Drafts, sources, targets, both: bool) -> int | None:
    """The one chemistry value of ``sources`` towards ``targets`` (with ``both``: and back), None when they differ
    (the colour of the editor's "to / with")."""
    found = set()
    for a in sources:
        for b in targets:
            found.add(shown_chem(snap, drafts, a, b))
            if both:
                found.add(shown_chem(snap, drafts, b, a))
    return found.pop() if len(found) == 1 else None


def chem_recap(snap: Snapshot, drafts: Drafts, members) -> list[tuple[int, int | None]]:
    """``(other ID, value)`` for every character ``members`` do not all hold neutral towards (None: their values
    differ): the editor's "Selected character/group chems"."""
    out = []
    for other in snap.ids:
        found = {shown_chem(snap, drafts, cid, other) for cid in members}
        value = found.pop() if len(found) == 1 else None
        if value != NEUTRAL:
            out.append((other, value))
    return out


def _everyone(snap: Snapshot, with_miis: bool) -> list[int]:
    return [c.id for c in snap.characters if with_miis or not c.mii]


def _except(with_miis: bool) -> str:
    return ' ' if with_miis else ' (except miis) '


def _apply_chem(snap: Snapshot, drafts: Drafts, pairs, value, both: bool) -> list[str]:
    """Set (``value`` a number) or reset (``RESET``) the directed ``pairs``; the one-byte note when it applies."""
    forced = 0
    for a, b in pairs:
        if value == RESET:
            for x, y in ((a, b), (b, a)) if both and a != b else ((a, b),):
                if (x, y) in snap.vanilla.chem:
                    forced += set_chem(snap, drafts, x, y, snap.vanilla.chem[(x, y)])
        else:
            forced += set_chem(snap, drafts, a, b, value, both)
    return [ONE_BYTE_NOTE] if forced else []


def chem_change(snap: Snapshot, drafts: Drafts, sources, targets, value: int, both: bool, source_name: str,
                target_name: str) -> list[str]:
    """``sources`` to (``both``: with) ``targets``."""
    notes = _apply_chem(snap, drafts, [(a, b) for a in sources for b in targets], value, both)
    return [f'{source_name} {"with" if both else "to"} {target_name}: {CHEM_NAMES[value]}'] + notes


def _set_to(value) -> str:
    return 'reverted to default' if value == RESET else f'set to {CHEM_NAMES[value]}'


def chem_everyone(snap: Snapshot, drafts: Drafts, value, with_miis: bool) -> list[str]:
    """Everyone with everyone. A reset covers every character, the Miis too (as in the editor)."""
    if value == RESET:
        for pair, base in snap.vanilla.chem.items():
            if pair in snap.pending.chem:
                set_chem(snap, drafts, pair[0], pair[1], base)
        return ['Chemistry reverted to default']
    people = _everyone(snap, with_miis)
    _apply_chem(snap, drafts, [(a, b) for a in people for b in people], value, False)
    return [f'Every chemistry{_except(with_miis)}set to {CHEM_NAMES[value]}']


def chem_from(snap: Snapshot, drafts: Drafts, sources, value, both: bool, with_miis: bool, name: str) -> list[str]:
    """``sources`` to (``both``: with) everyone."""
    notes = _apply_chem(snap, drafts, [(a, b) for a in sources for b in _everyone(snap, with_miis)], value, both)
    return [f'{name} chemistry {"with" if both else "to"} everyone{_except(with_miis)}{_set_to(value)}'] + notes


def chem_to(snap: Snapshot, drafts: Drafts, targets, value, with_miis: bool, name: str) -> list[str]:
    """Everyone to ``targets`` (one-sided)."""
    notes = _apply_chem(snap, drafts, [(a, b) for b in targets for a in _everyone(snap, with_miis)], value, False)
    return [f'Everyone{_except(with_miis)}chemistry to {name} {_set_to(value)}'] + notes


def chem_self(snap: Snapshot, drafts: Drafts) -> list[str]:
    for cid in snap.ids:
        set_chem(snap, drafts, cid, cid, GOOD)
    return ['Everyone chem with themselves']


def chem_variants(snap: Snapshot, drafts: Drafts) -> list[str]:
    for members in groups.variant_groups(snap.characters):
        for a in members:
            for b in members:
                if a != b:
                    set_chem(snap, drafts, a, b, GOOD)
    return ['Every variant chem with each other']


# -- the staged item ---------------------------------------------------------------------------------------------------

def _number(value):
    return fields.short(value) if isinstance(value, float) else value


def document(snap: Snapshot, drafts: Drafts, earlier: dict | None = None, extra: dict | None = None) -> dict:
    """The stat values document of the drafts, plus the keys of ``earlier`` (the tab's item in the pending list)
    with the values the tab shows now (module docstring)."""
    characters: dict[int, dict] = {}
    tables: dict[str, dict] = {}

    def put(cid, group, key, value):
        characters.setdefault(cid, {}).setdefault(group, {})[key] = _number(value)

    for text, found in ((earlier or {}).get('characters') or {}).items():
        try:
            cid = int(text, 16)
        except (TypeError, ValueError):
            continue
        if cid not in snap.pending.chars or not isinstance(found, dict):
            continue
        for group, values in found.items():
            for key in values if isinstance(values, dict) else ():
                if group == 'chemistry':
                    try:
                        other = int(key, 16)
                    except (TypeError, ValueError):
                        continue
                    if (cid, other) in snap.pending.chem:
                        put(cid, group, other, shown_chem(snap, drafts, cid, other))
                elif key in fields.BY_GROUP.get(group, {}):
                    put(cid, group, key, shown(snap, drafts, cid, fields.BY_GROUP[group][key]))
    for table, rows in ((earlier or {}).get('globals') or {}).items():
        for row, columns in rows.items() if isinstance(rows, dict) else ():
            for column in columns if isinstance(columns, dict) else ():
                g = fields.GLOBAL_LOOKUP.get((table, row, column))
                if g in snap.pending.globals:
                    tables.setdefault(table, {}).setdefault(row, {})[column] = _number(shown_global(snap, drafts, g))
    for (cid, f), value in drafts.chars.items():
        put(cid, f.group, f.name, value)
    for (a, b), value in drafts.chem.items():
        put(a, 'chemistry', b, value)
    for g, value in drafts.globals.items():
        tables.setdefault(g.table, {}).setdefault(g.row, {})[g.column] = _number(value)
    return apply.stats_document(characters, tables, origin=ORIGIN, **(extra or {}))


def write_item(folder: str, doc: dict) -> str:
    """Write ``doc`` as a new stat values file into ``folder``; its path."""
    os.makedirs(folder, exist_ok=True)
    n = 1
    while os.path.exists(os.path.join(folder, f'{ITEM_STEM}_{n}.json')):
        n += 1
    path = os.path.join(folder, f'{ITEM_STEM}_{n}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    return path


def read_item(path: str | None) -> dict | None:
    """A staged stat values file's document, None when it cannot be read."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            doc = json.load(f)
    except (OSError, ValueError, TypeError):
        return None
    return doc if isinstance(doc, dict) else None


def prune_staging(folder: str, keep) -> None:
    """Delete staged stat values files no pending edit uses any more."""
    keep = {os.path.normcase(os.path.abspath(p)) for p in keep}
    try:
        found = os.listdir(folder)
    except OSError:
        return
    for name in found:
        path = os.path.join(folder, name)
        if (name.startswith(ITEM_STEM + '_') and name.endswith('.json') and os.path.isfile(path)
                and os.path.normcase(os.path.abspath(path)) not in keep):
            try:
                os.remove(path)
            except OSError:
                pass
