import unittest
from pathlib import Path
import tempfile

from odol56 import load_odol56, viewer_mesh
from test_mlod_materials import _lod, _model, _tag


class Odol56Tests(unittest.TestCase):
    def test_mlod_exports_named_material_selections_for_variant_preview(self):
        pair = ('old_co.paa', 'body.rvmat')
        selection = _tag(b'camo', b'\1\1\1\0\0\0\1')
        data = _model(_lod(1, [((0, 1, 2), pair)], selection))
        with tempfile.TemporaryDirectory() as tmp:
            p3d = Path(tmp) / 'model.p3d'
            p3d.write_bytes(data)
            raw = load_odol56(p3d, data)[-1]
        self.assertEqual(raw['selection_material_slots'], {'camo': [list(pair)]})

    def test_drops_proxy_and_equipment_helpers_only(self):
        decoded = {
            'version': 56, 'lod': 0,
            'vertices': [[0, 0, 0], [.2, 0, 0], [0, .4, 0], [1, 1, 0], [20, 0, 0]],
            'normals': [[0, 0, 1]] * 5, 'uvs': [[0, 0]] * 5,
            'faces': [[0, 1, 4], [0, 1, 2], [0, 1, 2], [1, 2, 3], [0, 1, 2]],
            'face_slots': [['', ''], ['', ''], ['', ''], ['', ''], ['visible.paa', '']],
            'named_faces': {'proxy:\\dz\\light.001': [0], 'rightshoulder': [1, 3, 4]},
        }
        proxies = [{'name': 'light', 'pos': [0, 0, 0]}]
        points, _, _, triangles, _, _, raw = viewer_mesh(decoded, proxies)
        self.assertEqual(triangles, [(0, 1, 2), (1, 2, 3), (0, 1, 2)])
        self.assertEqual(len(points), 4)
        self.assertEqual(raw['proxies'], proxies)
        self.assertEqual(raw['diag']['hidden_helper_faces'], 2)

    def test_triangulates_and_preserves_per_face_materials(self):
        decoded = {
            'version': 56, 'lod': 0,
            'vertices': [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            'normals': [[0, 0, 1]] * 4, 'uvs': [[0, 0]] * 4,
            'faces': [[0, 1, 2, 3], [0, 3, 2]],
            'face_slots': [['a.paa', 'a.rvmat'], ['b.paa', '']],
        }
        points, uvs, normals, triangles, texture, groups, raw = viewer_mesh(decoded, [])
        self.assertEqual(triangles, [(0, 1, 2), (0, 2, 3), (0, 3, 2)])
        self.assertEqual([name for name, _ in groups], ['a.rvmat', 'b.paa'])
        self.assertEqual(raw['face_mats'], ['a.rvmat', 'a.rvmat', 'b.paa'])
        self.assertEqual(raw['face_map'], [(0, 1), (1, 2), (2, 3)])
        self.assertEqual(texture, 'a.paa')
        self.assertTrue(raw['exact_materials'])
        decoded['faces'] = [[0, 1, 10]]
        decoded['face_slots'] = [['', '']]
        with self.assertRaises(ValueError):
            viewer_mesh(decoded, [])

    def test_duplicate_anchor_vertices_are_hidden_and_texture_variants_stay_separate(self):
        triangle = [[0, 0, 0], [2, 0, 0], [0, 1, 0]]
        decoded = {
            'version': 56, 'lod': 0, 'model_origin': [0, 1, 2],
            'vertices': triangle + triangle + [[0, 0, 1], [2, 0, 1], [0, 1, 1], [0, 0, 2]],
            'normals': [[0, 0, 1]] * 10, 'uvs': [[0, 0]] * 10,
            'faces': [[0, 1, 2], [5, 4, 3], [6, 7, 8], [7, 8, 9]],
            'face_slots': [['', ''], ['helper.paa', ''], ['a.paa', 'shared.rvmat'],
                           ['b.paa', 'shared.rvmat']],
            'named_faces': {'proxy:\\dz\\item.001': [0]},
        }
        _, _, _, faces, _, groups, raw = viewer_mesh(decoded, [])
        self.assertEqual(len(faces), 2)
        self.assertEqual(raw['diag']['hidden_helper_faces'], 2)
        self.assertEqual([raw['surface_textures'][name] for name, _ in groups],
                         [('a.paa', 'shared.rvmat'), ('b.paa', 'shared.rvmat')])
        self.assertEqual(raw['model_origin'], [0, 1, 2])
