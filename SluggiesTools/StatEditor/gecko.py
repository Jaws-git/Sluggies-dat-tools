"""Gecko codes for the Stat Editor tab (no Dear PyGui): write the tab's values as a code, read a code back.

A Gecko code writes memory at fixed addresses, so it can only reach the stat
tables where the stock game keeps them (``vanilla_address``,
``vanilla_chem_address``, a global field's ``address``). ``generate`` therefore
refuses a game whose per-ID tables a roster run moved, and a roster with new
IDs (their rows and their chemistry exist only in the moved tables). Writing
the game files (Patch Game) has neither limit.

``generate`` gives the code that turns a game with ``1_Input``'s stat values
into what the tab shows (draft > pending): every byte of the stock characters'
fields, of the stock x stock chemistry (a character's chemistry with itself
too) and of the shown global tables that differs from ``1_Input/main.dol``.
The star boosts are never part of it (the gameplay settings own them).
Changed bytes are packed as a list of ``(address, bytes)`` runs: a lone byte
is a ``00`` write, an aligned pair a ``02`` write, an aligned word a ``04``
write, anything else a ``06`` string write. Runs that are at most
``MERGE_GAP`` table bytes apart are joined; the bytes between them are written
as the tab shows them (with ``rest_vanilla``, as ``1_Input`` holds them for the
characters outside ``members``).

``parse`` reads the code types ``00``, ``02``, ``04``, ``06`` and ``08`` into
``{address: byte}``; ``load`` finds the field, chemistry pair or global value
of every address and sets it as a draft through the view. Addresses are the
stock game's, so loading also works on a roster with moved tables: the values
go to the stock IDs they name. Star boost bytes, bytes outside the stat tables
and values that do not fit their field are counted and reported, not written.
"""

import re
from functools import lru_cache

try:
    from ..Dol import inventory
    from ..Roster import ids
    from . import carry, fields, view
except ImportError:
    from Dol import inventory
    from Roster import ids
    from StatEditor import carry, fields, view

TOO_BIG = 380                    # lines: the editor's "gecko code too big" warning threshold
MERGE_GAP = 3                    # unchanged table bytes two runs may be apart and still be one write
ADDRESS_MASK = 0x01FFFFFF
BASE = 0x80000000
LINE = re.compile(r'^[0-9a-fA-F]{8}\s[0-9a-fA-F]{8}$')
BAD_LINE = 'unexpected gecko code (each line must be xxxxxxxx xxxxxxxx)'
BAD_TYPE = 'Can only handle gecko codes with 00,02,04,06 or 08 codes'
LOADED = 'Gecko code loaded'


class GeckoError(ValueError):
    pass


@lru_cache(maxsize=None)
def _table(name: str):
    return inventory.table(name)


def _stock(cid: int) -> None:
    if not 0 <= cid < ids.STOCK_IDS:
        raise GeckoError(f'0x{cid:02X} is not a stock character: a Gecko code cannot reach its values')


def vanilla_address(cid: int, f: fields.Field) -> int:
    """Where the stock game keeps ``f`` of the stock character ``cid``."""
    _stock(cid)
    table = _table(f.table)
    return table.address + table.header + table.row_size * cid + f.offset


def vanilla_chem_address(a: int, b: int) -> int:
    """Where the stock game keeps the chemistry of ``a`` towards ``b`` (both stock IDs)."""
    _stock(a)
    _stock(b)
    table = _table('stats')
    return table.address + table.header + table.row_size * a + fields.chemistry_offset(b)


# -- generating --------------------------------------------------------------------------------------------------------

def refusal(snap: view.Snapshot) -> str | None:
    """Why no Gecko code can be made for this game, or None."""
    if not snap.usable:
        return 'There are no stat values to make a code from.'
    if any(c.kind == 'new' for c in snap.characters):
        return ('This roster has new character IDs. Their stats exist only in tables the roster added, which a '
                'Gecko code for the original game cannot reach. Use Patch Game instead.')
    if snap.moved:
        return ('The roster moved the stat tables inside main.dol, so a Gecko code (which writes the original '
                'addresses) cannot reach them. Use Patch Game instead.')
    return None


def _shown_bytes(snap: view.Snapshot, drafts: view.Drafts) -> tuple[dict, dict]:
    """``({address: byte}, {address: owner ID})`` of everything a code may write, as the tab shows it; the owner of
    a global table's byte is None."""
    want: dict[int, int] = {}
    owner: dict[int, int | None] = {}
    stock = [cid for cid in snap.ids if cid < ids.STOCK_IDS]
    for cid in stock:
        for f in fields.CHARACTER_FIELDS:
            at = vanilla_address(cid, f)
            for k, byte in enumerate(f.pack(view.shown(snap, drafts, cid, f))):
                want[at + k] = byte
                owner[at + k] = cid
        for other in stock:
            at = vanilla_chem_address(cid, other)
            want[at] = view.shown_chem(snap, drafts, cid, other) & 0xFF
            owner[at] = cid
    for g in view.SHOWN_GLOBALS:
        if g in snap.pending.globals:
            for k, byte in enumerate(g.pack(view.shown_global(snap, drafts, g))):
                want[g.address + k] = byte
                owner[g.address + k] = None
    return want, owner


def changed_runs(snap: view.Snapshot, drafts: view.Drafts, vanilla_image, members=None,
                 rest_vanilla: bool = False) -> list[tuple[int, bytes]]:
    """The ``(address, bytes)`` runs ``generate`` packs (module docstring)."""
    reason = refusal(snap)
    if reason:
        raise GeckoError(reason)
    if vanilla_image is None:
        raise GeckoError('A Gecko code needs the original main.dol in 1_Input to compare with.')
    chosen = None if members is None else set(members)
    want, owner = _shown_bytes(snap, drafts)
    base: dict[int, int] = {}                           # 1_Input's bytes, read in stretches
    for at in sorted(want):
        if at in base:
            continue
        size = 256
        while size > 1 and not vanilla_image.is_mapped(at, size):
            size //= 2
        if vanilla_image.is_mapped(at, size):
            for k, byte in enumerate(vanilla_image.read(at, size)):
                base[at + k] = byte

    def mine(at: int) -> bool:
        return chosen is None or owner[at] is None or owner[at] in chosen

    def filler(at: int) -> int:
        return base[at] if rest_vanilla and not mine(at) else want[at]

    changed = sorted(at for at, byte in want.items() if at in base and mine(at) and byte != base[at])
    runs: list[tuple[int, bytearray]] = []
    for at in changed:
        if runs:
            start, data = runs[-1]
            end = start + len(data)
            gap = range(end, at)
            if len(gap) <= MERGE_GAP and all(a in want and a in base for a in gap):
                data.extend(filler(a) for a in gap)
                data.append(want[at])
                continue
        runs.append((at, bytearray([want[at]])))
    return [(start, bytes(data)) for start, data in runs]


def _head(kind: int, address: int) -> str:
    return f'{(kind << 24) | (address & ADDRESS_MASK):08X}'


def pack(runs) -> list[str]:
    """Gecko lines for ``(address, bytes)`` runs."""
    lines = []
    for address, data in runs:
        if len(data) == 1:
            lines.append(f'{_head(0x00, address)} {data[0]:08X}')
        elif len(data) == 2 and address % 2 == 0:
            lines.append(f'{_head(0x02, address)} 0000{data.hex().upper()}')
        elif len(data) == 4 and address % 4 == 0:
            lines.append(f'{_head(0x04, address)} {data.hex().upper()}')
        else:
            lines.append(f'{_head(0x06, address)} {len(data):08X}')
            padded = data + bytes(-len(data) % 8)
            for i in range(0, len(padded), 8):
                lines.append(f'{padded[i:i + 4].hex().upper()} {padded[i + 4:i + 8].hex().upper()}')
    return lines


def generate(snap: view.Snapshot, drafts: view.Drafts, vanilla_image, members=None,
             rest_vanilla: bool = False) -> str:
    """The Gecko code for what the tab shows (module docstring); empty when nothing differs from ``1_Input``.
    ``members``: only these characters' values (the global tables always); None: everyone. Raises ``GeckoError``
    when the game's tables cannot be reached by a code (``refusal``)."""
    return '\n'.join(pack(changed_runs(snap, drafts, vanilla_image, members, rest_vanilla)))


def line_count(code: str) -> int:
    return sum(1 for line in code.splitlines() if line.strip())


def too_big(code: str) -> bool:
    return line_count(code) > TOO_BIG


# -- loading -----------------------------------------------------------------------------------------------------------

def parse(text: str) -> dict[int, int]:
    """``{address: byte}`` a code writes, in the order its lines write them (a later write wins). Blank lines and
    ``$name`` / ``*comment`` lines are skipped. Raises ``GeckoError``."""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in '$*':
            continue
        if not LINE.match(line):
            raise GeckoError(f'{BAD_LINE}: {line}')
        lines.append(line.split())
    out: dict[int, int] = {}
    string_left = 0                  # bytes of a 06 write still to come
    serial = None                    # the value of an 08 write whose second line is next
    address = 0
    for head, value in lines:
        if string_left:
            data = bytes.fromhex(head + value)[:string_left]
            for k, byte in enumerate(data):
                out[address + k] = byte
            address += 8
            string_left -= len(data)
            continue
        if serial is not None:
            size, amount = int(head[0], 16), int(head[1:4], 16) + 1
            skip, step = int(head[4:], 16), int(value, 16)
            width = {0: 1, 1: 2}.get(size, 4)
            for i in range(amount):
                number = (serial + step * i) % (1 << (8 * width))
                for k, byte in enumerate(number.to_bytes(width, 'big')):
                    out[address + skip * i + k] = byte
            serial = None
            continue
        first = int(head, 16)
        kind, address = (first >> 24) & 0xFE, BASE + (first & ADDRESS_MASK)
        if kind == 0x00:
            for i in range(int(value[:4], 16) + 1):
                out[address + i] = int(value[6:], 16)
        elif kind == 0x02:
            for i in range(int(value[:4], 16) + 1):
                out[address + 2 * i] = int(value[4:6], 16)
                out[address + 2 * i + 1] = int(value[6:], 16)
        elif kind == 0x04:
            for k, byte in enumerate(bytes.fromhex(value)):
                out[address + k] = byte
        elif kind == 0x06:
            string_left = int(value, 16)
        elif kind == 0x08:
            serial = int(value, 16)
        else:
            raise GeckoError(BAD_TYPE)
    if string_left or serial is not None:
        raise GeckoError('The gecko code ends in the middle of a write: lines are missing')
    return out


@lru_cache(maxsize=1)
def _where() -> dict:
    """``{address: (kind, ...)}`` for every byte of the stock game's stat tables: ``('field', ID, Field, byte
    index)``, ``('chem', a, b)``, ``('global', GlobalField, byte index)``."""
    out: dict[int, tuple] = {}
    for cid in range(ids.STOCK_IDS):
        for f in fields.CHARACTER_FIELDS:
            at = vanilla_address(cid, f)
            for k in range(f.size):
                out[at + k] = ('field', cid, f, k)
        for other in range(ids.STOCK_IDS):
            out[vanilla_chem_address(cid, other)] = ('chem', cid, other)
    for g in fields.GLOBAL_FIELDS:
        for k in range(g.size):
            out[g.address + k] = ('global', g, k)
    return out


def _count(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


def load(text: str, snap: view.Snapshot, drafts: view.Drafts) -> list[str]:
    """Set the values a Gecko code writes as drafts (module docstring); the lines for the "Changes made" list, the
    last one ``LOADED``. Raises ``GeckoError`` for a code that cannot be read; nothing is set then."""
    written = parse(text)
    where = _where()
    values: dict[tuple, dict[int, int]] = {}             # target -> {byte index: byte}
    outside = boosts = 0
    for at, byte in written.items():
        found = where.get(at)
        if found is None:
            outside += 1
        elif found[0] == 'chem':
            values[found] = {0: byte}
        elif found[0] == 'global' and found[1].table in carry.GAMEPLAY_TABLES:
            boosts += 1
        else:
            values.setdefault(found[:-1], {})[found[-1]] = byte
    taken = unfit = missing = 0
    forced = False
    for target, parts in sorted(values.items(), key=lambda item: _order(item[0])):
        if target[0] == 'chem':
            _kind, a, b = target
            if (a, b) not in snap.pending.chem:
                missing += 1
            elif fields.CHEMISTRY.problem(parts[0]):
                unfit += 1
            else:
                forced |= view.set_chem(snap, drafts, a, b, parts[0])
                taken += 1
            continue
        if target[0] == 'field':
            _kind, cid, spec = target
            now = view.shown(snap, drafts, cid, spec) if cid in snap.pending.chars else None
        else:
            spec = target[1]
            now = view.shown_global(snap, drafts, spec)
        if now is None:
            missing += 1
            continue
        raw = bytearray(spec.pack(now))
        for k, byte in parts.items():
            raw[k] = byte
        value = spec.unpack(bytes(raw))
        if spec.problem(value):
            unfit += 1
            continue
        if target[0] == 'field':
            view.set_value(snap, drafts, target[1], spec, value)
        else:
            view.set_global(snap, drafts, spec, value)
        taken += 1
    lines = [f'{_count(taken, "value", "values")} read from the gecko code']
    if forced:
        lines.append(view.ONE_BYTE_NOTE)
    if boosts:
        lines.append(f'{_count(boosts, "star boost byte", "star boost bytes")} skipped: the star boosts are edited '
                     'in the Gameplay tab')
    if outside:
        lines.append(f'{_count(outside, "byte", "bytes")} outside the stat tables ignored')
    if missing:
        lines.append(f'{_count(missing, "value", "values")} skipped: this main.dol does not hold '
                     f'{"it" if missing == 1 else "them"}')
    if unfit:
        lines.append(f'{_count(unfit, "value does", "values do")} not fit '
                     f'{"its field and was" if unfit == 1 else "their fields and were"} skipped')
    lines.append(LOADED)
    return lines


def _order(target: tuple) -> tuple:
    if target[0] == 'field':
        return (0, target[1], target[2].group, target[2].index, 0)
    if target[0] == 'chem':
        return (1, target[1], '', target[2], 0)
    return (2, 0, target[1].table, 0, target[1].address)
