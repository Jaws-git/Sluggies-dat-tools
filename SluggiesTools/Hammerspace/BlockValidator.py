"""Structural validator for Super Sluggers model blocks.

This module validates one assembled model block and returns a compact,
machine-readable report. It is intentionally section-oriented and suitable
for BuildModelBlock dry-run validation.
"""

from __future__ import annotations

import math
import struct
from collections import Counter

from binfmt import (
    color_entry_size as _color_stride,
    comp_size as _comp_size,
    skn_accumulation_entry_problem,
    skn_direct_entry_problem,
    u16 as _u16,
    u32 as _u32,
)
from ModelBlock import (
    GPL_MAGIC,
    HEADER_SIZE,
    TEXTURE_BIND_STATE_ID,
    TEXTURE_INDEX_MASK,
    ActSection,
    ArrayHeader,
    Bone,
    DisplayHeader,
    DisplayState,
    ModelBlock,
    Sk1,
    Sk2,
    SkAcc,
    SknSection,
    SubmeshDescriptor,
    SubmeshLayout,
    TexDescriptor,
    TexSection,
    texture_payload_len,
)
from ModelFormat import CACHE_LINE_SIZE, align_up, compute_mem_clear_range, is_array_aligned

_VECTOR_QUANTIZE_FORMATS = {0, 3, 4, 7, 0xA}
_COLOR_QUANTIZE_FORMATS = {0, 1, 2, 3, 4, 5}


def _vector_quantize_range(quantize_info: int) -> tuple[float, float] | None:
    fmt = quantize_info >> 4
    if fmt not in (0, 3):
        return None
    shift = quantize_info & 0x0F
    scale = float(1 << shift)
    return (-32768.0 / scale, 32767.0 / scale)


def _validate_vector_quantize_info(state: _ValidationState, quantize_info: int, label: str) -> bool:
    fmt = quantize_info >> 4
    if fmt not in _VECTOR_QUANTIZE_FORMATS:
        state.fail(f'{label} uses unsupported quantize format nibble {fmt}')
        return False
    return True


def _validate_color_quantize_info(state: _ValidationState, quantize_info: int, label: str) -> bool:
    fmt = quantize_info >> 4
    if fmt not in _COLOR_QUANTIZE_FORMATS:
        state.fail(f'{label} uses unsupported color quantize format nibble {fmt}')
        return False
    return True


def _validate_quantized_payload_values(
    state: _ValidationState,
    payload: bytes,
    count: int,
    comp_count: int,
    quantize_info: int,
    label: str,
) -> None:
    fmt = quantize_info >> 4
    if fmt in (0, 3):
        value_range = _vector_quantize_range(quantize_info)
        if value_range is None:
            return
        min_value, max_value = value_range
        shift = quantize_info & 0x0F
        scale = float(1 << shift)
        stride = comp_count * 2
        for row in range(count):
            row_off = row * stride
            for component in range(comp_count):
                raw = struct.unpack_from('>h', payload, row_off + component * 2)[0]
                value = raw / scale
                if value < min_value or value > max_value:
                    state.fail(
                        f'{label} value out of representable range at index {row}, '
                        f'component {component}: {value} not in '
                        f'[{min_value}, {max_value}]'
                    )
                    return
        return

    if fmt in (4, 7, 0xA):
        stride = comp_count * 4
        for row in range(count):
            row_off = row * stride
            for component in range(comp_count):
                value = struct.unpack_from('>f', payload, row_off + component * 4)[0]
                if not math.isfinite(value):
                    state.fail(
                        f'{label} has non-finite float at index {row}, '
                        f'component {component}: {value}'
                    )
                    return


_ATTR_KEYS = (
    'position',
    'lighting',
    'color0',
    'color1',
    'texture0',
    'texture1',
    'texture2',
    'texture3',
    'texture4',
    'texture5',
    'texture6',
    'texture7',
)


def _descriptors_from_type3(setting: int, label: str, state: _ValidationState) -> list[dict]:
    descriptors = []
    setting >>= 2  # skip position matrix field
    for key in _ATTR_KEYS:
        mode = setting & 0b11
        setting >>= 2
        if mode == 0b00:
            continue
        if mode == 0b01:
            state.fail(f'{label} uses unsupported direct descriptor for {key}')
            continue
        descriptors.append({
            'key': key,
            'index_size': 1 + (mode & 0b01),
        })
    return descriptors


def _validate_primitive_indices(
    state: _ValidationState,
    prim_bytes: bytes,
    descriptors: list[dict],
    index_limits: dict[str, int],
    label: str,
) -> None:
    if not prim_bytes:
        return
    if not descriptors:
        state.fail(f'{label} has primitive data but no active Type-3 descriptors')
        return

    record_width = sum(d['index_size'] for d in descriptors)
    if record_width <= 0:
        state.fail(f'{label} computed non-positive primitive record width')
        return

    width_by_key = {descriptor['key']: descriptor['index_size'] for descriptor in descriptors}
    for key, width in width_by_key.items():
        limit = index_limits.get(key, 0)
        if limit <= 0:
            continue
        capacity = 1 << (8 * width)
        if limit > capacity:
            state.fail(
                f'{label} descriptor {key} uses u{width * 8} indices but '
                f'array has {limit} entries; requires wider index width'
            )

    cursor = 0
    primitive_count = 0
    while cursor < len(prim_bytes):
        prim_type = prim_bytes[cursor]
        cursor += 1
        if prim_type == 0:
            break
        primitive_count += 1
        if cursor + 2 > len(prim_bytes):
            state.fail(f'{label} truncated primitive header at byte {cursor - 1}')
            return
        vertex_count = (prim_bytes[cursor] << 8) | prim_bytes[cursor + 1]
        cursor += 2
        bytes_needed = vertex_count * record_width
        if cursor + bytes_needed > len(prim_bytes):
            state.fail(
                f'{label} primitive 0x{prim_type:02X} overruns list: '
                f'need {bytes_needed} bytes for {vertex_count} vertices, '
                f'have {len(prim_bytes) - cursor}'
            )
            return

        for vertex_index in range(vertex_count):
            for descriptor in descriptors:
                key = descriptor['key']
                idx_size = descriptor['index_size']
                idx = 0
                for _ in range(idx_size):
                    idx = (idx << 8) | prim_bytes[cursor]
                    cursor += 1
                limit = index_limits.get(key, 0)
                if limit <= 0:
                    state.fail(f'{label} references missing array for attribute {key}')
                    return
                if idx >= limit:
                    state.fail(
                        f'{label} attribute {key} index {idx} out of range '
                        f'(limit {limit - 1}) at vertex {vertex_index}'
                    )
                    return

    trailing = prim_bytes[cursor:]
    if trailing and any(byte != 0 for byte in trailing):
        state.warn(f'{label} has non-zero trailing bytes after primitive terminator')
    state.facts.setdefault('primitive_lists_validated', 0)
    state.facts['primitive_lists_validated'] += primitive_count


class _ValidationState:
    def __init__(self, block: bytes):
        self.block = block
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.facts: dict = {
            'section_pointers': {},
            'section_ranges': {},
            'section_sizes': {},
            'alignment': {
                'checked': 0,
                'failed': 0,
            },
        }

    def fail(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def in_bounds(self, offset: int, size: int, label: str) -> bool:
        if offset < 0 or size < 0 or offset + size > len(self.block):
            self.fail(
                f'{label} out of bounds: off=0x{offset:X}, size=0x{size:X}, '
                f'block=0x{len(self.block):X}'
            )
            return False
        return True

    def check_array_alignment(self, offset: int, array_kind: str, label: str) -> bool:
        self.facts['alignment']['checked'] += 1
        ok = is_array_aligned(offset, array_kind)
        if not ok:
            self.facts['alignment']['failed'] += 1
            self.fail(f'{label} not 32-byte aligned: off=0x{offset:X}')
        return ok


def _validate_header(state: _ValidationState) -> dict[str, int]:
    block = state.block
    if len(block) < HEADER_SIZE:
        state.fail(f'block too short for model header: {len(block)} bytes')
        return {}

    try:
        first_word = _u32(block, 0x00)
        if first_word != 0:
            state.fail(f'header first word is 0x{first_word:08X}, expected 0')
        pointers = ModelBlock(block).pointers()
    except struct.error as exc:
        state.fail(f'header parse failed: {type(exc).__name__}: {exc}')
        return {}

    state.facts['section_pointers'] = pointers.copy()
    if not pointers['GPL']:
        state.fail('GPL pointer is zero (required section missing)')

    populated = [value for value in pointers.values() if value]
    valid_populated = [value for value in populated if HEADER_SIZE <= value < len(block)]
    for section, pointer in pointers.items():
        if pointer and not (HEADER_SIZE <= pointer < len(block)):
            state.fail(f'{section} pointer outside block: 0x{pointer:X}')

    if populated != sorted(populated):
        state.fail(f'section pointers out of order: {pointers}')

    for section, pointer in pointers.items():
        if pointer in valid_populated:
            state.check_array_alignment(pointer, 'section_start', f'{section} section start')

    starts = sorted(set(valid_populated + [len(block)]))
    section_ranges: dict[str, tuple[int, int]] = {}
    for section, pointer in pointers.items():
        if not pointer:
            continue
        if pointer not in valid_populated:
            continue
        next_pointer = min(candidate for candidate in starts if candidate > pointer)
        section_ranges[section] = (pointer, next_pointer)
        state.facts['section_ranges'][section] = {'start': pointer, 'end': next_pointer}
        state.facts['section_sizes'][section] = next_pointer - pointer

    return pointers


def _validate_gpl(
    state: _ValidationState,
    skn_positions: list[int],
    prim_offsets: list[int],
    non_pos_ranges: list[tuple[str, int, int]],
    structure_ranges: list[tuple[str, int, int]],
) -> None:
    if 'GPL' not in state.facts['section_ranges']:
        return

    gpl_start, _ = state.facts['section_ranges']['GPL']['start'], state.facts['section_ranges']['GPL']['end']
    block = state.block

    # Read with the plain helpers, not through ModelBlock: a GPL pointer near
    # the block end makes these reads fail, and the report quotes that error.
    try:
        magic = _u32(block, gpl_start)
        if magic != GPL_MAGIC:
            state.fail(f'GPL magic mismatch: 0x{magic:08X}')
        submesh_count = _u32(block, gpl_start + 0x0C)
        descriptor_ptr = _u32(block, gpl_start + 0x10)
    except struct.error as exc:
        state.fail(f'GPL header parse failed: {type(exc).__name__}: {exc}')
        return

    desc_off = gpl_start + descriptor_ptr
    if not state.in_bounds(desc_off, submesh_count * SubmeshDescriptor.SIZE, 'GPL descriptor table'):
        return

    model = ModelBlock(block)
    submesh_facts = []

    for submesh_index in range(submesh_count):
        descriptor = SubmeshDescriptor(model, desc_off + submesh_index * SubmeshDescriptor.SIZE)
        try:
            layout_rel = descriptor.layout_ptr
        except struct.error as exc:
            state.fail(f'GPL descriptor[{submesh_index}] parse failed: {type(exc).__name__}: {exc}')
            continue
        layout_off = gpl_start + layout_rel
        if not state.in_bounds(layout_off, SubmeshLayout.SIZE, f'GPL submesh[{submesh_index}] layout'):
            continue

        layout = SubmeshLayout(model, layout_off)
        try:
            pos_h = layout.position_header_ptr
            col_h = layout.color_header_ptr
            uv_h = layout.uv_header_ptr
            nor_h = layout.normal_header_ptr
            dsp_h = layout.display_header_ptr
            uv_count = layout.uv_count
        except struct.error as exc:
            state.fail(f'GPL submesh[{submesh_index}] layout fields failed: {type(exc).__name__}: {exc}')
            continue

        def hdr8(rel_off: int, label: str, layout_off: int = layout_off) -> tuple[int, int, int, int] | None:
            abs_off = layout_off + rel_off
            if not state.in_bounds(abs_off, ArrayHeader.SIZE, label):
                return None
            header = ArrayHeader(model, abs_off)
            try:
                return header.data_ptr, header.count, header.quantize_info, header.comp_count
            except struct.error as exc:
                state.fail(f'{label} parse failed: {type(exc).__name__}: {exc}')
                return None

        # GPL structures the skin write-back must never land on: an array
        # header there is overwritten every frame (skn_section.html#runtime-limits).
        structure_ranges.append((f'sub{submesh_index}.layout', layout_off, layout_off + SubmeshLayout.SIZE))
        header_offsets = [('pos', pos_h), ('col', col_h)] + ([('nor', nor_h)] if nor_h else [])
        header_offsets += [(f'uv{i}', uv_h + i * SubmeshLayout.UV_HEADER_STRIDE) for i in range(uv_count)]
        for header_name, header_rel in header_offsets:
            structure_ranges.append((f'sub{submesh_index}.{header_name}_header',
                                   layout_off + header_rel, layout_off + header_rel + ArrayHeader.SIZE))

        pos = hdr8(pos_h, f'GPL submesh[{submesh_index}] position header')
        col = hdr8(col_h, f'GPL submesh[{submesh_index}] color header')
        # A zero DOLightingHeaderPtr means the submesh has no normal data at
        # all (common for stadium/background models).  Reading the header at
        # offset 0 would misparse the DOLayout's own pointer words, so skip it.
        nor = hdr8(nor_h, f'GPL submesh[{submesh_index}] normal header') if nor_h else None
        pos_count = 0
        pos_cc = 0
        pos_q = 0
        if pos:
            pos_rel, pos_count, pos_q, pos_cc = pos
            _validate_vector_quantize_info(state, pos_q, f'GPL submesh[{submesh_index}] position header')
            if pos_cc not in (3, 6):
                state.fail(
                    f'GPL submesh[{submesh_index}] position component count {pos_cc} '
                    f'is unsupported (expected 3 or 6)'
                )
            pos_stride = _comp_size(pos_q) * pos_cc
            pos_size = pos_count * pos_stride
            pos_abs = layout_off + pos_rel
            if pos_rel:
                if state.in_bounds(pos_abs, pos_size, f'GPL submesh[{submesh_index}] position array'):
                    _validate_quantized_payload_values(
                        state,
                        block[pos_abs: pos_abs + pos_size],
                        pos_count,
                        pos_cc,
                        pos_q,
                        f'GPL submesh[{submesh_index}] position array',
                    )
                    if pos_cc == 6:
                        state.check_array_alignment(pos_abs, 'skinned_position', f'GPL submesh[{submesh_index}] skinned position array')
                        skn_positions.append(pos_abs)
                    elif submesh_index > 0:
                        non_pos_ranges.append((f'sub{submesh_index}.pos', pos_abs, pos_abs + pos_size))

        col_count = 0
        if col:
            col_rel, col_count, col_q, _ = col
            _validate_color_quantize_info(state, col_q, f'GPL submesh[{submesh_index}] color header')
            col_size = col_count * _color_stride(col_q)
            if col_rel:
                col_abs = layout_off + col_rel
                if state.in_bounds(col_abs, col_size, f'GPL submesh[{submesh_index}] color array'):
                    non_pos_ranges.append((f'sub{submesh_index}.col', col_abs, col_abs + col_size))

        nor_count = 0
        nor_cc = 0
        nor_q = 0
        if nor:
            nor_rel, nor_count, nor_q, nor_cc = nor
            _validate_vector_quantize_info(state, nor_q, f'GPL submesh[{submesh_index}] normal header')
            if nor_cc not in (0, 3, 6):
                state.fail(
                    f'GPL submesh[{submesh_index}] normal component count {nor_cc} '
                    f'is unsupported (expected 0, 3, or 6)'
                )
            nor_size = nor_count * _comp_size(nor_q) * nor_cc
            if nor_rel:
                nor_abs = layout_off + nor_rel
                if state.in_bounds(nor_abs, nor_size, f'GPL submesh[{submesh_index}] normal array'):
                    _validate_quantized_payload_values(
                        state,
                        block[nor_abs: nor_abs + nor_size],
                        nor_count,
                        nor_cc,
                        nor_q,
                        f'GPL submesh[{submesh_index}] normal array',
                    )
                    if pos_cc != 6:
                        non_pos_ranges.append((f'sub{submesh_index}.nor', nor_abs, nor_abs + nor_size))

        uv_counts = [0] * 8
        for uv_index in range(uv_count):
            uv_hdr_rel = uv_h + uv_index * SubmeshLayout.UV_HEADER_STRIDE
            uv = hdr8(uv_hdr_rel, f'GPL submesh[{submesh_index}] uv[{uv_index}] header')
            if not uv:
                continue
            uv_rel, uv_count_entries, uv_q, uv_cc = uv
            _validate_vector_quantize_info(state, uv_q, f'GPL submesh[{submesh_index}] uv[{uv_index}] header')
            if uv_cc not in (1, 2):
                state.fail(
                    f'GPL submesh[{submesh_index}] uv[{uv_index}] component count {uv_cc} '
                    f'is unsupported (expected 1 or 2)'
                )
            if uv_index < 8:
                uv_counts[uv_index] = uv_count_entries
            uv_size = uv_count_entries * _comp_size(uv_q) * uv_cc
            if uv_rel:
                uv_abs = layout_off + uv_rel
                if state.in_bounds(uv_abs, uv_size, f'GPL submesh[{submesh_index}] uv[{uv_index}] array'):
                    _validate_quantized_payload_values(
                        state,
                        block[uv_abs: uv_abs + uv_size],
                        uv_count_entries,
                        uv_cc,
                        uv_q,
                        f'GPL submesh[{submesh_index}] uv[{uv_index}] array',
                    )
                    non_pos_ranges.append((f'sub{submesh_index}.uv{uv_index}', uv_abs, uv_abs + uv_size))

        dsp_header_abs = layout_off + dsp_h
        if not state.in_bounds(dsp_header_abs, DisplayHeader.SIZE, f'GPL submesh[{submesh_index}] display-state header'):
            continue
        display_header = DisplayHeader(model, dsp_header_abs)
        try:
            ds_table_rel = display_header.state_table_ptr
            ds_count = display_header.state_count
        except struct.error as exc:
            state.fail(f'GPL submesh[{submesh_index}] display-state header parse failed: {type(exc).__name__}: {exc}')
            continue
        ds_table_abs = layout_off + ds_table_rel
        if not state.in_bounds(ds_table_abs, ds_count * DisplayState.SIZE, f'GPL submesh[{submesh_index}] display-state table'):
            continue
        structure_ranges.append((f'sub{submesh_index}.ds_header', dsp_header_abs, dsp_header_abs + DisplayHeader.SIZE))
        structure_ranges.append((f'sub{submesh_index}.ds_table', ds_table_abs, ds_table_abs + ds_count * DisplayState.SIZE))

        active_descriptors: list[dict] = []
        lighting_limit = nor_count if nor_count else (pos_count if pos_cc == 6 else 0)
        index_limits = {
            'position': pos_count,
            'lighting': lighting_limit,
            'color0': col_count,
            'color1': col_count,
            'texture0': uv_counts[0],
            'texture1': uv_counts[1],
            'texture2': uv_counts[2],
            'texture3': uv_counts[3],
            'texture4': uv_counts[4],
            'texture5': uv_counts[5],
            'texture6': uv_counts[6],
            'texture7': uv_counts[7],
        }

        for ds_index in range(ds_count):
            display_state = DisplayState(model, ds_table_abs + ds_index * DisplayState.SIZE)
            try:
                ds_id = display_state.id
                setting = display_state.setting
                prim_rel = display_state.primitive_ptr
                prim_len = display_state.primitive_length
            except struct.error as exc:
                state.fail(f'GPL submesh[{submesh_index}] ds[{ds_index}] parse failed: {type(exc).__name__}: {exc}')
                continue

            if ds_id == 3:
                active_descriptors = _descriptors_from_type3(
                    setting,
                    f'GPL submesh[{submesh_index}] ds[{ds_index}]',
                    state,
                )
            elif ds_id == TEXTURE_BIND_STATE_ID:
                state.facts.setdefault('gpl_texture_references', []).append({
                    'submesh': submesh_index,
                    'display_state': ds_index,
                    'texture_index': setting & TEXTURE_INDEX_MASK,
                })

            if prim_rel and prim_len:
                prim_abs = layout_off + prim_rel
                if prim_len % 32:
                    state.fail(
                        f'GPL submesh[{submesh_index}] ds[{ds_index}] primitive '
                        f'list size {prim_len} is not a multiple of 32 bytes'
                    )
                if state.in_bounds(prim_abs, prim_len, f'GPL submesh[{submesh_index}] ds[{ds_index}] primitive list'):
                    state.check_array_alignment(prim_abs, 'primitive_list', f'GPL submesh[{submesh_index}] ds[{ds_index}] primitive list')
                    prim_offsets.append(prim_abs)
                    non_pos_ranges.append((f'sub{submesh_index}.ds{ds_index}.prim', prim_abs, prim_abs + prim_len))
                    _validate_primitive_indices(
                        state,
                        block[prim_abs: prim_abs + prim_len],
                        active_descriptors,
                        index_limits,
                        f'GPL submesh[{submesh_index}] ds[{ds_index}]',
                    )

        submesh_facts.append({
            'position_count': pos_count,
            'position_comp_count': pos_cc,
            'position_quantize_info': pos_q,
            'normal_count': nor_count,
            'normal_comp_count': nor_cc,
            'normal_quantize_info': nor_q,
        })

    state.facts['gpl_submesh_layout'] = submesh_facts


def _validate_tex(state: _ValidationState) -> None:
    if 'TEX' not in state.facts['section_ranges']:
        return

    tex_start = state.facts['section_ranges']['TEX']['start']
    tex_end = state.facts['section_ranges']['TEX']['end']
    block = state.block

    if not state.in_bounds(tex_start, TexSection.HEADER_SIZE, 'TEX header'):
        return
    tex = TexSection(ModelBlock(block), tex_start)
    try:
        texture_count = tex.count
        clut_count = tex.clut_count
    except struct.error as exc:
        state.fail(f'TEX header parse failed: {type(exc).__name__}: {exc}')
        return

    state.facts['tex_texture_count'] = texture_count
    state.facts['tex_clut_count'] = clut_count
    for reference in state.facts.get('gpl_texture_references', []):
        texture_index = reference['texture_index']
        if texture_index >= texture_count:
            state.fail(
                f"GPL submesh[{reference['submesh']}] "
                f"ds[{reference['display_state']}] Type-1 texture index "
                f'{texture_index} is outside TEX count {texture_count}'
            )

    descriptor_table = tex_start + TexSection.HEADER_SIZE
    if not state.in_bounds(descriptor_table, texture_count * TexDescriptor.SIZE, 'TEX descriptor table'):
        return

    data_start = descriptor_table + texture_count * TexDescriptor.SIZE
    payload_ranges = []
    actual_clut_count = 0

    for index in range(texture_count):
        descriptor = tex.descriptor(index)
        if not state.in_bounds(descriptor.offset, TexDescriptor.SIZE, f'TEX descriptor[{index}]'):
            continue
        try:
            image_ptr = descriptor.image_ptr
            palette_ptr = descriptor.palette_ptr
            height = descriptor.height
            width = descriptor.width
            fmt = descriptor.format
            palette_entries = descriptor.palette_entries
        except struct.error as exc:
            state.fail(f'TEX descriptor[{index}] parse failed: {type(exc).__name__}: {exc}')
            continue

        image_len = texture_payload_len(fmt, width, height)
        if image_len is None:
            state.fail(f'TEX descriptor[{index}] uses unsupported format {fmt}')
            continue

        if not image_ptr:
            state.fail(f'TEX descriptor[{index}] has a zero image pointer')
            continue
        image_abs = tex_start + image_ptr
        if image_abs < data_start:
            state.fail(f'TEX descriptor[{index}] image payload overlaps descriptor table')
        if image_abs + image_len > tex_end:
            state.fail(
                f'TEX descriptor[{index}] image payload exceeds TEX section: '
                f'0x{image_abs + image_len:X} > 0x{tex_end:X}'
            )
            continue
        if not state.in_bounds(
            image_abs,
            image_len,
            f'TEX descriptor[{index}] image payload',
        ):
            continue
        payload_ranges.append((image_abs, image_abs + image_len, 'image', index))
        state.check_array_alignment(image_abs, 'texture_payload', f'TEX descriptor[{index}] image payload')

        is_indexed = fmt in (0x8, 0x9, 0xA)
        if is_indexed and (not palette_ptr or not palette_entries):
            state.fail(f'TEX descriptor[{index}] indexed format requires a palette')
        if not is_indexed and (palette_ptr or palette_entries):
            state.fail(f'TEX descriptor[{index}] direct format must not have a palette')

        if palette_ptr and palette_entries:
            actual_clut_count += 1
            palette_abs = tex_start + palette_ptr
            palette_len = palette_entries * 2
            if palette_abs < data_start:
                state.fail(f'TEX descriptor[{index}] palette payload overlaps descriptor table')
            if palette_abs + palette_len > tex_end:
                state.fail(
                    f'TEX descriptor[{index}] palette payload exceeds TEX section: '
                    f'0x{palette_abs + palette_len:X} > 0x{tex_end:X}'
                )
                continue
            if state.in_bounds(
                palette_abs,
                palette_len,
                f'TEX descriptor[{index}] palette payload',
            ):
                payload_ranges.append(
                    (palette_abs, palette_abs + palette_len, 'palette', index)
                )
                state.check_array_alignment(
                    palette_abs, 'texture_payload', f'TEX descriptor[{index}] palette payload')

        if image_abs < tex_start or image_abs >= tex_end:
            state.fail(
                f'TEX descriptor[{index}] image pointer outside TEX section: '
                f'0x{image_abs:X}'
            )

    if clut_count == 0 and actual_clut_count:
        # The only vanilla blocks with palettes (Donkey Kong and Baby DK High, chunks 20 and 83 file 0: one C8
        # texture each) leave this count at 0; no vanilla block sets it (2026-10-15).
        state.warn(
            f'TEX CLUT count is 0 but {actual_clut_count} palette payload(s) exist (as in vanilla Donkey Kong)'
        )
    elif clut_count != actual_clut_count:
        state.fail(
            f'TEX CLUT count {clut_count} does not match {actual_clut_count} palette payload(s)'
        )

    payload_ranges.sort()
    for previous, current in zip(payload_ranges, payload_ranges[1:]):
        if current[0] < previous[1]:
            if previous[0] == current[0] and previous[2] == current[2] == 'image':
                continue
            state.fail(
                f'TEX payload overlap: {previous[2]}[{previous[3]}] '
                f'0x{previous[0]:X}-0x{previous[1]:X} overlaps '
                f'{current[2]}[{current[3]}] 0x{current[0]:X}-0x{current[1]:X}'
            )


_GEO_ID_FREE = 0xFFFF


def _validate_act_geo_ids(state: _ValidationState, gpl_submeshes: list[dict]) -> None:
    """Check bone-to-submesh ownership (ACT bone ``GeoId``).

    Walks the ACT bone tree the same way ``act.ACTLayout`` does: the tree
    header sits at ACT+0x08, its root pointer at ACT+0x0C, and each node
    address ``addr`` is both the bone layout start (ACT+addr) and, 4 bytes
    later, the node's ``prev/next/parent/firstChild`` words.

    Rules, all verified across 721 exported models:
    - a ``GeoId`` other than 0xFFFF indexes an existing GPL submesh;
    - every rigid (``CompCount 3``) submesh has at least one owner bone. An
      unowned appended submesh crashes the game.
    Several bones sharing one ``GeoId`` occurs in vanilla effect and map
    models, so duplicates are only reported as facts.
    """
    act_range = state.facts['section_ranges'].get('ACT')
    if not act_range or not gpl_submeshes:
        return
    act_start, act_end = act_range['start'], act_range['end']
    block = state.block
    label = 'ACT bone tree'
    if act_end - act_start < 0x10:
        state.fail(f'{label}: ACT section too short (0x{act_end - act_start:X} bytes)')
        return

    act = ActSection(ModelBlock(block), act_start)
    bone_count = act.bone_count
    root = act.root_ptr

    def node_words(addr: int) -> tuple[int, int, int, int] | None:
        if addr <= 0 or act_start + addr + Bone.LINKED_SIZE > act_end:
            state.fail(f'{label}: bone node 0x{addr:X} outside ACT section')
            return None
        bone = act.bone_at(addr)
        return bone.previous_ptr, bone.next_ptr, bone.parent_ptr, bone.first_child_ptr

    owners: dict[int, list[int]] = {}
    visited: set[int] = set()
    stack = []
    sibling = root
    while sibling:
        if sibling in visited:
            state.fail(f'{label}: root chain loops at node 0x{sibling:X}')
            return
        words = node_words(sibling)
        if words is None:
            return
        visited.add(sibling)
        stack.append(sibling)
        sibling = words[1]
    visited.clear()

    while stack:
        addr = stack.pop()
        if addr in visited:
            state.fail(f'{label}: node 0x{addr:X} is reachable twice')
            return
        visited.add(addr)
        if len(visited) > bone_count:
            state.fail(f'{label}: tree holds more nodes than the bone count {bone_count}')
            return
        words = node_words(addr)
        if words is None:
            return
        bone = act.bone_at(addr)
        geo_id = bone.geo_id
        bone_id = bone.bone_id
        if geo_id != _GEO_ID_FREE:
            if geo_id >= len(gpl_submeshes):
                state.fail(
                    f'ACT bone {bone_id} GeoId {geo_id} is outside GPL submesh count '
                    f'{len(gpl_submeshes)}'
                )
            owners.setdefault(geo_id, []).append(bone_id)
        child = words[3]
        while child:
            if child in stack or child in visited:
                state.fail(f'{label}: child chain loops at node 0x{child:X}')
                return
            stack.append(child)
            child_words = node_words(child)
            if child_words is None:
                return
            child = child_words[1]

    if len(visited) != bone_count:
        state.fail(f'{label}: walked {len(visited)} bones, header says {bone_count}')

    for submesh_index, submesh in enumerate(gpl_submeshes):
        if submesh['position_comp_count'] == 3 and submesh_index not in owners:
            state.fail(
                f'GPL submesh[{submesh_index}] is rigid but no ACT bone owns it (GeoId); '
                'the game crashes on an unowned submesh'
            )

    state.facts['act_bone_count'] = len(visited)
    state.facts['act_geo_id_owners'] = {index: sorted(bones) for index, bones in sorted(owners.items())}
    state.facts['act_shared_geo_ids'] = sorted(index for index, bones in owners.items() if len(bones) > 1)


def _validate_ptr7_facial(state: _ValidationState, gpl_submeshes: list[dict]) -> None:
    ptr7_range = state.facts['section_ranges'].get('ptr7')
    if not ptr7_range:
        return

    start = ptr7_range['start']
    end = ptr7_range['end']
    length = end - start
    if length < 0x14:
        state.fail(f'ptr7 facial section too short: 0x{length:X}')
        return

    section = state.block[start:end]

    def _read_u16(offset: int) -> int:
        if offset < 0 or offset + 2 > len(section):
            raise ValueError(f'ptr7 facial u16 outside section at 0x{offset:X}')
        return struct.unpack_from('>H', section, offset)[0]

    def _read_u32(offset: int) -> int:
        if offset < 0 or offset + 4 > len(section):
            raise ValueError(f'ptr7 facial u32 outside section at 0x{offset:X}')
        return struct.unpack_from('>I', section, offset)[0]

    try:
        max_pose_count = _read_u16(0x00)
        object_count = _read_u16(0x02)
        attribute_type_count = _read_u16(0x04)
        object_table_offset = _read_u32(0x08)
    except (ValueError, struct.error) as exc:
        state.fail(f'ptr7 facial header parse failed: {type(exc).__name__}: {exc}')
        return

    if max_pose_count == 0:
        state.fail('ptr7 facial pose count is zero')
    if object_count == 0:
        state.fail('ptr7 facial object count is zero')
        return
    if attribute_type_count == 0:
        state.fail('ptr7 facial attribute type count is zero')

    if object_table_offset + object_count * 12 > len(section):
        state.fail(
            f'ptr7 facial object table outside section: '
            f'off=0x{object_table_offset:X}, count={object_count}'
        )
        return

    validated_objects = 0
    for object_index in range(object_count):
        table_off = object_table_offset + object_index * 12
        try:
            pose_count = _read_u16(table_off)
            attribute_count = _read_u16(table_off + 2)
            attribute_record_size = _read_u32(table_off + 4)
            object_data_offset = _read_u32(table_off + 8)
        except (ValueError, struct.error) as exc:
            state.fail(f'ptr7 facial object[{object_index}] table parse failed: {type(exc).__name__}: {exc}')
            continue

        if pose_count == 0:
            state.fail(f'ptr7 facial object[{object_index}] has zero pose count')
            continue
        if pose_count > max_pose_count:
            state.warn(
                f'ptr7 facial object[{object_index}] pose count {pose_count} '
                f'exceeds section maximum {max_pose_count}; accepting per-object layout'
            )
        if attribute_count == 0:
            state.fail(f'ptr7 facial object[{object_index}] has zero attributes')
            continue

        expected_record_size = 0x0C + pose_count * 4
        if attribute_record_size != expected_record_size:
            state.fail(
                f'ptr7 facial object[{object_index}] attribute record size '
                f'0x{attribute_record_size:X} does not match expected '
                f'0x{expected_record_size:X}'
            )
            continue

        object_end = object_data_offset + attribute_count * attribute_record_size
        if object_end > len(section):
            state.fail(
                f'ptr7 facial object[{object_index}] attribute records outside section: '
                f'off=0x{object_data_offset:X}, end=0x{object_end:X}'
            )
            continue

        record_offsets = [
            object_data_offset + attr_index * attribute_record_size
            for attr_index in range(attribute_count)
        ]

        try:
            run_offsets = [_read_u32(record_off + 8) for record_off in record_offsets]
            pose_offsets = [
                _read_u32(record_off + 0x0C + pose_index * 4)
                for record_off in record_offsets
                for pose_index in range(pose_count)
            ]
        except (ValueError, struct.error) as exc:
            state.fail(f'ptr7 facial object[{object_index}] offset parse failed: {type(exc).__name__}: {exc}')
            continue

        if not pose_offsets:
            state.fail(f'ptr7 facial object[{object_index}] has no pose offsets')
            continue

        min_pose_offset = min(pose_offsets)

        for attr_index, record_off in enumerate(record_offsets):
            label = f'ptr7 facial object[{object_index}] attribute[{attr_index}]'
            try:
                entry_count = _read_u32(record_off)
                submesh_index = section[record_off + 4]
                attribute_kind = section[record_off + 5]
                component_count = section[record_off + 6]
                component_size = section[record_off + 7]
                run_list_offset = _read_u32(record_off + 8)
                local_pose_offsets = [
                    _read_u32(record_off + 0x0C + pose_index * 4)
                    for pose_index in range(pose_count)
                ]
            except (ValueError, struct.error, IndexError) as exc:
                state.fail(f'{label} parse failed: {type(exc).__name__}: {exc}')
                continue

            if component_count not in (3, 6):
                state.fail(f'{label} component count {component_count} is unsupported')
                continue
            if component_size not in (1, 2, 4):
                state.fail(f'{label} component size {component_size} is unsupported')
                continue
            if attribute_kind > attribute_type_count:
                state.fail(
                    f'{label} attribute kind {attribute_kind} outside declared '
                    f'0..{attribute_type_count}'
                )
                continue

            run_end = (
                run_offsets[attr_index + 1]
                if attr_index + 1 < attribute_count
                else min_pose_offset
            )
            if run_list_offset > run_end or run_end > len(section):
                state.fail(
                    f'{label} run-list bounds invalid: '
                    f'0x{run_list_offset:X}..0x{run_end:X}'
                )
                continue
            if ((run_end - run_list_offset) % 4) != 0:
                state.fail(f'{label} run-list length is not 4-byte aligned')
                continue

            expanded_vertex_count = 0
            max_vertex_index = -1
            try:
                for run_off in range(run_list_offset, run_end, 4):
                    first_vertex = _read_u16(run_off)
                    vertex_count = _read_u16(run_off + 2)
                    expanded_vertex_count += vertex_count
                    if vertex_count:
                        max_vertex_index = max(max_vertex_index, first_vertex + vertex_count - 1)
            except (ValueError, struct.error) as exc:
                state.fail(f'{label} run-list parse failed: {type(exc).__name__}: {exc}')
                continue

            if expanded_vertex_count != entry_count:
                state.fail(
                    f'{label} run-list expands to {expanded_vertex_count} vertices but '
                    f'entry count is {entry_count}'
                )
                continue
            # The game reads run pairs until one with count 0 (main.dol
            # 0x805325B8); every vanilla run list ends with that pair.
            if run_end == run_list_offset or _read_u16(run_end - 2) != 0:
                state.fail(f'{label} run-list does not end with a zero-count terminator pair')
                continue

            target_quantize_info = None
            target_limit = None
            if attribute_kind in (1, 2):
                if submesh_index >= len(gpl_submeshes):
                    state.fail(
                        f'{label} references submesh {submesh_index}, '
                        f'but GPL has {len(gpl_submeshes)} submeshes'
                    )
                    continue
                submesh = gpl_submeshes[submesh_index]
                if attribute_kind == 1:
                    target_limit = submesh['position_count']
                    target_quantize_info = submesh['position_quantize_info']
                    expected_components = submesh['position_comp_count']
                    if expected_components in (3, 6) and component_count != expected_components:
                        state.fail(
                            f'{label} component count {component_count} does not match '
                            f'submesh position component count {expected_components}'
                        )
                        continue
                else:
                    target_limit = submesh['normal_count']
                    target_quantize_info = submesh['normal_quantize_info']
                    if target_limit == 0 and submesh['position_comp_count'] == 6:
                        target_limit = submesh['position_count']
                        target_quantize_info = submesh['position_quantize_info']
                    if component_count != 3:
                        state.fail(f'{label} normal component count must be 3')
                        continue

                if target_limit is None or target_limit <= 0:
                    state.fail(f'{label} references missing destination array')
                    continue
                if max_vertex_index >= target_limit:
                    state.fail(
                        f'{label} vertex index {max_vertex_index} out of range '
                        f'(limit {target_limit - 1})'
                    )
                    continue

            pose_size = entry_count * component_count * component_size
            for pose_index, pose_offset in enumerate(local_pose_offsets):
                if pose_offset + pose_size > len(section):
                    state.fail(
                        f'{label} pose[{pose_index}] outside section: '
                        f'off=0x{pose_offset:X}, size=0x{pose_size:X}'
                    )
                    break

                if target_quantize_info is None:
                    continue

                target_range = _vector_quantize_range(target_quantize_info)
                if target_range is None:
                    continue
                min_value, max_value = target_range

                pose_bytes = section[pose_offset: pose_offset + pose_size]
                if component_size == 2:
                    value_scale = float(1 << (target_quantize_info & 0x0F))
                    for value_index in range(entry_count * component_count):
                        raw = struct.unpack_from('>h', pose_bytes, value_index * 2)[0]
                        value = raw / value_scale
                        if value < min_value or value > max_value:
                            state.fail(
                                f'{label} pose[{pose_index}] value {value} out of '
                                f'range [{min_value}, {max_value}] at element {value_index}'
                            )
                            break
                elif component_size == 4:
                    for value_index in range(entry_count * component_count):
                        value = struct.unpack_from('>f', pose_bytes, value_index * 4)[0]
                        if not math.isfinite(value) or value < min_value or value > max_value:
                            state.fail(
                                f'{label} pose[{pose_index}] value {value} out of '
                                f'range [{min_value}, {max_value}] at element {value_index}'
                            )
                            break

        validated_objects += 1

    state.facts['ptr7_facial_objects_validated'] = validated_objects


def _validate_trailing_sections(state: _ValidationState, gpl_submeshes: list[dict]) -> None:
    ranges = state.facts.get('section_ranges', {})
    skn = ranges.get('SKN')
    if skn:
        skn_start = skn['start']
        for key in ('ptr6', 'ptr7', 'ptr8'):
            rng = ranges.get(key)
            if not rng:
                continue
            if rng['start'] < skn_start:
                state.fail(f'{key} starts before SKN section')
            if rng['end'] <= rng['start']:
                state.fail(f'{key} section is empty')

    if 'ptr7' in ranges:
        _validate_ptr7_facial(state, gpl_submeshes)


def _direct_write_back_end(gva: int, vertex_offset: int, vertex_count: int, stride: int) -> int:
    """Position-data-relative end of an SK1/SK2 entry's write-back. The game
    copies the locked-cache buffer back in whole 32-byte lines, so the entry
    writes up to the next line boundary, not just to its last vertex."""
    return gva + align_up(vertex_offset + vertex_count * stride)


def _validate_skn(
    state: _ValidationState,
    skn_write_ends: list[int],
    direct_write_ends: list[int],
    skn_stride_out: list[int],
) -> None:
    if 'SKN' not in state.facts['section_ranges']:
        return

    skn_start = state.facts['section_ranges']['SKN']['start']
    skn_end = state.facts['section_ranges']['SKN']['end']
    block = state.block
    if not state.in_bounds(skn_start, SknSection.HEADER_SIZE, 'SKN header'):
        return

    skn = SknSection(ModelBlock(block), skn_start)
    try:
        n1 = skn.sk1_count
        n2 = skn.sk2_count
        na = skn.acc_count
        quantize_info = skn.quantize_info
        sk1_ptr = skn.sk1_ptr
        sk2_ptr = skn.sk2_ptr
        acc_ptr = skn.acc_ptr
        memclr_ptr = skn.mem_clear_ptr
        memclr_size = skn.mem_clear_size
        flush_ptr = skn.flush_ptr
        flush_size = skn.flush_count
    except struct.error as exc:
        state.fail(f'SKN header parse failed: {type(exc).__name__}: {exc}')
        return

    _validate_vector_quantize_info(state, quantize_info, 'SKN header quantize info')
    if flush_size > 0xFFFF:
        state.fail(f'SKN flush index count exceeds uint16 capacity: {flush_size}')

    stride = _comp_size(quantize_info) * 6
    skn_stride_out.append(stride)
    bone_indices: dict[int, list[str]] = {}   # bone id -> entries naming it
    direct_writes: set[int] = set()
    direct_write_counts: Counter[int] = Counter()
    direct_entries: list[tuple[str, int, int, int, int]] = []
    accumulation_writes: set[int] = set()

    if sk1_ptr:
        state.in_bounds(skn_start + sk1_ptr, n1 * Sk1.SIZE, 'SK1 struct array')
    if sk2_ptr:
        state.in_bounds(skn_start + sk2_ptr, n2 * Sk2.SIZE, 'SK2 struct array')
    if acc_ptr:
        state.in_bounds(skn_start + acc_ptr, na * SkAcc.SIZE, 'SKAcc struct array')

    if flush_ptr and flush_size:
        flush_abs = skn_start + flush_ptr
        if state.in_bounds(flush_abs, flush_size * 2, 'SKN flush array'):
            state.check_array_alignment(flush_abs, 'skn_flush_index', 'SKN flush array')

    if memclr_size:
        skn_write_ends.append(memclr_ptr + memclr_size)

    for index in range(n1):
        sk1 = skn.sk1(sk1_ptr, index)
        if not state.in_bounds(sk1.offset, Sk1.SIZE, f'SK1[{index}] struct'):
            continue
        try:
            src_ptr = sk1.source_ptr
            gva = sk1.vertex_array_ptr
            bone_indices.setdefault(sk1.bone_id, []).append(f'SK1[{index}]')
            vertex_count = sk1.vertex_count
            vertex_offset = sk1.vertex_offset
        except struct.error as exc:
            state.fail(f'SK1[{index}] parse failed: {type(exc).__name__}: {exc}')
            continue
        src_size = vertex_offset + vertex_count * stride
        src_abs = skn_start + src_ptr
        if state.in_bounds(src_abs, src_size, f'SK1[{index}] source array'):
            state.check_array_alignment(src_abs, 'skn_source', f'SK1[{index}] source array')
        problem = skn_direct_entry_problem('SK1', vertex_count, vertex_offset, stride)
        if problem:
            state.fail(f'SK1[{index}]: {problem}')
        sk1_slots = [gva + vertex_offset + i * stride for i in range(vertex_count)]
        direct_entries.append((f'SK1[{index}]', src_ptr, gva, vertex_offset, vertex_count))
        direct_writes.update(sk1_slots)
        direct_write_counts.update(sk1_slots)
        direct_write_ends.append(_direct_write_back_end(gva, vertex_offset, vertex_count, stride))
        skn_write_ends.append(direct_write_ends[-1])

    for index in range(n2):
        sk2 = skn.sk2(sk2_ptr, index)
        if not state.in_bounds(sk2.offset, Sk2.SIZE, f'SK2[{index}] struct'):
            continue
        try:
            src_ptr = sk2.source_ptr
            wt_ptr = sk2.weight_ptr
            gva = sk2.vertex_array_ptr
            bone_indices.setdefault(sk2.bone_id_1, []).append(f'SK2[{index}]')
            bone_indices.setdefault(sk2.bone_id_2, []).append(f'SK2[{index}]')
            vertex_count = sk2.vertex_count
            vertex_offset = sk2.vertex_offset
        except struct.error as exc:
            state.fail(f'SK2[{index}] parse failed: {type(exc).__name__}: {exc}')
            continue
        src_size = vertex_offset + vertex_count * stride
        src_abs = skn_start + src_ptr
        wt_abs = skn_start + wt_ptr
        if state.in_bounds(src_abs, src_size, f'SK2[{index}] source array'):
            state.check_array_alignment(src_abs, 'skn_source', f'SK2[{index}] source array')
        if state.in_bounds(wt_abs, vertex_count * 2, f'SK2[{index}] weight array'):
            state.check_array_alignment(wt_abs, 'skn_weight', f'SK2[{index}] weight array')
        # NOTE: an SK2 weight pair does NOT always sum to 256 — a vertex with
        # an SKAcc supplement splits its 256-unit budget across the SK2 pair
        # AND the SKAcc weight(s) together. Verified against production data
        # (Luigi SK2[4]/[11]): many donor pairs legitimately sum to well
        # under 256 (e.g. 77, 115, 205) wherever an SKAcc entry supplies the
        # rest for that same vertex. No sum check is enforced here.
        problem = skn_direct_entry_problem('SK2', vertex_count, vertex_offset, stride)
        if problem:
            state.fail(f'SK2[{index}]: {problem}')
        sk2_slots = [gva + vertex_offset + i * stride for i in range(vertex_count)]
        direct_entries.append((f'SK2[{index}]', src_ptr, gva, vertex_offset, vertex_count))
        direct_writes.update(sk2_slots)
        direct_write_counts.update(sk2_slots)
        direct_write_ends.append(_direct_write_back_end(gva, vertex_offset, vertex_count, stride))
        skn_write_ends.append(direct_write_ends[-1])

    for index in range(na):
        acc = skn.acc(acc_ptr, index)
        if not state.in_bounds(acc.offset, SkAcc.SIZE, f'SKAcc[{index}] struct'):
            continue
        try:
            src_ptr = acc.source_ptr
            dst_ptr = acc.destination_index_ptr
            gda = acc.destination_array_ptr
            wt_ptr = acc.weight_ptr
            bone_indices.setdefault(acc.bone_id, []).append(f'SKAcc[{index}]')
            vertex_count = acc.vertex_count
        except struct.error as exc:
            state.fail(f'SKAcc[{index}] parse failed: {type(exc).__name__}: {exc}')
            continue

        src_abs = skn_start + src_ptr
        dst_abs = skn_start + dst_ptr
        wt_abs = skn_start + wt_ptr
        problem = skn_accumulation_entry_problem(vertex_count, stride)
        if problem:
            state.fail(f'SKAcc[{index}]: {problem}')
        if state.in_bounds(src_abs, vertex_count * stride, f'SKAcc[{index}] source array'):
            state.check_array_alignment(src_abs, 'skn_source', f'SKAcc[{index}] source array')
        if state.in_bounds(dst_abs, vertex_count * 2, f'SKAcc[{index}] destination-index array'):
            state.check_array_alignment(dst_abs, 'skn_destination_index', f'SKAcc[{index}] destination-index array')
            max_dest = 0
            if vertex_count:
                try:
                    destinations = [_u16(block, dst_abs + i * 2) for i in range(vertex_count)]
                    max_dest = max(destinations)
                    accumulation_writes.update(gda + destination * stride for destination in destinations)
                except struct.error as exc:
                    state.fail(f'SKAcc[{index}] destination-index parse failed: {type(exc).__name__}: {exc}')
            skn_write_ends.append(gda + (max_dest + 1) * stride)
        if state.in_bounds(wt_abs, vertex_count, f'SKAcc[{index}] weight array'):
            state.check_array_alignment(wt_abs, 'skn_weight', f'SKAcc[{index}] weight array')

    # Every SKN record names a bone of this block's ACT. The game reads the
    # bone's matrix by id; an id past the bone table reads whatever follows.
    bone_count = state.facts.get('act_bone_count')
    if bone_count is not None:
        for bone in sorted(bone for bone in bone_indices if bone >= bone_count):
            state.fail(
                f'SKN {", ".join(bone_indices[bone])} name(s) bone {bone}, but the ACT has only '
                f'{bone_count} bones (0-{bone_count - 1})'
            )
    state.facts['skn_bone_ids'] = sorted(bone_indices)

    duplicate_slots = sorted(slot for slot, count in direct_write_counts.items() if count > 1)
    if duplicate_slots:
        state.fail(
            f'SKN direct writes (SK1/SK2) claim {len(duplicate_slots)} position '
            f'slot(s) more than once: '
            + ', '.join(f'0x{slot:X}' for slot in duplicate_slots[:10])
            + (f' (+{len(duplicate_slots) - 10} more)' if len(duplicate_slots) > 10 else '')
        )

    # Destination layout rules, each verified with zero exceptions across all
    # 361 skinned exports (12,364 SK1/SK2 entries): gplVertexArr sits on a
    # cache-line boundary, gplVertexArr + vertexOffset lands on a vertex
    # boundary, and no cache line is touched by two SK1/SK2 entries. The
    # deformer zeroes whole cache lines per entry, so a shared line lets one
    # entry wipe another's output.
    line_owner: dict[int, str] = {}
    shared_lines: list[str] = []
    for label, _src_ptr, gva, vertex_offset, vertex_count in direct_entries:
        if gva % CACHE_LINE_SIZE:
            state.fail(f'{label} gplVertexArr 0x{gva:X} is not on a cache-line boundary')
        if (gva + vertex_offset) % stride:
            state.fail(
                f'{label} first write 0x{gva:X}+0x{vertex_offset:X} is not on a '
                f'{stride}-byte vertex boundary'
            )
        if vertex_offset >= stride:
            state.warn(
                f'{label} vertexOffset 0x{vertex_offset:X} skips a whole vertex; '
                'donor data never does this'
            )
        if not vertex_count:
            continue
        end = gva + vertex_offset + vertex_count * stride
        for line in range(gva // CACHE_LINE_SIZE, align_up(end) // CACHE_LINE_SIZE):
            if line in line_owner:
                shared_lines.append(f'0x{line * CACHE_LINE_SIZE:X} ({line_owner[line]}/{label})')
            line_owner[line] = label
    if shared_lines:
        state.fail(
            f'SKN direct writes (SK1/SK2) share {len(shared_lines)} cache line(s): '
            + ', '.join(shared_lines[:10])
            + (f' (+{len(shared_lines) - 10} more)' if len(shared_lines) > 10 else '')
        )
    # Source mirror rule (361/361 donors): SK1/SK2 source arrays mirror the
    # skinned position buffer at align32(end of struct arrays) + gplVertexArr.
    # In-game evidence that the runtime depends on it beyond the per-entry
    # pointers: Luigi facial-posed neck vertices stretched when it broke.
    struct_end = max(
        SknSection.HEADER_SIZE,
        sk1_ptr + n1 * Sk1.SIZE if sk1_ptr else 0,
        sk2_ptr + n2 * Sk2.SIZE if sk2_ptr else 0,
        acc_ptr + na * SkAcc.SIZE if acc_ptr else 0,
    )
    mirror_base = align_up(struct_end)
    off_mirror = [
        f'{label} (source 0x{src_ptr:X}, expected 0x{mirror_base + gva:X})'
        for label, src_ptr, gva, _vertex_offset, _vertex_count in direct_entries
        if src_ptr - gva != mirror_base
    ]
    if off_mirror:
        state.fail(
            f'SKN source arrays do not mirror the position buffer for {len(off_mirror)} '
            f'SK1/SK2 entr(y/ies): ' + ', '.join(off_mirror[:5])
            + (f' (+{len(off_mirror) - 5} more)' if len(off_mirror) > 5 else '')
        )

    if memclr_size:
        cleared_direct = sorted({
            line_owner[line]
            for line in range(memclr_ptr // CACHE_LINE_SIZE,
                              align_up(memclr_ptr + memclr_size) // CACHE_LINE_SIZE)
            if line in line_owner
        })
        if cleared_direct:
            state.fail(
                f'SKN memClr range 0x{memclr_ptr:X}/0x{memclr_size:X} touches cache lines '
                f"of direct writes: {', '.join(cleared_direct[:10])}"
            )

    # NOTE: a real donor model can legitimately leave some submesh-0 vertices
    # with NO direct (or even accumulation) write at all — verified against
    # production data (Luigi: 130 of 2808 submesh-0 vertices have zero
    # SK1/SK2/SKAcc coverage, another 40 are SKAcc-only). "Every vertex has a
    # direct write" is not a real invariant of this format, so no full-
    # coverage check is enforced here.

    expected_memclr = compute_mem_clear_range(direct_writes, accumulation_writes, stride)
    if (memclr_ptr, memclr_size) == expected_memclr:
        pass
    elif expected_memclr[1] and memclr_ptr == expected_memclr[0] and memclr_size > expected_memclr[1]:
        # A wider clear from the same start is safe as long as it spares the direct writes (checked above):
        # vanilla Birdo's High model (chunk 35 file 0) clears 0x80 bytes where the accumulation writes need
        # 0x60 (2026-10-15).
        state.warn(
            f'SKN memClr range 0x{memclr_ptr:X}/0x{memclr_size:X} is wider than the accumulation writes need '
            f'(0x{expected_memclr[0]:X}/0x{expected_memclr[1]:X})'
        )
    else:
        state.fail(
            f'SKN memClr range is 0x{memclr_ptr:X}/0x{memclr_size:X}, '
            f'expected position-data-relative 0x{expected_memclr[0]:X}/0x{expected_memclr[1]:X}'
        )

    if skn_end <= skn_start:
        state.fail('SKN section end is not greater than start')


def _validate_scratch_window(
    state: _ValidationState,
    skinned_positions: list[int],
    skn_write_ends: list[int],
    non_position_ranges: list[tuple[str, int, int]],
    direct_write_ends: list[int] | None = None,
    structure_ranges: list[tuple[str, int, int]] | None = None,
) -> None:
    if not skinned_positions or not skn_write_ends:
        return
    window_start = min(skinned_positions)
    window_end = window_start + max(skn_write_ends)
    for label, start, end in non_position_ranges:
        if end > window_start and start < window_end:
            state.fail(
                f'scratch window overlaps {label}: '
                f'array=0x{start:X}..0x{end:X}, '
                f'window=0x{window_start:X}..0x{window_end:X}'
            )
    # GPL structures (layouts, array headers, display-state tables) are only
    # checked against the SK1/SK2 line write-back, which the game really
    # writes every frame. The memClr range is not: vanilla chunk 2 file 0
    # clears 0x14 bytes past its position array into sub0's color header.
    if not direct_write_ends or not structure_ranges:
        return
    direct_end = window_start + max(direct_write_ends)
    for label, start, end in structure_ranges:
        if end > window_start and start < direct_end:
            state.fail(
                f'SK1/SK2 write-back overwrites {label}: '
                f'structure=0x{start:X}..0x{end:X}, '
                f'write-back=0x{window_start:X}..0x{direct_end:X}'
            )


def validate_model_block(block: bytes) -> dict:
    """Validate one assembled model block and return a structured report."""
    state = _ValidationState(block)
    pointers = _validate_header(state)
    if not pointers:
        return {
            'valid': False,
            'errors': state.errors,
            'warnings': state.warnings,
            'facts': state.facts,
        }

    skinned_positions: list[int] = []
    primitive_offsets: list[int] = []
    non_position_ranges: list[tuple[str, int, int]] = []
    structure_ranges: list[tuple[str, int, int]] = []
    skn_write_ends: list[int] = []
    direct_write_ends: list[int] = []
    skn_stride: list[int] = []

    try:
        _validate_gpl(state, skinned_positions, primitive_offsets, non_position_ranges, structure_ranges)
        _validate_tex(state)
        _validate_act_geo_ids(state, state.facts.get('gpl_submesh_layout', []))
        _validate_skn(state, skn_write_ends, direct_write_ends, skn_stride)
        _validate_trailing_sections(state, state.facts.get('gpl_submesh_layout', []))
        _validate_scratch_window(
            state, skinned_positions, skn_write_ends, non_position_ranges,
            direct_write_ends, structure_ranges,
        )
    except Exception as exc:  # pragma: no cover - defensive trap for binary edge cases
        state.fail(f'unhandled validator exception: {type(exc).__name__}: {exc}')

    state.facts['skinned_position_offsets'] = skinned_positions
    state.facts['primitive_offsets'] = primitive_offsets
    state.facts['scratch_write_ends'] = skn_write_ends
    state.facts['skn_stride'] = skn_stride[0] if skn_stride else None

    return {
        'valid': not state.errors,
        'errors': state.errors,
        'warnings': state.warnings,
        'facts': state.facts,
    }
