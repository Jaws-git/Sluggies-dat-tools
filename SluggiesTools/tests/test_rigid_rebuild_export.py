"""The bpy-free
RigidRebuildExport module is imported directly; the bpy glue in
ExportSluggies.py / ImportSluggies.py is checked with the AST or by executing
single helpers against small fakes."""
import ast
import base64
import pathlib
import struct
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADDON_DIR = ROOT / 'BlenderAddonSrc'
TOOLS_DIR = ROOT / 'SluggiesTools'
if str(pathlib.Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import addon_sources  # noqa: E402
EXPORTER_PATH = addon_sources.EXPORT
IMPORTER_PATH = addon_sources.IMPORT
for path in (ADDON_DIR, TOOLS_DIR, TOOLS_DIR / 'Hammerspace', pathlib.Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import BlockValidator  # noqa: E402
import CustomSubmeshExport as cse  # noqa: E402
import FieldCodec  # noqa: E402
import HammerspaceMain as main  # noqa: E402
import BlockAssembly  # noqa: E402
import RigidRebuildExport as rre  # noqa: E402
import SkinnedRebuildExport as sre  # noqa: E402
import synthetic_donor  # noqa: E402
import test_rigid_rebuild  # noqa: E402
import test_skinned_rebuild  # noqa: E402

RIGID = synthetic_donor.RIGID_OWNER_SUBMESH
OWNER = synthetic_donor.RIGID_OWNER_BONE
SURFACE = f'sm{RIGID}_ds{synthetic_donor.SURFACE_STATE_INDEX}'


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode('ascii')


def _load(path, names, namespace=None):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    nodes = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names
        or isinstance(node, ast.Assign) and any(getattr(t, 'id', None) in names for t in node.targets)
    ]
    namespace = dict(namespace or {})
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
    return namespace


# --- donor facts and decision ---------------------------------------------------

class DonorFactsTests(unittest.TestCase):
    def setUp(self):
        self.model = synthetic_donor.build_sluggie()['SluggiesModel']
        self.sub = self.model['Submeshes'][RIGID]

    def test_synthetic_rigid_submesh_facts(self):
        donor = rre.donor_rigid_submesh(RIGID, self.sub)
        self.assertEqual(donor.position_quantize, synthetic_donor.RIGID_QUANTIZE_INFO)
        self.assertIsNone(donor.normal_format)
        self.assertIsNone(donor.color_format)
        self.assertEqual(donor.uv_formats, {0: (2, 0x30), 1: (2, 0x30)})
        self.assertTrue(donor.uv_mirrored)
        self.assertEqual(len(donor.faces), self.sub['FacesCount'])
        # The synthetic states carry no FaceCount, so the imported surface per
        # face is unknown; a real export fills it from the cumulative ranges.
        self.assertEqual(donor.face_surfaces, [])
        for state in self.sub['DisplayStates']:
            state['FaceCount'] = self.sub['FacesCount'] if state.get('SurfaceId') else 0
        self.assertEqual(set(rre.donor_rigid_submesh(RIGID, self.sub).face_surfaces), {SURFACE})
        self.assertEqual(donor.drawable_surfaces, {SURFACE: synthetic_donor.SURFACE_STATE_INDEX})
        self.assertFalse(donor.facial)
        self.assertEqual(donor.owner_key, f'sm{RIGID}')
        self.assertTrue(rre.donor_rigid_submesh(RIGID, self.sub, facial_submeshes={RIGID}).facial)

    def test_type7_is_only_required_where_the_submesh_uses_it(self):
        # Item/stadium layout (641086144_banana.gpl submesh 0): no Type 7 at
        # all; every surface after the Type 3 draws.
        states = [
            {'SurfaceId': 'sm0_ds0', 'DisplayStateId': 1},
            {'SurfaceId': 'sm0_ds1', 'DisplayStateId': 4},
            {'SurfaceId': 'sm0_ds2', 'DisplayStateId': 3},
            {'SurfaceId': 'sm0_ds3', 'DisplayStateId': 6},
            {'SurfaceId': 'sm0_ds4', 'DisplayStateId': 1},
        ]
        expected = {'sm0_ds2': 2, 'sm0_ds3': 3, 'sm0_ds4': 4}
        self.sub['DisplayStates'] = states
        self.assertEqual(rre.donor_rigid_submesh(RIGID, self.sub).drawable_surfaces, expected)
        self.assertEqual(main._rigid_rebuild_drawable_surfaces(states), expected)
        # With a Type 7 in the submesh, records before it still cannot draw.
        states.insert(4, {'SurfaceId': 'sm0_ds7', 'DisplayStateId': 7})
        expected = {'sm0_ds7': 4, 'sm0_ds4': 5}
        self.assertEqual(rre.donor_rigid_submesh(RIGID, self.sub).drawable_surfaces, expected)
        self.assertEqual(main._rigid_rebuild_drawable_surfaces(states), expected)
        # ... unless it draws donor faces: then it draws with the Type 7 the
        # previous mesh left (stadiums, e.g. Daisy Cruiser sta08 submesh 0).
        states[3]['FaceCount'] = 116
        expected = {'sm0_ds3': 3, 'sm0_ds7': 4, 'sm0_ds4': 5}
        self.assertEqual(rre.donor_rigid_submesh(RIGID, self.sub).drawable_surfaces, expected)
        self.assertEqual(main._rigid_rebuild_drawable_surfaces(states), expected)

    def test_skinned_submesh_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'not a rigid submesh'):
            rre.donor_rigid_submesh(0, self.model['Submeshes'][0])
        self.assertFalse(rre.is_rigid_submesh(self.model['Submeshes'][0]))
        self.assertTrue(rre.is_rigid_submesh(self.sub))

    def test_float_position_format_error(self):
        donor = rre.donor_rigid_submesh(RIGID, self.sub)
        self.assertIsNone(rre.donor_position_format_error(donor, 'cap'))
        donor.position_quantize = 0x40      # float32: many stadium meshes
        self.assertIsNone(rre.donor_position_format_error(donor, 'cap'))
        donor.position_quantize = 0x70
        self.assertIn('format 112, which the rigid rebuild does not support',
                      rre.donor_position_format_error(donor, 'cap'))

    def test_vertex_bone_problem_messages(self):
        self.assertIsNone(rre.vertex_bone_problem('cap', [{5}, {5}, {5}]))
        self.assertIn('2 vertices are in no bone_<id> group', rre.vertex_bone_problem('cap', [{5}, set(), set()]))
        self.assertIn('1 vertices are in several', rre.vertex_bone_problem('cap', [{5}, {5, 6}]))
        message = rre.vertex_bone_problem('cap', [{5}, {6}])
        self.assertIn('spans bones [5, 6]', message)
        self.assertIn('Reassign to new bone', message)

    def test_decide_reasons(self):
        self.assertEqual(rre.decide_reasons(topology_changed=False, moved=False, host_changed=False, surfaces_changed=False), [])
        self.assertEqual(
            rre.decide_reasons(topology_changed=True, moved=True, host_changed=False, surfaces_changed=True),
            ['topology', 'object_transform', 'surfaces'],
        )
        self.assertEqual(rre.decide_reasons(topology_changed=False, moved=True, host_changed=True, surfaces_changed=False), ['host_bone_world'])
        # A host change with Keep offset to bone leaves the bytes alone: no reason.
        self.assertEqual(rre.decide_reasons(topology_changed=False, moved=False, host_changed=True, surfaces_changed=False), [])


class PositionsMovedTests(unittest.TestCase):
    """The importer places a rigid mesh at A @ B_host; an untouched object
    requantizes to the donor values, a moved one does not."""

    def setUp(self):
        self.model = synthetic_donor.build_sluggie()['SluggiesModel']
        self.absolute = cse.bone_absolute_matrices(self.model['BoneHierarchy'])
        self.host = self.absolute[OWNER]
        self.arm_world = cse.quaternion_matrix(0.7071068, 0.7071068, 0.0, 0.0)   # the importer's 90 degree X
        divisor = 1 << (synthetic_donor.RIGID_QUANTIZE_INFO & 0xF)
        raw = base64.b64decode(self.model['Submeshes'][RIGID]['VertexBuffer']['VertexBufferData'])
        self.local = [tuple(v / divisor for v in struct.unpack_from('>3h', raw, i * 6)) for i in range(len(raw) // 6)]
        self.triangles = [cse.Triangle(face, (3 * i, 3 * i + 1, 3 * i + 2), i)
                          for i, face in enumerate((0, k, k + 1) for k in range(1, 7))]

    def _geometry(self, obj_world):
        return cse.bone_local_geometry(self.local, self.triangles, obj_world, self.arm_world, self.host)

    def test_a_position_that_is_not_finite_is_refused_by_name(self):
        for bad in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, 'head: a vertex position is not a finite'):
                rre.quantized_positions([(0.0, bad, 0.0)], synthetic_donor.RIGID_QUANTIZE_INFO, 'head')
        geometry = self._geometry(cse.mat4_mul(self.arm_world, self.host))
        local = [(float('inf'), 0.0, 0.0)] * len(self.local)
        with self.assertRaisesRegex(ValueError, 'head: a vertex position'):
            rre.positions_moved(local, geometry, synthetic_donor.RIGID_QUANTIZE_INFO, 'head')

    def test_imported_placement_is_not_a_move(self):
        obj_world = cse.mat4_mul(self.arm_world, self.host)
        self.assertFalse(rre.positions_moved(self.local, self._geometry(obj_world), synthetic_donor.RIGID_QUANTIZE_INFO))

    def test_object_mode_translation_is_a_move(self):
        obj_world = cse.mat4_mul(self.arm_world, self.host)
        obj_world[1][3] += 0.01
        self.assertTrue(rre.positions_moved(self.local, self._geometry(obj_world), synthetic_donor.RIGID_QUANTIZE_INFO))

    def test_keep_world_on_another_bone_is_a_move_and_keep_offset_is_not(self):
        new_host = self.absolute[7]
        kept_world = cse.bone_local_geometry(
            self.local, self.triangles, cse.mat4_mul(self.arm_world, self.host), self.arm_world, new_host,
        )
        self.assertTrue(rre.positions_moved(self.local, kept_world, synthetic_donor.RIGID_QUANTIZE_INFO))
        moved_obj = cse.keep_offset_world_matrix(cse.mat4_mul(self.arm_world, self.host), self.arm_world, self.host, new_host)
        kept_offset = cse.bone_local_geometry(self.local, self.triangles, moved_obj, self.arm_world, new_host)
        self.assertFalse(rre.positions_moved(self.local, kept_offset, synthetic_donor.RIGID_QUANTIZE_INFO))

    def test_float_donor_positions_compare_without_quantizing(self):
        # Daisy Cruiser's mesh 0 stores float positions (QuantizeInfo 0x40);
        # an untouched one must not raise or count as moved.
        float_format = 0x40
        obj_world = cse.mat4_mul(self.arm_world, self.host)
        self.assertFalse(rre.positions_moved(self.local, self._geometry(obj_world), float_format))
        obj_world[1][3] += 0.01
        self.assertTrue(rre.positions_moved(self.local, self._geometry(obj_world), float_format))


# --- face routing ---------------------------------------------------------------

def _donor(face_surfaces, drawable):
    return rre.DonorRigidSubmesh(
        index=1, position_quantize=59, normal_format=None, color_format=None,
        uv_formats={0: (2, 62)}, uv_mirrored=False,
        faces=[(0, 1, 2)] * len(face_surfaces), face_surfaces=list(face_surfaces),
        drawable_surfaces=dict(drawable), facial=False,
    )


def _tris(count):
    return [cse.Triangle((0, 1, 2), (3 * i, 3 * i + 1, 3 * i + 2), i) for i in range(count)]


class RouteFacesTests(unittest.TestCase):
    def setUp(self):
        self.donor = _donor(['sm1_ds5'] * 2 + ['sm1_ds9'] * 2, {'sm1_ds5': 5, 'sm1_ds9': 9})
        self.slots = [rre.SlotSurface('cap_a', 'sm1_ds5'), rre.SlotSurface('cap_b', 'sm1_ds9')]

    def test_unchanged_assignment_does_not_trigger(self):
        routing = rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 1], self.slots, False)
        self.assertFalse(routing.changed)
        self.assertEqual(routing.table, ['sm1_ds5', 'sm1_ds9'])
        self.assertEqual(routing.indices, [0, 0, 1, 1])
        self.assertEqual(routing.counts_before, routing.counts_after)

    def test_one_face_moved_triggers(self):
        routing = rre.route_faces('cap', self.donor, _tris(4), [0, 1, 1, 1], self.slots, False)
        self.assertTrue(routing.changed)
        self.assertEqual(routing.counts_after, {'sm1_ds5': 1, 'sm1_ds9': 3})
        self.assertIn('sm1_ds5 2 -> 1', rre.surface_report('cap', routing))

    def test_changed_topology_takes_the_materials_as_they_are(self):
        routing = rre.route_faces('cap', self.donor, _tris(3), [0, 0, 1], self.slots, True)
        self.assertFalse(routing.changed)
        self.assertEqual(routing.indices, [0, 0, 1])

    def test_new_surface_triggers_and_is_listed(self):
        slots = self.slots + [rre.SlotSurface('brim', 'sm1_new0', new_surface=True, owner='sm1')]
        routing = rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 2], slots, False)
        self.assertTrue(routing.changed)
        self.assertEqual(routing.new_keys, ['sm1_new0'])
        self.assertEqual(routing.table, ['sm1_ds5', 'sm1_ds9', 'sm1_new0'])

    def test_unused_new_surface_is_not_listed(self):
        slots = self.slots + [rre.SlotSurface('brim', 'sm1_new0', new_surface=True, owner='sm1')]
        routing = rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 1], slots, False)
        self.assertEqual(routing.new_keys, [])
        self.assertFalse(routing.changed)

    def test_duplicate_slots_merge_with_a_warning(self):
        slots = self.slots + [rre.SlotSurface('cap_a.001', 'sm1_ds5')]
        routing = rre.route_faces('cap', self.donor, _tris(4), [0, 2, 1, 1], slots, False)
        self.assertFalse(routing.changed)
        self.assertEqual(routing.indices, [0, 0, 1, 1])
        self.assertEqual(len(routing.warnings), 1)
        self.assertIn('slots 0 and 2 both draw surface sm1_ds5', routing.warnings[0])

    def test_materialless_face_keeps_its_imported_surface(self):
        # An untextured donor surface gets no material on import (the Miis' Bip01 mesh).
        donor = _donor(face_surfaces=['sm2_ds5'] * 4, drawable={'sm2_ds5': 5})
        for slots in ([], [None]):
            routing = rre.route_faces('Bip01', donor, _tris(4), [0, 0, 0, 0], slots, False)
            self.assertEqual((routing.table, routing.indices, routing.changed), (['sm2_ds5'], [0] * 4, False))
        # Not with a changed topology, not when a slot holds that surface, not for a material without metadata.
        with self.assertRaisesRegex(ValueError, 'an empty material slot'):
            rre.route_faces('Bip01', donor, _tris(4), [0, 0, 0, 0], [], True)
        with self.assertRaisesRegex(ValueError, 'an empty material slot'):
            rre.route_faces('Bip01', donor, _tris(4), [0, 0, 1, 1], [rre.SlotSurface('m', 'sm2_ds5'), None], False)
        with self.assertRaisesRegex(ValueError, 'no Sluggies SurfaceId'):
            rre.route_faces('Bip01', donor, _tris(4), [0, 0, 0, 0], [rre.SlotSurface('plain', None)], False)

    def test_slot_hygiene_errors(self):
        with self.assertRaisesRegex(ValueError, r'an empty material slot \(1 face'):
            rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 2], self.slots + [None], False)
        with self.assertRaisesRegex(ValueError, "'plain' has no Sluggies SurfaceId"):
            rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 2], self.slots + [rre.SlotSurface('plain', None)], False)
        with self.assertRaisesRegex(ValueError, "'head' \\(sm2_ds9\\) is not a surface of this submesh"):
            rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 2], self.slots + [rre.SlotSurface('head', 'sm2_ds9')], False)
        with self.assertRaisesRegex(ValueError, "'other' belongs to sm2, not sm1"):
            rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 2],
                            self.slots + [rre.SlotSurface('other', 'sm2_new0', new_surface=True, owner='sm2')], False)
        with self.assertRaisesRegex(ValueError, 'invalid new-surface key'):
            rre.route_faces('cap', self.donor, _tris(4), [0, 0, 1, 2],
                            self.slots + [rre.SlotSurface('odd', 'sm1_ds77', new_surface=True, owner='sm1')], False)


# --- the entry, end to end through the patcher --------------------------------------

class BuildEntryTests(unittest.TestCase):
    def setUp(self):
        self.model = synthetic_donor.build_sluggie()['SluggiesModel']
        self.sub = self.model['Submeshes'][RIGID]
        self.donor = rre.donor_rigid_submesh(RIGID, self.sub)
        absolute = cse.bone_absolute_matrices(self.model['BoneHierarchy'])
        divisor = 1 << (synthetic_donor.RIGID_QUANTIZE_INFO & 0xF)
        raw = base64.b64decode(self.sub['VertexBuffer']['VertexBufferData'])
        self.local = [tuple(v / divisor for v in struct.unpack_from('>3h', raw, i * 6)) for i in range(len(raw) // 6)]
        faces = [(0, k, k + 1) for k in range(1, 7)]
        triangles = [cse.Triangle(face, (3 * i, 3 * i + 1, 3 * i + 2), i) for i, face in enumerate(faces)]
        self.geometry = cse.bone_local_geometry(self.local, triangles, absolute[OWNER], cse.IDENTITY4, absolute[OWNER])
        # Per-loop UVs from the donor channel (UV = vertex index * 64 / 16, * 32 / 16 at shift 0).
        uv_raw = base64.b64decode(self.sub['UVChannels'][0]['UVChannelData'])
        coords = [struct.unpack_from('>2h', uv_raw, i * 4) for i in range(len(uv_raw) // 4)]
        self.loop_uvs = [(coords[v][0], 1.0 - coords[v][1]) for face in faces for v in face]
        self.routing = rre.route_faces(
            'head', self.donor, self.geometry.triangles, [0] * 6, [rre.SlotSurface('head_mat', SURFACE)], False,
        )

    def _entry(self, **overrides):
        kwargs = dict(
            object_name='head', donor=self.donor, host_bone_id=OWNER, geometry=self.geometry,
            loop_normals=None, loop_uvs_by_channel={0: self.loop_uvs, 1: self.loop_uvs}, loop_colors=None,
            routing=self.routing, new_surfaces=[], reasons=['topology'], warnings=[],
        )
        kwargs.update(overrides)
        return rre.build_rigid_rebuild_entry(**kwargs)

    def test_counts_are_checked_before_the_facial_poses(self):
        # The facial poses pack vertex indices as uint16: the count checks of the positions and faces run first.
        with mock.patch.object(rre, 'encode_rigid_facial_poses', side_effect=AssertionError('packed first')), \
                mock.patch.object(cse, 'encode_faces', side_effect=ValueError('face count')):
            with self.assertRaisesRegex(ValueError, 'face count'):
                self._entry(facial_keys=[])

    def test_facial_normal_entries_past_uint16_are_refused(self):
        indices = [0, 0x10000]
        with mock.patch.object(rre.rc, 'encode_loop_normals', return_value=(b'', indices)):
            with self.assertRaisesRegex(ValueError, 'head: 65537 distinct normals exceed the uint16 index range'):
                rre.encode_facial_loop_normals('head', self.geometry, None, (3, 62), ())
        with mock.patch.object(rre.rc, 'encode_loop_normals', return_value=(b'', [0, 0xFFFE])):
            self.assertEqual(rre.encode_facial_loop_normals('head', self.geometry, None, (3, 62), ()), (b'', [0, 0xFFFE]))

    def test_entry_round_trips_through_the_patcher(self):
        entry = self._entry()
        self.assertEqual(entry['FacesCount'], 6)
        self.assertEqual(entry['FaceSurfaceTable'], [SURFACE])
        self.assertEqual(entry['UVChannels'][0]['UVChannelData'], entry['UVChannels'][1]['UVChannelData'])
        self.assertEqual(FieldCodec.decode_field(entry['VertexBufferData']),
                         base64.b64decode(self.sub['VertexBuffer']['VertexBufferData']))
        self.assertNotIn('NormalBufferData', entry)
        self.assertNotIn('ColorChannelData', entry)
        self.model['UseHammerspace'] = True
        self.sub['RigidRebuild'] = entry
        main._validate_rigid_rebuilds(self.model)
        with synthetic_donor.donor_environment() as env:
            data = env.reload()
            data['SluggiesModel']['UseHammerspace'] = True
            data['SluggiesModel']['Submeshes'][RIGID]['RigidRebuild'] = entry
            result = main.BuildModelBlock(data, main.SectionModes(gpl='build'), sluggie_path=env.sluggie_path)
            self.assertTrue(result.validation_report['valid'], result.validation_report.get('errors'))

    def test_mirrored_channel_ignores_separate_edits_with_an_info(self):
        warnings, infos = [], []
        edited = [(u + 0.5, v) for u, v in self.loop_uvs]
        entry = self._entry(loop_uvs_by_channel={0: self.loop_uvs, 1: edited}, warnings=warnings, infos=infos)
        self.assertEqual(entry['UVChannels'][0]['UVChannelData'], entry['UVChannels'][1]['UVChannelData'])
        self.assertEqual(warnings, [])
        self.assertEqual(len(infos), 1)
        self.assertIn('mirrors channel 0', infos[0])

    def test_missing_second_layer_falls_back_to_channel_0(self):
        warnings = []
        self.donor.uv_mirrored = False
        entry = self._entry(loop_uvs_by_channel={0: self.loop_uvs, 1: None}, warnings=warnings)
        self.assertEqual(len(entry['UVChannels']), 2)
        self.assertEqual(entry['UVChannels'][0]['UVChannelData'], entry['UVChannels'][1]['UVChannelData'])
        self.assertTrue(any('channel 1 not found' in w for w in warnings))
        # A mirrored donor needs no warning: channel 1 is channel 0 by rule.
        self.donor.uv_mirrored = True
        self._entry(loop_uvs_by_channel={0: self.loop_uvs, 1: None}, warnings=(quiet := []))
        self.assertEqual(quiet, [])

    def test_independent_channels_encode_separately(self):
        self.donor.uv_mirrored = False
        edited = [(u + 1.0, v) for u, v in self.loop_uvs]
        entry = self._entry(loop_uvs_by_channel={0: self.loop_uvs, 1: edited})
        self.assertNotEqual(entry['UVChannels'][0]['UVChannelData'], entry['UVChannels'][1]['UVChannelData'])

    def _far(self, offset):
        return cse.bone_local_geometry(
            [(x + offset, y, z) for x, y, z in self.local], self.geometry.triangles,
            cse.IDENTITY4, cse.IDENTITY4, cse.IDENTITY4,
        )

    def test_positions_in_range_keep_the_donor_format_without_a_field(self):
        infos = []
        entry = self._entry(infos=infos)
        self.assertNotIn('VertexBufferQuantizeInfo', entry)
        self.assertFalse(any('stored in format' in line for line in infos))

    def test_out_of_range_positions_widen_the_format(self):
        far = self._far(40.0)
        infos = []
        entry = self._entry(geometry=far, infos=infos)
        quantize = entry['VertexBufferQuantizeInfo']
        # The finest format that holds the mesh: +40 needs +/-64 (shift 9).
        self.assertEqual(quantize, 57)
        self.assertTrue(cse.position_format_fits(far, quantize))
        self.assertFalse(cse.position_format_fits(far, quantize + 1))
        self.assertTrue(any('stored in format 57' in line for line in infos), infos)
        raw = FieldCodec.decode_field(entry['VertexBufferData'])
        self.assertEqual(struct.unpack_from('>3h', raw, 0),
                         tuple(round(v * 512) for v in far.positions[0]))

    def test_widened_entry_round_trips_through_the_patcher(self):
        entry = self._entry(geometry=self._far(40.0))
        self.model['UseHammerspace'] = True
        self.sub['RigidRebuild'] = entry
        main._validate_rigid_rebuilds(self.model)
        with synthetic_donor.donor_environment() as env:
            data = env.reload()
            data['SluggiesModel']['UseHammerspace'] = True
            data['SluggiesModel']['Submeshes'][RIGID]['RigidRebuild'] = entry
            result = main.BuildModelBlock(data, main.SectionModes(gpl='build'), sluggie_path=env.sluggie_path)
            self.assertTrue(result.validation_report['valid'], result.validation_report.get('errors'))
            layout = BlockValidator.validate_model_block(result.block)['facts']['gpl_submesh_layout']
            self.assertEqual(layout[RIGID]['position_quantize_info'], 57)

    def _float_donor(self):
        self.donor.position_quantize = 0x40
        self.donor.uv_formats = {0: (2, 0x40), 1: (2, 0x40)}

    def test_float_donor_keeps_float_positions_and_uvs(self):
        # Stadium meshes: float32 positions and UVs (QuantizeInfo 0x40).
        self._float_donor()
        far = self._far(40000.0)                       # no range to outgrow
        infos = []
        entry = self._entry(geometry=far, infos=infos)
        self.assertNotIn('VertexBufferQuantizeInfo', entry)
        self.assertEqual(infos, [])
        raw = FieldCodec.decode_field(entry['VertexBufferData'])
        self.assertEqual(raw, struct.pack(f'>{3 * len(far.positions)}f', *(v for p in far.positions for v in p)))
        uv_raw = FieldCodec.decode_field(entry['UVChannels'][0]['UVChannelData'])
        indices = struct.unpack('>18H', FieldCodec.decode_field(entry['UVChannels'][0]['UVFacesData']))
        for loop, index in enumerate(indices):
            u, v = self.loop_uvs[loop]
            self.assertEqual(struct.unpack_from('>2f', uv_raw, index * 8), (u, 1.0 - v))

    def test_float_donor_refuses_bad_values_and_facial_poses(self):
        self._float_donor()
        with self.assertRaisesRegex(ValueError, 'head vertex 0 x: value is not finite'):
            self._entry(geometry=self._far(float('inf')))
        with self.assertRaisesRegex(ValueError, 'outside the float32 range'):
            self._entry(geometry=self._far(1e39))
        with self.assertRaisesRegex(ValueError, 'head loop 0 UV u: value is not finite'):
            self._entry(loop_uvs_by_channel={0: [(float('nan'), 0.0)] * 18, 1: None})
        with self.assertRaisesRegex(ValueError, 'facial poses on a submesh with float positions'):
            self._entry(facial_keys=[])

    def test_float_entry_round_trips_through_the_patcher(self):
        def float_formats(data):
            sub = data['SluggiesModel']['Submeshes'][RIGID]
            sub['VertexBuffer']['VertexBufferQuantizeInfo'] = 0x40
            for uv in sub['UVChannels']:
                uv['UVChannelQuantizeInfo'] = 0x40

        self._float_donor()
        entry = self._entry()
        with synthetic_donor.donor_environment(float_formats) as env:
            data = env.reload()
            data['SluggiesModel']['UseHammerspace'] = True
            data['SluggiesModel']['Submeshes'][RIGID]['RigidRebuild'] = entry
            result = main.BuildModelBlock(data, main.SectionModes(gpl='build'), sluggie_path=env.sluggie_path)
            self.assertTrue(result.validation_report['valid'], result.validation_report.get('errors'))
            layout = BlockValidator.validate_model_block(result.block)['facts']['gpl_submesh_layout']
            self.assertEqual(layout[RIGID]['position_quantize_info'], 0x40)

    def test_positions_beyond_the_widest_format_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'widest position format'):
            self._entry(geometry=self._far(40000.0))

    def test_widened_format_is_validated(self):
        entry = self._entry()
        self.model['UseHammerspace'] = True
        for bad in (0x40, 0x2F, True, '57'):
            entry['VertexBufferQuantizeInfo'] = bad
            self.sub['RigidRebuild'] = entry
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'must be an s16 position format'):
                main._validate_rigid_rebuilds(self.model)

    def test_outgrown_format_is_a_rebuild_reason(self):
        self.assertFalse(rre.outgrew_position_format(self.geometry, 59))
        self.assertTrue(rre.outgrew_position_format(self._far(40.0), 59))
        self.assertFalse(rre.outgrew_position_format(self._far(40.0), 0x40))   # float never outgrows
        self.assertEqual(
            rre.decide_reasons(topology_changed=False, moved=False, host_changed=False,
                               surfaces_changed=False, out_of_range=True),
            [rre.REASON_POSITION_RANGE],
        )

    def test_donor_position_candidates(self):
        self.assertEqual(cse.donor_position_candidates(61), tuple(range(61, 47, -1)))
        self.assertEqual(cse.donor_position_candidates(48), (48,))

    def test_colors_and_normals_use_the_donor_formats(self):
        self.donor.color_format = (3, 0)       # RGB565
        self.donor.normal_format = (3, 62)
        loops = [loop for tri in self.geometry.triangles for loop in tri.loops]
        colors = {loop: (1.0, 0.0, 0.0, 1.0) for loop in loops}
        normals = {loop: (0.0, 0.0, 1.0) for loop in loops}
        entry = self._entry(loop_colors=colors, loop_normals=normals)
        self.assertEqual(FieldCodec.decode_field(entry['ColorChannelData']), bytes.fromhex('f800'))
        self.assertEqual(FieldCodec.decode_field(entry['ColorFacesData']), bytes(36))
        self.assertEqual(len(FieldCodec.decode_field(entry['NormalBufferData'])), 6)   # one pooled normal

    def test_unset_colors_are_written_white_and_reported(self):
        self.donor.color_format = (4, 48)       # RGBA4444
        loops = [loop for tri in self.geometry.triangles for loop in tri.loops]
        colors = {loop: (0.0, 0.0, 0.0, 0.0) for loop in loops}
        colors[loops[0]] = (0.0, 0.0, 0.0, 1.0)   # opaque black is a real colour and stays
        infos = []
        entry = self._entry(loop_colors=colors, infos=infos)
        self.assertEqual(FieldCodec.decode_field(entry['ColorChannelData']), bytes.fromhex('000fffff'))
        self.assertEqual(len(infos), 1)
        self.assertIn(f'{len(loops) - 1} corner(s)', infos[0])
        self._entry(loop_colors={loop: (1.0, 1.0, 1.0, 1.0) for loop in loops}, infos=infos)
        self.assertEqual(len(infos), 1)        # all-white input reports nothing

    def test_new_surfaces_and_reasons_are_carried(self):
        slots = [rre.SlotSurface('head_mat', SURFACE), rre.SlotSurface('brim', 'sm1_new0', new_surface=True, owner='sm1')]
        routing = rre.route_faces('head', self.donor, self.geometry.triangles, [0, 0, 0, 1, 1, 1], slots, False)
        surface = {'SurfaceKey': 'sm1_new0', 'MaterialName': 'brim', 'TemplateSource': 'builtin:rigid_spec_v1',
                   'TextureAssignment': {'DonorTextureIndex': 1}, 'SpecularStrength': 50}
        entry = self._entry(routing=routing, new_surfaces=[surface], reasons=['surfaces'])
        self.assertEqual(entry['NewSurfaces'], [surface])
        self.assertEqual(entry['Reason'], ['surfaces'])
        self.assertEqual(struct.unpack('>6H', FieldCodec.decode_field(entry['FaceSurfaceIndices'])), (0, 0, 0, 1, 1, 1))

    def test_color_entry_formats(self):
        self.assertEqual(rre.encode_color_entry(0, (1.0, 0.0, 0.0, 1.0)), bytes.fromhex('f800'))
        self.assertEqual(rre.encode_color_entry(48, (1.0, 0.0, 0.0, 0.0)), bytes.fromhex('f000'))
        self.assertEqual(rre.encode_color_entry(0x20, (0.0, 1.0, 0.0, 1.0)), bytes.fromhex('00ff00ff'))

    def test_strip_in_place_edits(self):
        sub = {
            'FacesDataEdited': 'x', 'FacesCountEdited': 1, 'FaceSurfaceIdsEdited': 'x', 'FacesData': 'keep',
            'VertexBuffer': {'VertexBufferDataEdited': 'x', 'VertexBufferData': 'keep'},
            'NormalBuffer': {'NormalBufferDataEdited': 'x', 'NormalFacesDataEdited': 'x', 'NormalBufferData': 'keep'},
            'UVChannels': [{'UVChannelDataEdited': 'x', 'UVFacesDataEdited': 'x', 'UVChannelData': 'keep'}],
            'ColorChannels': [{'ColorChannelDataEdited': 'x', 'ColorFacesDataEdited': 'x', 'ColorChannelData': 'keep'}],
        }
        rre.strip_in_place_edits(sub)
        self.assertEqual(sub, {
            'FacesData': 'keep', 'VertexBuffer': {'VertexBufferData': 'keep'},
            'NormalBuffer': {'NormalBufferData': 'keep'}, 'UVChannels': [{'UVChannelData': 'keep'}],
            'ColorChannels': [{'ColorChannelData': 'keep'}],
        })
        self.assertEqual(rre.mode_reason('cap', ['topology', 'surfaces']), 'rigid rebuild of cap (topology, surfaces)')


class FacialPosesTests(unittest.TestCase):
    """``RigidRebuild.FacialPoses`` (2026-10-10) on the BuildEntryTests fan."""

    def setUp(self):
        BuildEntryTests.setUp(self)
        self.donor.normal_format = (3, 62)
        self.donor.facial = True
        self.loops = [loop for tri in self.geometry.triangles for loop in tri.loops]
        self.loop_normals = {loop: (0.0, 0.0, 1.0) for loop in self.loops}

    def _keys(self, moved=(), tilted=(), missing=False, object_index=0, pose_count=3):
        """Pose 1 moves *moved* vertices by +2 on x and tilts *tilted*
        vertices' normals to +X; pose 2 is missing when *missing*, else
        identical to the Basis."""
        basis = list(self.local)
        pose1 = [(x + 2.0, y, z) if i in moved else (x, y, z) for i, (x, y, z) in enumerate(basis)]
        basis_normals = [(0.0, 0.0, 1.0)] * len(basis)
        pose1_normals = [(1.0, 0.0, 0.0) if i in tilted else (0.0, 0.0, 1.0) for i in range(len(basis))]
        return rre.FacialObjectKeys(
            object_index=object_index, pose_count=pose_count,
            pose_positions=[pose1, None if missing else list(basis)],
            pose_normals=[pose1_normals, None if missing else basis_normals],
            basis_positions=basis, basis_normals=basis_normals,
        )

    def _entry(self, keys, **overrides):
        kwargs = dict(
            object_name='head', donor=self.donor, host_bone_id=OWNER, geometry=self.geometry,
            loop_normals=self.loop_normals, loop_uvs_by_channel={0: self.loop_uvs, 1: self.loop_uvs},
            loop_colors=None, routing=self.routing, new_surfaces=[], reasons=['topology'],
            facial_keys=keys,
        )
        kwargs.update(overrides)
        return rre.build_rigid_rebuild_entry(**kwargs)

    def test_moved_vertices_and_pinned_normal_entries(self):
        warnings, infos = [], []
        entry = self._entry([self._keys(moved=(2, 4), tilted=(2, 4))], warnings=warnings, infos=infos)
        poses = entry['FacialPoses']
        self.assertEqual(len(poses), 1)
        divisor = 1 << (synthetic_donor.RIGID_QUANTIZE_INFO & 0xF)
        self.assertEqual(struct.unpack('>2H', FieldCodec.decode_field(poses[0]['Vertices'])), (2, 4))
        self.assertEqual(struct.unpack('>6h', FieldCodec.decode_field(poses[0]['PoseDeltas'][0])), (2 * divisor, 0, 0) * 2)
        self.assertEqual(FieldCodec.decode_field(poses[0]['PoseDeltas'][1]), bytes(12))
        # Every loop holds +Z, so the unanimated vertices share entry 0; the
        # tilted vertices get their own entries in first-use order (2, then 4).
        normal_data = FieldCodec.decode_field(entry['NormalBufferData'])
        self.assertEqual(len(normal_data), 3 * 6)
        indices = struct.unpack(f'>{3 * 6}H', FieldCodec.decode_field(entry['NormalFacesData']))
        faces = [face for face in self.geometry.faces]
        for face, corner_indices in zip(faces, zip(indices[0::3], indices[1::3], indices[2::3])):
            for vertex, index in zip(face, corner_indices):
                self.assertEqual(index, {2: 1, 4: 2}.get(vertex, 0))
        self.assertEqual(struct.unpack('>2H', FieldCodec.decode_field(poses[0]['NormalEntries'])), (1, 2))
        self.assertEqual(struct.unpack('>6h', FieldCodec.decode_field(poses[0]['NormalPoseDeltas'][0])), (16384, 0, -16384) * 2)
        self.assertEqual(FieldCodec.decode_field(poses[0]['NormalPoseDeltas'][1]), bytes(12))
        self.assertEqual(warnings, [])
        self.assertEqual(len(infos), 1)
        self.assertIn('2 vertex(es), 2 normal entries', infos[0])

    def test_unmoving_object_missing_key_and_no_normals(self):
        warnings = []
        entry = self._entry([self._keys(), self._keys(moved=(3,), missing=True, object_index=1)], warnings=warnings)
        poses = entry['FacialPoses']
        self.assertEqual(len(warnings), 2)
        self.assertIn('no shape key for pose(s) 2', warnings[0])
        self.assertIn('moves no vertex', warnings[1])
        self.assertEqual(struct.unpack('>H', FieldCodec.decode_field(poses[0]['Vertices'])), (0,))
        self.assertEqual([FieldCodec.decode_field(d) for d in poses[0]['PoseDeltas']], [bytes(6)] * 2)
        self.assertEqual(struct.unpack('>H', FieldCodec.decode_field(poses[0]['NormalEntries'])), (0,))
        self.assertEqual(struct.unpack('>H', FieldCodec.decode_field(poses[1]['Vertices'])), (3,))
        # Nothing tilted: one pooled normal entry for the whole mesh.
        self.assertEqual(len(FieldCodec.decode_field(entry['NormalBufferData'])), 6)
        # A donor without normals writes no normal lists.
        self.donor.normal_format = None
        entry = self._entry([self._keys(moved=(1,), tilted=(1,))], loop_normals=None)
        self.assertNotIn('NormalBufferData', entry)
        self.assertNotIn('NormalEntries', entry['FacialPoses'][0])

    def test_facial_poses_round_trip_through_the_patcher(self):
        entry = self._entry([self._keys(moved=(2, 4), tilted=(4,))])
        with synthetic_donor.donor_environment(test_rigid_rebuild._with_normals) as env:
            data = env.reload()
            model = data['SluggiesModel']
            model['UseHammerspace'] = True
            section = test_rigid_rebuild._rigid_facial_section()
            model['FacialPoseData'] = test_skinned_rebuild._facial_data_from_section(section)
            model['TrailingSections'] = [
                {'HeaderFieldOffset': '0x18', 'OriginalPtr': '0x1000', 'Length': len(section), 'Data': _b64(section)},
            ]
            model['Submeshes'][RIGID]['RigidRebuild'] = entry
            main._validate_rigid_rebuilds(model)
            donor_header = bytearray(main.CloneHEADER(main.Donor.in_dat(env.model_offset)))
            struct.pack_into('>I', donor_header, 0x18, 0x1000)
            from unittest import mock
            with mock.patch.object(BlockAssembly, 'CloneHEADER', return_value=bytes(donor_header)):
                result = main.BuildModelBlock(data, main.SectionModes(gpl='build'), sluggie_path=env.sluggie_path)
            self.assertTrue(result.validation_report['valid'], result.validation_report.get('errors'))
            ptr7 = struct.unpack_from('>I', result.block, 0x18)[0]
            vertices, poses = test_skinned_rebuild._parse_facial_runs(result.block[ptr7:], 0)
            self.assertEqual(vertices, [2, 4])
            positions = FieldCodec.decode_field(entry['VertexBufferData'])
            self.assertEqual(poses[0], positions[12:18] + positions[24:30])

    def test_facial_warning_is_shared_with_the_body(self):
        self.assertIs(sre.facial_warning, rre.facial_warning)
        self.assertIn('no facial expressions', rre.facial_warning('head', self.donor, 0))
        self.assertIsNone(rre.facial_warning('head', self.donor, 0, carried=True))


# --- exporter glue (ExportSluggies.py) --------------------------------------------------

class _Mat(dict):
    def __init__(self, name, **props):
        super().__init__(props)
        self.name = name


def _obj(materials, comp_count=3, custom=False):
    props = {'SluggiesCustomSubmesh': True} if custom else {}
    return SimpleNamespace(
        name='obj', material_slots=[SimpleNamespace(material=m) for m in materials],
        get=props.get, __contains__=lambda key: key in props,
    )


class ExporterGlueTests(unittest.TestCase):
    def setUp(self):
        self.helpers = _load(EXPORTER_PATH, {
            '_find_new_materials', 'NEW_SURFACE_BODY_MESSAGE', '_empty_image_node_errors',
            '_partial_move_error', '_connected_image_texture_nodes', '_material_uses_nodes',
        }, {'struct': struct, '_to_bytes': lambda value: base64.b64decode(value), 'RigidRebuildExport': rre})
        self.rigid_sub = {'VertexBuffer': {'VertexBufferCompCount': 3},
                          'DisplayStates': [{'SurfaceId': 'sm1_ds5', 'FaceCount': 2}]}
        self.skinned_sub = {'VertexBuffer': {'VertexBufferCompCount': 6},
                            'DisplayStates': [{'SurfaceId': 'sm0_ds5', 'FaceCount': 2}, {'SurfaceId': 'sm0_ds6', 'FaceCount': 2}]}

    def test_new_surface_accepted_on_its_own_rigid_submesh_only(self):
        find = self.helpers['_find_new_materials']
        own = _Mat('brim', SurfaceId='sm1_new0', SluggiesNewSurface=True, SluggiesSurfaceOwner='sm1')
        foreign = _Mat('other', SurfaceId='sm2_new0', SluggiesNewSurface=True, SluggiesSurfaceOwner='sm2')
        donor = _Mat('cap', SurfaceId='sm1_ds5')
        self.assertEqual(find(_obj([donor, own]), self.rigid_sub, 1), [])
        self.assertEqual(find(_obj([donor, foreign]), self.rigid_sub, 1), [('other', 'belongs to sm2, not sm1')])
        # The body takes its own Add-material surfaces too (exported through
        # the body rebuild).
        body = _Mat('body_new', SurfaceId='sm0_new0', SluggiesNewSurface=True, SluggiesSurfaceOwner='sm0')
        self.assertEqual(find(_obj([body], comp_count=6), self.skinned_sub, 0), [])
        self.assertEqual(find(_obj([own], comp_count=6), self.skinned_sub, 0), [('brim', 'belongs to sm1, not sm0')])

    def test_empty_image_node_errors(self):
        node_with_image = SimpleNamespace(type='TEX_IMAGE', image=object(), inputs=())
        node_without = SimpleNamespace(type='TEX_IMAGE', image=None, inputs=())

        def material(name, nodes, **props):
            output = SimpleNamespace(type='OUTPUT_MATERIAL', is_active_output=True,
                                     inputs={'Surface': SimpleNamespace(links=[SimpleNamespace(from_node=n) for n in nodes])})
            mat = _Mat(name, **props)
            mat.use_nodes = True
            mat.node_tree = SimpleNamespace(nodes=[output] + list(nodes))
            return mat

        errors = self.helpers['_empty_image_node_errors']
        donor_ok = material('cap', [node_with_image], SurfaceId='sm1_ds5')
        donor_empty = material('cap2', [node_without], SurfaceId='sm1_ds6')
        donor_no_node = material('cap3', [], SurfaceId='sm1_ds7')
        new_no_node = material('brim', [], SurfaceId='sm1_new0', SluggiesNewSurface=True)
        self.assertEqual(errors([_obj([donor_ok, donor_no_node])]), [])
        found = errors([_obj([donor_empty, new_no_node])])
        self.assertEqual(len(found), 2)
        self.assertIn("'cap2' on obj has an Image Texture node without an image", found[0])
        self.assertIn("'brim' on obj has no image", found[1])

    def test_partial_move_error_on_the_body(self):
        partial = self.helpers['_partial_move_error']
        a, b = _Mat('a', SurfaceId='sm0_ds5'), _Mat('b', SurfaceId='sm0_ds6')
        surf_mat = {'sm0_ds5': a, 'sm0_ds6': b}

        def body(material_indices):
            obj = _obj([a, b])
            obj.data = SimpleNamespace(polygons=[SimpleNamespace(material_index=i) for i in material_indices])
            return obj

        states = self.skinned_sub['DisplayStates']
        self.assertIsNone(partial(body([0, 0, 1, 1]), states, surf_mat))      # unchanged
        self.assertIsNone(partial(body([1, 1, 1, 1]), states, surf_mat))      # complete move
        message = partial(body([0, 1, 1, 1]), states, surf_mat)
        self.assertIn("faces of surface 'sm0_ds5' were moved only partly", message)
        self.assertIn('rigid submeshes only', message)

    def test_execute_wiring(self):
        source = EXPORTER_PATH.read_text(encoding='utf-8')
        execute = source[source.index('    def execute(self, context):'):]
        self.assertLess(execute.index('_empty_image_node_errors('), execute.index('_rigid_rebuild_plan('))
        self.assertLess(execute.index('_rigid_rebuild_plan('), execute.index('ExportMode.model_level_reasons('))
        self.assertLess(execute.index('RigidRebuildExport.mode_reason('), execute.index('while True:'))
        self.assertIn('RigidRebuildExport.strip_in_place_edits(target_submesh)', execute)
        self.assertIn('target_submesh["RigidRebuild"] = entry', execute)
        self.assertIn('_partial_move_error(', execute)
        self.assertIn('_find_new_materials(obj, target_submesh, submesh_index)', execute)
        self.assertIn('both belong to', execute)
        # A rebuilt submesh never gets FaceSurfaceIdsEdited; the pop precedes the encode.
        self.assertLess(execute.index('target_submesh.pop("FaceSurfaceIdsEdited", None)\n            return True'),
                        execute.index('self._encode_face_surface_edits(run, obj, target_submesh, surf_mat)'))

    def test_texture_resolver_skips_new_surface_materials(self):
        helpers = _load(EXPORTER_PATH, {'_resolve_material_texture_changes', '_connected_image_texture_nodes',
                                        '_material_uses_nodes', '_template_signature', '_TEMPLATE_UNLENT_FIELDS'},
                        {'json': __import__('json'), 'os': __import__('os')})
        new_surface = _Mat('brim', SurfaceId='sm1_new0', SluggiesNewSurface=True)
        new_surface.use_nodes = False
        additions, assignments, changed = helpers['_resolve_material_texture_changes'](
            [(_obj([new_surface]), {})], [{'TextureIndex': 0, 'TextureFileName': 'a.png'}], 'tex',
        )
        self.assertEqual((additions, assignments, changed), ([], {}, []))


# --- importer glue (ImportSluggies.py) ---------------------------------------------------

class ImporterGlueTests(unittest.TestCase):
    def setUp(self):
        self.helpers = _load(IMPORTER_PATH, {
            '_submesh_owner_bones', '_surface_ranges_from_face_ids', '_rigid_rebuild_view', '_from_bytes',
            '_has_edited_data', 'GEO_ID_FREE', '_rigid_import_placement',
        }, {'struct': struct, 'FieldCodec': FieldCodec, '_to_bytes': FieldCodec.decode_field})

    def test_donor_object_stays_on_its_donor_bone(self):
        """User report 2026-10-07: after a Keep offset to bone move (no
        RigidRebuild), both cap objects imported on the new bone."""
        place = self.helpers['_rigid_import_placement']
        plain = {'VertexBuffer': {}}
        self.assertEqual(place(plain, 54, 54), (54, False))
        self.assertEqual(place(plain, 54, 7), (54, True))
        edited = {'VertexBuffer': {'VertexBufferDataEdited': 'x'}}
        self.assertEqual(place(edited, 54, 7), (54, True))
        self.assertEqual(place({'RigidRebuild': {'HostBoneId': 7}}, 54, 7), (54, True))
        self.assertEqual(place(plain, None, None), (None, False))

    def test_owner_bones_follow_geo_id_edited(self):
        owners = self.helpers['_submesh_owner_bones']
        bones = [{'BoneId': 5, 'GeoId': 1, 'Skinned': False}, {'BoneId': 7, 'GeoId': 0, 'Skinned': True}]
        self.assertEqual(owners(bones, 1), (5, 5))
        bones[0]['GeoIdEdited'] = 0xFFFF
        bones[1]['GeoIdEdited'] = 1
        self.assertEqual(owners(bones, 1), (5, 7))
        self.assertEqual(owners(bones, 0), (None, None))

    def test_face_runs_keep_one_slot_per_surface(self):
        ranges = self.helpers['_surface_ranges_from_face_ids'](['a', 'a', 'b', 'a'])
        self.assertEqual(ranges, [('a', 0, 2), ('b', 2, 1), ('a', 3, 1)])

    def test_rigid_rebuild_view_promotes_the_entry(self):
        faces = struct.pack('>6H', 0, 1, 2, 0, 2, 3)
        rebuild = {
            'HostBoneId': 7, 'VertexBufferData': _b64(bytes(24)), 'FacesCount': 2, 'FacesData': _b64(faces),
            'UVChannels': [{'UVChannelIndex': 0, 'UVChannelData': _b64(bytes(8)), 'UVFacesData': _b64(faces)}],
            'NormalBufferData': _b64(bytes(6)), 'NormalFacesData': _b64(faces),
            'ColorChannelData': _b64(bytes(2)), 'ColorFacesData': _b64(faces),
            'FaceSurfaceTable': ['sm1_ds5', 'sm1_new0'], 'FaceSurfaceIndices': _b64(struct.pack('>2H', 1, 0)),
        }
        sub = {
            'RigidRebuild': rebuild, 'FacesCount': 6, 'FacesData': 'donor', 'FacesDataEdited': 'stale',
            'VertexBuffer': {'VertexBufferData': 'donor', 'VertexBufferDataEdited': 'stale'},
            'NormalBuffer': {'NormalBufferData': 'donor', 'NormalFacesData': 'donor'},
            'ColorChannels': [{'ColorChannelData': 'donor', 'ColorFacesData': 'donor'}],
            'UVChannels': [{'UVChannelIndex': 0, 'UVChannelData': 'donor', 'UVFacesData': 'donor', 'UVChannelDataEdited': 'stale'}],
        }
        self.assertTrue(self.helpers['_has_edited_data'](sub))
        view = self.helpers['_rigid_rebuild_view'](dict(sub), rebuild)
        self.assertEqual(view['FacesCount'], 2)
        self.assertEqual(view['FacesData'], rebuild['FacesData'])
        self.assertEqual(view['VertexBuffer'], {'VertexBufferData': rebuild['VertexBufferData']})
        self.assertNotIn('FacesDataEdited', view)
        self.assertEqual(view['NormalBuffer']['NormalFacesData'], rebuild['NormalFacesData'])
        self.assertEqual(view['ColorChannels'][0]['ColorChannelData'], rebuild['ColorChannelData'])
        self.assertEqual(view['UVChannels'][0]['UVChannelData'], rebuild['UVChannels'][0]['UVChannelData'])
        self.assertNotIn('UVChannelDataEdited', view['UVChannels'][0])
        self.assertEqual(view['_FaceSurfaceIds'], ['sm1_new0', 'sm1_ds5'])
        self.assertEqual(FieldCodec.decode_field(view['FaceTextureIndices']), bytes(4))

    def test_import_operator_wiring(self):
        source = IMPORTER_PATH.read_text(encoding='utf-8')
        self.assertIn('face_surface_ids=face_surface_ids', source)
        self.assertIn('_new_surface_materials(', source)
        self.assertIn('_apply_nonskinned_transform(edit_obj, i, bone_list, abs_bone_mats, effective_owner)', source)
        self.assertIn("def add_vertex_groups(obj, submesh_index, bone_list, arm_obj, owner_bone_id=None, influences=None)", source)


if __name__ == '__main__':
    unittest.main()


class CarryUnselectedRebuildTests(unittest.TestCase):
    """A RigidRebuild left on a submesh this export does not include keeps
    its bone move and its PNG (user report 2026-10-07: Mario's cap rebuilt
    onto bone 31 with a new-PNG surface lost both when only a new custom
    submesh was exported, and the patcher refused the file)."""

    def _model(self):
        return {
            'BoneHierarchy': [
                {'BoneId': 54, 'GeoIdRaw': 1, 'Skinned': False},
                {'BoneId': 31, 'GeoIdRaw': 0xFFFF, 'Skinned': True},
                {'BoneId': 52, 'GeoIdRaw': 0xFFFF, 'Skinned': True},
            ],
            'Submeshes': [{}, {'MeshName': 'cap', 'RigidRebuild': {
                'HostBoneId': 31,
                'NewSurfaces': [{'SurfaceKey': 'sm1_new0', 'TemplateSource': 'builtin:rigid_spec_v1',
                                 'TextureAssignment': {'AdditionalTextureFileName': 'cap.png'}}],
            }}],
            'CustomSubmeshes': [{'CustomSubmeshId': 'custom0', 'HostBoneId': 52}],
        }

    def _geo(self, model):
        return {b['BoneId']: b.get('GeoIdEdited') for b in model['BoneHierarchy']}

    def test_bone_move_and_png_are_kept(self):
        model = self._model()
        previous = [{'TextureFileName': 'cap.png', 'TemplateTextureIndex': 0}]
        result = rre.carry_unselected_rebuilds(model, [0], previous)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.additions, previous)
        self.assertEqual(self._geo(model), {54: 0xFFFF, 31: 1, 52: None})
        self.assertIn('kept its earlier rigid rebuild', result.messages[0])

    def test_selected_submesh_is_left_to_the_export(self):
        model = self._model()
        result = rre.carry_unselected_rebuilds(model, [0, 1], [])
        self.assertEqual((result.additions, result.messages, result.errors), ([], [], []))
        self.assertEqual(self._geo(model), {54: None, 31: None, 52: None})

    def test_lost_png_is_recovered_or_reported(self):
        model = self._model()
        self.assertIn('no longer lists', rre.carry_unselected_rebuilds(model, [0], []).errors[0])
        result = rre.carry_unselected_rebuilds(self._model(), [0], [], lambda name, source: 3)
        self.assertEqual(result.additions, [{'TextureFileName': 'cap.png', 'TemplateTextureIndex': 3}])
        result = rre.carry_unselected_rebuilds(self._model(), [0], [], lambda name, source: None)
        self.assertEqual(len(result.errors), 1)

    def test_host_bone_taken_in_this_export_is_an_error(self):
        model = self._model()
        model['CustomSubmeshes'][0]['HostBoneId'] = 31
        result = rre.carry_unselected_rebuilds(model, [0], [{'TextureFileName': 'cap.png'}])
        self.assertIn("custom submesh 'custom0'", result.errors[0])
        model = self._model()
        model['BoneHierarchy'][1]['GeoIdEdited'] = 2
        result = rre.carry_unselected_rebuilds(model, [0], [{'TextureFileName': 'cap.png'}])
        self.assertIn('gives to submesh 2', result.errors[0])

    def test_rebuild_on_its_own_bone_writes_no_geo_id(self):
        model = self._model()
        model['Submeshes'][1]['RigidRebuild']['HostBoneId'] = 54
        result = rre.carry_unselected_rebuilds(model, [0], [{'TextureFileName': 'cap.png'}])
        self.assertEqual(result.errors, [])
        self.assertEqual(self._geo(model), {54: None, 31: None, 52: None})

    def test_execute_carries_before_writing_the_texture_list(self):
        source = EXPORTER_PATH.read_text(encoding='utf-8')
        carry = source.index('RigidRebuildExport.carry_unselected_rebuilds(')
        self.assertLess(source.index('encode_unskinned_bone_reassignments(candidates, data, warnings)'), carry)
        self.assertLess(carry, source.index('data["SluggiesModel"]["AdditionalTextureDescriptors"] = additions'))
        self.assertIn('custom_additions + new_surface_additions + carried.additions', source)
