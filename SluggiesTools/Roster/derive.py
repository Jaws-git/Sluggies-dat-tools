"""Read -> rebuild (GUI character grid): the roster config that rebuilds the game files as they are.

Every GUI change to the roster (patch a slot, rename, clear, load a pack) is
read -> rebuild: read the roster from the output files, turn it into a
**derived config**, apply the one change, then reset and rebuild with the
roster steps (``start.py --roster --state FILE``). The game files stay the
only truth; nothing is remembered between runs.

``derive(image, dat)`` gives that config, plus the portraits it names:

* ``ids``, ``wheels``, ``grid`` and ``wheel_order`` as the steps read them.
  Facts the binary holds come from the binary (grid shape and cells, spare
  rows, names, portraits); facts only hook code holds come from the roster
  manifest (``manifest.py``: new IDs, square members, wheel order). A
  top-level key is present exactly when the original config had it, as
  "ids" and "wheels" change the build even when empty.
* ``stats`` on every new ID with a configured stats source, and ``voice``
  on every new square with a configured voice (manifest), the square then
  written as ``{"members": [...], "voice": ...}``; stock IDs with another
  stats source become ``stock_stats`` entries, stock squares with another
  voice ``stock_voices`` entries, characters with a voice of their own
  ``character_voices`` entries (manifest).
* ``model`` on every new ID with an own model directory: its source
  (manifest) and the directory's current DAT routes, so its copies (and any
  model patched into them) are kept byte for byte.
* ``name`` on the entries of the IDs the original config named (manifest),
  each with the text its name table holds now; a named stock character
  becomes a ``stock_names`` entry.
* ``icon`` on every entry that has own art, in the bank's resource-row order
  (the order the icons step packs them in), with the ``like`` its records
  were copied from. The portraits are the bank's own cells: the 48x51 PNG
  decoded from the page plus the cell's CMPR blocks (``<name>.cmpr`` beside
  it). The icons step keeps those blocks for a PNG that still matches them,
  so an unchanged portrait keeps its bytes (wimgt's decode -> encode drifts);
  a replaced PNG is encoded afresh. A spare row with own art but no
  ``wheels`` entry (not on a wheel) becomes a ``spare_icons`` entry, so a
  rebuild keeps its portraits. A stock character whose own keys point
  at packed cells becomes a ``stock_icons`` entry (no ``like``: its records
  keep their own data). An entry whose normal_a key points at an alternate
  side cell (the rows after the side and front ones) gets ``side_alt`` too.
* ``clips`` on ``character_voices`` entries and ``species_clips`` entries
  (manifest): the custom voice clips, read back from the output sound archive
  (``sound``) as the encoded RWAVs the game plays, named by content
  (``clip_files.file_name``) in ``clips/`` beside the config. Without the
  archive they are dropped with a warning.

Rebuilding from an unchanged derived config gives byte-identical ``main.dol``
and ``dt_na.dat`` (``tests/test_roster_derive.py``). ``write(derived,
folder)`` stores it as ``roster.json`` plus ``icons/`` and ``clips/``; the
runner's ``--state`` reads that folder.
"""

import json
import os
import struct
from dataclasses import dataclass, field

from PIL import Image

try:
    from ..Dol import dolfile, inventory, relocate
    from ..Icons import gx_decode
    from ..Sound import brsar, brsar_write, sound_packs
    from . import (char_voices, clip_files, dat_hammerspace, icon_art, icons, ids, manifest, model_dirs, names, state,
                   state_icons, voices)
except ImportError:
    from Dol import dolfile, inventory, relocate
    from Icons import gx_decode
    from Sound import brsar, brsar_write, sound_packs
    import char_voices
    import clip_files
    import dat_hammerspace
    import icon_art
    import icons
    import manifest
    import model_dirs
    import names
    import ids
    import state
    import state_icons
    import voices

CONFIG_FILE = 'roster.json'
ICON_DIR = 'icons'                 # beside CONFIG_FILE; the runner's --state reads portraits from here
CLIP_DIR = clip_files.CLIP_DIR     # beside CONFIG_FILE; the custom voice clips (encoded RWAVs)
VIEWS = ('side', 'front')
ALT_VIEW = icons.ALT_VIEW          # the alternate side view: an optional third cell, on the side page
PAGES = {'side': icons.SIDE_PAGE, 'front': icons.FRONT_PAGE, ALT_VIEW: icons.SIDE_PAGE}


class DeriveError(ValueError):
    pass


@dataclass
class Derived:
    config: dict
    portraits: dict = field(default_factory=dict)      # {file name: (48x51 RGBA image, cell blocks or None)}
    warnings: list = field(default_factory=list)
    clips: dict = field(default_factory=dict)          # {file name: RWAV bytes} the config's custom voice clips
    lost_clips: list = field(default_factory=list)     # where each custom clip that could not be read back was


def _hex(cid: int) -> str:
    return f'0x{cid:02X}'


# --------------------------------------------------------------------------
# Config keys and entries
# --------------------------------------------------------------------------

def tables_moved(image: dolfile.DolImage) -> bool:
    """Whether the ids step ran (it moves the per-ID tables even with no new IDs)."""
    table = inventory.table('selector')
    return relocate.pair_address(image, *table.all_pairs[0]) != table.address


def config_keys(image: dolfile.DolImage, mf: dict) -> list[str]:
    """The original config's top-level keys (``manifest.CONFIG_KEYS``): stored by newer runs, else inferred."""
    if mf.get('config_keys') is not None:
        return list(mf['config_keys'])
    keys = []
    if tables_moved(image):
        keys.append('ids')
    if mf.get('spares'):
        keys.append('wheels')
    if mf.get('grid') is not None:
        keys.append('grid')
    if mf.get('wheel_order'):
        keys.append('wheel_order')
    return keys


def spare_wheels(image: dolfile.DolImage, mf: dict) -> list[tuple[int, int | None, int | None]]:
    """``[(spare id, wheel, swatch)]`` as configured (manifest), or read back from the selector rows."""
    if 'spare_wheels' in mf:
        return [tuple(entry) for entry in mf['spare_wheels']]
    rows = state.selector_rows(image)
    return [(cid, rows[cid][1], rows[cid][7]) for cid in mf.get('spares') or []]


def grid_config(st: dict) -> dict:
    """``grid`` from the read state: its shape, every cell in reading order (``order``) and the new squares."""
    new = sorted((sq for sq in st['squares'] if sq['kind'] == 'new'), key=lambda sq: sq['head_index'])
    order = [None if i is None else _hex(st['squares'][i]['head']) for i in st['cells']]
    while order and order[-1] is None:
        order.pop()
    def square(sq):
        members = [_hex(c) for c in sq['members']]
        if sq.get('voice_set') is None:
            return members
        return {'members': members, 'voice': _hex(sq['voice_set'])}
    return {'shape': list(st['shape']), 'squares': [square(sq) for sq in new], 'order': order}


def _ordered_ids(entries: dict[int, dict], rank: dict[int, int], wheel_of: dict[int, int | None]) -> list[dict]:
    """The ids entries in icon order (then by ID), each new-ID wheel host before its members (``parse_ids``)."""
    out, done = [], set()

    def emit(cid, path=()):
        if cid in done:
            return
        if cid in path:
            raise DeriveError(f'new ID {_hex(cid)}: its wheel hosts form a loop')
        host = wheel_of[cid]
        if host is not None and host in entries:
            emit(host, path + (cid,))
        done.add(cid)
        out.append(entries[cid])
    for cid in sorted(entries, key=lambda c: (rank.get(c, len(rank)), c)):
        emit(cid)
    return out


def model_routes(image: dolfile.DolImage, directory: int) -> list:
    """A directory's DAT routes as ``ids[].model.routes``: ``[offset, length]`` per file, or one per language
    when they differ."""
    records = model_dirs.directory_records(image, directory)
    if not records:
        raise DeriveError(f'own model directory {directory} has no records')
    out = []
    for words in records:
        slots = [list(dat_hammerspace.slot(words, lang)[:2]) for lang in dat_hammerspace.LANGS]
        out.append(slots[0] if slots.count(slots[0]) == 3 else slots)
    return out


# --------------------------------------------------------------------------
# Portraits
# --------------------------------------------------------------------------

def _records(bank: bytes, field_: int) -> dict[int, bytes]:
    desc = struct.unpack_from('>I', bank, 4)[0] + icons.CONTAINER_HEAD
    return {icons._key(r): bytes(r) for r in icons._table(bank, icons._pointer(bank, desc, field_))}


def _same_donor(record: bytes, donor: bytes) -> bool:
    """Whether ``record`` is a copy of ``donor`` as ``extend_table`` makes it (key, kind, row, the
    following-record flag and the side record's mirror bit replaced)."""
    flags = lambda r: int.from_bytes(r[0:2], 'big') & ~icons.FOLLOWING_RECORD_FLAG
    body = lambda r: bytes(r[8:icons.SIDE_FLAG_OFFSET]) + bytes([r[icons.SIDE_FLAG_OFFSET] & ~icons.SIDE_MIRROR_BIT
                                                               & 0xFF]) + bytes(r[icons.SIDE_FLAG_OFFSET + 1:])
    return body(record) == body(donor) and flags(record) == flags(donor)


def _like(cid: int, default: int, records: dict[int, dict[int, bytes]], stock: dict[int, dict[int, bytes]],
          has_alt: bool = False) -> int | None:
    """The ``like`` whose stock records ``cid``'s records copy (``default`` first), or None. ``has_alt``: the entry
    has a normal_a key of its own (an alternate side view), which a spare row otherwise has not."""
    fields = [icons.SIDE_FIELD, icons.FRONT_FIELD] + ([icons.NORMAL_A_FIELD] if cid >= ids.FIRST_NEW or has_alt
                                                       else [])
    for like in [default] + [c for c in range(ids.PLAYER_END) if c != default]:
        ok = True
        for f in fields:
            table = stock[f]
            below = [k for k in table if k <= like]
            if cid not in records[f] or not below:
                ok = False
                break
            donor = table.get(like) or table[max(below)]
            if not _same_donor(records[f][cid], donor):
                ok = False
                break
        if ok:
            return like
    return None


def own_portraits(image: dolfile.DolImage, dat) -> tuple[list[dict], dict, dict]:
    """The icon entries the bank holds, in its resource-row order (``{'id', 'side': (name, image, blocks),
    'front': ...}``), plus the bank's and the stock bank's source records per table (for ``_like``). A stock bank
    gives no entries."""
    bank = state_icons.read_bank(image, dat)
    total = len(bank.rows) - icons.STOCK_ROWS
    if total <= 0:
        return [], {}, {}
    # one front key per entry points past the stock rows: n entries, then 2n rows + one per alternate side view
    n = sum(1 for _key, row in bank.tables['front'] if row >= icons.STOCK_ROWS)
    if n <= 0 or total < 2 * n:
        raise DeriveError(f'the icon bank has {len(bank.rows)} resource rows: not a bank the icons step packed')
    by_row = {view: {row: key for key, row in bank.tables[view]} for view in (*VIEWS, ALT_VIEW)}
    stock_data = dat.read(icons.STOCK_BANK_OFFSET, icons.STOCK_BANK_LENGTH)
    records = {f: _records(bank.data, f) for f in icons.TABLE_FIELDS}
    stock = {f: _records(stock_data, f) for f in icons.TABLE_FIELDS}
    pages = {}

    def cell_of(cid, view, row):
        """``(name, art, blocks)`` of the cell ``row`` names; the name is the page's prefix plus the cell position,
        so a cell two rows share (an alternate view that equals another entry's side cell) keeps one name."""
        page_id, (x, y, w, h) = bank.row_rect(row)
        if page_id != PAGES[view] or (w, h) != (icon_art.ICON_WIDTH, icon_art.ICON_HEIGHT) or x % 4 or y % 4:
            raise DeriveError(f'{_hex(cid)} {view}: resource row {row} is not a packed portrait cell')
        prefix = 'side' if page_id == icons.SIDE_PAGE else 'front'
        if page_id not in pages:
            pages[page_id] = bank.page(page_id)
        page = pages[page_id]
        if page['format'] != gx_decode.CMPR:
            raise DeriveError(f'page 0x{page_id:02X} is not CMPR')
        blocks = icon_art.cell_blocks(page['image'], page['width'], x, y, icons.CELL)
        cell = gx_decode.decode(gx_decode.CMPR, icon_art.cell_payload(blocks, icons.CELL), icons.CELL, icons.CELL)
        art = Image.fromarray(cell[:icon_art.ICON_HEIGHT, :icon_art.ICON_WIDTH], 'RGBA')
        return f'{prefix}_{x}_{y}.png', art, blocks

    out = []
    for i in range(n):
        rows = {'side': icons.STOCK_ROWS + i, 'front': icons.STOCK_ROWS + n + i}
        cids = {view: by_row[view].get(rows[view]) for view in VIEWS}
        if cids['side'] is None or cids['side'] != cids['front']:
            raise DeriveError(f'icon bank rows {rows["side"]}/{rows["front"]}: no key owns both '
                              f'(side {cids["side"]}, front {cids["front"]})')
        cid = cids['side']
        entry = {'id': cid}
        for view in VIEWS:
            entry[view] = cell_of(cid, view, rows[view])
        out.append(entry)
    by_id = {e['id']: e for e in out}
    for row in range(icons.STOCK_ROWS + 2 * n, len(bank.rows)):
        cid = by_row[ALT_VIEW].get(row)
        if cid is None or cid not in by_id:
            raise DeriveError(f'icon bank row {row}: no normal_a key of a packed entry points at this alternate '
                              f'side cell')
        by_id[cid][ALT_VIEW] = cell_of(cid, ALT_VIEW, row)
    return out, records, stock


# --------------------------------------------------------------------------
# Derive
# --------------------------------------------------------------------------

def _clip_reader(sound, out: Derived):
    """``read(INFO ID, where) -> clip file name or None`` from the output archive (``sound``: ``Brsar`` or bytes),
    storing the RWAV in ``out.clips``."""
    archive = brsar.Brsar(sound) if isinstance(sound, (bytes, bytearray)) else sound
    sounds = archive.sounds() if archive is not None else None

    def read(sid, where):
        if sounds is None:
            out.warnings.append(f'{where}: custom clip (sound {sid}) dropped: the output sound archive is missing')
            out.lost_clips.append(where)
            return None
        if not 0 <= sid < len(sounds) or sounds[sid].type != brsar.WAVE:
            out.warnings.append(f'{where}: custom clip dropped: sound {sid} is not a wave sound of the output archive')
            out.lost_clips.append(where)
            return None
        try:
            rwav = brsar_write.sound_rwav(archive, sounds[sid])
        except Exception as exc:                  # BrsarError / WriteError of either import path, struct errors
            out.warnings.append(f'{where}: custom clip dropped: {exc}')
            out.lost_clips.append(where)
            return None
        name = clip_files.file_name(rwav)
        out.clips.setdefault(name, rwav)
        return name
    return read


def _clip_entries(read, clips: dict, where: str) -> dict:
    """``{moment: file}`` of a manifest's ``{slot: INFO ID}`` (dropped clips left out)."""
    out = {}
    for slot, sid in sorted(clips.items()):
        moment = sound_packs.MOMENT_KEYS[slot]
        name = read(sid, f'{where}.{moment}')
        if name is not None:
            out[moment] = name
    return out


def derive(image: dolfile.DolImage, dat, sound=None) -> Derived:
    """The derived config of the output files (module docstring). ``sound``: the output sound archive (``Brsar``
    or bytes), needed for custom voice clips."""
    if dat is None:
        raise DeriveError('dt_na.dat is missing: the roster cannot be read back without it')
    mf = state._manifest(image)
    st = state.read_state(image, dat, blocks=False)      # the grid fields only
    out = Derived({'version': 1, 'comment': 'Derived from the game files (GUI character grid, read -> rebuild).'})
    out.warnings += st['warnings']
    if mf is None:
        # No roster sections: a stock output, or a run without DOL code (stock portraits); only DAT facts remain
        mf = {'config_keys': []}
    keys = config_keys(image, mf)
    config = out.config

    new_ids = {c[0]: c for c in mf.get('ids') or []}
    id_entries: dict[int, dict] = {}
    for cid, template, wheel, swatch in new_ids.values():
        entry = {'id': _hex(cid), 'template': _hex(template), 'wheel': None if wheel is None else _hex(wheel)}
        if swatch is not None:
            entry['swatch'] = swatch
        id_entries[cid] = entry
    stock_stats = []
    for cid, source in mf.get('stats') or []:
        if cid in id_entries:
            id_entries[cid]['stats'] = _hex(source)
        elif cid < ids.PLAYER_END:
            stock_stats.append({'id': _hex(cid), 'stats': _hex(source)})
    for cid, directory, source in mf.get('model_dirs') or []:
        if cid not in id_entries:
            out.warnings.append(f'{_hex(cid)} has an own model directory but no ids entry: directory dropped')
            continue
        id_entries[cid]['model'] = {'from': _hex(source), 'routes': model_routes(image, directory)}
    spare_entries: dict[int, dict] = {}
    for cid, wheel, swatch in spare_wheels(image, mf):
        entry = {'id': _hex(cid)}
        if wheel is not None:
            entry['wheel'] = _hex(wheel)
        if swatch is not None:
            entry['swatch'] = swatch
        spare_entries[cid] = entry

    # names: the IDs the config named, with the text the name tables hold now
    text = state.read_names(image, dat) or {}
    stock_names: dict[int, dict] = {}
    named = mf.get('names')
    if named is None:                          # no manifest: renamed stock characters by their plate rows
        named = {str(cid): text[cid] for cid in state.renamed_ids(image, dat) if cid in text}
    for key, value in named.items():
        cid = int(key)
        entry = id_entries.get(cid) or spare_entries.get(cid)
        if entry is None and cid < names.RENAMEABLE_END and cid not in icons.SPARE_DONORS:
            stock_names[cid] = {'id': _hex(cid), 'name': dict(text.get(cid) or value)}   # a renamed stock character
            continue
        if entry is None:
            out.warnings.append(f'{_hex(cid)} is named but has no ids/wheels entry: name dropped')
            continue
        entry['name'] = dict(text.get(cid) or value)

    # portraits, in the bank's order
    rank = {}
    stock_entries: dict[int, dict] = {}
    spare_icon_entries: dict[int, dict] = {}
    portraits, records, stock = own_portraits(image, dat)
    for i, p in enumerate(portraits):
        cid = p['id']
        views = [*VIEWS] + ([ALT_VIEW] if ALT_VIEW in p else [])
        icon = {view: p[view][0] for view in views}
        if cid < icons.STOCK_ICON_END:                 # a stock character's replaced portraits
            stock_entries[cid] = {'id': _hex(cid), 'icon': dict(icon, fit='strict')}
            for view in views:
                name, art, blocks = p[view]
                out.portraits.setdefault(name, (art, blocks))
            rank[cid] = i
            continue
        entry = id_entries.get(cid) or spare_entries.get(cid)
        if entry is None and cid in icons.SPARE_DONORS:     # a spare row off the wheels (e.g. a Gecko code shows it)
            entry = spare_icon_entries[cid] = {'id': _hex(cid)}
        if entry is None:
            out.warnings.append(f'{_hex(cid)} has own portraits but no ids/wheels entry: portraits dropped')
            continue
        default = new_ids[cid][1] if cid in new_ids else icons.SPARE_DONORS[cid]
        like = _like(cid, default, records, stock, ALT_VIEW in p)
        if like is None:
            out.warnings.append(f'{_hex(cid)}: its icon records copy no stock record; '
                                f'using 0x{default:02X} (record flags may change)')
            like = default
        entry['icon'] = dict(icon, like=_hex(like), fit='strict')
        for view in views:
            name, art, blocks = p[view]
            out.portraits.setdefault(name, (art, blocks))
        rank[cid] = i

    if 'ids' in keys:
        wheel_of = {cid: new_ids[cid][2] for cid in id_entries}
        config['ids'] = _ordered_ids(id_entries, rank, wheel_of)
    elif id_entries:
        out.warnings.append('the manifest lists new IDs, but the per-ID tables are not moved: new IDs dropped')
    if 'wheels' in keys:
        config['wheels'] = [spare_entries[c] for c in sorted(spare_entries, key=lambda c: (rank.get(c, len(rank)), c))]
    if 'grid' in keys:
        if st['kind'] == 'expanded' and st['luigi_own_square']:
            config['grid'] = grid_config(st)
        else:
            out.warnings.append('the manifest has a grid, but the DOL\'s grid is stock: grid dropped')
    if 'wheel_order' in keys:
        config['wheel_order'] = [[_hex(c) for c in order] for _species, order in mf.get('wheel_order') or []]
    if spare_icon_entries:
        config[icons.SPARE_KEY] = [spare_icon_entries[c] for c in sorted(spare_icon_entries, key=lambda c: rank[c])]
    if stock_entries:
        config[icons.STOCK_KEY] = [stock_entries[c] for c in sorted(stock_entries, key=lambda c: rank[c])]
    if stock_names:
        config[names.STOCK_KEY] = [stock_names[c] for c in sorted(stock_names)]
    if stock_stats:
        config[ids.STOCK_STATS_KEY] = stock_stats
    heads = state.head_list(image, voices.SPECIES) if mf.get('stock_voices') or mf.get('species_clips') else None
    if mf.get('stock_voices'):
        config[voices.STOCK_KEY] = [{'id': _hex(heads[s]), 'voice': _hex(heads[v])} for s, v in mf['stock_voices']]
    read = _clip_reader(sound, out)
    species_clips = manifest.species_clips(mf)
    if species_clips:
        entries = []
        for s in sorted({s for s, _k in species_clips}):
            clips = _clip_entries(read, {k: i for (sp, k), i in species_clips.items() if sp == s},
                                  f'{clip_files.SPECIES_KEY} {_hex(heads[s])}')
            if clips:
                entries.append({'id': _hex(heads[s]), 'clips': clips})
        if entries:
            config[clip_files.SPECIES_KEY] = entries
    character_voices = manifest.character_voices(mf)
    if character_voices:
        entries = []
        for c, value in sorted(character_voices.items()):
            entry = {'id': _hex(c)}
            if value['voice'] is not None:
                entry['voice'] = _hex(value['voice'])
            clips = _clip_entries(read, value['clips'], f'{char_voices.KEY} {_hex(c)}') if value['clips'] else {}
            if clips:
                entry['clips'] = clips
                if value.get('pack'):
                    entry['pack'] = value['pack']
            if 'voice' in entry or 'clips' in entry:
                entries.append(entry)
            else:
                out.warnings.append(f'{_hex(c)}: its character voice had only custom clips, which were dropped')
        if entries:
            config[char_voices.KEY] = entries
    return out


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

def write(derived: Derived, folder: str) -> str:
    """``roster.json``, ``icons/`` (each portrait's PNG and kept CMPR blocks, when it has any) and ``clips/`` (the
    custom voice clips) in ``folder``; returns the JSON's path. Files from an earlier derive are removed."""
    icon_dir = os.path.join(folder, ICON_DIR)
    os.makedirs(icon_dir, exist_ok=True)
    for name in os.listdir(icon_dir):
        if name.endswith(('.png', icons.KEPT_BLOCKS_EXT)):
            os.remove(os.path.join(icon_dir, name))
    for name, (art, blocks) in derived.portraits.items():
        path = os.path.join(icon_dir, name)
        art.save(path, 'PNG')
        if blocks is not None:
            with open(icons.kept_blocks_path(path), 'wb') as f:
                f.write(blocks)
    clip_dir = os.path.join(folder, CLIP_DIR)
    os.makedirs(clip_dir, exist_ok=True)
    for name in os.listdir(clip_dir):
        if name.endswith(clip_files.clips.RWAV_EXTENSION):    # Sound/clips, through clip_files
            os.remove(os.path.join(clip_dir, name))
    for name, data in derived.clips.items():
        with open(os.path.join(clip_dir, name), 'wb') as f:
            f.write(data)
    path = os.path.join(folder, CONFIG_FILE)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(derived.config, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def icon_dir_of(config_path: str) -> str:
    """The portrait folder of a derived config written by ``write``."""
    return os.path.join(os.path.dirname(os.path.abspath(config_path)), ICON_DIR)


def clip_dir_of(config_path: str) -> str:
    """The clip folder of a derived config written by ``write``."""
    return os.path.join(os.path.dirname(os.path.abspath(config_path)), CLIP_DIR)
