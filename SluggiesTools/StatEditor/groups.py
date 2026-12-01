"""The characters and groups the Stat Editor tab's dropdowns and bulk tools work on (no Dear PyGui).

Everything is built from the roster (``Chemistry/read.Character``: ID, the
name the game shows, the family = the base character of its select-screen
square, stock / new, Mii), never from a list of stock indices, so new IDs take
part like stock ones:

* ``entries``: the dropdown list. One entry per character; the characters of
  one square also get a header entry ``<name> group`` that stands for all of
  them (its members follow it, indented). The stock Miis are grouped by colour
  (``<Colour> Miis``: the male and the female one).
* ``variant_groups``: every character in exactly one group: its square, or its
  Mii colour pair. The randomizers treat a group as one character unless they
  are told to separate variants.
* ``miis`` / ``unused``: the stock Miis, and the stock characters the game has
  but shows on no square (their model directories are
  ``UntanglePolicy.UNUSED_CHARACTER_DIRS``).

Names are made unique (``Character (0xNN)`` where two share one), because the
dropdowns find an entry by its text.
"""

from dataclasses import dataclass

try:
    from ..Chemistry import read
    from ..Hammerspace.UntanglePolicy import UNUSED_CHARACTER_DIRS
except ImportError:
    from Chemistry import read
    from Hammerspace.UntanglePolicy import UNUSED_CHARACTER_DIRS

PICK = 'Pick a character/group'
INDENT = '  '
MODEL_DIR_OFFSET = 0x12                                # a stock ID's model directory is ID + 0x12 (Roster/slots)
UNUSED_IDS = frozenset(d - MODEL_DIR_OFFSET for d in UNUSED_CHARACTER_DIRS)
# The stock Miis: twelve colours, the male ones first, then the female ones in the same order.
MII_COLOURS = ('Red', 'Orange', 'Yellow', 'Light Green', 'Green', 'Blue', 'Light Blue', 'Pink', 'Purple', 'Brown',
               'White', 'Black')
MII_SEXES = ('M', 'F')


@dataclass(frozen=True)
class Entry:
    label: str                    # the dropdown text (a group's members are indented)
    name: str                     # without the indentation, for the change lines
    ids: tuple[int, ...]
    group: bool = False


def mii_colour(cid: int) -> int | None:
    """The colour index of a stock Mii, None for any other ID."""
    if cid not in read.MII_IDS:
        return None
    return (cid - read.MII_IDS.start) % len(MII_COLOURS)


def _plain(c) -> str:
    colour = mii_colour(c.id)
    if colour is not None:
        sex = MII_SEXES[(c.id - read.MII_IDS.start) // len(MII_COLOURS)]
        return f'{MII_COLOURS[colour]} Mii ({sex})'
    return ' '.join(c.name.split()) if c.name else f'Character 0x{c.id:02X}'


def names(characters) -> dict[int, str]:
    """``{ID: name}``, every name unique."""
    plain = {c.id: _plain(c) for c in characters}
    counts: dict[str, int] = {}
    for name in plain.values():
        counts[name] = counts.get(name, 0) + 1
    return {cid: (f'{name} (0x{cid:02X})' if counts[name] > 1 else name) for cid, name in plain.items()}


def _families(characters) -> dict[int, list[int]]:
    """``{head ID: member IDs}``: the squares, and one group per Mii colour (keyed by its first Mii)."""
    present = {c.id for c in characters}
    out: dict[int, list[int]] = {}
    for c in characters:
        colour = mii_colour(c.id)
        if colour is not None:
            head = read.MII_IDS.start + colour
            head = head if head in present else c.id
        else:
            head = c.family if c.family in present else c.id
        out.setdefault(head, []).append(c.id)
    return out


def entries(characters) -> list[Entry]:
    """The dropdown list (module docstring): squares alphabetically, then the Mii colours."""
    named = names(characters)
    taken = set(named.values())
    blocks = []
    for head, members in _families(characters).items():
        mii = mii_colour(head) is not None
        members = sorted(members, key=lambda cid: named[cid].lower())
        if len(members) == 1:
            blocks.append(((mii, named[members[0]].lower()), [Entry(named[members[0]], named[members[0]],
                                                                    (members[0],))]))
            continue
        title = f'{MII_COLOURS[mii_colour(head)]} Miis' if mii else f'{named[head]} group'
        while title in taken:
            title += '+'
        taken.add(title)
        block = [Entry(title, title, tuple(sorted(members)), True)]
        block += [Entry(INDENT + named[cid], named[cid], (cid,)) for cid in members]
        blocks.append(((mii, named[head].lower() if not mii else title.lower()), block))
    return [entry for _key, block in sorted(blocks, key=lambda b: b[0]) for entry in block]


def labels(found: list[Entry]) -> list[str]:
    return [e.label for e in found]


def find(found: list[Entry], label: str | None) -> Entry | None:
    return next((e for e in found if e.label == label), None)


def miis(characters) -> list[int]:
    return [c.id for c in characters if c.mii]


def unused(characters) -> list[int]:
    return [c.id for c in characters if c.kind == 'stock' and c.id in UNUSED_IDS]


def variant_groups(characters, with_unused: bool = True, with_miis: bool = True) -> list[tuple[int, ...]]:
    """Every character in exactly one group (module docstring), in ID order of the groups' first members.
    ``with_unused`` / ``with_miis`` False leave those characters out (a group may get smaller, or go)."""
    skip = set()
    if not with_unused:
        skip |= set(unused(characters))
    if not with_miis:
        skip |= set(miis(characters))
    out = []
    for members in _families(characters).values():
        kept = tuple(sorted(cid for cid in members if cid not in skip))
        if kept:
            out.append(kept)
    return sorted(out)


def group_of(found: list[tuple[int, ...]], cid: int) -> tuple[int, ...]:
    return next((g for g in found if cid in g), (cid,))
