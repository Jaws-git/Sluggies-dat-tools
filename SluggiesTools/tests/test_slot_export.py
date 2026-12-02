"""Export as .sluggie (``Roster/slot_export.py``) and the embedded donor it relies on (``HammerspaceMain``).

No production data: the block is ``synthetic_donor``'s, read back with the export reader and rebuilt by the
Hammerspace builder from the ``.sluggie`` alone (the ``1_Input`` DAT the builder would read holds zeros there).
"""

import io
import json
import os
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

TOOLS_DIR = pathlib.Path(__file__).resolve().parents[1]
for _path in (TOOLS_DIR, TOOLS_DIR / 'Hammerspace', TOOLS_DIR / 'Roster', pathlib.Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import synthetic_donor  # noqa: E402
import HammerspaceHelper as hh  # noqa: E402
import DolRecords  # noqa: E402
import HammerspaceMain as main  # noqa: E402
import gui_grid  # noqa: E402
from binfmt import encode_field  # noqa: E402
from Roster import slot_export  # noqa: E402

BLOCK_BASE = synthetic_donor.MODEL_OFFSET


def donor_block():
    """``(sluggie, block)`` of the synthetic donor."""
    data, dat, length = synthetic_donor.build_donor()
    return data, dat[BLOCK_BASE:BLOCK_BASE + length]


class NameTests(unittest.TestCase):
    def test_folder_and_sluggie_names(self):
        self.assertEqual(slot_export.folder_name('Fire Mario', 1), 'Custom Fire Mario 01')
        self.assertEqual(slot_export.tag('Fire Mario', 12), 'FireMario12')
        self.assertEqual(slot_export.tag('?!', 1), 'Slot01')
        self.assertEqual(slot_export.sluggie_name('78277664_mario.gpl', 'FireMario01'),
                         '78277664_mario_FireMario01.gpl.sluggie')
        self.assertEqual(slot_export.sluggie_name('78711424_L_mario.gpl', 'Mario02'),
                         '78711424_L_mario_Mario02.gpl.sluggie')
        self.assertEqual(slot_export.sluggie_name('78798592_glove_L.tpl', 'Mario01'),
                         '78798592_glove_L_Mario01.tpl.sluggie')
        self.assertEqual(slot_export.glb_name('78711424_L_mario.gpl', 'Mario02'),
                         '78711424_L_mario_Mario02.gpl.glb')

    def test_safe_name(self):
        self.assertEqual(slot_export.safe_name('Mr. L: "Green"/?'), 'Mr. L Green')
        self.assertEqual(slot_export.safe_name('  Bowser   Jr.  '), 'Bowser Jr')
        self.assertEqual(slot_export.safe_name(None), '')

    def test_character_name_as_the_grid_shows_it(self):
        name = slot_export.character_name
        self.assertEqual(name({'id': 0, 'name': {'en': 'Mario'}, 'default_name': None}), 'Mario')
        # a spare row whose table text is the stock "#N/A"
        self.assertEqual(name({'id': 0x47, 'name': {'en': '#N/A'}, 'default_name': 'Black Yoshi'}), 'Black Yoshi')
        self.assertEqual(name({'id': 0x66, 'name': {'en': '-'}, 'default_name': None}), 'Slot 0x66')
        self.assertEqual(name({'id': 0x66, 'name': None, 'default_name': None}), 'Slot 0x66')

    def test_pick_number(self):
        models = ['78277664_mario.gpl', '78711424_L_mario.gpl']
        free = lambda _folder: False
        self.assertEqual(slot_export.pick_number('Mario', models, set(), free), 1)
        taken_folders = {'Custom Mario 01', 'Custom Mario 02'}
        self.assertEqual(slot_export.pick_number('Mario', models, set(), taken_folders.__contains__), 3)
        # a file name already in 2_Output_Assets (another folder of the same name moved away), any case
        self.assertEqual(slot_export.pick_number('Mario', models, {'78711424_l_mario_mario01.gpl.sluggie'}, free), 2)


class WorkFolderTests(unittest.TestCase):
    def test_only_stale_work_folders_are_swept(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('.slot_export_111', '.slot_export_222', '.slot_export_notes', 'Mario'):
                os.makedirs(os.path.join(tmp, name))
            old = os.path.getmtime(os.path.join(tmp, '.slot_export_111')) - 2 * slot_export.STALE_WORK_SECONDS
            for name in ('.slot_export_111', '.slot_export_notes', 'Mario'):
                os.utime(os.path.join(tmp, name), (old, old))
            slot_export.sweep_work_folders(tmp, slot_export.WORK_PREFIX)
            self.assertEqual(sorted(os.listdir(tmp)), ['.slot_export_222', '.slot_export_notes', 'Mario'])
            slot_export.sweep_work_folders(os.path.join(tmp, 'missing'), slot_export.WORK_PREFIX)   # no folder: fine


class EmbeddedDonorTests(unittest.TestCase):
    """``DonorEntry``: the builder reads the donor from the .sluggie, never from the DAT or the DOL route."""

    def setUp(self):
        self.data, self.block = donor_block()
        self.data['SluggiesModel']['DonorEntry'] = {'Offset': hex(BLOCK_BASE), 'Data': encode_field(self.block, True)}
        temp = self.enterContext(tempfile.TemporaryDirectory())
        blank = pathlib.Path(temp) / 'dt_na.dat'
        blank.write_bytes(bytes(BLOCK_BASE + len(self.block)))           # zeros where the donor would be
        self.enterContext(mock.patch.object(hh, 'INPUT_DAT', str(blank)))
        self.enterContext(mock.patch.object(hh, 'OUTPUT_DAT', str(blank)))
        self.enterContext(mock.patch.object(DolRecords, 'readDolEntry', return_value=(-1, -1)))

    def test_donor_entry(self):
        self.assertEqual(main.donor_entry(self.data['SluggiesModel']), (BLOCK_BASE, self.block))
        self.assertIsNone(main.donor_entry({'ChunkNumber': 18}))
        with self.assertRaises(ValueError):
            main.donor_entry({'DonorEntry': {'Offset': '0x10'}})

    def test_clone_build_is_the_donor(self):
        build = main.BuildModelBlock(self.data, main.SectionModes())
        self.assertTrue(build.validation_report['valid'])
        self.assertEqual(build.block, self.block)
        self.assertEqual(build.donor_block, self.block)

    def test_gpl_build_reads_the_embedded_donor(self):
        build = main.BuildModelBlock(self.data, main.SectionModes(gpl='build'))
        self.assertTrue(build.validation_report['valid'], build.validation_report['errors'])

    def test_reads_outside_the_entry_are_refused(self):
        donor = main.Donor.of_entry(BLOCK_BASE, self.block)
        with self.assertRaises(ValueError):
            donor.read(BLOCK_BASE - 1, 4)
        with self.assertRaises(ValueError):
            donor.read(BLOCK_BASE + len(self.block), 4)
        self.assertEqual(donor.read(BLOCK_BASE + 0x20, 8), self.block[0x20:0x28])

    def test_a_clone_outside_a_build_reads_the_embedded_donor(self):
        # The DAT files hold zeros where the donor would be (setUp): a read of them would return no GPL.
        donor = main.Donor.of_entry(*main.donor_entry(self.data['SluggiesModel']))
        gpl_offset, act_offset = struct.unpack_from('>II', self.block, 4)
        self.assertEqual(main.CloneGPL(donor), self.block[gpl_offset:act_offset])


class ExportReaderTests(unittest.TestCase):
    """The slot's block read with the regular export reader, then rebuilt from the .sluggie alone."""

    def setUp(self):
        self.data, self.block = donor_block()
        self.base = 0x40000                                               # where the base model lies in 1_Input

    def read(self):
        return slot_export.read_entry(self.base, len(self.block), slot_export.PlacedBlock(self.base, self.block))

    def test_document_round_trip(self):
        entry = self.read()
        models = slot_export.models_of(entry)
        self.assertEqual(len(models), 1)
        meta = {'Character': '0x00', 'Name': 'Mario', 'Exported': '2026-10-08'}
        doc = slot_export.document(models[0], 18, 0, self.base, self.block, meta)
        model = doc['SluggiesModel']
        keys = list(model)
        self.assertEqual(keys[keys.index('ModelLength') + 1], 'SlotExport')      # the Maintenance scan's marker
        self.assertEqual((model['ChunkNumber'], model['FileIndex'], model['ModelOffset']), (18, 0, hex(self.base)))
        self.assertTrue(model['UseHammerspace'])
        self.assertEqual(main.donor_entry(model), (self.base, self.block))
        doc = json.loads(json.dumps(doc))
        with tempfile.TemporaryDirectory() as temp:
            blank = pathlib.Path(temp) / 'dt_na.dat'
            blank.write_bytes(bytes(16))
            with (mock.patch.object(hh, 'INPUT_DAT', str(blank)), mock.patch.object(hh, 'OUTPUT_DAT', str(blank)),
                  mock.patch.object(DolRecords, 'readDolEntry', return_value=(-1, -1))):
                build = main.BuildModelBlock(doc, main.SectionModes())
        self.assertTrue(build.validation_report['valid'])
        self.assertEqual(build.block, self.block)

    def test_shifted_file_reads_the_route(self):
        # the slot's file lies at output offset 0x100 of the DAT, read as if it lay at its base offset
        dat = io.BytesIO(b'\xAA' * 0x100 + self.block + b'\xBB' * 8)
        view = slot_export.ShiftedFile(dat, 0x100 - self.base)
        view.seek(self.base + 4)
        self.assertEqual(view.read(4), self.block[4:8])
        self.assertEqual(view.tell(), self.base + 8)
        view.seek(self.base + len(self.block))
        self.assertEqual(view.read(2), b'\xBB\xBB')                     # past the entry: the DAT's bytes


class GuiTests(unittest.TestCase):
    def test_command_and_result(self):
        self.assertEqual(gui_grid.export_command(0x4A), ('--export-slot', '0x4A'))
        self.assertNotIn('--export-slot', gui_grid.WRITING_FLAGS)          # reads the game only: no re-read
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(gui_grid.export_result(root))
            path = os.path.join(root, gui_grid.SLOT_EXPORT_REL)
            os.makedirs(os.path.dirname(path))
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'id': '0x4A', 'folder': 'X/Custom Mario 01'}, f)
            self.assertEqual(gui_grid.export_result(root)['folder'], 'X/Custom Mario 01')
        self.assertEqual(os.path.basename(gui_grid.SLOT_EXPORT_REL), slot_export.RESULT_FILE)

    def test_export_toast_and_failed_dialog(self):
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, 'Custom Mario 01')
            os.makedirs(folder)
            self.assertEqual(gui_grid.export_toast(0, {'folder': folder}),
                             'Custom Mario 01 has been created in 2_Output_Assets')
            self.assertIsNone(gui_grid.export_toast(1, {'folder': folder}))
            self.assertIsNone(gui_grid.export_toast(0, {'folder': os.path.join(root, 'gone')}))
        self.assertIsNone(gui_grid.export_toast(0, None))
        aborted = gui_grid.export_failed_dialog(None, 0x4A, {'id': '0x4A', 'error': 'dt_na.dat is missing'})
        self.assertEqual(aborted.title, 'Export aborted')
        self.assertIn('Reason: dt_na.dat is missing', [t for t, _k in aborted.lines])
        crashed = gui_grid.export_failed_dialog(None, 0x4A, None)
        self.assertEqual(crashed.title, 'Export aborted')

    def test_failed_export_writes_its_reason(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(slot_export.main(['0x4A', '--output-dir', out, '--models-dir', out]), 1)
            with open(slot_export.result_path(out), 'r', encoding='utf-8') as f:
                result = json.load(f)
        self.assertEqual(result['id'], '0x4A')
        self.assertIn('dt_na.dat', result['error'])
        self.assertNotIn('folder', result)

    def test_glb_command_and_result(self):
        self.assertEqual(gui_grid.glb_export_command(0x4A, 'C:/out'), ('--export-slot-glb', '0x4A', 'C:/out'))
        self.assertNotIn('--export-slot-glb', gui_grid.WRITING_FLAGS)      # reads the game only: no re-read
        self.assertEqual(os.path.basename(gui_grid.SLOT_GLB_EXPORT_REL), slot_export.GLB_RESULT_FILE)
        with tempfile.TemporaryDirectory() as out:
            self.assertIsNone(gui_grid.glb_export_result(out))
            target = os.path.join(out, 'glb')
            self.assertEqual(slot_export.main(['0x4A', '--output-dir', out, '--glb', target]), 1)
            with open(slot_export.glb_result_path(out), 'r', encoding='utf-8') as f:
                result = json.load(f)
            self.assertFalse(os.path.exists(target))                        # nothing written on failure
        self.assertIn('dt_na.dat', result['error'])

    def test_pick_glb_number(self):
        with tempfile.TemporaryDirectory() as target:
            models = ['78277664_mario.gpl', '78711424_L_mario.gpl']
            self.assertEqual(slot_export.pick_glb_number('Mario', models, target), 1)
            open(os.path.join(target, '78711424_L_mario_Mario01.gpl.GLB'), 'wb').close()   # case ignored
            self.assertEqual(slot_export.pick_glb_number('Mario', models, target), 2)
            self.assertEqual(slot_export.pick_glb_number('Mario', models, os.path.join(target, 'new')), 1)

    def test_keys_match(self):
        self.assertEqual(slot_export.DONOR_KEY, main.DONOR_ENTRY_KEY)


if __name__ == '__main__':
    unittest.main()
