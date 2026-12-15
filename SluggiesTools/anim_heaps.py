"""Animation bank heaps of the output game (``3_Output_Dat/main.dol``).

The animation banks 6-13 of a character directory load into fixed-size heaps, one size per bank file: the u32
table at ``TABLE`` (``STOCK``: the largest stock bank of each file plus 130-154 bytes). A bank bigger than its
heap corrupts memory when the game loads it (a crash on entering a match). Bank 14 loads into the game heap and
has no heap of its own (``_docs/_docs_roster/RosterExpansion.md``, "Animation bank heaps").

The table is derived, never set by hand: each entry is the stock size, or what the largest bank the game routes
for that file needs (``wanted``). ``sync`` puts it right, and the dispatcher runs it after every command that can
change a character's files (``start.py``), so the table also follows a roster run, which rebuilds ``main.dol``
from the input file, and goes back to stock once the big bank is gone.

A bigger heap is taken from the game heap every scene shares, once per heap of that file a scene creates
(``HEAPS``). ``budget`` is what the game heap can give on top of the player heaps: past ``Budget.tested`` a
write is warned about, past ``Budget.limit`` it is refused (``bank_problem``: the planner and
``RouteWriter.WriteSlotAnimation``).
"""

import os
import struct
import sys
from dataclasses import dataclass

try:                                       # as SluggiesTools.anim_heaps (start.py, the GUI, the exe)
    from . import game_memory, slogger
    from .GameOptions import game_options
except ImportError:                        # as a bare module, SluggiesTools on sys.path
    _HERE = os.path.dirname(os.path.abspath(__file__))
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    import game_memory
    import slogger
    from GameOptions import game_options

FILES = tuple(range(6, 14))      # the banks with a heap of their own; bank 14 loads into the game heap
TABLE = 0x806B4770               # u32 per bank file 6-14 (the entry of file 14 is not read)
STOCK = (902_944, 1_451_424, 598_848, 647_488, 112_448, 603_648, 1_100_000, 53_728)
# Heap header (0x50), one block header and the block's alignment. The stock table leaves 130 bytes at least
# (file 9: Wario's 647,358-byte bank in 647,488), so a bank with STOCK_SLACK to spare keeps the stock heap; a
# raised heap gets OVERHEAD, a little more.
OVERHEAD = 0xA0
STOCK_SLACK = 128
ALIGN = 32
# Heaps of each file a scene creates at most. A match makes 16: 9, 1, 4, 1 and 1 of files 6-10 (the first 16
# entries of the slot list 0x806B3460); the other modes' lists (0x806B34A0-0x806B35D4, 0x80658850) hold up to
# 5, 4, 4, 4 of files 6-9, 4 of file 11 and 6 of file 12. No list names file 13; 2 is a guess.
HEAPS = (9, 4, 4, 4, 1, 4, 6, 2)
PLAYER_HEAPS = 13
# Game heap, stock memory (RAM dumps 2026-10-10, RosterExpansion.md "Game heap headroom"): what is left for
# bigger heaps at Wario City once the worst at-bat's ten file 14 banks, a run scored and a safety margin are
# taken (TESTED), and with the banks alone (LIMIT: past it an at-bat cannot load its banks).
TESTED = 645_516
LIMIT = 4_665_100 - 2_260_352
BIG_MEMORY = 0x04000000          # a player_heap_big_* level with Dolphin's 128 MB MEM2: 64 MB more game heap


def _index(file: int) -> int:
    return FILES.index(file)


def fits_stock(file: int, length: int) -> bool:
    """Whether the stock heap of ``file`` holds a bank of ``length`` bytes (always, for a file without one)."""
    return file not in FILES or length + STOCK_SLACK <= STOCK[_index(file)]


def needed(length: int) -> int:
    """The heap a bank of ``length`` bytes needs."""
    return (length + OVERHEAD + ALIGN - 1) // ALIGN * ALIGN


def wanted(largest: dict[int, int]) -> tuple[int, ...]:
    """The table for a game whose largest bank of each file is ``largest`` (``{file: bytes}``): the stock size,
    or more where a bank needs it. A bank the stock heap holds never changes its entry."""
    return tuple(stock if fits_stock(file, largest.get(file, 0)) else max(stock, needed(largest[file]))
                 for file, stock in zip(FILES, STOCK))


def sizes(image) -> tuple[int, ...]:
    """The table as ``image`` has it."""
    return struct.unpack(f'>{len(FILES)}I', image.read(TABLE, 4 * len(FILES)))


def largest(image) -> dict[int, int]:
    """``{file: bytes}``: the largest bank of each file 6-13 any character directory routes."""
    lengths = game_memory._lengths(image)
    out = dict.fromkeys(FILES, 0)
    for directory in game_memory.character_dirs(image):
        for file in FILES:
            out[file] = max(out[file], lengths.get(directory, {}).get(file, 0))
    return out


def cost(table) -> int:
    """Game heap bytes the table takes on top of the stock one, in the scene that creates the most heaps."""
    return sum(count * max(0, size - stock) for count, size, stock in zip(HEAPS, table, STOCK))


@dataclass(frozen=True)
class Budget:
    tested: int                  # more than this is past what the measurements cover
    limit: int                   # more than this cannot work
    big: bool = False            # counted with Dolphin's 128 MB MEM2 override


def budget(image) -> Budget:
    """What the game heap of ``image`` can give the bank heaps: less with bigger player heaps, 64 MB more with a
    ``player_heap_big_*`` level (the user picked it, and runs the game with Dolphin's MEM2 override)."""
    heap = game_memory.player_heap(image)
    players = PLAYER_HEAPS * (heap.selected - game_options.PLAYER_HEAP_STOCK)
    extra = BIG_MEMORY if heap.big_size is not None else 0
    return Budget(TESTED + extra - players, LIMIT + extra - players, heap.big_size is not None)


def bank_problem(image, file: int, length: int) -> tuple[str | None, str | None]:
    """``(error, warning)`` for giving a slot of ``image`` a bank of ``length`` bytes as file ``file`` (6-14).

    Nothing while the stock heap holds it. A bigger bank gets a bigger heap after the write (``sync``): a warning
    names what that takes from the game heap, an error refuses it when the game heap cannot give that much. The
    other banks are counted as the game routes them now."""
    if fits_stock(file, length):
        return None, None
    stock = STOCK[_index(file)]
    biggest = largest(image)
    biggest[file] = max(biggest[file], length)
    table = wanted(biggest)
    total, room = cost(table), budget(image)
    size, heaps = table[_index(file)], HEAPS[_index(file)]
    what = (f'{length:,} bytes is more than the game\'s heap for animation bank {file} holds ({stock:,} bytes), '
            f'so the patcher raises that heap to {size:,} bytes')
    memory = 'the game heap with Dolphin\'s 128 MB MEM2 override' if room.big else 'the game heap'
    if total > room.limit:
        return (f'{what}. The game creates up to {heaps} of them, and with every raised animation heap that '
                f'takes {game_memory.kb(total)} from {memory}, which has about '
                f'{game_memory.kb(max(0, room.limit))} left for it beside the player memory: the game would '
                'crash in a match. Use fewer keyframes, or a lower player memory level'), None
    if total > room.tested:
        return None, (f'{what}. The game creates up to {heaps} of them: with every raised animation heap '
                      f'{game_memory.kb(total)} of {memory} are taken, more than the '
                      f'{game_memory.kb(max(0, room.tested))} measured as spare beside the player memory. It may '
                      'crash in a busy moment (a run scored in a big stadium)')
    return None, (f'{what} ({game_memory.kb(total)} of {memory} for up to {heaps} heaps)')


def sync(image) -> list[tuple[int, int, int]]:
    """Set the table of ``image`` to what its banks need; ``[(file, old, new)]`` for the entries changed."""
    old, new = sizes(image), wanted(largest(image))
    changes = [(file, a, b) for file, a, b in zip(FILES, old, new) if a != b]
    if changes:
        image.write(TABLE, struct.pack(f'>{len(FILES)}I', *new))
    return changes


def sync_output(root_dir: str) -> bool:
    """``sync`` on ``3_Output_Dat/main.dol`` under ``root_dir``, logged; False when the file could not be read
    or written (a missing file is no failure)."""
    path = os.path.join(root_dir, game_memory.OUTPUT_FOLDER, 'main.dol')
    if not os.path.isfile(path):
        return True
    try:
        image = game_memory.load(path)
        changes = sync(image)
        if changes:
            with open(path, 'wb') as f:
                f.write(image.to_bytes())
    except Exception as exc:     # noqa: BLE001 - a DOL this tool cannot read is left as it is
        slogger.warning(f'Animation heaps not checked: {exc}', source='anim_heaps')
        return False
    for file, old, new in changes:
        stock = STOCK[_index(file)]
        state = 'back to the stock size' if new == stock else f'stock {stock:,}'
        slogger.info(f'Animation bank {file}: heap {old:,} -> {new:,} bytes ({state})', source='anim_heaps')
    if changes:
        total, room = cost(sizes(image)), budget(image)
        if total > room.tested:
            slogger.warning(f'Animation heaps: the raised heaps take {game_memory.kb(total)} of the game heap, '
                            f'more than the {game_memory.kb(max(0, room.tested))} measured as spare beside the '
                            'player memory. The game may crash in a match.', source='anim_heaps')
    return True
