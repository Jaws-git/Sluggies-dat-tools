"""Added captains in ``main.dol`` (US): the captain table moved and made longer, and a borrow table for
everything else the game keeps per captain.

A team stores a captain *index* (match settings ``*(r13-0xB00)`` +0x14 / +0x15), and the game turns it into a
character through the 12-entry table at ``TABLE`` (u32 character id per index; its neighbour is live data).

What the index reaches once captain select is over (disassembly of the clean ``main.dol``):

  the captain table      29 lis / low pairs (``PAIRS``): indexed reads (``GetCaptain`` 0x802D9910, the two default
                         lineup routines 0x80069CC0 / 0x8006AEA4, 0x803256E0) and "is this character a captain"
                         searches over the first twelve entries (2 x 6 unrolled loops)
  team logo / emblem     dir 119 file 1 rows 0x0C + index (0x80395C08) and index (0x80395CE0): about twenty
                         screens and the match HUD
  star gains             0x8062BD50, 0x52-byte rows (0x80180820)
  chance jingle          0x8062E6A0, 0x38-byte rows (0x80386990 gives the index; 0x803899F8)
  captain portrait       0x80631D30, the confirm picture of the game settings screen (0x80085B98)
  batting preference     0x80623428, the captain's preferred batting slot (0x80069CC0)
  records                0x8062834C, the captain's entry of the save file's records (0x80139340)

So: the captain table is moved to a longer copy in the DOL hammerspace text section (indices 0..11 keep the
game's captains, the added ones follow) and every pair is pointed at it. For the other six an added captain
*borrows* the rows of one of the twelve (its ``source``): each reader above is hooked where it takes the index,
and the stub looks it up in a 256-byte borrow table (identity for 0..11, so the twelve play as before, and
for every byte value, so a caller that passes something else reads what it read before). Nothing is copied:
a later edit of a stock captain's rows (star gains in the Stat Editor) also reaches who borrows them.

Not extended: the searches over twelve entries. An added captain's character is "not a captain" to them, as
it was before it was added; they are the in-match star move and cut-in choices and the lineup routines'
preferred slots of captains on other teams. The fielding preference (0x80623440) is only read through such a
search. The captain select screen (0x802C8AB8..0x802CF418) keeps its bounds of twelve.

The blob: ``MAGIC``, count, the table's offset, the borrow table, the stubs, then the captain table. The first
site's branch leads to it (``detect``); the blob in the DOL is the only state.

Registers (each stub replays its site's instruction with the borrowed index):
  logo      ``addi r3,r23,0xC``: r3 is the result
  emblem    ``sth r23,-0x88(r31)``: r5 is loaded by the next instruction
  stars     ``lbz r0,0x14(r5)``: r5 is loaded two instructions later
  chance    ``lbz r3,0x14(r3)``: r3 is the result
  jingle    ``lbz r0,0x14(r3)``: r3 is loaded by the next instruction
  portrait  ``lbz r0,0x14(r4)``: r4 is loaded on both paths before its next use
  batting   ``slwi r3,r26,1``: r3 is the result
  records   ``lbz r0,0x14(r6)``: r6 is not used again before the call that follows
No stub touches a condition register or the link register.
"""

import struct
from dataclasses import dataclass

try:
    from ..Dol import dolfile, relocate
    from ..Dol.ppc import Asm, branch_target, ha, lo, one, signed16
    from ..Roster import dol_hammerspace
except ImportError:
    from Dol import dolfile, relocate
    from Dol.ppc import Asm, branch_target, ha, lo, one, signed16
    import dol_hammerspace

TABLE = 0x806318A8
STOCK = (0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x09, 0x0A, 0x0B, 0x11, 0x13)
STOCK_COUNT = len(STOCK)
MAX_CAPTAINS = 64                        # an index is a byte that some readers sign-extend; far more than needed
MAGIC = b'SLGCAPT\x01'
COUNT_AT, TABLE_AT, BORROW_AT, BORROW_SIZE = 0x08, 0x0C, 0x10, 0x100
CODE_AT = BORROW_AT + BORROW_SIZE        # the first stub: where the first site branches to

PAIRS = (
    (0x80069DE8, 0x80069DF0), (0x80069F20, 0x80069F2C), (0x8006AEAC, 0x8006AEBC), (0x8006B298, 0x8006B2B0),
    (0x80071C20, 0x80071C24), (0x801DC644, 0x801DC654), (0x801DC6EC, 0x801DC6F4), (0x801DC7B0, 0x801DC7B8),
    (0x801DCC88, 0x801DCC98), (0x801DCF28, 0x801DCF38), (0x801DD0E4, 0x801DD0F4), (0x801F562C, 0x801F5634),
    (0x801F5844, 0x801F585C), (0x801F5AFC, 0x801F5B10), (0x801F5BD4, 0x801F5BDC), (0x801F5C28, 0x801F5C30),
    (0x801F5CA0, 0x801F5CA8), (0x801F5CE8, 0x801F5CF8), (0x801F5CE8, 0x801F5CFC), (0x801F6D38, 0x801F6D48),
    (0x801F7974, 0x801F79E8), (0x802CA4AC, 0x802CA4B8), (0x802CA6C8, 0x802CA6CC), (0x802CC1D4, 0x802CC1E4),
    (0x802CC978, 0x802CC988), (0x802D9914, 0x802D991C), (0x80325860, 0x80325868), (0x8046CD58, 0x8046CD68),
    (0x804E9AD0, 0x804E9AE0),
)


class CaptainError(dolfile.DolError):
    pass


@dataclass(frozen=True)
class Captain:
    """An added captain: its character, and the stock captain (index 0..11) whose logo, emblem, portrait, star
    gains, chance jingle, batting preference and records entry it borrows."""
    character: int
    source: int


@dataclass(frozen=True)
class Site:
    site: int
    stock: int
    label: str
    index: int            # the register that holds the captain index (load: that the site loads it into)
    scratch: int          # the register the lookup may use (load: the site's base register)
    kind: str             # 'load': stock is lbz index,0x14(base); 'use': stock works on the index register


def _lookup(a: Asm, base: int, rt: int, index: int, scratch: int) -> None:
    """rt = borrow[index], through ``scratch`` (neither it nor ``index`` is r0; they may be one register)."""
    at = base + BORROW_AT
    a.addis(scratch, index, ha(at)).lbz(rt, signed16(lo(at)), scratch)


LOGO = Site(0x80395C74, 0x3877000C, 'logo', 23, 3, 'use')            # addi r3,r23,0xC
EMBLEM = Site(0x80395D4C, 0xB2FFFF78, 'emblem', 23, 5, 'use')        # sth r23,-0x88(r31)
STARS = Site(0x801808A0, 0x88050014, 'stars', 0, 5, 'load')          # lbz r0,0x14(r5)
CHANCE = Site(0x803869B0, 0x88630014, 'chance', 3, 3, 'load')        # lbz r3,0x14(r3)
JINGLE = Site(0x80389A30, 0x88030014, 'jingle', 0, 3, 'load')        # lbz r0,0x14(r3)
PORTRAIT = Site(0x80085BE0, 0x88040014, 'portrait', 0, 4, 'load')    # lbz r0,0x14(r4)
BATTING = Site(0x80069E20, 0x5743083C, 'batting', 26, 3, 'use')      # slwi r3,r26,1
RECORDS = Site(0x801394BC, 0x88060014, 'records', 0, 6, 'load')      # lbz r0,0x14(r6)
SITES = (LOGO, EMBLEM, STARS, CHANCE, JINGLE, PORTRAIT, BATTING, RECORDS)     # LOGO first: ``detect``


def _stub(a: Asm, base: int, s: Site) -> None:
    a.label(s.label)
    if s.kind == 'load':                 # lbz index,0x14(scratch): the base register is free afterwards
        a.lbz(s.scratch, 0x14, s.scratch)
        _lookup(a, base, s.index, s.scratch, s.scratch)
    elif s is LOGO:
        _lookup(a, base, 3, 23, 3)
        a.addi(3, 3, 0x0C)
    elif s is EMBLEM:
        _lookup(a, base, 5, 23, 5)
        a.sth(5, -0x88, 31)
    else:                                # BATTING
        _lookup(a, base, 3, 26, 3)
        a.slwi(3, 3, 1)
    a.b(s.site + 4)


def check(added) -> list[Captain]:
    """``added`` as a list of ``Captain``; raises CaptainError on a list the table cannot hold."""
    out = []
    for entry in added:
        c = entry if isinstance(entry, Captain) else Captain(*entry)
        if not 0 <= c.character <= 0xFF:
            raise CaptainError(f'captain character 0x{c.character:X} is not a character id')
        if c.character in STOCK:
            raise CaptainError(f'0x{c.character:02X} is one of the game\'s twelve captains already')
        if any(o.character == c.character for o in out):
            raise CaptainError(f'0x{c.character:02X} is in the captain list twice')
        if not 0 <= c.source < STOCK_COUNT:
            raise CaptainError(f'0x{c.character:02X}: the captain it borrows from must be one of the twelve '
                               f'(0..{STOCK_COUNT - 1}), not {c.source}')
        out.append(c)
    if STOCK_COUNT + len(out) > MAX_CAPTAINS:
        raise CaptainError(f'{STOCK_COUNT + len(out)} captains: at most {MAX_CAPTAINS}')
    return out


def code(base: int, added) -> Asm:
    """The blob for load address ``base`` (labels: the sites' and ``table``)."""
    added = check(added)
    count = STOCK_COUNT + len(added)
    borrow = bytearray(range(BORROW_SIZE))
    for k, c in enumerate(added):
        borrow[STOCK_COUNT + k] = c.source
    stubs = Asm(base + CODE_AT)
    for s in SITES:
        _stub(stubs, base, s)
    head = MAGIC + struct.pack('>HHI', count, 0, CODE_AT + len(stubs)) + bytes(borrow)
    a = Asm(base)
    a.words(struct.unpack(f'>{len(head) // 4}I', head))
    a.labels.update(stubs.labels)
    a.words(struct.unpack(f'>{len(stubs) // 4}I', stubs.assemble()))
    a.label('table')
    a.words(STOCK + tuple(c.character for c in added))
    return a


def _hooked(image: dolfile.DolImage, s: Site) -> int | None:
    if not image.is_mapped(s.site, 4):
        return None
    target = branch_target(image.u32(s.site), s.site)
    if target is None or not dol_hammerspace.TEXT_BASE <= target < dol_hammerspace.TEXT_LIMIT:
        return None
    return target


def _base(image: dolfile.DolImage) -> int | None:
    """The blob's address, None when the first site does not lead to one."""
    target = _hooked(image, LOGO)
    if target is None:
        return None
    base = target - CODE_AT
    if not image.is_mapped(base, CODE_AT) or image.read(base, len(MAGIC)) != MAGIC:
        return None
    return base


def _header(image: dolfile.DolImage, base: int) -> tuple[int, int]:
    """``(count, table address)`` of the blob at ``base``."""
    count, _spare, offset = struct.unpack('>HHI', image.read(base + COUNT_AT, 8))
    if not STOCK_COUNT <= count <= MAX_CAPTAINS or not image.is_mapped(base + offset, 4 * count):
        raise CaptainError(f'the captain table\'s header at 0x{base:08X} cannot be read (count {count})')
    return count, base + offset


def detect(image: dolfile.DolImage) -> list[Captain] | None:
    """The added captains of ``image``, None when the table is the game's own."""
    base = _base(image)
    if base is None:
        return None
    count, table = _header(image, base)
    borrow = image.read(base + BORROW_AT, BORROW_SIZE)
    return [Captain(image.u32(table + 4 * k), borrow[k]) for k in range(STOCK_COUNT, count)]


def table_address(image: dolfile.DolImage) -> int:
    """Where the game reads its captain table."""
    base = _base(image)
    return TABLE if base is None else _header(image, base)[1]


def read_table(image: dolfile.DolImage) -> tuple[int, ...]:
    """Character id per captain index: the twelve, then the added captains."""
    base = _base(image)
    count, table = (STOCK_COUNT, TABLE) if base is None else _header(image, base)
    return tuple(image.u32(table + 4 * k) for k in range(count))


def unhook(image: dolfile.DolImage) -> bool:
    """The game's own table again: stock words at the sites, every pair back at ``TABLE``. The blob stays behind
    as unused bytes (the next roster run, or the game options' section rebuild, drops it)."""
    base = _base(image)
    if base is None:
        return False
    count, table = _header(image, base)
    relocate.relocate_table(image, PAIRS, table, 4 * count, TABLE)
    for s in SITES:
        if _hooked(image, s) is not None:
            image.write_word(s.site, s.stock)
    return True


def _check_stock(image: dolfile.DolImage) -> None:
    for s in SITES:
        if not image.is_mapped(s.site, 4):
            raise CaptainError(f'added captains: 0x{s.site:08X} is not in this main.dol')
        word = image.u32(s.site)
        if word != s.stock:
            raise CaptainError(f'added captains: 0x{s.site:08X} holds 0x{word:08X}, expected the stock '
                               f'0x{s.stock:08X}; another patch changed it')
    if tuple(image.u32(TABLE + 4 * k) for k in range(STOCK_COUNT)) != STOCK:
        raise CaptainError(f'added captains: the captain table at 0x{TABLE:08X} is not the game\'s own; another '
                           'patch changed it')
    for lis_site, low_site in PAIRS:
        try:
            address = relocate.pair_address(image, lis_site, low_site)
        except dolfile.DolError as exc:
            raise CaptainError(f'added captains: {exc}') from exc
        if address != TABLE:
            raise CaptainError(f'added captains: 0x{lis_site:08X} / 0x{low_site:08X} builds 0x{address:08X}, not '
                               f'the captain table; another patch changed it')


def apply(image: dolfile.DolImage, added) -> list[str]:
    """Make ``added`` the game's added captains (an empty list: the game's own table again). Returns log lines."""
    added = check(added)
    was = detect(image)
    if was == added or (was is None and not added):
        return ['added captains: ' + (f'{len(added)}, already there' if added else 'none, the table is the game\'s '
                                                                               'own')]
    unhook(image)
    if not added:
        return ['added captains: off (the game\'s own captain table and readers again)']
    _check_stock(image)
    hs = dol_hammerspace.DolHammerspace.open_or_create(image)
    at = hs.code.here + (-hs.code.here % 4)
    asm = code(at, added)
    if hs.code.put(asm.assemble(), 4) != at:
        raise CaptainError('added captains: code placement moved')
    hs.commit()
    try:
        relocate.relocate_table(image, PAIRS, TABLE, 4 * STOCK_COUNT, asm.labels['table'])
    except relocate.RelocationError as exc:
        raise CaptainError(f'added captains: {exc}') from exc
    for s in SITES:
        image.write_word(s.site, one(s.site, lambda a, t=asm.labels[s.label]: a.b(t)))
    return [f'added captains: {len(added)} (indices {STOCK_COUNT}..{STOCK_COUNT + len(added) - 1}: '
            + ', '.join(f'0x{c.character:02X} borrows from captain {c.source}' for c in added)
            + f'); captain table at 0x{asm.labels["table"]:08X}, {len(PAIRS)} references, {len(SITES)} hooks']
