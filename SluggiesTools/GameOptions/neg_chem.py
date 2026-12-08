"""The bad chemistry marker's picture: a skull in the select layout file, and its row number in ``main.dol``.

The game option ``neg_chem_display`` (``game_options.NEG_CHEM_KEY``) is ten hooks in ``main.dol``. Its stubs
draw the stock note element with another resource row, whose number they read at
``dol_hammerspace.NEG_CHEM_ROW``; while that word is 0 they do what the stock code does. This module is the
other half: ``sync`` adds the skull to the select layout file (dir 119 file 19: one 24 x 24 RGB5A3 page of its
own, never a spot on a stock atlas, and one resource row) and writes the row's number into that word.

The row is the next free one of the file as ``sync`` finds it, so it depends on what the roster's steps and the
bench added before. Whoever builds the select layout file anew therefore calls ``sync`` afterwards: the roster
run (after its carries), the bench's runner, the game options' runner. ``sync`` is safe to call at any time: it
looks for the skull's page in each copy first and adds nothing twice.

Without a roster and without the bench the stock copies have no room, so ``sync`` moves them into DAT
hammerspace (``Bench/section._update_layout``, as the bench does) and, once the option is off, puts the record
back. Copies the roster or the bench own keep the unused page and row when the option goes off; their next
rebuild starts from stock.

The art is fixed (``ART``): gray with a thin red outline, the note's 21 x 24 pixels.
"""

import struct

from PIL import Image

try:
    from ..Bench import section as bench_section
    from ..Dol import dolfile
    from ..Icons import layout2d
    from ..Roster import dat_hammerspace as dhs
    from ..Roster import dol_hammerspace, layout_file, names
    from . import game_options
except ImportError:
    from Bench import section as bench_section
    from Dol import dolfile
    from Icons import layout2d
    import dat_hammerspace as dhs
    import dol_hammerspace
    import layout_file
    import names
    from GameOptions import game_options

KEY = game_options.NEG_CHEM_KEY
WHAT = 'bad chemistry marker'
ART = (
    '.....RRRRRRRRRRR.....',
    '...RRLLLLLLLLLGGRR...',
    '..RLLLLLLLLGGGGGGGR..',
    '.RLLLLLGGGGGGGGGGGDR.',
    '.RLLLGGGGGGGGGGGGGDR.',
    'RLLLGGGGGGGGGGGGGGGDR',
    'RLLGGGGGGGGGGGGGGGGDR',
    'RLLGGGGGGGGGGGGGGGGDR',
    'RLGKKKKKKGGGKKKKKKGDR',
    'RLGKKKKKKKGKKKKKKKGDR',
    'RLGKKKKKKKGKKKKKKKGDR',
    'RGGKKKKKKKGKKKKKKKGDR',
    'RGGGKKKKKGGGKKKKKGGDR',
    'RGGGGGGGGGKGGGGGGGDDR',
    '.RGGGGGGGKKKGGGGGGDR.',
    '.RDGGGGGGKKKGGGGGDDR.',
    '..RRDGGGGGGGGGGGDRR..',
    '....RGGGGGGGGGGGR....',
    '....RGKGGKGGKGGKR....',
    '....RGKGGKGGKGGKR....',
    '....RGGGGGGGGGGDR....',
    '....RDGKGGKGGKDDR....',
    '.....RDDDDDDDDDR.....',
    '......RRRRRRRRR......',
)
COLOURS = {'.': (0, 0, 0, 0), 'R': (200, 16, 24, 255), 'L': (232, 232, 236, 255), 'G': (176, 178, 186, 255),
           'D': (120, 122, 132, 255), 'K': (24, 24, 32, 255)}
ART_SIZE = (21, 24)                    # the stock note's cell (rows 0x62 / 0x63)
PAGE_SIZE = (24, 24)                   # whole 4 x 4 blocks
TEMPLATE_PAGE = 0                      # the new descriptor copies its sampler fields (as the bench's pictures do)
FORMAT_OFFSET = 0x17                   # texture descriptor: the GX format byte


class NegChemError(game_options.GameOptionError):
    pass


def art() -> Image.Image:
    """The skull (RGBA, ``ART_SIZE``)."""
    image = Image.new('RGBA', ART_SIZE)
    for y, line in enumerate(ART):
        for x, char in enumerate(line):
            image.putpixel((x, y), COLOURS[char])
    return image


def page_bytes() -> bytes:
    """The skull's texture page (RGB5A3, ``PAGE_SIZE``, the art in its top left corner)."""
    page = Image.new('RGBA', PAGE_SIZE)
    page.alpha_composite(art(), (0, 0))
    return names.rgb5a3(page)


def find_row(data: bytes) -> int | None:
    """The skull's resource row in a select layout file, None when the file has no skull page."""
    lay = layout2d.Layout(data)
    want = page_bytes()
    count = struct.unpack_from('>H', lay.prefix, 0x20)[0]
    for page in range(count):
        at = 0x24 + page * layout2d.TEXTURE_DESCRIPTOR_SIZE
        image, _palette, height, width = struct.unpack_from('>IIHH', lay.prefix, at)
        start = layout2d.TEXTURE_OFFSET_BASE + image
        if ((width, height) != PAGE_SIZE or lay.prefix[at + FORMAT_OFFSET] != names.GX_RGB5A3
                or lay.prefix[start:start + len(want)] != want):
            continue
        for row, blob in enumerate(lay.rows):
            if struct.unpack_from('>H', blob, 0)[0] == page:
                return row
    return None


def layout_bytes(data: bytes) -> tuple[bytes, int]:
    """``data`` with the skull's page and row (unchanged when it has them), and the row."""
    row = find_row(data)
    if row is not None:
        return data, row
    lay = layout2d.Layout(data)
    page = lay.add_texture(page_bytes(), PAGE_SIZE[0], PAGE_SIZE[1], names.GX_RGB5A3, TEMPLATE_PAGE)
    row = lay.add_row(page, (0.0, 0.0, ART_SIZE[1] / PAGE_SIZE[1], ART_SIZE[0] / PAGE_SIZE[0]))
    return lay.to_bytes(), row


def row_in_dol(image: dolfile.DolImage) -> int:
    """The row the stubs draw (0: none, or no DOL hammerspace)."""
    if not image.is_mapped(dol_hammerspace.NEG_CHEM_ROW, 2):
        return 0
    return struct.unpack('>H', image.read(dol_hammerspace.NEG_CHEM_ROW, 2))[0]


def _set_row(image: dolfile.DolImage, row: int) -> None:
    if image.is_mapped(dol_hammerspace.NEG_CHEM_ROW, 2):
        image.write(dol_hammerspace.NEG_CHEM_ROW, struct.pack('>H', row))


def _copies(image: dolfile.DolImage, dat, input_dat) -> dict[tuple[int, int], bytes]:
    """The select layout copies the DOL routes to: ``{(offset, length): bytes}`` (stock ranges from the input
    file when there is one, as the bench reads them)."""
    out = {}
    for where in set(bench_section.layout_copies(image).values()):
        source = (input_dat or dat) if where[0] < dhs.BASE_SIZE else dat
        out[where] = source.read(*where)
    return out


def _has_roster(image: dolfile.DolImage) -> bool:
    hs = dol_hammerspace.DolHammerspace.open(image)
    return hs is not None and hs.has_data


def _release(image: dolfile.DolImage, dat, vanilla: dolfile.DolImage, input_dat) -> list[str]:
    """The option is off: on a game without a roster and without the bench, the copies ``sync`` moved go and the
    record points at the stock files again. Other owners' copies stay as they are."""
    if _has_roster(image) or bench_section.is_on(image):
        return []
    words = dhs.read_record(image, layout_file.RECORD)
    stock_words = dhs.read_record(vanilla, layout_file.RECORD)
    if words == stock_words:
        return []
    moved = {where: data for where, data in _copies(image, dat, input_dat).items() if where[0] >= dhs.BASE_SIZE}
    try:
        ours = all(find_row(data) is not None for data in moved.values())
    except (layout2d.Layout2dError, struct.error):
        ours = False
    if not ours:
        return [f'{WHAT}: the select layout was moved by something else; left as it is']
    for offset, length in moved:
        dat.write(offset, bytes(length))
    dhs.write_record(image, layout_file.RECORD, stock_words)
    return [f'{WHAT}: the select layout record is back to the stock files']


def sync(image: dolfile.DolImage, dat, vanilla: dolfile.DolImage | None, reserved=(), input_dat=None) -> list[str]:
    """Make the select layout file and the row word match the option's state in ``image``; returns log lines.

    On: every copy gets the skull (once) and the word its row. Off: the word is 0 and copies only this option
    moved are given back. ``dat`` / ``vanilla`` missing: the word is 0, so the stubs draw nothing new."""
    if not game_options.is_on(image, KEY):
        _set_row(image, 0)
        if dat is None or vanilla is None:
            return []
        return _release(image, dat, vanilla, input_dat)
    if dat is None or vanilla is None:
        _set_row(image, 0)
        return [f'{WHAT}: ' + ('dt_na.dat is missing' if dat is None else 'the original main.dol is missing')
                + ', the skull was not added to the select layout; no skull is drawn until it is']
    try:
        current = {find_row(data) for data in _copies(image, dat, input_dat).values()}
        log = []
        if None in current:
            rows = []

            def transform(data):
                new, row = layout_bytes(data)
                rows.append(row)
                return new, row

            log, _row = bench_section._update_layout(image, dat, vanilla, transform, reserved, False, input_dat)
            current = set(rows)
    except (layout2d.Layout2dError, struct.error, ValueError, IndexError) as exc:
        _set_row(image, 0)
        raise NegChemError(f'{WHAT}: the select layout cannot be read ({type(exc).__name__}: {exc})') from exc
    if len(current) != 1:
        _set_row(image, 0)
        raise NegChemError(f'{WHAT}: the language copies of the select layout disagree about the skull\'s row '
                           f'({", ".join(str(r) for r in sorted(current))})')
    row, = current
    was = row_in_dol(image)
    _set_row(image, row)
    if log or was != row:
        log.append(f'{WHAT}: the skull is resource row 0x{row:X} of the select layout (dir 119 file 19)')
    return log
