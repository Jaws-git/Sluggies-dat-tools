import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT_DIR = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TOOLS_DIR = ROOT_DIR / 'SluggiesTools'
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import start
from texture_helper import PngTextureTarget

from SluggiesTools import patch_dispatch  # noqa: E402


class HammerspaceSectionArgsTests(unittest.TestCase):
    def test_surface_assignments_request_gpl_build(self):
        model = {'Submeshes': [{}, {'FaceSurfaceIdsEdited': 'AAE='}]}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), ['--gpl', 'build'])

    def test_excluded_submesh_requests_gpl_build_and_hammerspace(self):
        model = {'Submeshes': [{}, {'Excluded': True}]}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), ['--gpl', 'build'])
        self.assertTrue(patch_dispatch._needs_hammerspace(model, ''))

    def test_custom_submesh_only_export_requests_gpl_build(self):
        # No donor edit at all, just a
        # custom submesh on an existing texture.
        model = {
            'Submeshes': [{}],
            'CustomSubmeshes': [{'TextureAssignment': {'DonorTextureIndex': 0}}],
        }

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), ['--gpl', 'build'])

    def test_custom_submesh_with_new_texture_requests_gpl_and_tex_build(self):
        model = {
            'Submeshes': [{}],
            'CustomSubmeshes': [
                {'TextureAssignment': {'AdditionalTextureFileName': 'Hat.png'}},
            ],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build', '--tex', 'build'],
        )

    def test_custom_submesh_with_reimport_textures_adds_tex_build_once(self):
        model = {
            'ReimportTextures': True,
            'Submeshes': [{}],
            'CustomSubmeshes': [
                {'TextureAssignment': {'AdditionalTextureFileName': 'Hat.png'}},
            ],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build', '--tex', 'build'],
        )

    def test_empty_custom_submesh_list_keeps_clone_defaults(self):
        model = {'Submeshes': [{}], 'CustomSubmeshes': []}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_unchanged_model_keeps_clone_defaults(self):
        self.assertEqual(patch_dispatch.hammerspace_section_args({'Submeshes': [{}]}), [])

    def test_static_position_edit_requests_only_gpl_build(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {
                    'VertexBufferData': [0, 1],
                    'VertexBufferDataEdited': [0, 2],
                    'VertexBufferCompCount': 3,
                },
            }],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build'],
        )

    def test_skinned_position_edit_requests_gpl_and_skn_build(self):
        model = {
            'UseCompression': False,
            'SkinDataEdited': {'SK1s': []},
            'Submeshes': [{
                'VertexBuffer': {
                    'VertexBufferData': [0, 1],
                    'VertexBufferDataEdited': [0, 2],
                    'VertexBufferCompCount': 6,
                },
            }],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build', '--skn', 'build'],
        )

    def test_identical_reexported_position_buffer_keeps_clone_defaults(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {
                    'VertexBufferData': [0, 1],
                    'VertexBufferDataEdited': [0, 1],
                    'VertexBufferCompCount': 3,
                },
            }],
        }

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_uv_edit_payload_requests_gpl_build(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'UVChannels': [{
                    'UVChannelDataEdited': [0, 1],
                    'UVFacesDataEdited': [0, 0],
                }],
            }],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build'],
        )

    def test_identical_stale_uv_payload_keeps_clone_defaults(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'UVChannels': [{
                    'UVChannelData': [0, 1],
                    'UVChannelDataEdited': [0, 1],
                    'UVFacesDataEdited': [0, 0],
                }],
            }],
        }

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_normal_edit_payload_requests_gpl_build(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'NormalBuffer': {
                    'NormalBufferData': [0, 1],
                    'NormalBufferDataEdited': [0, 2],
                    'NormalFacesDataEdited': [0, 0],
                },
            }],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build'],
        )

    def test_identical_stale_normal_payload_keeps_clone_defaults(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'NormalBuffer': {
                    'NormalBufferData': [0, 1],
                    'NormalBufferDataEdited': [0, 1],
                    'NormalFacesDataEdited': [0, 0],
                },
            }],
        }

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_color_edit_payload_requests_gpl_build(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'ColorChannels': [{
                    'ColorChannelData': [0, 1],
                    'ColorChannelDataEdited': [0, 2],
                    'ColorFacesDataEdited': [0, 0],
                }],
            }],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build'],
        )

    def test_identical_stale_color_payload_keeps_clone_defaults(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'ColorChannels': [{
                    'ColorChannelData': [0, 1],
                    'ColorChannelDataEdited': [0, 1],
                    'ColorFacesDataEdited': [0, 0],
                }],
            }],
        }

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_normal_and_color_edits_request_gpl_build(self):
        model = {
            'UseCompression': False,
            'Submeshes': [{
                'VertexBuffer': {},
                'NormalBuffer': {
                    'NormalBufferData': [0, 1],
                    'NormalBufferDataEdited': [0, 2],
                },
                'ColorChannels': [{
                    'ColorChannelData': [0, 1],
                    'ColorChannelDataEdited': [0, 2],
                }],
            }],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build'],
        )

    def test_other_edit_markers_do_not_activate_unfinished_rebuilders(self):
        model = {'Submeshes': [{'FacesDataEdited': 'AAAA'}]}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_reimport_textures_requests_tex_build(self):
        model = {'Submeshes': [{}], 'ReimportTextures': True}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), ['--tex', 'build'])

    def test_desired_texture_assignment_requests_gpl_and_tex_build(self):
        model = {
            'Submeshes': [{}],
            'ReimportTextures': True,
            'DesiredTextureAssignments': {'sm0_ds1': 2},
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build', '--tex', 'build'],
        )

    def test_reimport_textures_with_geometry_edits_requests_gpl_and_tex_build(self):
        model = {
            'Submeshes': [{'FaceSurfaceIdsEdited': 'AAE='}],
            'ReimportTextures': True,
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build', '--tex', 'build'],
        )

    def test_additional_textures_request_tex_build_without_reimport_textures(self):
        model = {
            'Submeshes': [{}],
            'ReimportTextures': False,
            'DesiredTextureAssignments': {'sm0_ds1': 1},
            'AdditionalTextureDescriptors': [{'TextureFileName': 'new.png', 'TemplateTextureIndex': 0}],
        }

        self.assertEqual(
            patch_dispatch.hammerspace_section_args(model),
            ['--gpl', 'build', '--tex', 'build'],
        )

    def test_reimport_textures_false_keeps_tex_clone(self):
        model = {'Submeshes': [{}], 'ReimportTextures': False}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])

    def test_absent_reimport_textures_keeps_tex_clone(self):
        model = {'Submeshes': [{}]}

        self.assertEqual(patch_dispatch.hammerspace_section_args(model), [])


class PatchPngTests(unittest.TestCase):
    """_patch_png dispatches to the correct child
    script with the right arguments."""

    def _make_target(self, sluggie_path='/tmp/model.sluggie', png_path='/tmp/tex/0.png', texture_index=0):
        return PngTextureTarget(
            png_path=png_path,
            sluggie_path=sluggie_path,
            descriptor={'TextureIndex': texture_index, 'TextureFileName': '0.png'},
            texture_index=texture_index,
        )

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_inplace_path_command(self, mock_run, _mock_hs_check):
        target = self._make_target()
        model = {'ChunkNumber': 18, 'FileIndex': 0}

        patch_dispatch._patch_png(target, model)

        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        self.assertIn('--texture-file', cmd)
        self.assertIn('--texture-index', cmd)
        self.assertIn('0', cmd)
        self.assertTrue(any('patch_inplace' in arg for arg in cmd))

    @mock.patch('start.subprocess.run')
    def test_hammerspace_path_command(self, mock_run):
        target = self._make_target()
        model = {'UseHammerspace': True, 'Submeshes': [{}]}

        patch_dispatch._patch_png(target, model)

        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        self.assertIn('--texture-file', cmd)
        self.assertIn('--texture-index', cmd)
        self.assertIn('--tex', cmd)
        self.assertIn('build', cmd)
        self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))


class RunPatchingDispatchTests(unittest.TestCase):
    """run_patching routes .png and .sluggie files
    correctly and handles per-file failures without aborting."""

    def _write_sluggie(self, path, model_data=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            json.dump({'SluggiesModel': model_data or {}}, f)

    def _make_target(self, sluggie_path, png_path='0.png', texture_index=0):
        return PngTextureTarget(
            png_path=png_path,
            sluggie_path=sluggie_path,
            descriptor={'TextureIndex': texture_index, 'TextureFileName': '0.png'},
            texture_index=texture_index,
        )

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_png_routes_to_patch_png(self, mock_run, _mock_hs_check):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, 'model', 'model.sluggie')
            self._write_sluggie(sluggie)
            target = self._make_target(sluggie)

            with mock.patch.object(patch_dispatch._tex, 'resolve_png_to_texture', return_value=target):
                patch_dispatch.run_patching(['0.png'])

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertIn('--texture-file', cmd)

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_sluggie_routes_to_patch_sluggie(self, mock_run, _mock_hs_check):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, 'model.sluggie')
            self._write_sluggie(sluggie)

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                patch_dispatch.run_patching(['model.sluggie'])

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertNotIn('--texture-file', cmd)

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_sluggie_name_found_twice_is_refused(self, mock_run, _mock_hs_check):
        # A copied model folder: the bare name has two targets, so nothing is patched (the walk used to take the
        # first one silently).
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write_sluggie(os.path.join(temp_dir, '18 Mario', 'model.sluggie'))
            self._write_sluggie(os.path.join(temp_dir, '18 Mario - Copy', 'model.sluggie'))

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir),                     mock.patch.object(start.slogger, 'error') as error:
                ok = patch_dispatch.run_patching(['model.sluggie'])

            self.assertFalse(ok)
            mock_run.assert_not_called()
            message = error.call_args[0][0]
            self.assertIn("exists 2 times", message)
            self.assertIn(os.path.join('18 Mario - Copy', 'model.sluggie'), message)

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_full_path_patches_one_of_two_copies(self, mock_run, _mock_hs_check):
        with tempfile.TemporaryDirectory() as temp_dir:
            chosen = os.path.join(temp_dir, '18 Mario - Copy', 'model.sluggie')
            self._write_sluggie(os.path.join(temp_dir, '18 Mario', 'model.sluggie'))
            self._write_sluggie(chosen)

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                ok = patch_dispatch.run_patching([chosen])

            self.assertTrue(ok)
            mock_run.assert_called_once()
            self.assertIn(chosen, mock_run.call_args[0][0])

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_sluggie_name_without_extension_routes_to_patch_sluggie(self, mock_run, _mock_hs_check):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, 'model.sluggie')
            self._write_sluggie(sluggie)

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                patch_dispatch.run_patching(['model'])

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertNotIn('--texture-file', cmd)

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_mixed_png_and_sluggie(self, mock_run, _mock_hs_check):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, 'model.sluggie')
            self._write_sluggie(sluggie)
            target = self._make_target(sluggie)

            with (
                mock.patch.object(patch_dispatch._tex, 'resolve_png_to_texture', return_value=target),
                mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir),
            ):
                patch_dispatch.run_patching(['0.png', 'model.sluggie'])

            self.assertEqual(mock_run.call_count, 2)
            cmds = [call[0][0] for call in mock_run.call_args_list]
            self.assertTrue(any('--texture-file' in c for c in cmds))
            self.assertTrue(any('--texture-file' not in c for c in cmds))

    @mock.patch('start.subprocess.run')
    def test_unpatch_png_rejected(self, mock_run):
        with mock.patch.object(start.slogger, 'error') as mock_error:
            patch_dispatch.run_patching(['0.png'], unpatch=True)

        mock_run.assert_not_called()
        mock_error.assert_called_once()
        self.assertIn('--unpatch does not accept .png', mock_error.call_args[0][0])

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_png_child_failure_continues_batch(self, mock_run, _mock_hs_check):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, 'model', 'model.sluggie')
            self._write_sluggie(sluggie)
            target = self._make_target(sluggie)

            mock_run.side_effect = [
                subprocess.CalledProcessError(1, 'patch'),
                None,
            ]

            with (
                mock.patch.object(patch_dispatch._tex, 'resolve_png_to_texture', return_value=target),
                mock.patch.object(start.slogger, 'error'),
                mock.patch.object(start.slogger, 'info'),
            ):
                patch_dispatch.run_patching(['first.png', 'second.png'])

            self.assertEqual(mock_run.call_count, 2)

    @mock.patch('start.subprocess.run')
    def test_hammerspace_png_routes_to_hammerspace(self, mock_run):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, 'model', 'model.sluggie')
            self._write_sluggie(sluggie, model_data={'UseHammerspace': True, 'Submeshes': [{}]})
            target = self._make_target(sluggie)

            with mock.patch.object(patch_dispatch._tex, 'resolve_png_to_texture', return_value=target):
                patch_dispatch.run_patching(['0.png'])

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))
            self.assertIn('--texture-file', cmd)


class UnusedCharacterGuardTests(unittest.TestCase):
    """Unused characters (dirs 89-94) share a playable character's model block
    and have no data block of their own, so a file without UseHammerspace
    still goes through Hammerspace rather than into the shared donor block."""

    def test_dir_index_from_export_folder_name(self):
        with mock.patch.object(patch_dispatch, 'SEARCH_DIR', '/x/2_Output_Assets'):
            self.assertEqual(
                patch_dispatch._unused_character_dir_index(
                    '/x/2_Output_Assets/89 Unused Yoshi A/'
                    '715046144_yoshi.gpl/715046144_yoshi.gpl.sluggie'
                ),
                89,
            )

    def test_dir_index_non_digit_folder_returns_none(self):
        with mock.patch.object(patch_dispatch, 'SEARCH_DIR', '/x/2_Output_Assets'):
            self.assertIsNone(
                patch_dispatch._unused_character_dir_index('/x/2_Output_Assets/model/model.sluggie')
            )

    def test_dir_index_path_outside_search_dir_returns_none(self):
        with mock.patch.object(patch_dispatch, 'SEARCH_DIR', '/x/2_Output_Assets'):
            self.assertIsNone(
                patch_dispatch._unused_character_dir_index('/elsewhere/89 Unused Yoshi A/model.sluggie')
            )

    def test_dir_index_empty_returns_none(self):
        self.assertIsNone(patch_dispatch._unused_character_dir_index(''))

    @mock.patch('start.subprocess.run')
    def test_sluggie_inplace_for_unused_character_routes_to_hammerspace(self, mock_run):
        with tempfile.TemporaryDirectory() as temp_dir:
            found = os.path.join(temp_dir, '89 Unused Yoshi A', 'm.gpl', 'm.gpl.sluggie')
            os.makedirs(os.path.dirname(found))
            with open(found, 'w') as f:
                json.dump({'SluggiesModel': {'UseHammerspace': False, 'Submeshes': [{}]}}, f)

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                patch_dispatch._patch_sluggie(found, {'UseHammerspace': False, 'Submeshes': [{}]}, False)

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))

    @mock.patch('start.subprocess.run')
    def test_sluggie_hammerspace_for_unused_character_is_allowed(self, mock_run):
        with tempfile.TemporaryDirectory() as temp_dir:
            found = os.path.join(temp_dir, '89 Unused Yoshi A', 'm.gpl', 'm.gpl.sluggie')
            os.makedirs(os.path.dirname(found))
            with open(found, 'w') as f:
                json.dump({'SluggiesModel': {'UseHammerspace': True, 'Submeshes': [{}]}}, f)

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                patch_dispatch._patch_sluggie(found, {'UseHammerspace': True, 'Submeshes': [{}]}, False)

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))

    @mock.patch('start.subprocess.run')
    def test_sluggie_inplace_for_regular_character_is_allowed(self, mock_run):
        with tempfile.TemporaryDirectory() as temp_dir:
            found = os.path.join(temp_dir, '18 Mario', 'm.gpl', 'm.gpl.sluggie')
            os.makedirs(os.path.dirname(found))
            with open(found, 'w') as f:
                json.dump({'SluggiesModel': {'UseHammerspace': False, 'Submeshes': [{}]}}, f)

            with (
                mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir),
                mock.patch.object(patch_dispatch, '_current_model_in_hammerspace', return_value=False),
            ):
                patch_dispatch._patch_sluggie(found, {'UseHammerspace': False, 'Submeshes': [{}]}, False)

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertTrue(any('patch_inplace' in arg for arg in cmd))

    @mock.patch('start.subprocess.run')
    def test_png_inplace_for_unused_character_routes_to_hammerspace(self, mock_run):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, '89 Unused Yoshi A', 'm.gpl', 'm.gpl.sluggie')
            os.makedirs(os.path.dirname(sluggie))
            with open(sluggie, 'w') as f:
                json.dump({'SluggiesModel': {'UseHammerspace': False, 'Submeshes': [{}]}}, f)
            target = PngTextureTarget(
                png_path=os.path.join(temp_dir, '0.png'),
                sluggie_path=sluggie,
                descriptor={'TextureIndex': 0, 'TextureFileName': '0.png'},
                texture_index=0,
            )

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                patch_dispatch._patch_png(target, {'UseHammerspace': False, 'Submeshes': [{}]})

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))

    @mock.patch('start.subprocess.run')
    def test_png_hammerspace_for_unused_character_is_allowed(self, mock_run):
        with tempfile.TemporaryDirectory() as temp_dir:
            sluggie = os.path.join(temp_dir, '89 Unused Yoshi A', 'm.gpl', 'm.gpl.sluggie')
            os.makedirs(os.path.dirname(sluggie))
            with open(sluggie, 'w') as f:
                json.dump({'SluggiesModel': {'UseHammerspace': True, 'Submeshes': [{}]}}, f)
            target = PngTextureTarget(
                png_path=os.path.join(temp_dir, '0.png'),
                sluggie_path=sluggie,
                descriptor={'TextureIndex': 0, 'TextureFileName': '0.png'},
                texture_index=0,
            )

            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir):
                patch_dispatch._patch_png(target, {'UseHammerspace': True, 'Submeshes': [{}]})

            mock_run.assert_called_once()
            cmd = mock_run.call_args[0][0]
            self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))


class NeedsHammerspaceTests(unittest.TestCase):
    """Files without UseHammerspace still go to Hammerspace when they carry
    edits the in-place patcher cannot apply."""

    PATH = '/x/2_Output_Assets/18 Mario/m.gpl/m.gpl.sluggie'

    def needs(self, model):
        with mock.patch.object(patch_dispatch, 'SEARCH_DIR', '/x/2_Output_Assets'):
            return patch_dispatch._needs_hammerspace(model, self.PATH)

    def test_flag_decides_for_a_plain_file(self):
        self.assertFalse(self.needs({'UseHammerspace': False, 'Submeshes': [{}]}))
        self.assertTrue(self.needs({'UseHammerspace': True, 'Submeshes': [{}]}))

    def test_model_level_hammerspace_fields(self):
        for field in ('DonorEntry', 'CustomSubmeshes', 'BoneHierarchyEdited',
                      'AdditionalTextureDescriptors', 'DesiredTextureAssignments'):
            with self.subTest(field=field):
                self.assertTrue(self.needs({'Submeshes': [{}], field: [{'x': 1}]}))
        # An empty list is no edit.
        self.assertFalse(self.needs({'Submeshes': [{}], 'CustomSubmeshes': []}))

    def test_submesh_level_hammerspace_fields(self):
        for field in ('FacesDataEdited', 'FaceSurfaceIdsEdited'):
            with self.subTest(field=field):
                self.assertTrue(self.needs({'Submeshes': [{}, {field: 'AAAA'}]}))


class RosterArgsTests(unittest.TestCase):
    def parse(self, *argv):
        with mock.patch.object(sys, 'argv', ['start.py', *argv]):
            return start.parse_args()

    def test_roster_flags(self):
        args = self.parse('--roster', '--remove', '--dry-run')
        self.assertTrue(args.roster and args.remove and args.dry_run)
        self.assertEqual(self.parse('--roster', '--config', 'x.json').config, 'x.json')
        self.assertTrue(self.parse('--roster-dev', '--config', 'x.json').roster)        # the old name still works

    def test_roster_needs_a_config_or_remove(self):
        for argv in (('--roster',), ('--export', '--remove')):
            with self.subTest(argv=argv), mock.patch('sys.stderr'), self.assertRaises(SystemExit):
                self.parse(*argv)

    @mock.patch('start.subprocess.run')
    def test_command(self, mock_run):
        start.run_roster(config='c.json', remove=True)
        cmd = mock_run.call_args.args[0]
        # the config path is made absolute: the runner works in SluggiesTools/
        self.assertEqual(cmd[1:], [start.ROSTER_SCRIPT, '--config', os.path.abspath('c.json'), '--remove'])


class TargetedPatchDispatchTests(unittest.TestCase):
    """--target-id always goes through Hammerspace."""

    @mock.patch('start.subprocess.run')
    def test_inplace_file_with_target_goes_to_hammerspace(self, mock_run):
        patch_dispatch._patch_sluggie('/tmp/model.sluggie', {'ChunkNumber': 18, 'FileIndex': 0}, False, '0x13', True)

        cmd = mock_run.call_args[0][0]
        self.assertTrue(any('HammerspaceMain' in arg for arg in cmd))
        self.assertEqual(cmd[-3:], ['--target-id', '0x13', '--as-low'])

    @mock.patch('start.subprocess.run')
    def test_targeted_unpatch_passes_the_target(self, mock_run):
        patch_dispatch._patch_sluggie('/tmp/model.sluggie', {'ChunkNumber': 18, 'FileIndex': 0}, True, '0x13')

        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[-3:], ['--target-id', '0x13', '--unpatch'])

    def test_high_poly_file_is_patched_first(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            for name in ('1_L_kinopio.gpl.sluggie', '0_kinopio.gpl.sluggie'):
                with open(os.path.join(temp_dir, name), 'w') as f:
                    json.dump({'SluggiesModel': {}}, f)
            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir), \
                    mock.patch('SluggiesTools.patch_dispatch._build_partner_block', return_value=True), \
                    mock.patch('SluggiesTools.patch_dispatch._patch_sluggie') as patch:
                patch_dispatch.run_patching(['1_L_kinopio.gpl.sluggie', '0_kinopio.gpl.sluggie'], target_id='0x13')

        order = [os.path.basename(call.args[0]) for call in patch.call_args_list]
        self.assertEqual(order, ['0_kinopio.gpl.sluggie', '1_L_kinopio.gpl.sluggie'])


class LodPairDispatchTests(unittest.TestCase):
    """A run that patches both models of a high-/low-poly pair checks the
    first one against the second one's incoming block: Koopa, 2026-10-21, both
    models dropping added bone 85 was refused because the high-poly model was
    checked against the live L_ model that still drew on it."""

    def _write(self, temp_dir, name, model):
        path = os.path.join(temp_dir, name)
        with open(path, 'w') as f:
            json.dump({'SluggiesModel': model}, f)
        return path

    def _run(self, temp_dir, names, build_ok=True, patch_side_effect=None, **kwargs):
        with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir), \
                mock.patch('SluggiesTools.patch_dispatch._build_partner_block', return_value=build_ok) as build, \
                mock.patch('SluggiesTools.patch_dispatch._patch_sluggie', side_effect=patch_side_effect) as patch, \
                mock.patch.object(start.slogger, 'error') as error, \
                mock.patch.object(start.slogger, 'info'):
            ok = patch_dispatch.run_patching(names, **kwargs)
        return ok, build, patch, error

    def test_slot_pair_checks_the_high_poly_against_the_incoming_low_poly(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write(temp_dir, '0_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 0})
            low = self._write(temp_dir, '1_L_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 1})
            ok, build, patch, _ = self._run(
                temp_dir, ['0_nokonoko.gpl.sluggie', '1_L_nokonoko.gpl.sluggie'], target_id='0x0C')

        self.assertTrue(ok)
        build.assert_called_once()
        self.assertEqual(build.call_args.args[0], low)
        self.assertEqual(build.call_args.args[3], '0x0C')
        high_block, low_block = (call.args[7] for call in patch.call_args_list)
        self.assertEqual(high_block, build.call_args.args[2])
        self.assertIsNone(low_block)

    def test_partner_that_does_not_build_falls_back_to_the_live_check(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write(temp_dir, '0_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 0})
            self._write(temp_dir, '1_L_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 1})
            _, _, patch, _ = self._run(
                temp_dir, ['0_nokonoko.gpl.sluggie', '1_L_nokonoko.gpl.sluggie'], build_ok=False, target_id='0x0C')

        self.assertIsNone(patch.call_args_list[0].args[7])

    def test_second_model_failing_after_the_first_went_in_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write(temp_dir, '0_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 0})
            self._write(temp_dir, '1_L_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 1})
            ok, _, _, error = self._run(
                temp_dir, ['0_nokonoko.gpl.sluggie', '1_L_nokonoko.gpl.sluggie'],
                patch_side_effect=[None, subprocess.CalledProcessError(1, 'patch')], target_id='0x0C')

        self.assertFalse(ok)
        self.assertIn('may not match now', error.call_args_list[-1].args[0])

    def test_own_route_pair_is_found_by_chunk_and_file_index(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model = {'UseHammerspace': True, 'ChunkNumber': 30}
            high = self._write(temp_dir, '0_nokonoko.gpl.sluggie', {**model, 'FileIndex': 0})
            self._write(temp_dir, '1_L_nokonoko.gpl.sluggie', {**model, 'FileIndex': 1})
            _, build, patch, _ = self._run(temp_dir, ['1_L_nokonoko.gpl.sluggie', '0_nokonoko.gpl.sluggie'])

        # no slot: the given order stands, so the L_ model goes first, checked against the incoming high-poly one
        self.assertEqual(build.call_args.args[0], high)
        self.assertIsNone(build.call_args.args[3])
        self.assertIsNotNone(patch.call_args_list[0].args[7])

    def test_unrelated_or_in_place_models_are_not_paired(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write(temp_dir, '0_nokonoko.gpl.sluggie', {'UseHammerspace': True, 'ChunkNumber': 30, 'FileIndex': 0})
            self._write(temp_dir, '1_L_mario.gpl.sluggie', {'UseHammerspace': True, 'ChunkNumber': 18, 'FileIndex': 1})
            self._write(temp_dir, '1_L_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 1})
            _, build, _, _ = self._run(
                temp_dir, ['0_nokonoko.gpl.sluggie', '1_L_mario.gpl.sluggie', '1_L_nokonoko.gpl.sluggie'])

        build.assert_not_called()

    def test_unpatch_and_validate_only_runs_build_nothing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write(temp_dir, '0_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 0})
            self._write(temp_dir, '1_L_nokonoko.gpl.sluggie', {'ChunkNumber': 30, 'FileIndex': 1})
            names = ['0_nokonoko.gpl.sluggie', '1_L_nokonoko.gpl.sluggie']
            _, unpatch_build, _, _ = self._run(temp_dir, names, unpatch=True, target_id='0x0C')
            _, validate_build, _, _ = self._run(temp_dir, names, validate_only=True, target_id='0x0C')

        unpatch_build.assert_not_called()
        validate_build.assert_not_called()

    @mock.patch('start.subprocess.run')
    def test_partner_block_reaches_the_hammerspace_command(self, mock_run):
        patch_dispatch._patch_sluggie('/tmp/model.sluggie', {'ChunkNumber': 30, 'FileIndex': 0}, False, '0x0C',
                             lod_partner_block='/tmp/low.bin')

        self.assertEqual(mock_run.call_args[0][0][-2:], ['--lod-partner-block', '/tmp/low.bin'])

    @mock.patch('start.subprocess.run')
    def test_partner_build_writes_the_block_only(self, mock_run):
        mock_run.return_value.returncode = 0
        self.assertTrue(patch_dispatch._build_partner_block('/tmp/low.sluggie', {}, '/tmp/low.bin', '0x0C'))

        cmd = mock_run.call_args[0][0]
        self.assertIn('--build-to', cmd)
        self.assertEqual(cmd[-2:], ['--target-id', '0x0C'])
        self.assertNotIn('--unpatch', cmd)

    @mock.patch('start.subprocess.run')
    def test_png_with_target_is_refused(self, mock_run):
        patch_dispatch.run_patching(['0.png'], target_id='0x13')
        mock_run.assert_not_called()


class LowFallbackDispatchTests(unittest.TestCase):
    """A High-only slot patch with ``--low-fallback`` keeps the slot's Low model while it fits (Tiny Kong,
    2026-11-29: BIKINI2 without a Low named like it reset the slot's BIKINI Low to the exported stock one)."""

    def _write(self, temp_dir, name, model):
        path = os.path.join(temp_dir, name)
        with open(path, 'w') as f:
            json.dump({'SluggiesModel': model}, f)
        return path

    def _run(self, fit, validate_only=False):
        with tempfile.TemporaryDirectory() as temp_dir:
            self._write(temp_dir, '0_tiny_kong.BIKINI2.sluggie', {'ChunkNumber': 75, 'FileIndex': 0})
            low = self._write(temp_dir, '1_L_tiny_kong.gpl.sluggie', {'ChunkNumber': 75, 'FileIndex': 1})
            with mock.patch.object(patch_dispatch, 'SEARCH_DIR', temp_dir), \
                    mock.patch.object(patch_dispatch, 'ROOT_DIR', temp_dir), \
                    mock.patch('SluggiesTools.patch_dispatch._check_low_fit', return_value=fit), \
                    mock.patch('SluggiesTools.patch_dispatch._build_partner_block', return_value=True), \
                    mock.patch('SluggiesTools.patch_dispatch._patch_sluggie') as patch, \
                    mock.patch.object(start.slogger, 'warning') as warning, \
                    mock.patch.object(start.slogger, 'info'):
                ok = patch_dispatch.run_patching(['0_tiny_kong.BIKINI2.sluggie'], target_id='0x39',
                                                 validate_only=validate_only, low_fallback=low)
                records = patch_dispatch._low_change.read(temp_dir)
        patched = [os.path.basename(call.args[0]) for call in patch.call_args_list]
        return ok, patched, warning, records

    def test_low_model_that_fits_is_kept(self):
        ok, patched, warning, records = self._run((True, 'L_tiny_kong.gpl', []))
        self.assertTrue(ok)
        self.assertEqual(patched, ['0_tiny_kong.BIKINI2.sluggie'])
        warning.assert_not_called()
        self.assertEqual(records, [])

    def test_low_model_that_does_not_fit_is_replaced_warned_and_recorded(self):
        ok, patched, warning, records = self._run((False, 'L_tiny_kong.gpl', ['bones removed']))
        self.assertTrue(ok)
        self.assertEqual(patched, ['0_tiny_kong.BIKINI2.sluggie', '1_L_tiny_kong.gpl.sluggie'])
        self.assertIn('Low model changed', warning.call_args.args[0])
        self.assertEqual([(r['target'], r['low'], r['problems']) for r in records],
                         [('0x39', '1_L_tiny_kong.gpl.sluggie', ['bones removed'])])
        self.assertIn('now based on 1_L_tiny_kong.gpl.sluggie', patch_dispatch._low_change.toast_text(records))

    def test_failed_check_takes_the_fallback(self):
        _, patched, _, _ = self._run((None, None, []))
        self.assertEqual(len(patched), 2)

    def test_validate_only_checks_the_fallback_but_records_nothing(self):
        _, patched, warning, records = self._run((False, 'L_tiny_kong.gpl', ['x']), validate_only=True)
        self.assertEqual(len(patched), 2)
        self.assertIn('would change', warning.call_args.args[0])
        self.assertEqual(records, [])


class StadiumCollisionDispatchTests(unittest.TestCase):
    """A .sluggie with StadiumCollision also runs the collision writer."""

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_collision_script_runs_after_the_model(self, mock_run, _mock_hs_check):
        model = {'ChunkNumber': 10, 'FileIndex': 0, 'StadiumCollision': []}
        patch_dispatch._patch_sluggie('/tmp/sta.sluggie', model, False)
        # the collision is checked (nothing written) before the model is patched, and written after it
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertEqual(len(commands), 3)
        check, model_patch, write = commands
        self.assertIn(patch_dispatch.COLLISION_SCRIPT, check)
        self.assertIn('--dry-run', check)
        self.assertNotIn(patch_dispatch.COLLISION_SCRIPT, model_patch)
        self.assertIn(patch_dispatch.COLLISION_SCRIPT, write)
        self.assertNotIn('--dry-run', write)
        self.assertNotIn('--unpatch', write)

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_a_refused_collision_stops_before_the_model_is_patched(self, mock_run, _mock_hs_check):
        mock_run.side_effect = subprocess.CalledProcessError(1, 'collision')
        model = {'ChunkNumber': 10, 'FileIndex': 0, 'StadiumCollision': []}
        with self.assertRaises(subprocess.CalledProcessError):
            patch_dispatch._patch_sluggie('/tmp/sta.sluggie', model, False)
        self.assertEqual(mock_run.call_count, 1)
        self.assertIn('--dry-run', mock_run.call_args_list[0][0][0])

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_unpatch_restores_collision(self, mock_run, _mock_hs_check):
        model = {'ChunkNumber': 10, 'FileIndex': 0, 'UseHammerspace': True, 'StadiumCollision': [{}]}
        patch_dispatch._patch_sluggie('/tmp/sta.sluggie', model, True)
        cmd = mock_run.call_args_list[-1][0][0]
        self.assertIn(patch_dispatch.COLLISION_SCRIPT, cmd)
        self.assertIn('--unpatch', cmd)

    @mock.patch('SluggiesTools.patch_dispatch._current_model_in_hammerspace', return_value=False)
    @mock.patch('start.subprocess.run')
    def test_no_field_no_collision_step(self, mock_run, _mock_hs_check):
        patch_dispatch._patch_sluggie('/tmp/sta.sluggie', {'ChunkNumber': 10, 'FileIndex': 0}, False)
        mock_run.assert_called_once()


class PatchExitCodeTests(unittest.TestCase):
    """A failed .png patch and a failed plain unpatch fail the command, like a failed .sluggie patch."""

    def test_png_failures_fail_the_run(self):
        self.assertFalse(patch_dispatch.run_patching(['tex.png'], unpatch=True))             # --unpatch takes no .png
        with mock.patch.object(patch_dispatch._tex, 'resolve_png_to_texture', side_effect=ValueError('no such texture')):
            self.assertFalse(patch_dispatch.run_patching(['tex.png']))
        target = PngTextureTarget(png_path='/tmp/tex.png', sluggie_path='/tmp/model.sluggie', descriptor={},
                                  texture_index=0)
        with mock.patch.object(patch_dispatch._tex, 'resolve_png_to_texture', return_value=target):
            with mock.patch.object(patch_dispatch, '_load_sluggie', side_effect=OSError('gone')):
                self.assertFalse(patch_dispatch.run_patching(['tex.png']))
            with (mock.patch.object(patch_dispatch, '_load_sluggie', return_value={'SluggiesModel': {}}),
                  mock.patch.object(patch_dispatch, '_patch_png',
                                    side_effect=subprocess.CalledProcessError(1, 'patch'))):
                self.assertFalse(patch_dispatch.run_patching(['tex.png']))
            with (mock.patch.object(patch_dispatch, '_load_sluggie', return_value={'SluggiesModel': {}}),
                  mock.patch.object(patch_dispatch, '_patch_png')):
                self.assertTrue(patch_dispatch.run_patching(['tex.png']))

    def test_a_failed_plain_unpatch_exits_1(self):
        from SluggiesTools.Hammerspace import DatAllocation
        with (mock.patch.object(sys, 'argv', ['start.py', '--unpatch', 'model.sluggie']),
              mock.patch.object(DatAllocation, 'defragBackupPending', return_value=False),
              mock.patch.object(patch_dispatch, 'run_patching', return_value=False)):
            self.assertEqual(start.main(), 1)


class InterruptedDefragTests(unittest.TestCase):
    """A pending defrag backup is restored before any other command reads or writes the output files."""

    def _main(self, argv, pending, restore_ok=True):
        from SluggiesTools.Hammerspace import DatAllocation
        calls = []
        with (
            mock.patch.object(sys, 'argv', ['start.py', *argv]),
            mock.patch.object(DatAllocation, 'defragBackupPending', return_value=pending),
            mock.patch.object(start, 'run_defrag_hammerspace',
                              side_effect=lambda dry_run=False: calls.append(('defrag', dry_run)) or restore_ok),
            mock.patch.object(start, 'run_deploy_game_files', side_effect=lambda: calls.append('deploy') or True),
            mock.patch.object(start, 'run_gui', side_effect=lambda: calls.append('gui')),
        ):
            return start.main(), calls

    def test_nothing_pending_runs_the_command(self):
        self.assertEqual(self._main(['--deploy-game-files'], pending=False), (0, ['deploy']))

    def test_pending_backup_is_restored_first(self):
        self.assertEqual(self._main(['--deploy-game-files'], pending=True), (0, [('defrag', False), 'deploy']))

    def test_a_failed_restore_stops_the_command(self):
        self.assertEqual(self._main(['--deploy-game-files'], pending=True, restore_ok=False),
                         (1, [('defrag', False)]))

    def test_defrag_and_gui_handle_it_themselves(self):
        self.assertEqual(self._main(['--defrag-hammerspace', '--dry-run'], pending=True), (0, [('defrag', True)]))
        self.assertEqual(self._main(['--gui'], pending=True), (0, ['gui']))


class ModeTableTests(unittest.TestCase):
    """``start.MODES`` is the one list of commands: what runs, what takes ``--dry-run``, what changes player memory."""

    def parse(self, *argv):
        with mock.patch.object(sys, 'argv', ['start.py', *argv]):
            return start.parse_args()

    def test_dry_run_and_memory_sets(self):
        self.assertEqual({m.attr for m in start.MODES if m.dry_run}, {
            'roster', 'game_options', 'load_roster', 'defrag_hammerspace', 'patch_slot', 'clear_slot', 'rename_slot',
            'set_voice', 'set_char_voice', 'set_species_clip', 'copy_slot', 'set_stats', 'set_icon', 'apply_slots',
            'apply_stat_edits', 'apply_gameplay', 'import_slgmodel', 'custom_cpu', 'custom_cpu_off',
            'custom_cpu_picture', 'bench', 'bench_off', 'captains', 'captains_off'})
        self.assertEqual({m.attr for m in start.MODES if m.memory}, {
            'patch', 'unpatch', 'patch_slot', 'clear_slot', 'copy_slot', 'import_slgmodel', 'apply_slots',
            'load_roster', 'write_slot_blocks', 'write_slot_equipment', 'roster', 'game_options'})
        self.assertEqual(len({m.attr for m in start.MODES}), len(start.MODES))

    def test_selection(self):
        self.assertEqual(start.selected_mode(self.parse('--unpatch', '--target-id', '0x13')).attr, 'unpatch')
        self.assertEqual(start.selected_mode(self.parse('--roster-derive')).attr, 'roster_derive')
        self.assertEqual(start.selected_mode(self.parse('--rename-slot', '0x0D', 'Toad', '--dry-run')).attr,
                         'rename_slot')
        for argv in (('--export', '--dry-run'), ('--patch', 'a.sluggie', '--dry-run')):
            with self.subTest(argv=argv), mock.patch('sys.stderr'), self.assertRaises(SystemExit):
                self.parse(*argv)

    def test_an_empty_value_still_selects_its_command(self):
        self.assertEqual(start.selected_mode(self.parse('--clear-slot', '')).attr, 'clear_slot')
        self.assertEqual(start.selected_mode(self.parse('--save-roster', '')).attr, 'save_roster')

    def test_options_without_a_command_are_an_error(self):
        with mock.patch('sys.stderr'), self.assertRaises(SystemExit) as raised:
            self.parse('--accept-gecko-break')
        self.assertEqual(raised.exception.code, 2)

    def test_a_failed_child_script_fails_the_command_without_a_traceback(self):
        failed = mock.Mock(returncode=1)
        with (mock.patch.object(start.subprocess, 'run', return_value=failed),
              mock.patch.object(start.slogger, 'error') as error):
            self.assertFalse(start.run_resplit_unused())
            self.assertFalse(start.run_export_icons())
        self.assertEqual(error.call_count, 2)
        with mock.patch.object(start.subprocess, 'run', return_value=mock.Mock(returncode=0)):
            self.assertTrue(start.run_resplit_unused())
            self.assertTrue(start.run_export_icons())

    def test_changes_game_memory(self):
        self.assertTrue(start._changes_game_memory(self.parse('--patch', 'a.sluggie')))
        self.assertTrue(start._changes_game_memory(self.parse('--unpatch', '--target-id', '0x13')))
        self.assertFalse(start._changes_game_memory(self.parse('--patch', 'a.sluggie', '--validate-only')))
        self.assertFalse(start._changes_game_memory(self.parse('--apply-slots', 'e.json', '--dry-run')))
        self.assertFalse(start._changes_game_memory(self.parse('--rename-slot', '0x0D', 'Toad')))
        self.assertFalse(start._changes_game_memory(self.parse('--game-options')))
        self.assertTrue(start._changes_game_memory(self.parse('--game-options', '--on', 'cpu_vs_cpu')))

    def test_roster_dispatch(self):
        from SluggiesTools.Hammerspace import DatAllocation
        for argv, expected in ((('--roster', '--config', 'c.json'), 'switch'),
                               (('--roster', '--config', 'c.json', '--fresh'), 'roster'),
                               (('--roster', '--remove'), 'roster')):
            calls = []
            with (mock.patch.object(sys, 'argv', ['start.py', *argv]),
                  mock.patch.object(DatAllocation, 'defragBackupPending', return_value=False),
                  mock.patch.object(start, '_memory_snapshot', return_value=None),
                  mock.patch.object(start, 'run_roster_switch', side_effect=lambda *a, **k: calls.append('switch') or True),
                  mock.patch.object(start, 'run_roster', side_effect=lambda *a, **k: calls.append('roster') or False)):
                code = start.main()
            self.assertEqual((calls, code), ([expected], 0 if expected == 'switch' else 1), argv)
