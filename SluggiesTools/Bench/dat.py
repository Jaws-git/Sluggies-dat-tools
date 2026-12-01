"""The bench's ``dt_na.dat`` side: the select layout file (dir 119 file 19, through ``Icons/layout2d.Layout``).

``layout_bytes(data, n, screen_dx, dh, fo)`` adds, for N bench slots per team:

* N roster slots per team as nodes 9.. of the roster rows (elements ``0xB8`` / ``0xB9``), right of the nine
  (``roster_bench``: x0 535 + the roster screen's shift, 44 px apart at scale 0.75; 6 and 7 slots pack tighter
  to stay inside 220 px), then, with the DH, the 10th order slot's node (``SLOT10_DX`` further right).
* The stat cards (elements ``0xB5`` / ``0xB4``) moved left and shrunk to make room (``STAT_CARDS``).
* N bench cell frames appended to the defense screen's cell element ``0xB`` (frames 10..; the position -> frame
  table in the DOL maps bench positions 9.. to them): with the DH, his cell at the field's bottom right and the
  others a column left of the field; without it, all N in the column (``field_bench``; 6 and 7 slots step
  closer).
* Three new elements built from the player's own game textures (none of the art ships): the "DH" picture
  (``dh_art``: the D and H of two stock words of dir 119 file 21's CI4 page 6), the batting-order digits 1..9
  (the stock digit rows of file 19) and the "FO" (fielder only) picture (``fo_art``: an F of file 21 and an O of
  file 19). Their element ids are returned for the code (``li r6, <element>`` sites).

Everything else in the file stays as the roster steps left it: this transform runs after the grid, wheels and
names steps (``Roster/layout_file.LayoutFiles.update``), so the rows and element ``0xB`` are in their final
state and the new elements take the next free ids.
"""

import struct

from PIL import Image

try:
    from ..Icons import layout2d
    from ..Roster import names
    from .layout import BENCH_FRAME, DEFAULT_BENCH, check_size
except ImportError:
    from Icons import layout2d
    import names
    from Bench.layout import BENCH_FRAME, DEFAULT_BENCH, check_size

ROSTER_ROWS = (0xB8, 0xB9)                # team 0 / team 1 roster slots (nodes 0..8 the nine)
DEFENSE_CELLS = 0xB                       # the defense screen's cell frames (10 stock: 9 positions + 1)
STAT_CARDS = dict(elements=(0xB5, 0xB4), anchor=567, new_anchor=-103, scale=0.88)
SPRITE_TEMPLATE = 0xA8                    # a one-sprite element the pictures are copies of
CATCHER_NODE = 3                          # element 0xB's frame of position 1 (C), the cell frame copied
SLOT10_DX = 219                           # the 10th order slot's node, right of slot 9
ROSTER_SPAN, ROSTER_STEP, ROSTER_SCALE = 220, 44, 0.75
FIELD_SPAN, FIELD_STEP = 160, 40
DH_ABOVE_Y = -38                          # the "DH" picture's second node: above a field cell
NUM_ROW0, NUM_XY, NUM_SCALE, NUM_SIZE = 0x119, (-17, 17), 0.55, (20, 22)
WHITE4 = (0xFFFFFFFF,) * 4
# glyphs: ((directory, file), row, first column, end column, page, the row's pixel rect on the page)
DH_GLYPHS = (((119, 21), 2, 1, 20, 6, (222, 353, 414, 382)), ((119, 21), 1, 63, 82, 6, (222, 324, 414, 353)))
DH_ART_SIZE, DH_ART_SCALE = (37, 29), 0.8
FO_F_GLYPH = ((119, 21), 9, 0, 17, 6, (222, 556, 414, 585))
FO_O_GLYPH = ((119, 19), 0xE7, 30, 50, 92, (874, 693, 991, 732))
FO_O_ROWS, FO_O_Y, FO_O_OVERLAP = (11, 31), 3, 1
FO_ART_SIZE = (17 - FO_O_OVERLAP + 20, 29)
GLYPH_FILES = ((119, 21), (119, 19))       # the stock files the pictures are cut from
OUTLINE = (20, 22, 28, 255)
GX_CI4, TL_IA8 = 8, 0
X_OFFSETS, Y_OFFSETS = (0x08, 0x18, 0x1C), (0x0A, 0x1A, 0x1E)


class BenchLayoutFileError(layout2d.Layout2dError):
    pass


def roster_bench(n: int) -> dict:
    """Placement of the roster rows' bench slots: 44 px apart at 0.75 up to 5; packed into 220 px above."""
    step = min(ROSTER_STEP, ROSTER_SPAN // n)
    return dict(x0=535, step=step, scale=ROSTER_SCALE * step / ROSTER_STEP)


def field_bench(n: int, designated: bool = True) -> dict:
    """Placement of the defense screen's bench cells: with the DH, his cell at (84, 84) and the others a column at
    x -121 from y -72; without it, all N in that column."""
    column = n - 1 if designated else n
    return dict(x=-121, y0=-72, step=min(FIELD_STEP, FIELD_SPAN // max(1, column)), scale=0.75,
                dh=(84, 84) if designated else None)


def field_bench_xy(k: int, field: dict) -> tuple[int, int]:
    if field['dh'] is None:
        return field['x'], field['y0'] + k * field['step']
    if k == 0:
        return field['dh']
    return field['x'], field['y0'] + (k - 1) * field['step']


# -- node edits -----------------------------------------------------------------------------------------------------

def _moved(node: bytes, dx: int, dy: int) -> bytes:
    node = bytearray(node)
    for offset, _record in layout2d.node_records(bytes(node)):
        for o in X_OFFSETS:
            struct.pack_into('>h', node, offset + o, struct.unpack_from('>h', node, offset + o)[0] + dx)
        for o in Y_OFFSETS:
            struct.pack_into('>h', node, offset + o, struct.unpack_from('>h', node, offset + o)[0] + dy)
    return bytes(node)


def _scaled(node: bytes, s: float) -> bytes:
    node = bytearray(node)
    for offset, record in layout2d.node_records(bytes(node)):
        if len(record) >= 0x3C:
            sx, sy = struct.unpack_from('>ff', node, offset + 0x34)
            struct.pack_into('>ff', node, offset + 0x34, sx * s, sy * s)
    return bytes(node)


def _xy(node: bytes) -> tuple[int, int]:
    return struct.unpack_from('>hh', node, 4 + 8)


def _append_nodes(lay: layout2d.Layout, element: int, nodes: list) -> None:
    lay.set_nodes(element, lay.node_blobs(element) + list(nodes))


def _roster_rows(lay: layout2d.Layout, n: int, screen_dx: int, designated: bool = True) -> None:
    cfg = roster_bench(n)
    for element in ROSTER_ROWS:
        stock = lay.node_blobs(element)
        if len(stock) != 9:
            raise BenchLayoutFileError(f'element 0x{element:X} has {len(stock)} roster slots, expected 9')
        last = stock[8]
        x_last = _xy(last)[0]
        nodes = [_scaled(_moved(last, round(cfg['x0'] + screen_dx + i * cfg['step']) - x_last, 0), cfg['scale'])
                 for i in range(n)]
        if designated:                              # the 10th order slot: the DH's target fields only
            nodes.append(_moved(last, SLOT10_DX, 0))
        _append_nodes(lay, element, nodes)


def _stat_cards(lay: layout2d.Layout, screen_dx: int) -> None:
    cfg = STAT_CARDS
    anchor, s = cfg['anchor'] + screen_dx, cfg['scale']
    for element in cfg['elements']:
        nodes = []
        for node in lay.node_blobs(element):
            node = bytearray(node)
            for offset, record in layout2d.node_records(bytes(node)):
                if len(record) < 0x3C:
                    raise BenchLayoutFileError(f'element 0x{element:X}: not a stat card node')
                if struct.unpack_from('>h', node, offset + 8)[0] != anchor:
                    raise BenchLayoutFileError(f'element 0x{element:X}: the stat card is not at x {anchor}')
                for o in X_OFFSETS:
                    x = struct.unpack_from('>h', node, offset + o)[0]
                    struct.pack_into('>h', node, offset + o, round(cfg['new_anchor'] + (x - anchor) * s))
                sx, sy = struct.unpack_from('>ff', node, offset + 0x34)
                struct.pack_into('>ff', node, offset + 0x34, sx * s, sy * s)
            nodes.append(bytes(node))
        lay.set_nodes(element, nodes)


def _bench_cells(lay: layout2d.Layout, n: int, designated: bool = True) -> None:
    stock = lay.node_blobs(DEFENSE_CELLS)
    if len(stock) != BENCH_FRAME:
        raise BenchLayoutFileError(f'element 0x{DEFENSE_CELLS:X} has {len(stock)} frames, expected {BENCH_FRAME}')
    catcher = stock[CATCHER_NODE]
    cx, cy = _xy(catcher)
    field = field_bench(n, designated)
    nodes = []
    for k in range(n):
        x, y = field_bench_xy(k, field)
        nodes.append(_scaled(_moved(catcher, x - cx, y - cy), field['scale']))
    _append_nodes(lay, DEFENSE_CELLS, nodes)


# -- textures and glyphs ---------------------------------------------------------------------------------------------

def _descriptor(lay: layout2d.Layout, page: int) -> bytes:
    count = struct.unpack_from('>H', lay.prefix, 0x20)[0]
    if not 0 <= page < count:
        raise BenchLayoutFileError(f'texture page {page} is not in the file ({count} pages)')
    at = 0x24 + page * layout2d.TEXTURE_DESCRIPTOR_SIZE
    return lay.prefix[at:at + layout2d.TEXTURE_DESCRIPTOR_SIZE]


def _row(lay: layout2d.Layout, row: int) -> tuple:
    if not 0 <= row < len(lay.rows):
        raise BenchLayoutFileError(f'resource row 0x{row:X} is not in the file ({len(lay.rows)} rows)')
    return struct.unpack('>HH4f', lay.rows[row])


def _glyph(lay: layout2d.Layout, spec) -> Image.Image:
    """One letter cut from a stock word (RGBA, the row's cell height): ``spec`` = ((dir, file), row, first
    column, end column, page, the row's pixel rect on the page (checked)). The page must be the stock CI4 page
    with 16 IA8 colours. The cut columns get the dark outline colour where the letter has ink (the letters of a
    word touch)."""
    (d, f), row, c0, c1, page_no, want = spec
    desc = _descriptor(lay, page_no)
    img, pal = struct.unpack_from('>II', desc, 0)
    h, w = struct.unpack_from('>HH', desc, 8)
    if (w, h, desc[0x17], desc[0x1A], struct.unpack_from('>H', desc, 0x18)[0]) != (1024, 1024, GX_CI4, TL_IA8, 16):
        raise BenchLayoutFileError(f'dir {d} file {f} page {page_no} is not the stock CI4 / IA8 page')
    base = layout2d.TEXTURE_OFFSET_BASE
    colours = []
    for i in range(16):
        v = struct.unpack_from('>H', lay.prefix, base + pal + 2 * i)[0]
        colours.append((v & 0xFF,) * 3 + (v >> 8,))
    page, _zero, v1, u1, v2, u2 = _row(lay, row)
    rect = tuple(round(v * 1024) for v in (u1, v1, u2, v2))
    if page != page_no or rect != want:
        raise BenchLayoutFileError(f'dir {d} file {f} row 0x{row:X} moved ({page}, {rect})')
    glyph = Image.new('RGBA', (c1 - c0, rect[3] - rect[1]))
    px = glyph.load()
    tiles = w // 8
    for y in range(glyph.height):
        for x in range(glyph.width):
            gx, gy = rect[0] + c0 + x, rect[1] + y
            b = lay.prefix[base + img + ((gy // 8) * tiles + gx // 8) * 32 + (gy % 8) * 4 + (gx % 8) // 2]
            c = colours[b >> 4 if gx % 2 == 0 else b & 15]
            if x in (0, glyph.width - 1) and c[3]:
                c = OUTLINE
            px[x, y] = c
    return glyph


def dh_art(file21: bytes) -> Image.Image:
    """The "DH" picture (RGBA, ``DH_ART_SIZE``) from the stock dir 119 file 21."""
    lay = layout2d.Layout(file21)
    out = Image.new('RGBA', DH_ART_SIZE)
    x_at = 0
    for spec in DH_GLYPHS:
        glyph = _glyph(lay, spec)
        out.alpha_composite(glyph, (x_at, 0))
        x_at += glyph.width - 1
    if x_at + 1 != DH_ART_SIZE[0]:
        raise BenchLayoutFileError('the "DH" glyphs do not fill the picture')
    return out


def fo_art(file21: bytes, file19: bytes) -> Image.Image:
    """The "FO" (fielder only) picture: file 21's F and file 19's O on the D's cap line."""
    f = _glyph(layout2d.Layout(file21), FO_F_GLYPH)
    o = _glyph(layout2d.Layout(file19), FO_O_GLYPH).crop((0, FO_O_ROWS[0], FO_O_GLYPH[3] - FO_O_GLYPH[2],
                                                          FO_O_ROWS[1]))
    px = o.load()
    for y in range(o.height):                      # the O's inside gets the outline colour where it is thin
        ink = [x for x in range(o.width) if px[x, y][3] > 128]
        for x in range(ink[0], ink[-1] + 1) if ink else ():
            if px[x, y][3] < 128:
                px[x, y] = OUTLINE
    out = Image.new('RGBA', FO_ART_SIZE)
    out.alpha_composite(f, (0, 0))
    out.alpha_composite(o, (f.width - FO_O_OVERLAP, FO_O_Y))
    if f.width - FO_O_OVERLAP + o.width != FO_ART_SIZE[0]:
        raise BenchLayoutFileError('the "FO" glyphs do not fill the picture')
    return out


def _sprite_template(lay: layout2d.Layout) -> tuple[bytearray, int, int]:
    """Element ``SPRITE_TEMPLATE``'s bytes, the offset of its one node and of the node's key."""
    elem = bytearray(lay.elements[SPRITE_TEMPLATE])
    nodes = lay.node_blobs(SPRITE_TEMPLATE)
    fo = struct.unpack_from('>I', elem, 0x0C + 4)[0]
    if len(nodes) != 1 or struct.unpack_from('>HH', elem, fo) != (1, 0x50) or elem[fo + 4 + 4] != 4 \
            or struct.unpack_from('>hh', elem, fo + 4 + 8) != (0, 0):
        raise BenchLayoutFileError(f'element 0x{SPRITE_TEMPLATE:X} is not a one-sprite element at (0, 0)')
    return elem, fo, fo + 4


def _picture_element(lay: layout2d.Layout, art: Image.Image, size: tuple, scale: float) -> tuple[int, bytes]:
    """A new RGB5A3 page with ``art``, its row, and a copy of the sprite template showing it centred at
    ``scale``. Returns (the element's id, its key record)."""
    w, h = (-(-v // 4) * 4 for v in size)
    page_img = Image.new('RGBA', (w, h))
    page_img.alpha_composite(art.convert('RGBA'), (0, 0))
    page = lay.add_texture(names.rgb5a3(page_img), w, h, names.GX_RGB5A3, 0)
    row = lay.add_row(page, (0.0, 0.0, size[1] / h, size[0] / w))
    elem, fo, key = _sprite_template(lay)
    struct.pack_into('>H', elem, key + 6, row)
    struct.pack_into('>8h', elem, key + 0x28, *[-(size[0] // 2), -(size[1] // 2)] * 4)
    struct.pack_into('>4I', elem, key + 0x40, *WHITE4)
    struct.pack_into('>ff', elem, key + 0x38, scale, scale)
    return lay.add_element(bytes(elem)), bytes(elem[fo:fo + 4 + 0x50])


def _dh_element(lay: layout2d.Layout, art: Image.Image) -> int:
    element, node = _picture_element(lay, art, DH_ART_SIZE, DH_ART_SCALE)
    above = bytearray(node)                        # node 1: above a field cell (the DH's target)
    for o in X_OFFSETS:
        struct.pack_into('>hh', above, 4 + o, 0, DH_ABOVE_Y)
    _append_nodes(lay, element, [bytes(above)])
    return element


def _fo_element(lay: layout2d.Layout, art: Image.Image) -> int:
    return _picture_element(lay, art, FO_ART_SIZE, DH_ART_SCALE)[0]


def _digits_element(lay: layout2d.Layout) -> int:
    """Element of 9 nodes, node i the stock digit i + 1 (rows ``NUM_ROW0`` + 1 ..), each a copy of the sprite
    template's key at ``NUM_XY``, centred, white, at ``NUM_SCALE``."""
    keys = []
    element = None
    for i in range(9):
        row = NUM_ROW0 + 1 + i
        page, _zero, v1, u1, v2, u2 = _row(lay, row)
        ph, pw = struct.unpack_from('>HH', _descriptor(lay, page), 8)
        w, h = round((u2 - u1) * pw), round((v2 - v1) * ph)
        if (w, h) != NUM_SIZE:
            raise BenchLayoutFileError(f'digit row 0x{row:X} is {w} x {h}, expected {NUM_SIZE[0]} x {NUM_SIZE[1]}')
        elem, fo, key = _sprite_template(lay)
        struct.pack_into('>H', elem, key + 6, row)
        for o in X_OFFSETS:
            struct.pack_into('>hh', elem, key + o, *NUM_XY)
        struct.pack_into('>8h', elem, key + 0x28, *[-(w // 2), -(h // 2)] * 4)
        struct.pack_into('>ff', elem, key + 0x38, NUM_SCALE, NUM_SCALE)
        struct.pack_into('>4I', elem, key + 0x40, *WHITE4)
        if i == 0:
            element = lay.add_element(bytes(elem))
        keys.append(bytes(elem[fo:fo + 4 + 0x50]))
    _append_nodes(lay, element, keys[1:])
    return element


def element_ids(data: bytes) -> dict:
    """The ids the three new elements take when added to ``data`` (the file before the bench transform)."""
    first = len(layout2d.Layout(data).elements)
    return {'dh': first, 'num': first + 1, 'fo': first + 2}


def layout_bytes(data: bytes, n: int = DEFAULT_BENCH, screen_dx: int = 0, dh: Image.Image | None = None,
                 fo: Image.Image | None = None, designated: bool = True) -> tuple[bytes, dict]:
    """Dir 119 file 19 with the bench's nodes and elements (module docstring). ``screen_dx``: the roster screen's
    shift (``Roster/grid.screen_dx`` of the grid in use). ``dh`` / ``fo``: the pictures (``dh_art`` / ``fo_art``).
    ``designated``: the DH switch; off, there is no DH cell (all N in the column) and no 10th order slot node (the
    three elements are added either way, so the ids stay the same). Returns (the file, the new elements' ids)."""
    check_size(n)
    try:
        lay = layout2d.Layout(data)
        _roster_rows(lay, n, screen_dx, designated)
        _stat_cards(lay, screen_dx)
        _bench_cells(lay, n, designated)
        ids = {'dh': _dh_element(lay, dh), 'num': _digits_element(lay), 'fo': _fo_element(lay, fo)}
        return lay.to_bytes(), ids
    except (struct.error, ValueError, IndexError) as exc:
        raise BenchLayoutFileError(f'the select layout is damaged: {type(exc).__name__}: {exc}') from exc
