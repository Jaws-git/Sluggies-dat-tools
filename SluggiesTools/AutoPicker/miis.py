"""The Wii's Mii database (``RFL_DB.dat``), read for the team picker.

Dolphin keeps it in its user folder under ``Wii/shared2/menu/FaceLib/``. Layout: magic ``RNOD``, then 100 records
of 74 bytes. A record: +0 u16 (bit 14 female, bits 1-4 favourite colour 0..11), +2 name (10 UTF-16BE characters),
+0x18 Mii id (4 bytes) and +0x1C console id (4 bytes); a slot whose Mii id is zero is empty.

In the game a Mii is one of 24 character type ids ``0x4D + colour + 12 * female``; the person behind it is the
database record (see the plan's Mii section for how the game refers to one).
"""

from __future__ import annotations

import dataclasses
import os

MAGIC = b'RNOD'
FIRST, SIZE, SLOTS = 4, 74, 100
COLOURS = ('Red', 'Orange', 'Yellow', 'Light Green', 'Green', 'Blue',
           'Light Blue', 'Pink', 'Purple', 'Brown', 'White', 'Black')
TYPE_FIRST = 0x4D


@dataclasses.dataclass(frozen=True)
class Mii:
    slot: int               # index in the database, 0..99
    name: str
    mii_id: bytes           # 8 bytes: Mii id + console id
    female: bool
    colour: int             # 0..11

    @property
    def type_id(self) -> int:
        """The game's character id for this Mii's shirt colour and gender."""
        return TYPE_FIRST + self.colour + (12 if self.female else 0)


def database_path(user_dir: str) -> str:
    return os.path.join(user_dir, 'Wii', 'shared2', 'menu', 'FaceLib', 'RFL_DB.dat')


def parse(raw: bytes) -> list[Mii]:
    """The filled slots of a database, in slot order. Raises ValueError when it is not a Mii database."""
    if raw[:4] != MAGIC or len(raw) < FIRST + SIZE * SLOTS:
        raise ValueError('not a Mii database (RFL_DB.dat)')
    out = []
    for slot in range(SLOTS):
        rec = raw[FIRST + SIZE * slot:FIRST + SIZE * (slot + 1)]
        if rec[0x18:0x1C] == bytes(4):
            continue
        head = int.from_bytes(rec[:2], 'big')
        name = rec[2:22].decode('utf-16-be', 'replace').split('\0', 1)[0]
        out.append(Mii(slot, name, rec[0x18:0x20], bool(head >> 14 & 1), min(head >> 1 & 15, 11)))
    return out


def read(user_dir: str) -> list[Mii]:
    """The Miis of the Dolphin user folder; an empty list when it has no database."""
    try:
        with open(database_path(user_dir), 'rb') as f:
            return parse(f.read())
    except (OSError, ValueError):
        return []


def find(database: list, name: str = '', mii_id: str = ''):
    """The Mii of ``database`` a team file means: the one with that Mii id (hex), else the only one with that
    name (case ignored). None when there is none, or when the name alone fits several."""
    if mii_id:
        for mii in database:
            if mii.mii_id.hex() == mii_id.lower():
                return mii
    named = [mii for mii in database if name and mii.name.casefold() == name.strip().casefold()]
    return named[0] if len(named) == 1 else None


def labels(database: list) -> list:
    """One label per Mii for a list to choose from, in database order: the name, with its place in the database
    when the name is not unique."""
    names = [mii.name.casefold() for mii in database]
    return [mii.name if names.count(mii.name.casefold()) == 1 else f'{mii.name} (#{mii.slot + 1})'
            for mii in database]
