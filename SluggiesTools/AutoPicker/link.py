"""The auto team picker's link to the game: what the game files say, and the running game in Dolphin.

``game_facts`` reads what the start check needs (``check.Game``) from the output game's ``main.dol``.
``Link`` talks to the running game through Dolphin's RAM (``dolphin_ram``, or anything with its
``hook`` / ``is_hooked`` / ``read_bytes`` / ``write_bytes``): it finds the picker's parameter block, tells whether
the game in Dolphin is the build ``main.dol`` describes and whether a main menu screen is open, writes a matchup
and reads how far the hooks got.

The facts come from the file and not from RAM because the file is what the rest of the tool reads; ``same_build``
is what makes them true for the running game (Dolphin may run an older copy of the game).

Front-end tasks (``NpLib::Task::CTaskManager``, ``*(r13-0x72C)``): manager +4 the sentinel of a list of entries
{prev, next, node}, +0xC an array of +0x10 more such lists (0xC bytes each); node +4 the next node of the same
priority, +0x14 its task; a task's vtable at +4 (some classes +0) = {RTTI, 0, Update, ...}, RTTI +0 the class
name.
"""

import struct

try:
    from ..Bench import section as bench_section
    from ..Captains import table as captain_table
    from ..CustomCpu import engine as custom_cpu
    from ..GameOptions import game_options
    from ..Roster import dol_hammerspace, state
    from . import block as B, check, code as C
except ImportError:
    from Bench import section as bench_section
    from Captains import table as captain_table
    from CustomCpu import engine as custom_cpu
    from GameOptions import game_options
    from Roster import dol_hammerspace, state
    from AutoPicker import block as B, check, code as C

R13 = 0x807961C0
TASK_MANAGER = R13 - 0x72C
MENU_TASKS = ('CMainSelModeTask', 'CMainSelStadiumTask', 'CMainSelSetumeiTask')
VTABLES = (0x80600000, 0x807A0000)                   # where a task's vtable can be
CHUNK = 0x1000


class LinkError(RuntimeError):
    pass


def game_facts(image, dat=None) -> check.Game:
    """What ``main.dol`` (and ``dt_na.dat`` for the names) says about the game."""
    roster = state.read_state(image, dat, blocks=False)
    characters = {c['id']: state.display_name(c) for c in roster['characters']}
    captains = captain_table.read_table(image)       # the twelve, then the added captains (their own indices)
    game = check.Game(characters, captains, tuple(c.source for c in captain_table.detect(image) or ()),
                      options=tuple(game_options.detect(image)),
                      custom_cpu=custom_cpu.is_on(image),
                      picker_outdated=game_options.is_outdated(image, game_options.TEAM_PICKER_KEY))
    deployed = bench_section.detect(image)
    if deployed is not None:
        data_at = bench_section.parse_header(image.read(deployed.base, bench_section.HEADER))[5]
        data, layout = deployed.base + data_at, deployed.layout
        game.bench, game.dh = layout.n, layout.dh
        game.bench_ptrs = (data + layout.fake(0, 0), data + layout.fake(1, 0))
        game.dhsel_ptr = data + layout.DHSEL
    return game


def fingerprint(image) -> list:
    """``[(address, bytes)]``: what the running game must hold to be the build of ``image``: the hammerspace code
    (everything a roster run, the game options and the picker put there) without the bytes the game itself
    writes (the marker's flags, the picker's block), and the bench block's header."""
    slot = image.section_at(dol_hammerspace.TEXT_BASE)
    if slot is None:
        return []
    start, end = slot.address + dol_hammerspace.MARKER_SIZE, slot.end
    block = C.block_address(image.u32)
    spans = [(start, end)] if block is None else [(start, block + len(B.MAGIC)), (block + B.SIZE, end)]
    out = [(a, image.read(a, b - a)) for a, b in spans if b > a]
    deployed = bench_section.detect(image)
    if deployed is not None:
        out.append((deployed.base, image.read(deployed.base, bench_section.HEADER)))
    return out


class Link:
    def __init__(self, ram):
        self.ram = ram

    # ---- the process ----
    def connect(self) -> None:
        """Find Dolphin's running game (again, when it was closed since)."""
        self.ram.hook()
        if not self.ram.is_hooked():
            raise LinkError('Dolphin with a running game was not found')

    def _read(self, address: int, size: int) -> bytes:
        try:
            return self.ram.read_bytes(address, size)
        except RuntimeError as exc:
            raise LinkError(f'the game\'s memory cannot be read ({exc})') from exc

    def _write(self, address: int, data: bytes) -> None:
        try:
            self.ram.write_bytes(address, data)
        except RuntimeError as exc:
            raise LinkError(f'the game\'s memory cannot be written ({exc})') from exc

    def u32(self, address: int) -> int:
        return struct.unpack('>I', self._read(address, 4))[0]

    # ---- the game ----
    def is_sluggers(self) -> bool:
        return self._read(0x80000000, 4) == b'RMBE'

    def block(self) -> int:
        """The parameter block's address in the running game."""
        base = C.block_address(self.u32)
        if base is None or not dol_hammerspace.TEXT_BASE <= base < dol_hammerspace.TEXT_LIMIT \
                or self._read(base, len(B.MAGIC)) != B.MAGIC:
            raise LinkError('the running game has no team picker (turn the game option on, deploy, restart the '
                            'game; Gecko codes off)')
        return base

    def same_build(self, image) -> bool:
        """The running game is the build of ``image`` (``fingerprint``)."""
        spans = fingerprint(image)
        if not spans:
            return False
        try:
            for address, expected in spans:
                for at in range(0, len(expected), CHUNK):
                    if self._read(address + at, len(expected[at:at + CHUNK])) != expected[at:at + CHUNK]:
                        return False
        except LinkError:                    # the build's code reaches past what the running game has
            return False
        return True

    def _class(self, task: int, names: dict) -> str:
        for offset in (4, 0):
            try:
                vtable = self.u32(task + offset)
                if not VTABLES[0] <= vtable < VTABLES[1]:
                    continue
                if vtable not in names:
                    raw = self._read(self.u32(self.u32(vtable)), 64).split(b'\0')[0]
                    names[vtable] = raw.decode('ascii', 'replace')
                return names[vtable]
            except LinkError:
                pass
        return ''

    def tasks(self) -> list[str]:
        """The class names of the live front-end tasks."""
        def ok(p):
            return 0x80000000 <= p < 0x98000000 and p % 4 == 0
        try:
            manager = self.u32(TASK_MANAGER)
            if not ok(manager):
                return []
            lists = [manager]
            array, count = self.u32(manager + 0xC), self.u32(manager + 0x10)
            if ok(array) and count < 32:
                lists += [array + 0xC * k for k in range(count)]
            out, seen, names = [], set(), {}
            for head in lists:
                sentinel, entry, guard = head + 4, self.u32(head + 8), 0
                while entry != sentinel and ok(entry) and guard < 64:
                    guard += 1
                    node = self.u32(entry + 8)
                    while ok(node) and node not in seen and len(seen) < 256:
                        seen.add(node)
                        _, nxt, _, _, _, task = struct.unpack('>6I', self._read(node, 0x18))
                        if ok(task):
                            out.append(self._class(task, names))
                        node = nxt
                    entry = self.u32(entry + 4)
            return out
        except LinkError:
            return []

    def on_main_menu(self) -> bool:
        """A main menu screen is open (mode menu, stadium select or the explanation screen): where the hooks
        start a pick."""
        return any(name.split('::')[-1] in MENU_TASKS for name in self.tasks())

    # ---- the pick ----
    def send(self, matchup: B.Matchup) -> None:
        base = self.block()
        for offset, data in B.writes(matchup):
            self._write(base + offset, data)

    def status(self) -> int:
        return self._read(self.block() + B.STATUS, 1)[0]

    def armed(self) -> bool:
        return self._read(self.block() + B.ARMED, 2) == b'\x01\x01'

    def beep(self) -> None:
        """Ask the main menu's hook for the game's "refused" sound (played once, on the mode list)."""
        self._write(self.block() + B.BEEP, b'\x01')

    def disarm(self) -> None:
        """Call a pick off. The hooks' own CPU vs CPU flag stays, as in ``block.writes``."""
        self._write(self.block() + B.ARMED, b'\0\0')
