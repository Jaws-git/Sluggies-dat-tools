"""The added captains across rebuilds of ``main.dol``: read the list before, build table and hooks from it after.

A roster run resets ``main.dol`` to ``1_Input`` (the moved table and the hooks are gone); the game options
rebuild the DOL sections when an option is turned off on a DOL without a roster (``game_options.remove`` carries
the list itself). The roster run calls ``detect`` first and ``apply`` afterwards, as for the bench and the custom
CPU level. A captain whose character the rebuilt game no longer has is left out, and the ones behind it move up.
The blob in the DOL is the only state.
"""

try:
    from ..Dol import dolfile
    from ..Roster import ids
    from ..StatEditor import bridge
    from . import table
except ImportError:
    from Dol import dolfile
    import ids
    from StatEditor import bridge
    from Captains import table

MII_FIRST, MII_LAST = 0x4D, 0x64             # the 24 Mii types: never a captain


def detect(image: dolfile.DolImage) -> list[table.Captain] | None:
    """The added captains of ``image``, None when there are none. Raises ``table.CaptainError`` when the header
    cannot be read."""
    return table.detect(image) or None


def characters(image: dolfile.DolImage) -> set[int]:
    """The character ids ``image`` has that can be a captain: the game's own without the Miis, and the roster's
    new IDs."""
    out = {cid for cid in range(ids.STOCK_IDS) if not MII_FIRST <= cid <= MII_LAST}
    try:
        out |= {c.id for c in bridge.read_roster(image).new}
    except (RuntimeError, ValueError):       # no roster of ours that can be read: the game's own characters
        pass
    return out


def split(image: dolfile.DolImage, added) -> tuple[list[table.Captain], list[table.Captain]]:
    """``(kept, dropped)``: the captains whose character ``image`` has, and the others."""
    there = characters(image)
    added = table.check(added)
    return [c for c in added if c.character in there], [c for c in added if c.character not in there]


def apply(image: dolfile.DolImage, added) -> list[str]:
    kept, dropped = split(image, added)
    log = table.apply(image, kept)
    if dropped:
        log.append('added captains: left out, the game no longer has '
                   + ', '.join(f'0x{c.character:02X}' for c in dropped)
                   + ' (teams with these captains are refused by the team picker until they are added again)')
    return log
