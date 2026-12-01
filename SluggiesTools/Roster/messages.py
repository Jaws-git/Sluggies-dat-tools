"""Dir 121 file 4, the popup caption table, with the extra messages of our features appended.

The stock table has ``STOCK_COUNT`` (0x124) messages per language copy. Two features append one each, at fixed,
reserved indices, so neither depends on whether the other is on:

* ``POPUP`` (0x124): the custom CPU level's button caption (``CustomCpu/menu_files``);
* ``SUBSTITUTE`` (0x125): the bench players' "Substitute" pause-menu entry (``Bench``).

``table`` rebuilds a copy from its stock bytes with the messages given; an index below the highest one given
that no feature fills holds an empty message, so a message always has its index. ``apply_dat`` builds every
language copy from the stock file (offsets and lengths from ``1_Input/main.dol``'s record, bytes from the output
``dt_na.dat`` or ``input_dat``), writes the copies to DAT hammerspace and routes them by the directory record,
exactly as ``CustomCpu/menu_files`` did for its caption alone; with no messages at all it puts the stock record
back and zeroes our copies. Both features call it with the union of the messages that should be in the file
(each asks the other whether it is on), so a deploy, a redeploy, a removal and a roster run all end with the
same file.
"""

import struct
from typing import Callable

try:
    from . import dat_hammerspace as dhs
    from . import names
except ImportError:
    import dat_hammerspace as dhs
    import names

MSG_DIR, MSG_FILE = 121, 4
STOCK_COUNT = 0x124
POPUP = STOCK_COUNT                      # the custom CPU level's caption
SUBSTITUTE = STOCK_COUNT + 1             # the bench's "Substitute"
SUBSTITUTE_TEXT = 'Substitute'
Builder = Callable[[bytes], bytes]       # (the stock copy of a language) -> the message's bytes


class MessageFileError(RuntimeError):
    pass


def encode_text(text: str) -> bytes:
    """``text`` in the message tables' encoding (printable ASCII as fullwidth forms, space, Latin-1 as itself),
    without the terminator."""
    return b''.join(struct.pack('>H', ord(ch) + 0xFEE0 if '!' <= ch <= '~' else ord(ch)) for ch in text)


def substitute_message(_stock: bytes = b'') -> bytes:
    """The "Substitute" entry: the game's white text prefix, then the word."""
    return b'\xF0\x00' + encode_text(SUBSTITUTE_TEXT)


def table(stock: bytes, extras: dict[int, bytes]) -> bytes:
    """``stock`` (a stock copy) with ``extras`` ({index: message bytes}, indices ``POPUP`` / ``SUBSTITUTE``)
    appended; indices below the highest given that are not given hold an empty message. Empty ``extras``: the
    stock table itself."""
    msgs = names.messages(stock)
    if len(msgs) != STOCK_COUNT:
        raise MessageFileError(f'the popup message table has {len(msgs)} messages, expected {STOCK_COUNT}')
    if not extras:
        return bytes(stock)
    bad = [i for i in extras if i not in (POPUP, SUBSTITUTE)]
    if bad:
        raise MessageFileError(f'no reserved message index {bad}')
    out = list(msgs)
    for index in range(STOCK_COUNT, max(extras) + 1):
        out.append(extras.get(index, b''))
    return names.build_table(out)


def count(data: bytes) -> int:
    """How many messages a copy holds (stock: ``STOCK_COUNT``)."""
    return len(names.messages(data))


def record(image) -> int:
    return dhs.dir_pointers(image)[MSG_DIR] + MSG_FILE * dhs.RECORD_SIZE


def stock_copy(dat, vanilla, lang: str, input_dat=None) -> bytes:
    offset, length, _alloc = dhs.slot(dhs.read_record(vanilla, record(vanilla)), lang)
    if offset >= dhs.BASE_SIZE:
        raise MessageFileError(f'dir {MSG_DIR} file {MSG_FILE}: 1_Input/main.dol routes it into hammerspace')
    return (input_dat or dat).read(offset, length)


def apply_dat(image, dat, vanilla, builders: dict[int, Builder], reserved=(), input_dat=None) -> list[str]:
    """Build the file's three language copies with the messages of ``builders`` ({index: builder(stock copy)})
    and route them in ``image`` (``dat``: the output's ``DatFile``, written at its flush). ``vanilla``:
    ``1_Input/main.dol``'s image. ``reserved``: more ranges the allocator must not use. ``input_dat``: read the
    stock copies there instead. No builders: the stock record back (``remove_dat``). Returns log lines."""
    if not builders:
        return remove_dat(image, dat, vanilla)
    at_record = record(image)
    words = dhs.read_record(image, at_record)
    moved = 0
    for lang in dhs.LANGS:
        stock = stock_copy(dat, vanilla, lang, input_dat)
        try:
            new = table(stock, {index: build(stock) for index, build in builders.items()})
        except names.NameConfigError as exc:
            raise MessageFileError(f'popup captions ({lang}): the stock copy in dt_na.dat cannot be read ({exc})') \
                from exc
        offset, length, _alloc = dhs.slot(words, lang)
        if length == len(new) and dat.read(offset, length) == new:
            continue
        if offset >= dhs.BASE_SIZE:
            dat.write(offset, bytes(length))             # our old copy
        taken = [r for r in dhs.routed_ranges(image) if r != (offset, length)] + list(reserved)
        at = dhs.allocate(dat, len(new), taken)
        dat.write(at, new)
        dhs.set_slot(words, lang, at, len(new))
        dhs.write_record(image, at_record, words)
        moved += 1
    what = ' + '.join({POPUP: 'the custom CPU caption', SUBSTITUTE: '"Substitute"'}[i] for i in sorted(builders))
    return [f'popup captions (dir {MSG_DIR} file {MSG_FILE}, {what}): '
            + (f'{moved} language cop{"y" if moved == 1 else "ies"} written to DAT hammerspace' if moved
               else 'already in place')]


def remove_dat(image, dat, vanilla) -> list[str]:
    """The file back to its ``1_Input`` record; our copies zeroed. Returns log lines."""
    at_record = record(image)
    words = dhs.read_record(image, at_record)
    stock_words = dhs.read_record(vanilla, record(vanilla))
    if words == stock_words:
        return []
    for lang in dhs.LANGS:
        offset, length, _alloc = dhs.slot(words, lang)
        if offset >= dhs.BASE_SIZE and dhs.slot(stock_words, lang)[0] != offset and dat is not None:
            dat.write(offset, bytes(length))
    dhs.write_record(image, at_record, stock_words)
    return [f'popup captions (dir {MSG_DIR} file {MSG_FILE}) back to the stock copies']
