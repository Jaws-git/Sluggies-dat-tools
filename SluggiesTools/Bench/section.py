"""The bench's DOL section and its hooks: ``detect`` / ``apply_dol`` / ``unhook``, and ``apply`` / ``remove``
for the DOL and ``dt_na.dat`` together.

The section (``Roster/dol_hammerspace.set_bench``) holds, behind the hammerspace marker: a header (magic, the
bench size N, the DH switch, the "Substitute" message index, the roster screen's star-flag offset, the three
layout element ids, the data and code offsets), the data block (``layout.initial_data``) and the code
(``code.code``), built for the section's address behind the roster data section. The DOL describes its own
bench: ``detect`` reads the settings from the header; the roster run's carry (``Bench/carry``) rebuilds the
section from them after the reset, and the custom CPU level's section follows ours (``cpu_base``).

The hook sites (``hooks.sites(n)``) hold the stock words when the bench is off; ``apply_dol`` refuses a site
another patch changed (``check_stock``) and ``unhook`` writes the stock words back. The position -> frame table's
7 spare bytes carry the bench frames while the bench is on (``hooks.FRAME_TABLE``).

``apply`` also rewrites the select layout file (dir 119 file 19, ``dat.layout_bytes``) and the popup caption
table (dir 121 file 4, ``Roster/messages``, with the custom CPU level's caption when that level is on). The
layout transform must start from a file without the bench's nodes: the stock copies (``from_stock``, a DOL
without a roster: the bench then routes the record to its own copies and owns them, ``owns_layout``), or the
roster's freshly built copies (the carry). On a roster DOL with the bench already on, ``Bench/runner`` runs the
roster again instead, whose carry does this.
"""

import struct
from dataclasses import dataclass

try:
    from ..Dol import dolfile
    from ..Dol.ppc import branch_target, one
    from ..Roster import dat_hammerspace as dhs
    from ..Roster import dol_hammerspace, grid, layout_file, messages
    from . import code as bench_code
    from . import dat as bench_dat
    from . import hooks as H
    from .layout import DEFAULT_BENCH, Layout, check_size, initial_data
except ImportError:
    from Dol import dolfile
    from Dol.ppc import branch_target, one
    import dat_hammerspace as dhs
    import dol_hammerspace
    import grid
    import layout_file
    import messages
    from Bench import code as bench_code
    from Bench import dat as bench_dat
    from Bench import hooks as H
    from Bench.layout import DEFAULT_BENCH, Layout, check_size, initial_data

MAGIC = b'SLGBENCH\x00\x01'
HEADER = 0x20
STOCK_FLAGS = 0x260                   # the roster screen's per-head star flags without the 12 x 5 grid
HEAD_FLAG_RANGE = (0x260, 0x289)       # grid.py remaps these displacements to grid.FLAGS


class BenchError(dolfile.DolError):
    pass


@dataclass(frozen=True)
class Settings:
    """What the user chooses: the bench size and the designated hitter switch."""
    slots: int = DEFAULT_BENCH
    dh: bool = True

    def __post_init__(self):
        check_size(self.slots)

    def to_dict(self) -> dict:
        return {'slots': self.slots, 'dh': self.dh}

    @classmethod
    def from_dict(cls, doc) -> 'Settings':
        if not isinstance(doc, dict):
            raise BenchError(f'bench settings: {doc!r} is not a mapping')
        try:
            return cls(int(doc.get('slots', DEFAULT_BENCH)), bool(doc.get('dh', True)))
        except (TypeError, ValueError) as exc:
            raise BenchError(f'bench settings: {exc}') from exc

    def describe(self) -> str:
        return (f'{self.slots} bench slot{"s" if self.slots != 1 else ""} per team, designated hitter '
                f'{"on" if self.dh else "off"}')


@dataclass(frozen=True)
class Deployed:
    """What the DOL holds: the settings plus the build facts the header records."""
    settings: Settings
    message: int
    flags_off: int
    elements: dict
    base: int                          # the block (header) address
    owns_layout: bool                  # the bench moved the stock select layout copies itself (no roster)

    @property
    def layout(self) -> Layout:
        return Layout(self.settings.slots, self.settings.dh)


# -- the block ------------------------------------------------------------------------------------------------------

def header(settings: Settings, message: int, flags_off: int, elements: dict, data_at: int, code_at: int,
           owns_layout: bool) -> bytes:
    return MAGIC + struct.pack('>BBHHHHHBBII', settings.slots, int(settings.dh), message, flags_off,
                               elements['dh'], elements['num'], elements['fo'], int(owns_layout), 0, data_at,
                               code_at)


def parse_header(blob: bytes) -> tuple:
    if blob[:len(MAGIC)] != MAGIC:
        raise BenchError('the bench block in main.dol has no header')
    n, dh, message, flags_off, dh_el, num_el, fo_el, owns, _pad, data_at, code_at = struct.unpack_from(
        '>BBHHHHHBBII', blob, len(MAGIC))
    return (Settings(n, bool(dh)), message, flags_off, {'dh': dh_el, 'num': num_el, 'fo': fo_el}, bool(owns),
            data_at, code_at)


def vt_stock(image: dolfile.DolImage) -> dict:
    return {'base': struct.unpack('>4I', image.read(H.VT_BASE, 16)), 'kao': struct.unpack('>4I', image.read(H.VT_KAO, 16))}


def build_block(base: int, settings: Settings, flags_off: int, message: int, elements: dict, vt: dict,
                owns_layout: bool) -> tuple[bytes, dict]:
    """The block's bytes for load address ``base`` and the code's labels."""
    lay = Layout(settings.slots, settings.dh)
    data_at = dolfile.align_up(HEADER)
    code_at = data_at + lay.size
    asm = bench_code.code(base + code_at, base + data_at, lay, flags_off, elements)
    text = asm.assemble()
    draw = {'base': asm.labels['draw_base'], 'kao': asm.labels['draw_kao']}
    data = initial_data(lay, H.MENU_STOCK, message, H.SUB_CODE, vt, draw)
    head = header(settings, message, flags_off, elements, data_at, code_at, owns_layout)
    blob = head + bytes(data_at - len(head)) + data + text
    return blob, asm.labels


# -- reading --------------------------------------------------------------------------------------------------------

def block_address(image: dolfile.DolImage) -> int | None:
    """The block's address from the first hook site; None when the bench is off."""
    site = H.DETECT_SITE.site
    if not image.is_mapped(site, 4):
        return None
    target = branch_target(image.u32(site), site)
    if target is None or not dol_hammerspace.DATA_BASE <= target < dol_hammerspace.ARENA_LO_MAX:
        return None
    slot = dol_hammerspace.bench_slot(image)
    if slot is None:
        return None
    base = slot.address + dol_hammerspace.MARKER_SIZE
    if not (image.is_mapped(base, HEADER) and image.read(base, len(MAGIC)) == MAGIC and base <= target < slot.end):
        return None
    return base


def is_on(image: dolfile.DolImage) -> bool:
    return block_address(image) is not None


def detect(image: dolfile.DolImage) -> Deployed | None:
    """The deployed bench, or None when it is off."""
    base = block_address(image)
    if base is None:
        return None
    try:
        settings, message, flags_off, elements, owns, _data_at, _code_at = parse_header(image.read(base, HEADER))
    except (ValueError, struct.error) as exc:
        raise BenchError(f'the bench block in main.dol cannot be read ({exc})') from exc
    return Deployed(settings, message, flags_off, elements, base, owns)


def flags_offset(image: dolfile.DolImage) -> int:
    """Where the roster screen object keeps its per-head star flags: ``grid.FLAGS`` once the 12 x 5 grid's code
    moved them (the grid step remaps every HEAD_SITES load), else the stock 0x260."""
    for site in grid.HEAD_SITES:
        stock = grid._stock(site)
        d = stock & 0xFFFF
        if HEAD_FLAG_RANGE[0] <= d < HEAD_FLAG_RANGE[1] and image.is_mapped(site, 4):
            word = image.u32(site)
            if word == stock:
                return STOCK_FLAGS
            if word >> 16 == stock >> 16:
                return (word & 0xFFFF) - (d - HEAD_FLAG_RANGE[0])
            raise BenchError(f'bench: 0x{site:08X} holds 0x{word:08X}; the roster screen code is not the stock '
                             "one, so the picks' star flags cannot be found")
    raise BenchError('bench: no head site with a star flag load in the grid table')


def _span(image: dolfile.DolImage) -> tuple[int, int] | None:
    slot = dol_hammerspace.bench_slot(image)
    return None if slot is None else (slot.address, slot.end)


def _ours(image: dolfile.DolImage, site: int, span) -> bool:
    if span is None or not image.is_mapped(site, 4):
        return False
    target = branch_target(image.u32(site), site)
    return target is not None and span[0] <= target < span[1]


def check_stock(image: dolfile.DolImage) -> None:
    """Every site and every byte the bench rests on is stock (``unhook`` first when it is on)."""
    for s in H.sites(1):
        if not image.is_mapped(s.site, 4):
            raise BenchError(f'bench players: 0x{s.site:08X} is not in this main.dol')
        got = image.u32(s.site)
        if got != s.stock:
            raise BenchError(f'bench players: 0x{s.site:08X} holds 0x{got:08X}, expected the stock 0x{s.stock:08X}; '
                             'another patch changed it')
    if image.read(H.FRAME_TABLE, len(H.FRAME_TABLE_STOCK)) != H.FRAME_TABLE_STOCK:
        raise BenchError('bench players: the position -> frame table at 0x%08X is not stock' % H.FRAME_TABLE)
    if struct.unpack('>10i', image.read(H.BATTING_MENU, 0x28)) != H.MENU_STOCK:
        raise BenchError('bench players: the batting pause menu at 0x%08X is not stock' % H.BATTING_MENU)
    vt = vt_stock(image)
    if vt != {'base': H.VT_BASE_STOCK, 'kao': H.VT_KAO_STOCK}:
        raise BenchError('bench players: the roster panel widget vtables are not stock')


# -- writing --------------------------------------------------------------------------------------------------------

def _custom_cpu():
    try:
        from ..CustomCpu import engine
    except ImportError:
        from CustomCpu import engine
    return engine


def apply_dol(image: dolfile.DolImage, settings: Settings, elements: dict, message: int = messages.SUBSTITUTE,
              owns_layout: bool = False, stock_get=None) -> list[str]:
    """Turn the bench on in ``image`` (or rewrite it) with ``settings``: the section, every hook, the frame table.
    ``elements``: the layout element ids (``dat.element_ids`` of the file before the transform). A custom CPU
    section is rebuilt behind ours (``stock_get``: its clean-game bytes, as ``CustomCpu/engine.apply_dol``).
    Returns log lines."""
    if is_on(image):
        unhook(image)
    check_stock(image)
    flags_off = flags_offset(image)
    engine = _custom_cpu()
    cpu_record = engine.detect(image)
    if cpu_record is not None:
        engine.unhook(image)
    hs = dol_hammerspace.DolHammerspace.open_or_create(image)
    base = hs.bench_base + dol_hammerspace.MARKER_SIZE
    blob, labels = build_block(base, settings, flags_off, message, elements, vt_stock(image), owns_layout)
    hs.set_bench(blob)
    for s in H.sites(settings.slots):
        if isinstance(s, H.Hook):
            image.write_word(s.site, one(s.site, lambda a, t=labels[s.label]: a.b(t)))
        elif isinstance(s, H.BlSite):
            image.write_word(s.site, one(s.site, lambda a, t=labels[s.label]: a.bl(t)))
        elif isinstance(s, H.Pointer):
            image.write_word(s.site, labels[s.label])
        else:
            image.write_word(s.site, s.new)
    image.write(H.FRAME_TABLE + 9, bytes(range(bench_code.BENCH_FRAME, bench_code.BENCH_FRAME + settings.slots)))
    hs.commit()
    log = [f'bench players: on, {settings.describe()} (block at 0x{base:08X}, 0x{len(blob):X} bytes; "Substitute" '
           f'is dir 121 file 4 message {message}; star flags at +0x{flags_off:X}; layout elements '
           f'{elements["dh"]}/{elements["num"]}/{elements["fo"]})']
    if cpu_record is not None:
        engine.apply_dol(image, cpu_record, stock_get)
        log.append('bench players: the custom CPU level was rebuilt behind the bench section')
    return log


def unhook(image: dolfile.DolImage) -> bool:
    """Turn the bench off in ``image``: stock words back, the frame table cleared, the section dropped. Returns
    whether it was on."""
    base = block_address(image)
    if base is None:
        return False
    span = _span(image)
    deployed = detect(image)
    n = deployed.settings.slots if deployed is not None else 1
    for s in H.sites(n) + list(H.RETIRED):
        if isinstance(s, (H.Hook, H.BlSite)):
            if _ours(image, s.site, span):
                image.write_word(s.site, s.stock)
        elif isinstance(s, H.Pointer):
            if span[0] <= image.u32(s.site) < span[1]:
                image.write_word(s.site, s.stock)
        elif image.u32(s.site) == s.new:
            image.write_word(s.site, s.stock)
    image.write(H.FRAME_TABLE, H.FRAME_TABLE_STOCK)
    hs = dol_hammerspace.DolHammerspace.open(image)
    hs.set_bench(None)
    hs.commit()
    return True


# -- the DAT side ------------------------------------------------------------------------------------------------------

def _stock_file(dat, vanilla, directory: int, file: int, lang: str, input_dat=None) -> bytes:
    offset, length, _alloc = dhs.slot(dhs.read_record(vanilla, dhs.dir_pointers(vanilla)[directory]
                                                      + file * dhs.RECORD_SIZE), lang)
    if offset >= dhs.BASE_SIZE:
        raise BenchError(f'dir {directory} file {file}: 1_Input/main.dol routes it into hammerspace')
    return (input_dat or dat).read(offset, length)


def pictures(dat, vanilla, input_dat=None) -> tuple:
    """The "DH" and "FO" pictures cut from the player's stock files."""
    file21 = _stock_file(dat, vanilla, *bench_dat.GLYPH_FILES[0], 'en', input_dat)
    file19 = _stock_file(dat, vanilla, *bench_dat.GLYPH_FILES[1], 'en', input_dat)
    return bench_dat.dh_art(file21), bench_dat.fo_art(file21, file19)


def screen_dx(image: dolfile.DolImage) -> int:
    """The roster screen's shift of the grid in use (0 without the roster's grid step)."""
    try:
        from ..Roster import state as roster_state
    except ImportError:
        import state as roster_state
    try:
        cols = roster_state._shape(image)[0]
    except Exception:          # noqa: BLE001 - a DOL without the grid code: the stock screen
        return 0
    return grid.screen_dx(cols)


def layout_copies(image: dolfile.DolImage) -> dict[str, tuple[int, int]]:
    words = dhs.read_record(image, layout_file.RECORD)
    return {lang: dhs.slot(words, lang)[:2] for lang in dhs.LANGS}


def _update_layout(image, dat, vanilla, transform, reserved, from_stock: bool, input_dat=None) -> tuple[list[str], dict]:
    """Rewrite the three select layout copies with ``transform(data) -> (data, ids)``: in place when a moved copy
    keeps its size, else into new DAT hammerspace (the stock copies are never written). ``from_stock``: the
    source is the stock copy of each language (``1_Input/main.dol``'s record), not the current one."""
    stock_words = dhs.read_record(vanilla, layout_file.RECORD)
    words = dhs.read_record(image, layout_file.RECORD)
    log, ids = [], None
    placed: dict[tuple[int, int], tuple[int, int]] = {}
    for lang in dhs.LANGS:
        src = dhs.slot(stock_words, lang)[:2] if from_stock else dhs.slot(words, lang)[:2]
        offset, length = src
        if src in placed:
            dhs.set_slot(words, lang, *placed[src])
            continue
        old = (input_dat or dat).read(offset, length) if offset < dhs.BASE_SIZE else dat.read(offset, length)
        new, ids = transform(old)
        current = dhs.slot(words, lang)[:2]
        taken = [r for r in dhs.routed_ranges(image) if r != current] + list(reserved)
        if current[0] >= dhs.BASE_SIZE and current == src and len(new) <= length:
            at = offset
            dat.write(offset, new + bytes(length - len(new)))
        else:
            if current[0] >= dhs.BASE_SIZE and current != dhs.slot(stock_words, lang)[:2]:
                dat.write(current[0], bytes(current[1]))             # our old copy
            at = dhs.allocate(dat, len(new), taken)
            dat.write(at, new)
        placed[src] = (at, len(new))
        dhs.set_slot(words, lang, at, len(new))
        log.append(f'select layout ({lang}): 0x{length:X} -> 0x{len(new):X} bytes'
                   + (' (in place)' if at == offset else f', 0x{offset:08X} -> 0x{at:08X}'))
    dhs.write_record(image, layout_file.RECORD, words)
    return log, ids


def _popup_builders(image: dolfile.DolImage) -> dict:
    """The custom CPU level's caption builder when that level is on (``Roster/messages`` reserves its index)."""
    engine = _custom_cpu()
    record = engine.detect(image)
    if record is None:
        return {}
    try:
        from ..CustomCpu import menu_files
    except ImportError:
        from CustomCpu import menu_files
    return {messages.POPUP: lambda stock: menu_files.popup_message(stock, record.button)}


def apply(image: dolfile.DolImage, dat, vanilla: dolfile.DolImage, settings: Settings, reserved=(), input_dat=None,
          from_stock: bool | None = None, stock_get=None) -> list[str]:
    """The bench on with ``settings``: the layout file, the caption table, then the DOL. ``from_stock``: the
    layout transform's source (default: the stock copies unless a roster holds the file). A roster DOL with the
    bench already on is refused (the layout file would get the nodes twice): ``Bench/runner`` runs the roster
    again then."""
    if dat is None:
        raise BenchError('bench players: dt_na.dat is missing in the output folder')
    hs = dol_hammerspace.DolHammerspace.open(image)
    roster = hs is not None and hs.has_data
    if from_stock is None:
        from_stock = not roster
    if not from_stock and is_on(image):
        raise BenchError('bench players: already on in a roster-built game; run the roster again to change it')
    dh_art, fo_art = pictures(dat, vanilla, input_dat)
    dx = screen_dx(image)
    transform = lambda data: bench_dat.layout_bytes(data, settings.slots, dx, dh_art, fo_art,  # noqa: E731
                                                       designated=settings.dh)
    log, ids = _update_layout(image, dat, vanilla, transform, reserved, from_stock, input_dat)
    log += messages.apply_dat(image, dat, vanilla,
                              {**_popup_builders(image), messages.SUBSTITUTE: messages.substitute_message},
                              reserved, input_dat)
    log += apply_dol(image, settings, ids, messages.SUBSTITUTE, owns_layout=from_stock, stock_get=stock_get)
    return log


def remove(image: dolfile.DolImage, dat, vanilla: dolfile.DolImage | None) -> list[str]:
    """The bench off: stock words, the section dropped, the caption table without "Substitute" (the custom CPU
    caption stays), and the select layout record back to stock when the bench owned the copies. Returns log lines."""
    deployed = detect(image)
    was_on = unhook(image)
    log = ['bench players: off' if was_on else 'bench players: already off']
    if vanilla is None or dat is None:
        return log
    log += messages.apply_dat(image, dat, vanilla, _popup_builders(image))
    if deployed is not None and deployed.owns_layout:
        words = dhs.read_record(image, layout_file.RECORD)
        stock_words = dhs.read_record(vanilla, layout_file.RECORD)
        if words != stock_words:
            for lang in dhs.LANGS:
                offset, length, _alloc = dhs.slot(words, lang)
                if offset >= dhs.BASE_SIZE and dhs.slot(stock_words, lang)[0] != offset:
                    dat.write(offset, bytes(length))
            dhs.write_record(image, layout_file.RECORD, stock_words)
            log.append('bench players: the select layout record is back to the stock copies')
    return log
