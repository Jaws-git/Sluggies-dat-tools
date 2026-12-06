import ast
import json
import os
import pathlib
import sys
import struct
import tempfile
import unittest
from types import SimpleNamespace


ROOT_DIR = pathlib.Path(__file__).resolve().parents[2]
if str(pathlib.Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import addon_sources  # noqa: E402
IMPORTER_PATH = addon_sources.IMPORT
EXPORTER_PATH = addon_sources.EXPORT
ADDON_INIT_PATH = ROOT_DIR / 'BlenderAddonSrc' / '__init__.py'

if str(ROOT_DIR / 'BlenderAddonSrc') not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / 'BlenderAddonSrc'))
import FieldCodec  # noqa: E402  (bpy-free; the exec'd add-on helpers use it)
import TextureSlotsCore  # noqa: E402  (bpy-free, likewise)
import ModelCheckCore  # noqa: E402  (bpy-free, likewise)
import TextureConvert  # noqa: E402  (bpy-free, likewise)
import CustomSubmeshExport  # noqa: E402  (bpy-free, likewise)


def _load_helper(path, name):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == name
    )
    module = ast.Module(body=[helper], type_ignores=[])
    namespace = {}
    exec(compile(module, str(path), 'exec'), namespace)
    return namespace[name]


def _load_metadata_helper():
    return _load_helper(IMPORTER_PATH, '_set_surface_material_metadata')


def _load_assignment_helpers():
    tree = ast.parse(EXPORTER_PATH.read_text(encoding='utf-8'))
    names = {
        '_effective_type7_modes',
        '_encode_face_surface_assignment',
    }
    helpers = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    module = ast.Module(body=helpers, type_ignores=[])
    namespace = {
        'struct': struct,
        '_from_bytes': lambda value, _use_compression: list(value),
    }
    exec(compile(module, str(EXPORTER_PATH), 'exec'), namespace)
    return namespace


def _load_texture_helpers():
    tree = ast.parse(EXPORTER_PATH.read_text(encoding='utf-8'))
    names = {
        '_connected_image_texture_nodes',
        '_material_uses_nodes',
        '_resolve_material_texture_changes',
        '_resolve_export_texture_context',
        '_partner_added_texture_descriptors',
        '_custom_submesh_texture_layer',
        '_custom_submesh_template_texture_index',
        '_plan_external_texture_copy',
        '_resolve_custom_submesh_texture_changes',
        '_template_signature',
    }
    helpers = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
        or isinstance(node, ast.Assign)
        and any(getattr(t, 'id', None) == '_TEMPLATE_UNLENT_FIELDS' for t in node.targets)
    ]
    module = ast.Module(body=helpers, type_ignores=[])
    namespace = {
        'json': __import__('json'), 'os': os, 'FieldCodec': FieldCodec,
        'TextureSlotsCore': TextureSlotsCore, 'ModelCheckCore': ModelCheckCore,
        'TextureConvert': TextureConvert, 'CustomSubmeshExport': CustomSubmeshExport,
    }
    exec(compile(module, str(EXPORTER_PATH), 'exec'), namespace)
    return namespace


def _load_inplace_normal_helper():
    helper = _load_helper(EXPORTER_PATH, '_apply_inplace_normal_edits')
    helper.__globals__.update({
        'encode_normal_edits': lambda *_args, **_kwargs: None,
        '_to_bytes': lambda value: bytes(value),
    })
    return helper


def _load_color_roundtrip_helpers():
    """Load the import/export color accessors plus the exporter's quantizer."""
    import_helper = _load_helper(IMPORTER_PATH, '_set_loop_color')
    tree = ast.parse(EXPORTER_PATH.read_text(encoding='utf-8'))
    names = {'_get_loop_color', '_encode_color_entry', 'encode_color_edits', '_per_loop_buffer'}
    helpers = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'CustomSubmeshExport', ROOT_DIR / 'BlenderAddonSrc' / 'CustomSubmeshExport.py',
    )
    custom_submesh_export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(custom_submesh_export)
    namespace = {
        'struct': struct,
        '_from_bytes': lambda value, _use_compression=True: list(value),
        'CustomSubmeshExport': custom_submesh_export,
    }
    exec(compile(ast.Module(body=helpers, type_ignores=[]), str(EXPORTER_PATH), 'exec'),
         namespace)
    namespace['_set_loop_color'] = import_helper
    return namespace


def _srgb_encode(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def _srgb_decode(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


class _FakeByteColorEntry:
    """Models a Blender BYTE_COLOR attribute entry.

    Storage is 8-bit. ``color_srgb`` maps straight onto the stored bytes;
    ``color`` applies the sRGB<->scene-linear conversion on top of that same
    8-bit storage, which is where the round-trip precision is lost.
    """

    def __init__(self):
        self.stored = [0, 0, 0, 255]

    @property
    def color_srgb(self):
        return tuple(v / 255.0 for v in self.stored)

    @color_srgb.setter
    def color_srgb(self, rgba):
        self.stored = [round(max(0.0, min(1.0, c)) * 255) for c in rgba]

    @property
    def color(self):
        return tuple(_srgb_decode(v / 255.0) for v in self.stored)

    @color.setter
    def color(self, rgba):
        self.stored = [
            round(max(0.0, min(1.0, _srgb_encode(max(0.0, min(1.0, c))))) * 255)
            for c in rgba
        ]


class _FakeColorAttribute:
    def __init__(self, name, count):
        self.name = name
        self.data = [_FakeByteColorEntry() for _ in range(count)]


class ColorRoundTripTests(unittest.TestCase):
    """Plan 3.3: an untouched color attribute must re-export byte-for-byte.

    Going through ``.color`` re-quantizes in a different transfer curve, so 73
    of the 256 byte values come back shifted by one and every export of an
    unedited model reports a spurious color edit.
    """

    QUANT_RGBA8 = 0x50

    def _roundtrip_bytes(self, helpers, accessor):
        donor = list(range(256))
        entry = _FakeByteColorEntry()
        out = []
        for value in donor:
            level = value / 255.0
            setattr(entry, accessor, (level, level, level, 1.0))
            recovered = getattr(entry, accessor)
            out.append(helpers['_encode_color_entry'](self.QUANT_RGBA8, recovered)[0])
        return donor, out

    def test_linear_color_accessor_would_lose_byte_values(self):
        helpers = _load_color_roundtrip_helpers()
        donor, out = self._roundtrip_bytes(helpers, 'color')
        self.assertNotEqual(donor, out, 'fixture no longer models the lossy path')

    def test_srgb_accessor_round_trips_every_byte_value(self):
        helpers = _load_color_roundtrip_helpers()
        donor, out = self._roundtrip_bytes(helpers, 'color_srgb')
        self.assertEqual(donor, out)

    def test_untouched_channel_round_trips_through_import_and_export(self):
        helpers = _load_color_roundtrip_helpers()
        donor_entries = [
            (0, 0, 0, 255), (75, 83, 200, 255), (128, 129, 130, 64), (255, 255, 255, 255),
        ]
        loop_count = len(donor_entries)
        attribute = _FakeColorAttribute('color0', loop_count)
        for loop, rgba in enumerate(donor_entries):
            helpers['_set_loop_color'](
                attribute.data[loop], tuple(c / 255.0 for c in rgba)
            )

        mesh = SimpleNamespace(color_attributes=[attribute])
        obj = SimpleNamespace(name='body', data=mesh)
        encoded, _faces = helpers['encode_color_edits'](
            obj,
            {'ColorChannelIndex': 0, 'ColorChannelQuantizeInfo': self.QUANT_RGBA8},
            list(range(loop_count)),
            use_compression=False,
        )

        expected = [c for rgba in donor_entries for c in rgba]
        self.assertEqual(list(encoded), expected)


class _FakeUi:
    def __init__(self):
        self.values = {}

    def update(self, **values):
        self.values.update(values)


class _FakeMaterial(dict):
    def __init__(self, name='material'):
        super().__init__()
        self.name = name
        self.ui = {}

    def id_properties_ui(self, name):
        return self.ui.setdefault(name, _FakeUi())


class _FakeInputs:
    def __init__(self, **sockets):
        self._sockets = sockets

    def __getitem__(self, name):
        return self._sockets[name]

    def __iter__(self):
        return iter(self._sockets.values())


def _node(node_type, **inputs):
    return SimpleNamespace(type=node_type, inputs=_FakeInputs(**inputs))


def _link(from_node):
    return SimpleNamespace(from_node=from_node)


def _socket(*nodes):
    return SimpleNamespace(links=[_link(node) for node in nodes])


def _material_graph(name, surface_id, texture_index, images, disconnected=()):
    image_nodes = [
        SimpleNamespace(
            type='TEX_IMAGE',
            inputs=_FakeInputs(),
            image=SimpleNamespace(filepath=str(image_path), filepath_raw=''),
        )
        for image_path in images
    ]
    shader = _node('BSDF_DIFFUSE', Color=_socket(*image_nodes))
    output = _node('OUTPUT_MATERIAL', Surface=_socket(shader))
    output.is_active_output = True
    material = _FakeMaterial(name)
    material.update(SurfaceId=surface_id, TextureIndex=texture_index)
    material.use_nodes = True
    material.node_tree = SimpleNamespace(
        nodes=[output, shader, *image_nodes, *disconnected]
    )
    return material


class BlenderMaterialMetadataTests(unittest.TestCase):
    def test_inplace_extended_normals_skip_incompatible_loop_mapping(self):
        normal_buffer = {
            'NormalFacesData': bytes(6),
            'NormalBufferDataEdited': 'stale-data',
            'NormalFacesDataEdited': 'stale-faces',
        }
        errors = []

        _load_inplace_normal_helper()(
            SimpleNamespace(name='body'),
            normal_buffer,
            list(range(6)),
            errors,
        )

        self.assertNotIn('NormalBufferDataEdited', normal_buffer)
        self.assertNotIn('NormalFacesDataEdited', normal_buffer)
        # Reported at ERROR level: the export completes but the user's normal
        # edits are silently absent from it unless this is made loud.
        self.assertEqual(len(errors), 1)
        self.assertIn('normal edits not exported', errors[0])

    def test_type1_surface_exposes_raw_shader_mode(self):
        material = _FakeMaterial()

        _load_metadata_helper()(material, {
            'DisplayStateId': 1,
            'ShaderMode': '11110001',
        })

        self.assertEqual(material['DisplayStateId'], 1)
        self.assertEqual(material['ShaderMode'], '11110001')
        self.assertIn(
            'only Type-7 shader-mode edits are exported',
            material.ui['ShaderMode'].values['description'],
        )

    def test_type7_surface_exposes_editable_shader_mode(self):
        material = _FakeMaterial()

        _load_metadata_helper()(material, {
            'DisplayStateId': 7,
            'ShaderMode': 'Spec',
        })

        self.assertEqual(material['ShaderMode'], 'Spec')
        self.assertIn(
            'Editable Type-7 shader mode',
            material.ui['ShaderMode'].values['description'],
        )

    def test_type1_draw_batch_inherits_preceding_type7_mode(self):
        effective_modes = _load_helper(EXPORTER_PATH, '_effective_type7_modes')

        self.assertEqual(effective_modes([
            {'DisplayStateId': 1, 'ShaderMode': '11110000'},
            {'DisplayStateId': 7, 'ShaderMode': 'Spec'},
            {'DisplayStateId': 1, 'ShaderMode': '11110001'},
        ]), [None, 'Spec', 'Spec'])

    def test_export_accepts_type1_batch_moving_to_inherited_type7_surface(self):
        encode = _load_assignment_helpers()['_encode_face_surface_assignment']
        display_states = [
            {'SurfaceId': 'ds0', 'DisplayStateId': 1, 'ShaderMode': '11110000', 'FaceCount': 0},
            {'SurfaceId': 'ds1', 'DisplayStateId': 7, 'ShaderMode': 'Spec', 'FaceCount': 1},
            {'SurfaceId': 'ds2', 'DisplayStateId': 1, 'ShaderMode': '11110001', 'FaceCount': 1},
        ]
        material = {'SurfaceId': 'ds1'}
        obj = SimpleNamespace(
            name='mesh',
            material_slots=[SimpleNamespace(material=material)],
            data=SimpleNamespace(polygons=[
                SimpleNamespace(index=0, material_index=0),
                SimpleNamespace(index=1, material_index=0),
            ]),
        )

        encoded, changed = encode(obj, display_states, {}, False, [])

        self.assertTrue(changed)
        self.assertEqual(encoded, [0, 1, 0, 1])

    def test_export_accepts_type7_batch_moving_to_later_inheriting_type1_surface(self):
        encode = _load_assignment_helpers()['_encode_face_surface_assignment']
        display_states = [
            {'SurfaceId': 'ds0', 'DisplayStateId': 1, 'ShaderMode': '11110000', 'FaceCount': 0},
            {'SurfaceId': 'ds1', 'DisplayStateId': 7, 'ShaderMode': 'Spec', 'FaceCount': 1},
            {'SurfaceId': 'ds2', 'DisplayStateId': 1, 'ShaderMode': '11110001', 'FaceCount': 1},
        ]
        material = {'SurfaceId': 'ds2'}
        obj = SimpleNamespace(
            name='mesh',
            material_slots=[SimpleNamespace(material=material)],
            data=SimpleNamespace(polygons=[
                SimpleNamespace(index=0, material_index=0),
                SimpleNamespace(index=1, material_index=0),
            ]),
        )

        encoded, changed = encode(obj, display_states, {}, False, [])

        self.assertTrue(changed)
        self.assertEqual(encoded, [0, 2, 0, 2])

    def test_export_rejects_hand_role_to_spec_conversion(self):
        encode = _load_assignment_helpers()['_encode_face_surface_assignment']
        display_states = [
            {'SurfaceId': 'right', 'DisplayStateId': 7, 'ShaderMode': 'RhSp', 'FaceCount': 1},
            {'SurfaceId': 'body', 'DisplayStateId': 7, 'ShaderMode': 'Spec', 'FaceCount': 1},
        ]
        material = {'SurfaceId': 'body'}
        obj = SimpleNamespace(
            name='mesh',
            material_slots=[SimpleNamespace(material=material)],
            data=SimpleNamespace(polygons=[
                SimpleNamespace(index=0, material_index=0),
                SimpleNamespace(index=1, material_index=0),
            ]),
        )

        with self.assertRaisesRegex(ValueError, 'shader modes differ'):
            encode(obj, display_states, {}, False, [])


class BlenderMaterialTextureTests(unittest.TestCase):
    def setUp(self):
        helpers = _load_texture_helpers()
        self.connected_nodes = helpers['_connected_image_texture_nodes']
        self.resolve_changes = helpers['_resolve_material_texture_changes']
        self.resolve_context = helpers['_resolve_export_texture_context']

    @staticmethod
    def _object(*materials):
        return SimpleNamespace(
            material_slots=[SimpleNamespace(material=material) for material in materials]
        )

    def test_counts_only_image_nodes_connected_to_active_output(self):
        connected = SimpleNamespace(type='TEX_IMAGE', inputs=_FakeInputs(), image=None)
        disconnected = SimpleNamespace(type='TEX_IMAGE', inputs=_FakeInputs(), image=None)
        material = _material_graph('body', 'sm0_ds1', 0, [], (disconnected,))
        shader = material.node_tree.nodes[1]
        shader.inputs = _FakeInputs(Color=_socket(connected))
        material.node_tree.nodes.append(connected)

        self.assertEqual(self.connected_nodes(material), [connected])

    def test_one_image_node_linked_twice_counts_once(self):
        # Blender returns a fresh wrapper per link.from_node read; the
        # wrappers share as_pointer().
        def wrapper():
            return SimpleNamespace(type='TEX_IMAGE', inputs=_FakeInputs(), image=None,
                                   as_pointer=lambda: 0x1234)
        material = _material_graph('eyes', 'sm0_ds1', 0, [])
        shader = material.node_tree.nodes[1]
        shader.inputs = _FakeInputs(Color=_socket(wrapper()), Alpha=_socket(wrapper()))

        self.assertEqual(len(self.connected_nodes(material)), 1)

    def test_zero_connected_images_is_unchanged(self):
        material = _material_graph('body', 'sm0_ds1', 0, [])
        obj = self._object(material)
        additions, assignments, changed = self.resolve_changes(
            [(obj, {})],
            [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
            'unused',
        )
        self.assertEqual((additions, assignments, changed), ([], {}, []))

    def test_existing_donor_filename_is_rebind(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            pathlib.Path(temp_dir, '1.png').write_bytes(b'png')
            material = _material_graph(
                'body', 'sm0_ds1', 0, [pathlib.Path(temp_dir, '1.png')]
            )
            additions, assignments, changed = self.resolve_changes(
                [(self._object(material), {})],
                [
                    {'TextureIndex': 0, 'TextureFileName': '0.png'},
                    {'TextureIndex': 1, 'TextureFileName': '1.png'},
                ],
                temp_dir,
            )
        self.assertEqual(additions, [])
        self.assertEqual(assignments, {'sm0_ds1': 1})
        self.assertEqual(changed, ['body'])

    def test_original_donor_filename_is_unchanged(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            pathlib.Path(temp_dir, '0.png').write_bytes(b'png')
            material = _material_graph(
                'body', 'sm0_ds1', 0, [pathlib.Path(temp_dir, '0.png')]
            )
            result = self.resolve_changes(
                [(self._object(material), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                temp_dir,
            )
        self.assertEqual(result, ([], {}, []))

    def test_new_filename_on_several_materials_is_appended_once(self):
        """One PNG on several surfaces must not be encoded and stored once per
        surface (Tiny Kong, 2026-09-27: four 512 KB copies of one image)."""
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = pathlib.Path(temp_dir, 'new.png')
            image_path.write_bytes(b'png')
            first = _material_graph('body', 'sm0_ds1', 0, [image_path])
            second = _material_graph('hand', 'sm0_ds2', 0, [image_path])
            additions, assignments, changed = self.resolve_changes(
                [(self._object(first, second), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                temp_dir,
            )
        self.assertEqual(additions, [
            {'TextureFileName': 'new.png', 'TemplateTextureIndex': 0},
        ])
        self.assertEqual(assignments, {'sm0_ds1': 1, 'sm0_ds2': 1})
        self.assertEqual(changed, ['body', 'hand'])

    def test_same_filename_shares_across_templates_with_identical_format(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = pathlib.Path(temp_dir, 'new.png')
            image_path.write_bytes(b'png')
            first = _material_graph('body', 'sm0_ds1', 0, [image_path])
            second = _material_graph('hand', 'sm0_ds2', 1, [image_path])
            additions, assignments, _changed = self.resolve_changes(
                [(self._object(first, second), {})],
                [
                    {'TextureIndex': 0, 'TextureFileName': '0.png', 'Format': 14,
                     'Width': 512, 'Height': 512},
                    {'TextureIndex': 1, 'TextureFileName': '1.png', 'Format': 14,
                     'Width': 64, 'Height': 64},
                ],
                temp_dir,
            )
        self.assertEqual(additions, [
            {'TextureFileName': 'new.png', 'TemplateTextureIndex': 0},
        ])
        self.assertEqual(assignments, {'sm0_ds1': 2, 'sm0_ds2': 2})

    def test_same_filename_under_different_formats_is_appended_per_format(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = pathlib.Path(temp_dir, 'new.png')
            image_path.write_bytes(b'png')
            first = _material_graph('body', 'sm0_ds1', 0, [image_path])
            second = _material_graph('hand', 'sm0_ds2', 1, [image_path])
            additions, assignments, _changed = self.resolve_changes(
                [(self._object(first, second), {})],
                [
                    {'TextureIndex': 0, 'TextureFileName': '0.png', 'Format': 14},
                    {'TextureIndex': 1, 'TextureFileName': '1.png', 'Format': 5},
                ],
                temp_dir,
            )
        self.assertEqual(additions, [
            {'TextureFileName': 'new.png', 'TemplateTextureIndex': 0},
            {'TextureFileName': 'new.png', 'TemplateTextureIndex': 1},
        ])
        self.assertEqual(assignments, {'sm0_ds1': 2, 'sm0_ds2': 3})

    def test_missing_model_local_png_is_rejected(self):
        material = _material_graph('body', 'sm0_ds1', 0, ['elsewhere/new.png'])
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, 'must exist in the resolved tex folder'):
                self.resolve_changes(
                    [(self._object(material), {})],
                    [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                    temp_dir,
                )

    def test_png_outside_tex_is_planned_as_copy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir = pathlib.Path(temp_dir, 'tex')
            tex_dir.mkdir()
            tex_dir.joinpath('0.png').write_bytes(b'donor')
            outside = pathlib.Path(temp_dir, 'new.png')
            outside.write_bytes(b'png')
            # Same name as the donor PNG, other bytes: takes a free name.
            edited = pathlib.Path(temp_dir, 'edited', '0.png')
            edited.parent.mkdir()
            edited.write_bytes(b'edited')
            body = _material_graph('body', 'sm0_ds1', 0, [outside])
            hand = _material_graph('hand', 'sm0_ds2', 0, [edited])
            planned = {}
            additions, assignments, _changed = self.resolve_changes(
                [(self._object(body, hand), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
                planned_copies=planned,
            )
        self.assertEqual(planned, {'new.png': str(outside), '0_1.png': str(edited)})
        self.assertEqual(additions, [
            {'TextureFileName': 'new.png', 'TemplateTextureIndex': 0},
            {'TextureFileName': '0_1.png', 'TemplateTextureIndex': 0},
        ])
        self.assertEqual(assignments, {'sm0_ds1': 1, 'sm0_ds2': 2})

    def test_missing_png_is_not_checked_when_reimport_is_disabled(self):
        material = _material_graph('body', 'sm0_ds1', 0, ['missing/0.png'])

        result = self.resolve_changes(
            [(self._object(material), {})],
            [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
            'missing/tex',
            validate_texture_files=False,
        )

        self.assertEqual(result, ([], {}, []))

    def test_lowpoly_context_uses_paired_main_model_tex_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            parent = pathlib.Path(temp_dir)
            lowpoly_dir = parent / '78711424_L_mario.gpl'
            main_dir = parent / '78277664_mario.gpl'
            lowpoly_dir.mkdir()
            (main_dir / 'tex').mkdir(parents=True)
            lowpoly_path = lowpoly_dir / '78711424_L_mario.gpl.sluggie'
            lowpoly_path.write_text('{}', encoding='utf-8')
            descriptors = [{'TextureIndex': 0, 'TextureFileName': 'body.png'}]
            image_path = main_dir / 'tex' / 'body.png'
            image_path.write_bytes(b'png')
            (main_dir / '78277664_mario.gpl.sluggie').write_text(
                __import__('json').dumps({
                    'SluggiesModel': {'TextureDescriptors': descriptors},
                }),
                encoding='utf-8',
            )

            resolved_descriptors, tex_dir, owns_textures = self.resolve_context(
                str(lowpoly_path),
                {'TextureDescriptors': []},
            )
            material = _material_graph('body', 'sm0_ds1', 0, [image_path])
            changes = self.resolve_changes(
                [(self._object(material), {})],
                resolved_descriptors,
                tex_dir,
            )

        self.assertEqual(resolved_descriptors, descriptors)
        self.assertEqual(tex_dir, str(main_dir / 'tex'))
        self.assertFalse(owns_textures)
        self.assertEqual(changes, ([], {}, []))

    def _lowpoly_pair(self, parent, additions):
        lowpoly_dir = parent / '314772416_L_yoshi.gpl'
        main_dir = parent / '314420544_yoshi.gpl'
        lowpoly_dir.mkdir()
        (main_dir / 'tex').mkdir(parents=True)
        lowpoly_path = lowpoly_dir / '314772416_L_yoshi.gpl.sluggie'
        lowpoly_path.write_text('{}', encoding='utf-8')
        (main_dir / '314420544_yoshi.gpl.sluggie').write_text(
            __import__('json').dumps({'SluggiesModel': {
                'TextureDescriptors': [
                    {'TextureIndex': 0, 'TextureFileName': 'body.png'},
                    {'TextureIndex': 1, 'TextureFileName': 'eyes.png'},
                ],
                'AdditionalTextureDescriptors': additions,
            }}),
            encoding='utf-8',
        )
        return lowpoly_path, main_dir

    def test_lowpoly_context_includes_main_model_added_textures(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            lowpoly_path, main_dir = self._lowpoly_pair(pathlib.Path(temp_dir), [
                {'TextureFileName': 'libloshi.png', 'TemplateTextureIndex': 1},
                {'TextureFileName': 'other.png', 'TemplateTextureIndex': 0},
            ])
            resolved, tex_dir, owns_textures = self.resolve_context(
                str(lowpoly_path), {'TextureDescriptors': []},
            )
        self.assertFalse(owns_textures)
        self.assertEqual(tex_dir, str(main_dir / 'tex'))
        self.assertEqual(resolved[2:], [
            {'TextureIndex': 2, 'TextureFileName': 'libloshi.png'},
            {'TextureIndex': 3, 'TextureFileName': 'other.png'},
        ])

    def test_lowpoly_context_pairs_with_the_main_variant_of_the_same_name(self):
        # A main model variant saved under a new name next to the exported file.
        with tempfile.TemporaryDirectory() as temp_dir:
            parent = pathlib.Path(temp_dir)
            lowpoly_path, main_dir = self._lowpoly_pair(parent, [])
            (main_dir / '314420544_yoshi_red.gpl.sluggie').write_text(json.dumps({'SluggiesModel': {
                'TextureDescriptors': [{'TextureIndex': 0, 'TextureFileName': 'body.png'},
                                       {'TextureIndex': 1, 'TextureFileName': 'eyes.png'}],
                'AdditionalTextureDescriptors': [{'TextureFileName': 'red.png', 'TemplateTextureIndex': 0}],
            }}), encoding='utf-8')
            exported, _tex_dir, _owns = self.resolve_context(str(lowpoly_path), {'TextureDescriptors': []})
            variant_low = lowpoly_path.parent / '314772416_L_yoshi_red.gpl.sluggie'
            variant_low.write_text('{}', encoding='utf-8')
            variant, _tex_dir, _owns = self.resolve_context(str(variant_low), {'TextureDescriptors': []})
        self.assertEqual(len(exported), 2)
        self.assertEqual(variant[2:], [{'TextureIndex': 2, 'TextureFileName': 'red.png'}])

    def test_lowpoly_context_skips_added_textures_with_repeated_names(self):
        # The patcher merges repeated names, renumbering later additions.
        with tempfile.TemporaryDirectory() as temp_dir:
            lowpoly_path, _main_dir = self._lowpoly_pair(pathlib.Path(temp_dir), [
                {'TextureFileName': 'a.png', 'TemplateTextureIndex': 1},
                {'TextureFileName': 'a.png', 'TemplateTextureIndex': 0},
            ])
            resolved, _tex_dir, _owns = self.resolve_context(
                str(lowpoly_path), {'TextureDescriptors': []},
            )
        self.assertEqual(len(resolved), 2)

    def test_lowpoly_donor_material_on_added_texture_is_still_a_change(self):
        # A donor L material moved onto an added texture is a retarget, which
        # the export refuses for models that own no TEX section.
        with tempfile.TemporaryDirectory() as temp_dir:
            lowpoly_path, main_dir = self._lowpoly_pair(pathlib.Path(temp_dir), [
                {'TextureFileName': 'libloshi.png', 'TemplateTextureIndex': 1},
            ])
            image_path = main_dir / 'tex' / 'libloshi.png'
            image_path.write_bytes(b'png')
            resolved, tex_dir, _owns = self.resolve_context(
                str(lowpoly_path), {'TextureDescriptors': []},
            )
            material = _material_graph('body', 'sm0_ds1', 0, [image_path])
            changes = self.resolve_changes(
                [(self._object(material), {})], resolved, tex_dir,
            )
        self.assertEqual(changes, ([], {'sm0_ds1': 2}, ['body']))

    def test_unreadable_non_png_image_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = pathlib.Path(temp_dir, 'new.jpg')
            image_path.write_bytes(b'jpg')
            material = _material_graph('body', 'sm0_ds1', 0, [image_path])
            with self.assertRaisesRegex(
                    ValueError, 'image must be a PNG, JPEG, TGA, WEBP or BMP: new.jpg is not an image'):
                self.resolve_changes(
                    [(self._object(material), {})],
                    [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                    temp_dir,
                )

    def test_unsupported_format_is_rejected(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = pathlib.Path(temp_dir, 'new.tif')
            Image.new('RGB', (4, 4)).save(image_path, 'TIFF')
            material = _material_graph('body', 'sm0_ds1', 0, [image_path])
            with self.assertRaisesRegex(ValueError, 'new.tif is a TIFF image'):
                self.resolve_changes(
                    [(self._object(material), {})],
                    [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                    temp_dir, planned_copies={},
                )

    def test_multiple_connected_images_uses_exact_error(self):
        material = _material_graph(
            'body', 'sm0_ds1', 0, ['first.png', 'second.png']
        )
        with self.assertRaisesRegex(
            ValueError,
            '^Multiple textures in one material are not supported: body$',
        ):
            self.resolve_changes(
                [(self._object(material), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                'unused',
            )

    def test_without_reimport_only_new_pngs_must_exist_in_tex(self):
        """Reimport textures off: a donor-named image is not read, so its PNG
        may be missing from tex/; a new PNG is appended and must be there."""
        descriptors = [
            {'TextureIndex': 0, 'TextureFileName': '0.png'},
            {'TextureIndex': 1, 'TextureFileName': '1.png'},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            rebind = _material_graph('body', 'sm0_ds1', 0, [pathlib.Path(temp_dir, '1.png')])
            additions, assignments, changed = self.resolve_changes(
                [(self._object(rebind), {})], descriptors, temp_dir,
                require_donor_files=False,
            )
            self.assertEqual((additions, assignments, changed), ([], {'sm0_ds1': 1}, ['body']))

            new = _material_graph('hand', 'sm0_ds2', 0, [pathlib.Path(temp_dir, 'new.png')])
            with self.assertRaisesRegex(ValueError, 'must exist in the resolved tex folder'):
                self.resolve_changes(
                    [(self._object(new), {})], descriptors, temp_dir,
                    require_donor_files=False,
                )


class CustomSubmeshTextureTests(unittest.TestCase):
    def setUp(self):
        helpers = _load_texture_helpers()
        self.texture_layer = helpers['_custom_submesh_texture_layer']
        self.template_texture_index = helpers['_custom_submesh_template_texture_index']
        self.resolve_custom_changes = helpers['_resolve_custom_submesh_texture_changes']

    @staticmethod
    def _mode(layer, texture_index):
        return f'{(layer << 13) | texture_index:08x}'

    def test_texture_layer_decodes_layer_and_index(self):
        self.assertEqual(self.texture_layer(CustomSubmeshTextureTests._mode(0, 4)), (0, 4))
        self.assertEqual(self.texture_layer(CustomSubmeshTextureTests._mode(1, 7)), (1, 7))

    def test_rigid_template_uses_last_effective_layer0_before_surface(self):
        model = {'Submeshes': [
            {'DisplayStates': []},
            {'DisplayStates': [
                {'DisplayStateId': 1, 'ShaderMode': self._mode(0, 2)},
                {'SurfaceId': 'sm1_ds1', 'DisplayStateId': 1, 'ShaderMode': self._mode(0, 5)},
                {'SurfaceId': 'sm1_ds2', 'DisplayStateId': 7, 'ShaderMode': 'Spec'},
            ]},
        ]}
        self.assertEqual(
            self.template_texture_index(model, 'rigid:sm1_ds1'), 5
        )
        # A surface after the last layer-0 setter still resolves to it.
        self.assertEqual(
            self.template_texture_index(model, 'rigid:sm1_ds2'), 5
        )

    def test_derived_template_reads_submesh0_up_to_surface(self):
        model = {'Submeshes': [{'DisplayStates': [
            {'DisplayStateId': 1, 'ShaderMode': self._mode(0, 3)},
            {'SurfaceId': 'sm0_ds1', 'DisplayStateId': 7, 'ShaderMode': 'Spec'},
            {'DisplayStateId': 1, 'ShaderMode': self._mode(0, 9)},
            {'SurfaceId': 'sm0_ds2', 'DisplayStateId': 7, 'ShaderMode': 'Spec'},
        ]}]}
        self.assertEqual(self.template_texture_index(model, 'derived:sm0_ds1'), 3)
        self.assertEqual(self.template_texture_index(model, 'derived:sm0_ds2'), 9)

    def test_builtin_template_uses_first_submesh0_layer0(self):
        model = {'Submeshes': [{'DisplayStates': [
            {'DisplayStateId': 1, 'ShaderMode': self._mode(1, 6)},
            {'DisplayStateId': 1, 'ShaderMode': self._mode(0, 4)},
            {'DisplayStateId': 1, 'ShaderMode': self._mode(0, 8)},
        ]}]}
        self.assertEqual(self.template_texture_index(model, 'builtin:rigid_spec_v1'), 4)

    def test_missing_surface_is_rejected(self):
        model = {'Submeshes': [{'DisplayStates': []}]}
        with self.assertRaisesRegex(ValueError, "not found in donor submeshes"):
            self.template_texture_index(model, 'rigid:missing')
        with self.assertRaisesRegex(ValueError, "not found in submesh 0"):
            self.template_texture_index(model, 'derived:missing')

    def test_surface_with_no_layer0_texture_is_rejected(self):
        model = {'Submeshes': [{'DisplayStates': [
            {'SurfaceId': 'sm0_ds1', 'DisplayStateId': 1, 'ShaderMode': self._mode(1, 2)},
        ]}]}
        with self.assertRaisesRegex(ValueError, 'no layer-0 texture'):
            self.template_texture_index(model, 'derived:sm0_ds1')

    def test_builtin_with_no_submesh0_layer0_texture_is_rejected(self):
        model = {'Submeshes': [{'DisplayStates': [
            {'DisplayStateId': 1, 'ShaderMode': self._mode(1, 2)},
        ]}]}
        with self.assertRaisesRegex(ValueError, "no submesh with a layer-0 texture"):
            self.template_texture_index(model, 'builtin:rigid_spec_v1')

    def test_builtin_falls_back_to_first_textured_submesh(self):
        # The Miis' submesh 0 (`Bip01`) binds no texture at all.
        model = {'Submeshes': [
            {'DisplayStates': [{'DisplayStateId': 4, 'ShaderMode': 'fffffff4'}]},
            {'DisplayStates': [{'DisplayStateId': 1, 'ShaderMode': self._mode(1, 3)}]},
            {'DisplayStates': [{'DisplayStateId': 1, 'ShaderMode': self._mode(0, 6)}]},
            {'DisplayStates': [{'DisplayStateId': 1, 'ShaderMode': self._mode(0, 2)}]},
        ]}
        self.assertEqual(self.template_texture_index(model, 'builtin:rigid_spec_v1'), 6)

    def test_unrecognized_template_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unrecognized TemplateSource'):
            self.template_texture_index({'Submeshes': []}, 'sculpted:foo')

    def test_new_png_appends_descriptor_cloning_template_texture(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = pathlib.Path(temp_dir, 'custom0.png')
            image_path.write_bytes(b'png')
            material = _material_graph('custom0_mat', 'custom0_ds0', 0, [image_path])
            additions, assignments, copies = self.resolve_custom_changes(
                [(material, 2)],
                [
                    {'TextureIndex': 0, 'TextureFileName': '0.png'},
                    {'TextureIndex': 1, 'TextureFileName': '1.png'},
                    {'TextureIndex': 2, 'TextureFileName': '2.png'},
                ],
                temp_dir,
            )
        self.assertEqual(additions, [
            {'TextureFileName': 'custom0.png', 'TemplateTextureIndex': 2},
        ])
        self.assertEqual(
            assignments, {'custom0_mat': {'AdditionalTextureFileName': 'custom0.png'}}
        )
        self.assertEqual(copies, [])

    def test_existing_donor_png_rebinds_instead_of_appending(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            pathlib.Path(temp_dir, '1.png').write_bytes(b'png')
            material = _material_graph(
                'custom0_mat', 'custom0_ds0', 0, [pathlib.Path(temp_dir, '1.png')]
            )
            additions, assignments, copies = self.resolve_custom_changes(
                [(material, 0)],
                [
                    {'TextureIndex': 0, 'TextureFileName': '0.png'},
                    {'TextureIndex': 1, 'TextureFileName': '1.png'},
                ],
                temp_dir,
            )
        self.assertEqual(additions, [])
        self.assertEqual(
            assignments, {'custom0_mat': {'DonorTextureIndex': 1}}
        )
        self.assertEqual(copies, [])

    def test_lowpoly_custom_submesh_binds_main_model_added_texture(self):
        # Yoshi, 2026-10-01: the main model appends libloshi.png; a custom
        # submesh on the L partner showing it binds TEX index 4 instead of
        # appending (which an L model, owning no TEX, refuses).
        resolve_context = _load_texture_helpers()['_resolve_export_texture_context']
        with tempfile.TemporaryDirectory() as temp_dir:
            parent = pathlib.Path(temp_dir)
            lowpoly_dir = parent / '314772416_L_yoshi.gpl'
            main_dir = parent / '314420544_yoshi.gpl'
            lowpoly_dir.mkdir()
            (main_dir / 'tex').mkdir(parents=True)
            lowpoly_path = lowpoly_dir / '314772416_L_yoshi.gpl.sluggie'
            lowpoly_path.write_text('{}', encoding='utf-8')
            (main_dir / '314420544_yoshi.gpl.sluggie').write_text(
                __import__('json').dumps({'SluggiesModel': {
                    'TextureDescriptors': [
                        {'TextureIndex': i, 'TextureFileName': f'{i}.png'}
                        for i in range(4)
                    ],
                    'AdditionalTextureDescriptors': [
                        {'TextureFileName': 'libloshi.png', 'TemplateTextureIndex': 1},
                    ],
                }}),
                encoding='utf-8',
            )
            image_path = main_dir / 'tex' / 'libloshi.png'
            image_path.write_bytes(b'png')
            descriptors, tex_dir, _owns = resolve_context(
                str(lowpoly_path), {'TextureDescriptors': []},
            )
            material = _material_graph('Mickey', 'custom0_ds0', 0, [image_path])
            additions, assignments, copies = self.resolve_custom_changes(
                [(material, 1)], descriptors, tex_dir,
            )
        self.assertEqual(additions, [])
        self.assertEqual(assignments, {'Mickey': {'DonorTextureIndex': 4}})
        self.assertEqual(copies, [])

    def _external_setup(self, temp_dir):
        tex_dir = pathlib.Path(temp_dir, 'model', 'tex')
        tex_dir.mkdir(parents=True)
        external_dir = pathlib.Path(temp_dir, 'elsewhere')
        external_dir.mkdir()
        return tex_dir, external_dir

    def test_external_png_is_planned_as_copy_into_tex(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir, external_dir = self._external_setup(temp_dir)
            image_path = external_dir / 'hat.png'
            image_path.write_bytes(b'hat')
            additions, assignments, copies = self.resolve_custom_changes(
                [(_material_graph('hat_mat', 'custom0_ds0', 0, [image_path]), 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
            self.assertEqual(additions, [
                {'TextureFileName': 'hat.png', 'TemplateTextureIndex': 0},
            ])
            self.assertEqual(
                assignments, {'hat_mat': {'AdditionalTextureFileName': 'hat.png'}}
            )
            self.assertEqual(copies, [(str(image_path), str(tex_dir / 'hat.png'))])
            # Planning does not touch the filesystem.
            self.assertFalse((tex_dir / 'hat.png').exists())

    def test_external_png_identical_to_tex_file_reuses_it(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir, external_dir = self._external_setup(temp_dir)
            (tex_dir / '0.png').write_bytes(b'donor')
            image_path = external_dir / '0.png'
            image_path.write_bytes(b'donor')
            additions, assignments, copies = self.resolve_custom_changes(
                [(_material_graph('hat_mat', 'custom0_ds0', 0, [image_path]), 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
        self.assertEqual(additions, [])
        self.assertEqual(assignments, {'hat_mat': {'DonorTextureIndex': 0}})
        self.assertEqual(copies, [])

    def test_external_png_name_clash_gets_suffixed_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir, external_dir = self._external_setup(temp_dir)
            (tex_dir / '0.png').write_bytes(b'donor')
            image_path = external_dir / '0.png'
            image_path.write_bytes(b'different')
            additions, assignments, copies = self.resolve_custom_changes(
                [(_material_graph('hat_mat', 'custom0_ds0', 0, [image_path]), 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
            self.assertEqual(additions, [
                {'TextureFileName': '0_1.png', 'TemplateTextureIndex': 0},
            ])
            self.assertEqual(copies, [(str(image_path), str(tex_dir / '0_1.png'))])

            # After the copy, a re-export reuses 0_1.png instead of adding 0_2.png.
            (tex_dir / '0_1.png').write_bytes(b'different')
            _additions, assignments, copies = self.resolve_custom_changes(
                [(_material_graph('hat_mat', 'custom0_ds0', 0, [image_path]), 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
        self.assertEqual(assignments, {'hat_mat': {'AdditionalTextureFileName': '0_1.png'}})
        self.assertEqual(copies, [])

    def test_external_png_never_claims_missing_donor_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir, external_dir = self._external_setup(temp_dir)
            image_path = external_dir / '0.png'
            image_path.write_bytes(b'new')
            additions, _assignments, copies = self.resolve_custom_changes(
                [(_material_graph('hat_mat', 'custom0_ds0', 0, [image_path]), 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
        self.assertEqual([a['TextureFileName'] for a in additions], ['0_1.png'])
        self.assertEqual([pathlib.Path(t).name for _s, t in copies], ['0_1.png'])

    def test_same_named_external_pngs_from_different_folders_both_copy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir, external_dir = self._external_setup(temp_dir)
            first = external_dir / 'hat.png'
            first.write_bytes(b'first')
            (external_dir / 'b').mkdir()
            second = external_dir / 'b' / 'hat.png'
            second.write_bytes(b'second')
            additions, assignments, copies = self.resolve_custom_changes(
                [
                    (_material_graph('a_mat', 'custom0_ds0', 0, [first]), 0),
                    (_material_graph('b_mat', 'custom1_ds0', 0, [second]), 0),
                    (_material_graph('c_mat', 'custom2_ds0', 0, [first]), 0),
                ],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
        # Repeats are collapsed later by _merge_texture_additions.
        self.assertEqual(
            list(dict.fromkeys(a['TextureFileName'] for a in additions)),
            ['hat.png', 'hat_1.png'],
        )
        self.assertEqual(assignments['c_mat'], {'AdditionalTextureFileName': 'hat.png'})
        self.assertEqual(
            copies,
            [(str(first), str(tex_dir / 'hat.png')), (str(second), str(tex_dir / 'hat_1.png'))],
        )

    def test_missing_external_png_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir, external_dir = self._external_setup(temp_dir)
            with self.assertRaisesRegex(ValueError, 'does not exist'):
                self.resolve_custom_changes(
                    [(_material_graph('hat_mat', 'custom0_ds0', 0,
                                      [external_dir / 'gone.png']), 0)],
                    [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                    str(tex_dir),
                )

    def test_out_of_range_template_texture_index_is_rejected(self):
        material = _material_graph('custom0_mat', 'custom0_ds0', 0, [])
        with self.assertRaisesRegex(ValueError, 'invalid template texture index'):
            self.resolve_custom_changes(
                [(material, 5)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                'unused',
            )

    def test_no_connected_texture_is_rejected(self):
        material = _material_graph('custom0_mat', 'custom0_ds0', 0, [])
        with self.assertRaisesRegex(ValueError, 'no connected texture'):
            self.resolve_custom_changes(
                [(material, 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                'unused',
            )

    def test_multiple_connected_images_is_rejected(self):
        material = _material_graph(
            'custom0_mat', 'custom0_ds0', 0, ['first.png', 'second.png']
        )
        with self.assertRaisesRegex(
            ValueError,
            '^Multiple textures in one material are not supported: custom0_mat$',
        ):
            self.resolve_custom_changes(
                [(material, 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                'unused',
            )


class BlenderExportUiTests(unittest.TestCase):
    def test_export_execute_rejects_empty_target_before_file_io(self):
        tree = ast.parse(EXPORTER_PATH.read_text(encoding='utf-8'))
        export_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == 'SLUGGIES_OT_export'
        )
        execute = next(
            node for node in export_class.body
            if isinstance(node, ast.FunctionDef) and node.name == 'execute'
        )
        first_statement = execute.body[0]
        self.assertIsInstance(first_statement, ast.If)
        source = ast.unparse(first_statement)
        self.assertIn('No target .sluggie file was selected', source)
        self.assertIn("return {'CANCELLED'}", source)

    def test_sidebar_module_is_registered(self):
        self.assertTrue(addon_sources.PANEL.is_file())
        tree = ast.parse(ADDON_INIT_PATH.read_text(encoding='utf-8'))
        imported_modules = {
            alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        self.assertIn('SluggiesToolsPanel', imported_modules)
        init_source = ADDON_INIT_PATH.read_text(encoding='utf-8')
        self.assertIn('SluggiesToolsPanel.register()', init_source)
        self.assertIn('SluggiesToolsPanel.unregister()', init_source)

    def test_transfer_pose_and_animation_placeholders_are_removed(self):
        panel_path = addon_sources.PANEL
        source = panel_path.read_text(encoding='utf-8')
        self.assertNotIn('SLUGGIES_OT_transfer_pose', source)
        self.assertNotIn('SLUGGIES_OT_transfer_animation', source)


class NonPngTextureConversionTests(unittest.TestCase):
    """Other image formats go into tex/ as their PNG conversion (TextureConvert)."""

    def setUp(self):
        from unittest import mock
        from PIL import Image
        self.Image = Image

        def pillow_rgba(path):
            with Image.open(path) as img:
                rgba = img.convert('RGBA')
            return rgba.width, rgba.height, rgba.tobytes()

        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        for patch in (mock.patch.object(TextureConvert, 'cache_dir', cache.name),
                      mock.patch.object(TextureConvert, 'decode_rgba', pillow_rgba)):
            patch.start()
            self.addCleanup(patch.stop)
        helpers = _load_texture_helpers()
        self.resolve_changes = helpers['_resolve_material_texture_changes']
        self.resolve_custom_changes = helpers['_resolve_custom_submesh_texture_changes']

    def _image(self, path, fmt, color=(200, 30, 10, 255)):
        self.Image.new('RGBA', (8, 4), color).convert('RGB' if fmt == 'JPEG' else 'RGBA').save(path, fmt)
        return path

    @staticmethod
    def _object(*materials):
        return SimpleNamespace(material_slots=[SimpleNamespace(material=m) for m in materials])

    def test_non_png_in_tex_is_planned_as_its_png(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir = pathlib.Path(temp_dir)
            (tex_dir / '0.png').write_bytes(b'donor')
            image_path = self._image(tex_dir / 'new.jpg', 'JPEG')
            planned = {}
            additions, assignments, _changed = self.resolve_changes(
                [(self._object(_material_graph('body', 'sm0_ds1', 0, [image_path])), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir), planned_copies=planned,
            )
            self.assertEqual(list(planned), ['new.png'])
            self.assertEqual(TextureConvert.source_of(planned['new.png']), str(image_path))
            with self.Image.open(planned['new.png']) as png:
                self.assertEqual((png.format, png.size), ('PNG', (8, 4)))
        self.assertEqual(additions, [{'TextureFileName': 'new.png', 'TemplateTextureIndex': 0}])
        self.assertEqual(assignments, {'sm0_ds1': 1})

    def test_conversion_identical_to_a_tex_png_rebinds_without_copy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir = pathlib.Path(temp_dir, 'tex')
            tex_dir.mkdir()
            source = self._image(pathlib.Path(temp_dir, '1.tga'), 'TGA', (1, 2, 3, 128))
            (tex_dir / '0.png').write_bytes(b'donor')
            (tex_dir / '1.png').write_bytes(pathlib.Path(TextureConvert.converted_png(str(source))).read_bytes())
            planned = {}
            result = self.resolve_changes(
                [(self._object(_material_graph('body', 'sm0_ds1', 0, [source])), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'},
                 {'TextureIndex': 1, 'TextureFileName': '1.png'}],
                str(tex_dir), planned_copies=planned,
            )
        self.assertEqual(planned, {})
        self.assertEqual(result, ([], {'sm0_ds1': 1}, ['body']))

    def test_conversion_never_overwrites_a_tex_png_with_other_bytes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir = pathlib.Path(temp_dir)
            (tex_dir / '0.png').write_bytes(b'donor')
            image_path = self._image(tex_dir / '0.webp', 'WEBP')
            planned = {}
            additions, assignments, _changed = self.resolve_changes(
                [(self._object(_material_graph('body', 'sm0_ds1', 0, [image_path])), {})],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir), planned_copies=planned,
            )
        self.assertEqual(list(planned), ['0_1.png'])
        self.assertEqual(additions, [{'TextureFileName': '0_1.png', 'TemplateTextureIndex': 0}])
        self.assertEqual(assignments, {'sm0_ds1': 1})

    def test_custom_submesh_image_is_converted_into_tex(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tex_dir = pathlib.Path(temp_dir, 'tex')
            tex_dir.mkdir()
            image_path = self._image(pathlib.Path(temp_dir, 'hat.bmp'), 'BMP')
            material = _material_graph('hat_mat', 'custom0_ds0', 0, [image_path])
            additions, assignments, copies = self.resolve_custom_changes(
                [(material, 0), (material, 0)],
                [{'TextureIndex': 0, 'TextureFileName': '0.png'}],
                str(tex_dir),
            )
            converted = TextureConvert.converted_png(str(image_path))
        self.assertEqual(additions[0], {'TextureFileName': 'hat.png', 'TemplateTextureIndex': 0})
        self.assertEqual(assignments, {'hat_mat': {'AdditionalTextureFileName': 'hat.png'}})
        self.assertEqual(copies, [(converted, str(tex_dir / 'hat.png'))])

    def test_missing_custom_submesh_image_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            material = _material_graph('hat_mat', 'custom0_ds0', 0, [pathlib.Path(temp_dir, 'gone.jpg')])
            with self.assertRaisesRegex(ValueError, 'Texture image .* does not exist'):
                self.resolve_custom_changes(
                    [(material, 0)], [{'TextureIndex': 0, 'TextureFileName': '0.png'}], temp_dir,
                )


if __name__ == '__main__':
    unittest.main()