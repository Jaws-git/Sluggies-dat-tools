"""DOL hammerspace: a text and a data section above the boot stacks, with the MEM1 arena moved behind them, and
an optional third section for the custom CPU level's code.

Layout (US ``main.dol``; P2/P10 of the character-expansion plan, external tool):

  0x807A4E80-0x807B4E80  main-thread stack (bss end .. stack top)
  0x807B4E80-0x807B6E80  debugger stack; FUN_80612d80 also uses 0x807B6E80 as a stack top,
                         so its frame writes land just above it
  0x807B7000-TEXT_LIMIT  our text section (hook stubs)
  DATA_BASE-             our data section (tables), up to ARENA_LO_MAX
  bench_base-            the bench players' section (``Bench/section.py``), when the bench is on: at the next
                         ``BENCH_ALIGN`` boundary behind the data section
  cpu_base-              the custom CPU section (``CustomCpu/engine.py``), when that level is on: at the next
                         ``CPU_ALIGN`` boundary behind the data section, or behind the bench section
  arena low              end of the last section; OSInit takes it from four lis/addi pairs

The game makes a fixed 15 MB MEM1 heap at arena low + 0x4006C, which must end
below arena high, so arena low may rise to at most ``ARENA_LO_MAX`` (measured
by the external tool in six RAM dumps).

Each section starts with a 0x20-byte marker: a 16-byte magic, then the
section's used length (u32), so a later step can continue allocating where
the last one stopped; the 12 bytes after it are zero (``CUSTOM_CPU_FLAG``
uses two of the text marker's at run time, ``NEG_CHEM_ROW`` two more, which ``commit`` keeps). The sections are
always the last bytes of the file; ``commit`` rewrites them and the arena constants together.

The bench and custom CPU sections are position-dependent code built for their addresses, so they are built
after the roster steps, the bench first: a roster run drops them with the other sections (``reset``) and the
carries put them back (``Bench/carry``, then ``CustomCpu/carry``). Nothing else lives there, and neither is
roster data (``has_data`` does not see them). ``set_bench`` refuses while a custom CPU section sits where the
bench would end: the caller rebuilds that level afterwards (``CustomCpu/engine.apply_dol``).
"""

import struct

try:
    from ..Dol import dolfile, inventory
    from ..Dol.ppc import ha, lo, signed16
    from . import steps
except ImportError:
    from Dol import dolfile, inventory
    from Dol.ppc import ha, lo, signed16
    import steps

TEXT_BASE = 0x807B7000
TEXT_LIMIT = 0x807C0000
DATA_BASE = TEXT_LIMIT
ARENA_LO_MAX = 0x808BF000
MARKER_SIZE = 0x20
TEXT_MAGIC = b'SLUGGIES ROSTER\x01'
DATA_MAGIC = b'SLUGGIES ROSTER\x02'
CPU_MAGIC = b'SLUGGIES CPUCODE'
CPU_ALIGN = 0x1000
BENCH_MAGIC = b'SLUGGIES BENCH\x01\x00'
BENCH_ALIGN = 0x1000
STOCK_ARENA_VALUES = (0x807B6E80, 0x807B4E80)
# Two of the text marker's spare bytes (zero in the file, so zero at boot; ``commit`` writes them as zero) are
# run-time flags of the custom CPU level (``CustomCpu/engine.py``): +0 "this match plays the custom level",
# +1 "its tables are swapped in". Fixed addresses, so a stub of another feature can test them.
CUSTOM_CPU_FLAG = TEXT_BASE + 0x14
# The next two spare bytes hold a value in the file: the select layout's resource row of the bad chemistry
# marker (u16; ``GameOptions/neg_chem.py`` writes it, the option's stubs read it; 0 = no picture, the stubs then
# do nothing). ``commit`` carries it over; sections made anew start with 0.
NEG_CHEM_ROW = TEXT_BASE + 0x16


class HammerspaceError(dolfile.DolError):
    pass


def _marker(magic: bytes, used: int) -> bytes:
    return magic + struct.pack('>I', used) + bytes(MARKER_SIZE - len(magic) - 4)


def arena_pairs() -> list[tuple[int, int]]:
    """The four OSInit lis/addi pairs that set the MEM1 arena start (inventory group ``arena_lo``)."""
    sites = [s.address for s in inventory.group('arena_lo')]
    return list(zip(sites[0::2], sites[1::2]))


def arena_values(image: dolfile.DolImage) -> list[int]:
    out = []
    for lis_site, addi_site in arena_pairs():
        lis_word, addi_word = image.u32(lis_site), image.u32(addi_site)
        if lis_word >> 26 != 15 or addi_word >> 26 != 14:
            raise HammerspaceError(f'arena pair 0x{lis_site:08X}/0x{addi_site:08X} is not lis/addi')
        out.append(((lis_word & 0xFFFF) << 16) + signed16(addi_word) & 0xFFFFFFFF)
    return out


def set_arena_low(image: dolfile.DolImage, value: int) -> None:
    if value > ARENA_LO_MAX:
        raise HammerspaceError(f'arena low 0x{value:08X} is above 0x{ARENA_LO_MAX:08X}: the game\'s 15 MB MEM1 '
                               'heap would run past arena high')
    for lis_site, addi_site in arena_pairs():
        image.write_word(lis_site, (image.u32(lis_site) & 0xFFFF0000) | ha(value))
        image.write_word(addi_site, (image.u32(addi_site) & 0xFFFF0000) | lo(value))


def _magic_slot(image: dolfile.DolImage, magic: bytes):
    for slot in image.header.used_slots:
        if slot.address > DATA_BASE and slot.size >= MARKER_SIZE and image.read(slot.address, len(magic)) == magic:
            return slot
    return None


def cpu_slot(image: dolfile.DolImage):
    """The custom CPU section's slot, or None."""
    return _magic_slot(image, CPU_MAGIC)


def bench_slot(image: dolfile.DolImage):
    """The bench players' section's slot, or None."""
    return _magic_slot(image, BENCH_MAGIC)


def _extra_slots(image: dolfile.DolImage) -> list:
    return [s for s in (image.section_at(TEXT_BASE), image.section_at(DATA_BASE), bench_slot(image), cpu_slot(image))
            if s is not None]


class DolHammerspace:
    """Our two sections in ``image``: allocate with ``code.put`` / ``data.put``, then ``commit``. ``bench`` / ``cpu``:
    the bench players' and the custom CPU section as ``(address, bytes)`` or None; set them with ``set_bench`` /
    ``set_cpu``."""

    def __init__(self, image: dolfile.DolImage, code: dolfile.Space, data: dolfile.Space, cpu=None, bench=None):
        self.image, self.code, self.data, self.cpu, self.bench = image, code, data, cpu, bench

    @staticmethod
    def _load(image: dolfile.DolImage, base: int, magic: bytes) -> bytes | None:
        slot = image.section_at(base)
        if slot is None:
            return None
        blob = image.read(base, slot.size)
        if blob[:len(magic)] != magic:
            raise HammerspaceError(f'the section at 0x{base:08X} is not a roster section')
        used = struct.unpack_from('>I', blob, len(magic))[0]
        if not MARKER_SIZE <= used <= slot.size:
            raise HammerspaceError(f'roster section at 0x{base:08X}: bad used length 0x{used:X}')
        return blob[:used]

    @classmethod
    def open(cls, image: dolfile.DolImage) -> 'DolHammerspace | None':
        text = cls._load(image, TEXT_BASE, TEXT_MAGIC)
        data = cls._load(image, DATA_BASE, DATA_MAGIC)
        if text is None and data is None:
            return None
        if text is None or data is None:
            raise HammerspaceError('only one of the two roster sections is present')
        def load(slot):
            return None if slot is None else (slot.address, image.read(slot.address, slot.size))
        return cls(image, dolfile.Space(TEXT_BASE, TEXT_LIMIT, text), dolfile.Space(DATA_BASE, ARENA_LO_MAX, data),
                   load(cpu_slot(image)), load(bench_slot(image)))

    @classmethod
    def create(cls, image: dolfile.DolImage) -> 'DolHammerspace':
        if cls.open(image) is not None:
            raise HammerspaceError('the roster sections already exist')
        values = arena_values(image)
        if any(v not in STOCK_ARENA_VALUES for v in values):
            raise HammerspaceError('arena start is not stock (' + ', '.join(f'0x{v:08X}' for v in values) +
                                   '); another DOL extension is installed')
        for slot in image.header.used_slots:
            if slot.end > TEXT_BASE:
                raise HammerspaceError(f'{slot.name} already loads at 0x{slot.address:08X}, above the boot stacks')
        hs = cls(image, dolfile.Space(TEXT_BASE, TEXT_LIMIT, _marker(TEXT_MAGIC, MARKER_SIZE)),
                 dolfile.Space(DATA_BASE, ARENA_LO_MAX, _marker(DATA_MAGIC, MARKER_SIZE)))
        hs.commit()
        return hs

    @classmethod
    def open_or_create(cls, image: dolfile.DolImage) -> 'DolHammerspace':
        return cls.open(image) or cls.create(image)

    @property
    def has_data(self) -> bool:
        """Whether the data section holds anything past its marker. Game options (``GameOptions``) put stubs into
        the text section only, so sections without data on an otherwise stock DOL come from them, not a roster."""
        return len(self.data.blob) > MARKER_SIZE

    @property
    def bench_base(self) -> int:
        """Where the bench section goes: behind the data section as it is now."""
        return dolfile.align_up(self.data.here, BENCH_ALIGN)

    @property
    def bench_end(self) -> int:
        """The end of the bench section, or of the data section when there is none."""
        return self.data.here if self.bench is None else self.bench[0] + len(self.bench[1])

    @property
    def cpu_base(self) -> int:
        """Where the custom CPU section goes: behind the data section (and the bench section) as they are now."""
        return dolfile.align_up(self.bench_end, CPU_ALIGN)

    def set_bench(self, payload: bytes | None) -> None:
        """The bench section's contents behind its marker (built for ``bench_base + MARKER_SIZE``); None drops
        the section. Written by ``commit``. Refused while the custom CPU section would end up inside it: that
        level is built last, so its caller drops it first and deploys it again afterwards."""
        if payload is None:
            self.bench = None
            return
        base = self.bench_base
        if self.cpu is not None and self.cpu[0] < dolfile.align_up(base + MARKER_SIZE + len(payload)):
            raise HammerspaceError('the custom CPU section sits where the bench section would go; rebuild the '
                                   'custom CPU level after the bench')
        self.bench = (base, _marker(BENCH_MAGIC, MARKER_SIZE + len(payload)) + bytes(payload))

    def set_cpu(self, payload: bytes | None) -> None:
        """The custom CPU section's contents behind its marker (built for ``cpu_base + MARKER_SIZE``); None
        drops the section. Written by ``commit``."""
        self.cpu = None if payload is None else (
            self.cpu_base, _marker(CPU_MAGIC, MARKER_SIZE + len(payload)) + bytes(payload))

    @property
    def arena_low(self) -> int:
        end = self.bench_end if self.cpu is None else max(self.bench_end, self.cpu[0] + len(self.cpu[1]))
        return dolfile.align_up(end)

    def commit(self) -> None:
        """Write the sections (current contents) and point the arena start behind them."""
        if self.arena_low > ARENA_LO_MAX:
            raise HammerspaceError(f'the added DOL sections would end at 0x{self.arena_low:08X}, past '
                                   f'0x{ARENA_LO_MAX:08X}')
        if self.bench is not None and self.bench[0] < dolfile.align_up(self.data.here):
            raise HammerspaceError('the data section grew into the bench section; deploy the bench players again')
        if self.cpu is not None and self.cpu[0] < dolfile.align_up(self.bench_end):
            raise HammerspaceError('the data section grew into the custom CPU section; deploy the custom CPU '
                                   'level again')
        marker = bytearray(_marker(TEXT_MAGIC, len(self.code.blob)))
        kept = NEG_CHEM_ROW - TEXT_BASE
        marker[kept:kept + 2] = self.code.blob[kept:kept + 2]
        self.code.write(TEXT_BASE, bytes(marker))
        self.data.write(DATA_BASE, _marker(DATA_MAGIC, len(self.data.blob)))
        # The sections are the file's tail: drop them (last first, so the file shrinks) and append anew.
        for slot in sorted(_extra_slots(self.image), key=lambda s: s.file_offset, reverse=True):
            self.image.remove_section(slot)
        self.image.add_section('text', TEXT_BASE, bytes(self.code.blob))
        self.image.add_section('data', DATA_BASE, bytes(self.data.blob))
        if self.bench is not None:
            self.image.add_section('text', *self.bench)
        if self.cpu is not None:
            self.image.add_section('text', *self.cpu)
        set_arena_low(self.image, self.arena_low)

    def write(self, address: int, blob: bytes) -> None:
        """Write to the DOL. Bytes inside our sections also go to their allocator buffer, which ``commit``
        writes back: a plain image write there would be lost on the next commit."""
        self.image.write(address, blob)
        for space in (self.code, self.data):
            if space.base <= address and address + len(blob) <= space.here:
                space.write(address, blob)

    def summary(self) -> str:
        return (f'text 0x{TEXT_BASE:08X}-0x{self.code.here:08X} (0x{len(self.code.blob):X} of '
                f'0x{TEXT_LIMIT - TEXT_BASE:X}), data 0x{DATA_BASE:08X}-0x{self.data.here:08X}, '
                + ('' if self.bench is None else
                   f'bench 0x{self.bench[0]:08X}-0x{self.bench[0] + len(self.bench[1]):08X}, ')
                + ('' if self.cpu is None else
                   f'custom CPU 0x{self.cpu[0]:08X}-0x{self.cpu[0] + len(self.cpu[1]):08X}, ') +
                f'arena low 0x{self.arena_low:08X} (limit 0x{ARENA_LO_MAX:08X})')


def remove_sections(image: dolfile.DolImage) -> bool:
    """Drop both sections and put the arena start back to its stock words (inventory ``arena_lo``). Only for
    sections without data (``has_data``: game option stubs, no roster): roster code would point into them.
    Returns whether there was anything to drop."""
    hs = DolHammerspace.open(image)
    if hs is None:
        return False
    if hs.has_data:
        raise HammerspaceError('the roster sections hold roster data; reset the roster instead')
    for slot in sorted(_extra_slots(image), key=lambda s: s.file_offset, reverse=True):
        image.remove_section(slot)
    for site in inventory.group('arena_lo'):
        image.write_word(site.address, site.stock)
    return True


def get(ctx: steps.RosterContext) -> DolHammerspace:
    """The run's DOL hammerspace (opened, or created by this step)."""
    hs = ctx.state.get('hammerspace')
    if hs is None:
        hs = DolHammerspace.open_or_create(ctx.dol)
        ctx.state['hammerspace'] = hs
    return hs


@steps.register('dol_hammerspace')
def apply(ctx: steps.RosterContext) -> list[str]:
    """Creates nothing up front: the first step that needs DOL space does (``get``). A run without DOL code
    (e.g. stock portraits only) keeps the stock sections and arena start, so the MEM1 heap stays where stock
    Gecko codes expect it."""
    hs = ctx.state.get('hammerspace') or DolHammerspace.open(ctx.dol)
    if hs is None:
        return ['DOL hammerspace: none yet (created by the first step that needs DOL code or tables)']
    return [f'DOL hammerspace: {hs.summary()}']
