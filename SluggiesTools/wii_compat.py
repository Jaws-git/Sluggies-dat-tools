"""Real Wii compatibility of the output game, and the one compatibility popup (Wii + Gecko codes).

Everything the tools write is tested in Dolphin only. :func:`status` reads the output game and sorts what it
finds into three levels (the Maintenance tab's "Wii compatible" LED):

* ``GREEN``: nothing known or suspected to break on a console (in-place edits, table edits, plain patches).
* ``AMBER``: unconfirmed. Something Dolphin cannot vouch for: added code sections in ``main.dol`` (DOL hammerspace:
  roster, hook game options, bench, custom CPU level; a loader that sets the arena start itself would bypass the
  patched constants), models in DAT hammerspace (rebuilt meshes; Dolphin has no data cache, so a wrong skin flush
  list cannot show there), a player memory level past the stock-memory budget, a changed sound archive.
* ``RED``: known break. A 128 MB player memory level is on (``player_heap_big_*``: made for Dolphin's MEM2
  override, incompatible with a console), or a character needs more player memory than a console has, so the
  game crashes when it takes the field.

None of the amber causes is confirmed either way (no console test yet, 2026-12-08); each is one reason line, so a
test result can strike it off.

**The popup.** A write that risks Wii or Gecko code compatibility asks once, in one popup (:func:`ask`; a
``danger`` popup in the GUI). Confirming turns the warnings shown off for later runs
(``_gui/compat_warnings.json``, :func:`set_warn`); the Maintenance tab turns them back on. Where it is asked:

* a ``main.dol`` write that adds DOL hammerspace (``gecko_compat.confirm`` / ``guard_chain``: the Gecko break, plus
  the Wii line while the game is still green);
* a model write into DAT hammerspace on a green game (:func:`guard_models`: ``patch_dispatch`` and the slot chains);
* a planned chain that leaves a character over a console's player memory (:func:`guard_over`: ``memory_guard``).

Sound writes and icon writes are not asked about; the LED shows them afterwards.

The settings file is found through :data:`ROOT_ENV` (set by ``start.py``) or a ``root_dir`` argument; without
either (tests, a module used bare) every warning is on and nothing is saved.
"""

import json
import os
import sys
from dataclasses import dataclass

try:                                       # as SluggiesTools.wii_compat (start.py, the GUI, the exe)
    from . import game_memory, slogger
    from .Captains import table as captain_table
    from .Roster import dol_hammerspace
except ImportError:                        # as a bare module, SluggiesTools on sys.path
    _HERE = os.path.dirname(os.path.abspath(__file__))
    for _path in (_HERE, os.path.join(_HERE, 'Roster')):
        if _path not in sys.path:
            sys.path.insert(0, _path)
    import game_memory
    import slogger
    import dol_hammerspace
    from Captains import table as captain_table

SOURCE = 'compat'
GREEN, AMBER, RED = 0, 1, 2
LEVEL_NAMES = {GREEN: 'yes', AMBER: 'unconfirmed', RED: 'no'}
OUTPUT_FOLDER = '3_Output_Dat'
GUI_FOLDER = '_gui'
WARN_FILE = 'compat_warnings.json'
WII, GECKO = 'wii', 'gecko'
KINDS = (WII, GECKO)
ROOT_ENV = 'SLUGGIES_ROOT_DIR'             # the tools folder, set by start.py for itself and its children
ACCEPT_ENV = 'SLUGGIES_WII_ACCEPTED'       # ``--accept-wii-break``, or the user's yes: not asked again in this run

GECKO_LINE = ('Gecko codes made for the stock game (e.g. CPU vs CPU) and the stock MSS-AutoTeam autopicker will '
              'stop working with these files.')
WII_LINE = 'Real Wii: this change is untested on a console and may not work there. Dolphin is not affected.'
WII_OVER_LINE = ('Real Wii: {names} will be too big for a console\'s player memory and crash the game there. '
                 'It plays only in Dolphin with MEM2 at 128 MB.')
TITLE = 'Compatibility warning'
TAIL = 'Continue? These warnings are then turned off; the Maintenance tab turns them back on.'
# What the game files cannot show (the Maintenance tab's note).
DOLPHIN_ONLY_NOTE = ('Dolphin texture packs, Dolphin\'s memory override, its Gecko code list and the MSS-AutoTeam '
                     'PC tool are Dolphin features: they do nothing on a console, whatever the lights say.')
# Chain commands that write a model block into DAT hammerspace (a plain ``--patch`` may be in-place:
# ``patch_dispatch`` asks for it).
SLOT_WRITES = ('--write-slot-blocks', '--write-slot-equipment', '--write-slot-animation')


@dataclass(frozen=True)
class Reason:
    level: int
    text: str


@dataclass(frozen=True)
class Status:
    reasons: tuple = ()

    @property
    def level(self) -> int:
        return max((r.level for r in self.reasons), default=GREEN)


# --------------------------------------------------------------------------
# The status of the output game
# --------------------------------------------------------------------------

def dol_reasons(image) -> list[Reason]:
    """What ``main.dol`` alone shows: added code sections, a moved arena start, the player memory level."""
    out = []
    try:
        hs = dol_hammerspace.DolHammerspace.open(image)
        arena = dol_hammerspace.arena_values(image)
    except RuntimeError as exc:
        return [Reason(AMBER, f'main.dol could not be read ({exc}).')]
    if hs is not None:
        options = game_memory.game_options
        parts = [name for name, there in (
            ('the roster', hs.has_data),
            ('game options', any(options.BY_KEY[key].hooks for key in options.detect(image))),
            ('added captains', bool(captain_table.detect(image))),
            ('the bench players', dol_hammerspace.bench_slot(image) is not None),
            ('the custom CPU level', dol_hammerspace.cpu_slot(image) is not None)) if there]
        out.append(Reason(AMBER, f'main.dol has added code sections ({", ".join(parts) or "empty"}): loading and '
                                 'running them is untested on a console.'))
    elif any(v not in dol_hammerspace.STOCK_ARENA_VALUES for v in arena):
        out.append(Reason(AMBER, 'main.dol moves the game memory (another DOL extension): untested on a console.'))
    heap = game_memory.player_heap(image)
    extra_kb = (heap.size - game_memory.game_options.PLAYER_HEAP_STOCK) // 1024
    if heap.big_size is not None:
        big_kb = (heap.big_size - game_memory.game_options.PLAYER_HEAP_STOCK) // 1024
        out.append(Reason(RED, f'A 128 MB player memory level is on (+{big_kb} KB, made for Dolphin\'s MEM2 '
                               'override): incompatible with a real Wii.'))
    elif extra_kb > game_memory.game_options.PLAYER_HEAP_SAFE_KB:
        out.append(Reason(AMBER, f'Player memory +{extra_kb} KB is past the stock-memory budget: busy scenes may '
                                 'run out of memory.'))
    return out


def model_reasons(image, names: dict[int, str]) -> list[Reason]:
    """Characters over a console's player memory (red), and the files living in DAT hammerspace (amber)."""
    out = []
    heap = game_memory.player_heap(image)
    for directory, c in sorted(game_memory.characters(image).items()):
        over = c.need - heap.usable
        if over > 0:
            out.append(Reason(RED, f'{game_memory.describe(directory, names)} needs about '
                                   f'{game_memory.kb(c.need)} of player memory, {game_memory.kb_over(over)} more '
                                   f'than a console has ({game_memory.kb(heap.size)}): the game crashes when it '
                                   'takes the field.'))
    moved = len(game_memory.dat_hammerspace.routed_ranges(image))
    if moved:
        out.append(Reason(AMBER, f'{moved} file{"s" if moved != 1 else ""} of dt_na.dat live in DAT hammerspace '
                                 '(rebuilt or added models and data): untested on a console.'))
    return out


def _same_file(a: str, b: str) -> bool:
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, 'rb') as fa, open(b, 'rb') as fb:
        while True:
            block = fa.read(1 << 20)
            if block != fb.read(1 << 20):
                return False
            if not block:
                return True


def sound_reasons(root_dir: str) -> list[Reason]:
    try:
        from .Sound import brsar
    except ImportError:
        from Sound import brsar
    vanilla, output = brsar.archive_paths(root_dir)
    if os.path.isfile(vanilla) and os.path.isfile(output) and not _same_file(vanilla, output):
        return [Reason(AMBER, 'The sound archive (MY2.brsar) differs from the stock one: custom sounds are '
                              'untested on a console.')]
    return []


def status(root_dir: str, sound: bool = True) -> Status | None:
    """The output game's status, None when there is no ``3_Output_Dat/main.dol``. ``sound=False`` skips the sound
    archive (a whole-file compare). A part that cannot be read is an amber reason, never an exception."""
    path = os.path.join(root_dir, OUTPUT_FOLDER, 'main.dol')
    if not os.path.isfile(path):
        return None
    try:
        image = game_memory.load(path)
    except Exception as exc:             # noqa: BLE001 - a status must never fail its caller
        return Status((Reason(AMBER, f'main.dol could not be read ({exc}).'),))
    reasons = []
    parts = [lambda: dol_reasons(image), lambda: model_reasons(image, game_memory.folder_names(root_dir))]
    if sound:
        parts.append(lambda: sound_reasons(root_dir))
    for part in parts:
        try:
            reasons += part()
        except Exception as exc:         # noqa: BLE001
            reasons.append(Reason(AMBER, f'A part of the game could not be checked ({type(exc).__name__}: {exc}).'))
    return Status(tuple(sorted(reasons, key=lambda r: -r.level)))


def level(root_dir: str | None) -> int | None:
    """The output game's level without the sound archive, None when it is not known (no root, no game)."""
    if not root_dir:
        return None
    found = status(root_dir, sound=False)
    return None if found is None else found.level


def untested_line(root_dir: str | None) -> str | None:
    """:data:`WII_LINE` for a change that adds something untested, while the game is still green; else None."""
    return WII_LINE if level(root_dir) == GREEN else None


# --------------------------------------------------------------------------
# The warnings' switches
# --------------------------------------------------------------------------

def root() -> str | None:
    return os.environ.get(ROOT_ENV) or None


def warn_path(root_dir: str) -> str:
    return os.path.join(root_dir, GUI_FOLDER, WARN_FILE)


def warnings(root_dir: str | None) -> dict[str, bool]:
    """``{WII: on, GECKO: on}``; everything on without a root or a readable file."""
    out = dict.fromkeys(KINDS, True)
    if root_dir:
        try:
            with open(warn_path(root_dir), 'r', encoding='utf-8') as f:
                data = json.load(f)
            out.update({kind: bool(data[kind]) for kind in KINDS if kind in data})
        except (OSError, ValueError, TypeError):
            pass
    return out


def set_warn(root_dir: str | None, kind: str, on: bool) -> None:
    if not root_dir:
        return
    data = warnings(root_dir)
    data[kind] = bool(on)
    path = warn_path(root_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError as exc:
        slogger.warning(f'The compatibility warning setting was not saved: {exc}', source=SOURCE)


def accepted() -> bool:
    return bool(os.environ.get(ACCEPT_ENV))


def accept() -> None:
    os.environ[ACCEPT_ENV] = '1'


# --------------------------------------------------------------------------
# The popup
# --------------------------------------------------------------------------

def shown(gecko: bool, wii: str | None, root_dir: str | None) -> dict[str, str]:
    """``{kind: line}`` of the risks to warn about: those at stake whose warning is still on."""
    on = warnings(root_dir)
    out = {}
    if gecko and on[GECKO]:
        out[GECKO] = GECKO_LINE
    if wii and on[WII] and not accepted():
        out[WII] = wii
    return out


def ask(what: str, gecko: bool = False, wii: str | None = None, root_dir: str | None = None) -> bool:
    """The compatibility popup for ``what``: True to go on. Not asked (True) when no warning at stake is on. A
    yes turns the warnings shown off for later runs; a closed input counts as no."""
    lines = shown(gecko, wii, root_dir)
    if not lines:
        return True
    prompt = '\n'.join([TITLE + ':'] + [f'- {line}' for line in lines.values()] + [TAIL + ' (y/n) '])
    try:
        answer = slogger.ask(prompt, kind='danger')
    except EOFError:
        answer = ''
    if answer.strip().lower() not in ('y', 'yes'):
        return False
    confirmed(lines, root_dir)
    slogger.info(f'Compatibility warning confirmed for {what} ({", ".join(lines)}); these warnings are off now.',
                 source=SOURCE)
    return True


def confirmed(kinds, root_dir: str | None) -> None:
    """The user went on past a warning about ``kinds``: those warnings are off from now on."""
    for kind in kinds:
        set_warn(root_dir, kind, False)
    if WII in kinds:
        accept()


def guard_models(what: str, root_dir: str | None) -> bool:
    """Before a model goes into DAT hammerspace: asks while the game is still green. True to go on."""
    if accepted() or not warnings(root_dir)[WII]:
        return True
    if ask(what, wii=untested_line(root_dir), root_dir=root_dir):
        return True
    slogger.warning(f'Cancelled: {what} would leave the game untested on a real Wii; nothing was written.',
                    source=SOURCE)
    return False


def guard_chain(commands, what: str, root_dir: str | None, patch_writes=None) -> bool:
    """:func:`guard_models` for a planned chain, before its first write. ``patch_writes(args)``: whether a
    ``--patch`` command goes through Hammerspace (``patch_dispatch``)."""
    def writes(args) -> bool:
        if not args or '--validate-only' in args or '--dry-run' in args:
            return False
        if args[0] in SLOT_WRITES:
            return True
        return args[0] == '--patch' and ('--target-id' in args or bool(patch_writes and patch_writes(args)))
    return not any(writes(tuple(args)) for args in commands) or guard_models(what, root_dir)


def guard_over(names: list[str], what: str, root_dir: str | None) -> bool:
    """Before a chain leaves ``names`` over a console's player memory: asks unless the game is red already."""
    if not names or accepted() or not warnings(root_dir)[WII] or level(root_dir) == RED:
        return True
    if ask(what, wii=WII_OVER_LINE.format(names=', '.join(names)), root_dir=root_dir):
        return True
    slogger.warning(f'Cancelled: {what} would break real Wii compatibility; nothing was written.', source=SOURCE)
    return False
