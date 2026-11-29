"""Cross-model guard between a character's high-poly model and its low-poly
(``L_*``) partner.

A low-poly model may only draw geometry on a bone that its high-poly partner
also has. Confirmed in Dolphin on 2026-09-27 with Mario:

- ``L_mario`` with a new bone 91 (HP Mario still at 91 bones, 0-90) and a
  custom submesh on existing bone 49: loads.
- the same, but the custom submesh on the new bone 91: crashes on model load.
- bone 91 added to HP Mario too, ``L_mario``'s submesh on bone 91: loads.

The game poses both models of a pair from the high-poly skeleton, so a bone
past its end is harmless until something is drawn with it. The reverse
direction is fine: the high-poly model drawing on a new bone its low-poly
partner lacks was Dolphin-verified on 2026-09-18.

The low-poly model's own placement of a bone is ignored. Confirmed in Dolphin
on 2026-09-27: with bone 91 moved to HP Mario's arm while ``L_mario``'s bone
91 stayed on the head, ``L_mario``'s submesh on bone 91 followed the arm. A
new bone whose parent or SRT differs between the two models is therefore
reported as a (non-fatal) warning.

The two models are exported and patched independently, so neither
``.sluggie`` knows the other's state. This module reads the partner's
*current* block (the output DOL route, or the input files before anything
has been patched) and checks the pair as it would stand after the write.
When one run patches both models, the first one is checked against the
partner's incoming block instead (``partner_block``, built beforehand by
the dispatcher): otherwise a pair that drops an added bone from both models
would be refused whichever model went first.

Partners are the two entries of one chunk at file indices ``n`` (high-poly)
and ``n + 1`` (low-poly), confirmed by their ACT geo names: stripping the
``L_`` prefix and the extension must give the same stem. Names are read
through ``binfmt.clean_geo_name`` (some game strings carry a leftover byte,
e.g. the Mii ``mii_male.gplp``). All 66 vanilla pairs follow this layout.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass

import HammerspaceHelper as hh
import DolRecords
import slogger as _slogger
from binfmt import clean_geo_name
from act_rebuild import BONE_RECORD_SIZE, HEADER_SIZE as ACT_HEADER_SIZE, SRT_RECORD_SIZE
from ModelBlock import HEADER_SIZE as MODEL_HEADER_SIZE, ModelBlock, ModelBlockError, SknSection

_GEO_ID_NONE = 0xFFFF
_LOW_POLY_PREFIX = 'L_'
_SRT_FORMAT = '>B3x3f4f3f'  # type, scale, raw quaternion, translation (act_rebuild.pack_srt_blob)
# The Blender exporter rounds SRT components to 6 decimals, so a bone placed
# identically in both models can still differ by float noise.
_SRT_TOLERANCE = 1e-4


@dataclass(frozen=True)
class ActSummary:
    geo_name: str
    bone_count: int
    drawn_bones: dict[int, int]  # bone id -> GeoId, for bones that own a submesh
    parents: dict[int, int | None]  # bone id -> parent bone id (None for a root)
    srts: dict[int, tuple | None]  # bone id -> unpacked _SRT_FORMAT, or None without an SRT
    skin_bones: frozenset[int] = frozenset()  # bone ids the SKN section skins to (empty without SKN)

    @property
    def is_low_poly(self) -> bool:
        return self.geo_name.startswith(_LOW_POLY_PREFIX)

    @property
    def stem(self) -> str:
        name = self.geo_name[len(_LOW_POLY_PREFIX):] if self.is_low_poly else self.geo_name
        return name.split('.', 1)[0]


def act_summary(block: bytes) -> ActSummary | None:
    """Geo name, bone count and geometry-owning bones of a model block's ACT
    section, or None when the block has no readable ACT section."""
    model = ModelBlock(block)
    try:
        if not model.has(0, MODEL_HEADER_SIZE):
            return None
        act = model.act()
        if act is None or not model.has(act.offset, ACT_HEADER_SIZE):
            return None
        bone_count = act.bone_count
        geo_name_ptr = act.geo_name_ptr
        if (not model.has(act.offset, ACT_HEADER_SIZE + bone_count * BONE_RECORD_SIZE)
                or not geo_name_ptr or not model.has(act.offset + geo_name_ptr, 1)):
            return None

        name_start = act.offset + geo_name_ptr
        name_end = model.find_nul(name_start)
        if name_end == -1:
            return None
        geo_name = clean_geo_name(model.raw(name_start, name_end - name_start).decode('latin-1'))

        drawn, parents, srts = {}, {}, {}
        for index in range(bone_count):
            bone = act.bone(index)
            orientation_ptr, parent_ptr, geo_id, bone_id = (
                bone.orientation_ptr, bone.parent_ptr, bone.geo_id, bone.bone_id)
            if geo_id != _GEO_ID_NONE:
                drawn[bone_id] = geo_id
            parents[bone_id] = (parent_ptr - ACT_HEADER_SIZE) // BONE_RECORD_SIZE if parent_ptr else None
            srt_at = act.offset + orientation_ptr
            srts[bone_id] = (
                model.unpack(_SRT_FORMAT, srt_at)
                if orientation_ptr and model.has(srt_at, SRT_RECORD_SIZE) else None
            )
        return ActSummary(geo_name, bone_count, drawn, parents, srts, _skin_bones(block))
    except ModelBlockError:
        return None


def _skin_bones(block: bytes) -> frozenset[int]:
    """Bone ids named by the block's SK1/SK2/SKAcc records (header word
    +0x10 points at the SKN section); empty when the block has none. A
    record that runs past the block is skipped, the others still count."""
    model = ModelBlock(block)
    try:
        skn = model.skn()
        if skn is None or not model.has(skn.offset, SknSection.HEADER_SIZE):
            return frozenset()
        return frozenset(model.u16(at) for at in skn.bone_id_offsets() if model.has(at, 2))
    except ModelBlockError:
        return frozenset()


def read_current_block(chunk_number: int, file_index: int) -> bytes | None:
    """The model block the game currently loads for an entry: the output DOL
    route into the output DAT, or the input files when nothing is patched yet.
    Returns None for an entry that does not exist."""
    if os.path.exists(hh.OUTPUT_DOL) and os.path.exists(hh.OUTPUT_DAT):
        offset, length = DolRecords.readOutputDolEntry(chunk_number, file_index)
        dat_path = hh.OUTPUT_DAT
    else:
        offset, length = DolRecords.readDolEntry(chunk_number, file_index)
        dat_path = hh.INPUT_DAT
    if offset == -1 or length <= 0:
        return None
    with open(dat_path, 'rb') as dat:
        dat.seek(offset)
        block = dat.read(length)
    return block if len(block) == length else None


def _entry_exists(chunk_number: int, file_index: int) -> bool:
    """Whether the chunk has a model entry at this index (entries are a
    contiguous run of 48-byte records tagged with the DAT filename pointer).
    The DOL lays the chunks' runs out back to back, so an index past the end
    of this chunk's run would read the next chunk's first entry; the next
    directory pointer bounds it."""
    has_output = os.path.exists(hh.OUTPUT_DOL)
    dir_ptrs = DolRecords._outputDirPtrs() if has_output else DolRecords._readDirPtrs()
    if not (0 <= chunk_number < len(dir_ptrs)) or file_index < 0:
        return False
    entry = dir_ptrs[chunk_number] + file_index * hh._ENTRY_SIZE
    later_runs = [ptr for ptr in dir_ptrs if ptr > dir_ptrs[chunk_number]]
    if later_runs and entry + hh._ENTRY_SIZE > min(later_runs):
        return False
    dol_path = hh.OUTPUT_DOL if has_output else hh.INPUT_DOL
    with open(dol_path, 'rb') as dol:
        dol.seek(entry)
        raw = dol.read(4)
    return len(raw) == 4 and struct.unpack('>I', raw)[0] == hh._DAT_FNAME_PTR


def find_partner(
    chunk_number: int, file_index: int, own: ActSummary, any_stem: bool = False,
    partner_block: bytes | None = None,
) -> tuple[int, ActSummary] | None:
    """``(file_index, summary)`` of the other model of a high-/low-poly pair,
    or None when the model has no partner. ``any_stem``: pair by position
    only (a model patched into another character's slot, SlotTarget, pairs
    with that slot's other model whatever its name). ``partner_block``: the
    partner's incoming block, read instead of its current one."""
    partner_index = file_index + (-1 if own.is_low_poly else 1)
    if not _entry_exists(chunk_number, partner_index):
        return None
    block = partner_block if partner_block is not None else read_current_block(chunk_number, partner_index)
    partner = act_summary(block) if block else None
    if partner is None or partner.is_low_poly == own.is_low_poly or (partner.stem != own.stem and not any_stem):
        return None
    return partner_index, partner


def _pair(
    new_block: bytes, chunk_number: int, file_index: int, any_stem: bool = False,
    partner_block: bytes | None = None,
) -> tuple[ActSummary, int, ActSummary] | None:
    """``(own, partner_index, partner)`` for *new_block* as this entry, or
    None when the model has no partner or the partner cannot be read (logged)."""
    own = act_summary(new_block)
    if own is None:
        return None
    try:
        found = find_partner(chunk_number, file_index, own, any_stem, partner_block)
    except (OSError, struct.error, ValueError) as exc:
        _slogger.warning(
            f'[LOD] could not read the high-/low-poly partner of {own.geo_name} '
            f'(chunk {chunk_number}): {exc}; partner bone check skipped',
            source='hammerspace.main',
        )
        return None
    if found is None:
        return None
    return (own, *found)


def _bone_use(summary: ActSummary, bone: int) -> str:
    """``91 (submesh 3)``, ``91 (skin)`` or ``91 (submesh 3, skin)``."""
    uses = []
    if bone in summary.drawn_bones:
        uses.append(f'submesh {summary.drawn_bones[bone]}')
    if bone in summary.skin_bones:
        uses.append('skin')
    return f'{bone} ({", ".join(uses)})'


def lod_partner_errors(
    new_block: bytes, chunk_number: int, file_index: int, any_stem: bool = False,
    partner_block: bytes | None = None,
) -> list[str]:
    """Blocking errors for making *new_block* the live model of this entry,
    given the partner model's current state (or its incoming
    *partner_block*). Empty when the pair stays valid, the model has no
    partner, or the partner cannot be read (logged)."""
    pair = _pair(new_block, chunk_number, file_index, any_stem, partner_block)
    if pair is None:
        return []
    own, partner_index, partner = pair
    state = 'currently' if partner_block is None else 'as patched in this run'

    high, low = (partner, own) if own.is_low_poly else (own, partner)
    missing = sorted(
        bone for bone in set(low.drawn_bones) | set(low.skin_bones) if bone >= high.bone_count
    )
    if not missing:
        return []

    bones = ', '.join(_bone_use(low, bone) for bone in missing)
    high_range = f'{high.bone_count} bones, 0-{high.bone_count - 1}'
    if own.is_low_poly:
        return [
            f'{low.geo_name} draws geometry on bone(s) {bones}, but its high-poly '
            f'partner {high.geo_name} (chunk {chunk_number}, file {partner_index}) '
            f'{state} has only {high_range}. The game poses both models from the '
            'high-poly skeleton, so this crashes on model load. Add the same bone(s) '
            f'to {high.geo_name} and patch it first, or host the geometry on an '
            'existing bone.'
        ]
    return [
        f'This {high.geo_name} would have only {high_range}, but its low-poly '
        f'partner {low.geo_name} (chunk {chunk_number}, file {partner_index}) '
        f'{state} draws geometry on bone(s) {bones}. The game poses both models '
        'from the high-poly skeleton, so that would crash on model load. Keep those '
        f'bone(s) in {high.geo_name}, or first re-patch {low.geo_name} with its '
        'geometry on an existing bone.'
    ]


def srt_matches(a: tuple | None, b: tuple | None) -> bool:
    if a is None or b is None:
        return a is b
    return a[0] == b[0] and all(abs(x - y) <= _SRT_TOLERANCE for x, y in zip(a[1:], b[1:]))


def _vanilla_block(chunk_number: int, file_index: int) -> bytes | None:
    """The INPUT block an entry started from (an own model directory: its source's, ``DolRecords.vanillaRoute``)."""
    route = DolRecords.vanillaRoute(chunk_number, file_index)
    if route is None or not os.path.exists(hh.INPUT_DAT):
        return None
    offset, length = DolRecords.readDolEntry(*route)
    if offset == -1 or length <= 0:
        return None
    with open(hh.INPUT_DAT, 'rb') as dat:
        dat.seek(offset)
        return dat.read(length)


def _vanilla_bone_count(chunk_number: int, file_index: int) -> int | None:
    block = _vanilla_block(chunk_number, file_index)
    summary = act_summary(block) if block else None
    return summary.bone_count if summary else None


def lod_partner_warnings(
    new_block: bytes, chunk_number: int, file_index: int, any_stem: bool = False,
    partner_block: bytes | None = None,
) -> list[str]:
    """Non-fatal warnings for added bones (ids past the vanilla skeleton,
    present in both models) whose parent or SRT differs between the pair:
    the low-poly model is posed with the high-poly model's bone, so its own
    placement of that bone has no effect."""
    pair = _pair(new_block, chunk_number, file_index, any_stem, partner_block)
    if pair is None:
        return []
    own, partner_index, partner = pair
    try:
        vanilla_count = _vanilla_bone_count(chunk_number, file_index)
    except (OSError, struct.error, ValueError):
        vanilla_count = None
    if vanilla_count is None:
        return []

    high, low = (partner, own) if own.is_low_poly else (own, partner)
    warnings = []
    for bone in range(vanilla_count, min(high.bone_count, low.bone_count)):
        differences = []
        if high.parents.get(bone) != low.parents.get(bone):
            differences.append(
                f'parent {high.parents.get(bone)} in {high.geo_name} vs '
                f'{low.parents.get(bone)} in {low.geo_name}'
            )
        if not srt_matches(high.srts.get(bone), low.srts.get(bone)):
            differences.append('different SRT (position/rotation/scale)')
        if not differences:
            continue
        if bone in low.drawn_bones:
            effect = (
                f"{low.geo_name}'s geometry on it (submesh {low.drawn_bones[bone]}) "
                f"follows {high.geo_name}'s bone {bone}"
            )
        else:
            effect = f"anything {low.geo_name} draws on it would follow {high.geo_name}'s bone {bone}"
        warnings.append(
            f'Added bone {bone} differs between {high.geo_name} and {low.geo_name} '
            f'(chunk {chunk_number}, partner file {partner_index}): '
            f'{"; ".join(differences)}. The game poses the low-poly model from the '
            f"high-poly skeleton, so {low.geo_name}'s own placement of bone {bone} "
            f'is ignored: {effect}.'
        )
    return warnings


def low_fit_problems(high_block: bytes, low_block: bytes | None, vanilla_bone_count: int | None = None) -> list[str]:
    """Why the Low model ``low_block`` (a slot's current one) cannot stay under the incoming High model
    ``high_block``; empty when it fits. All 66 vanilla pairs share bone count and parent chain, and their Low binds
    stay inside the High TEX, so the check asks the same of the pair after the write:

    - the Low model is an ``L_`` model of the same character (same geo-name stem);
    - no bone removed: the Low model has no more bones than the High model;
    - no bone re-parented among the bones both have (ids shift when a bone is removed in the middle); added bones
      (ids from ``vanilla_bone_count`` on) only warn, ``lod_partner_warnings``: the game poses the Low model from
      the High skeleton;
    - no Low geometry or skin on a bone past the High skeleton (crashes on load, ``lod_partner_errors``);
    - no Low texture bind past the High TEX (``LodTextureSync.low_bind_range_errors``).
    Bones the High model adds are fine (Dolphin-verified 2026-09-18)."""
    import LodTextureSync  # it imports this module

    high = act_summary(high_block)
    if high is None:
        return ['the new High model has no readable ACT section']
    low = act_summary(low_block) if low_block else None
    if low is None:
        return ['the slot has no readable Low model']
    if not low.is_low_poly:
        return [f"the slot's Low model {low.geo_name} is not a Low (L_) model"]
    if low.stem != high.stem:
        return [f"the slot's Low model {low.geo_name} is not {high.geo_name}'s Low partner"]
    problems = []
    if low.bone_count > high.bone_count:
        problems.append(f'{low.geo_name} has {low.bone_count} bones, the new {high.geo_name} only '
                        f'{high.bone_count} (bones removed)')
    shared = min(low.bone_count, high.bone_count)
    if vanilla_bone_count is not None:
        shared = min(shared, vanilla_bone_count)
    parents = [b for b in range(shared) if high.parents.get(b) != low.parents.get(b)]
    if parents:
        shown = ', '.join(f'bone {b} (parent {low.parents.get(b)} vs {high.parents.get(b)})' for b in parents[:3])
        problems.append(f'the parent chains differ: {shown}' + (f' and {len(parents) - 3} more' if len(parents) > 3
                                                                 else ''))
    missing = sorted(b for b in set(low.drawn_bones) | set(low.skin_bones) if b >= high.bone_count)
    if missing:
        problems.append(f'{low.geo_name} draws or skins on bone(s) {", ".join(map(str, missing))}, past the new '
                        f'{high.geo_name} skeleton (0-{high.bone_count - 1})')
    count = LodTextureSync.texture_count(high_block)
    if count is None:
        problems.append(f'the new {high.geo_name} has no readable TEX section')
    else:
        bad = sorted({bind.texture for bind in LodTextureSync.texture_binds(low_block) if bind.texture >= count})
        if bad:
            problems.append(f'{low.geo_name} binds texture(s) {", ".join(map(str, bad))}, past the new '
                            f'{high.geo_name} TEX ({count} texture(s), 0-{count - 1})')
    return problems


def lod_partner_unpatch_errors(chunk_number: int, file_index: int, any_stem: bool = False) -> list[str]:
    """Blocking errors for restoring this entry's vanilla model."""
    vanilla = _vanilla_block(chunk_number, file_index)
    if not vanilla:
        return []
    return lod_partner_errors(vanilla, chunk_number, file_index, any_stem)
