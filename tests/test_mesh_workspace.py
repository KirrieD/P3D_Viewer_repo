import unittest

from mesh_workspace import pick_triangle, transform_uv, scene_layout


class MeshWorkspaceTests(unittest.TestCase):
    def test_nearest_face_and_uv_seam_independence(self):
        points = [(0,0,0), (1,0,0), (0,1,0), (1,1,0)]
        faces = [(0,1,2), (1,3,2)]
        self.assertEqual(pick_triangle((.2,.2,1),(.2,.2,-1),points,faces), faces[0])
        mesh = dict(pts=points, nrms=[(0,0,1)] * 4, uvs=[(0,0),(1,0),(0,1),(1,1)],
                    tris=faces, mat_groups=[('surface', faces)], raw={'best_tris': faces})
        edited = transform_uv(mesh, {faces[0]}, (.25, 0), (1, 1), 0)
        self.assertEqual(edited['tris'][1], faces[1])
        self.assertEqual(edited['uvs'][:4], mesh['uvs'])
        self.assertEqual(edited['uvs'][edited['tris'][0][0]], (.25, 0))
        self.assertEqual(edited['raw']['best_tris'], edited['tris'])

    def test_scene_layout_does_not_overlap_models(self):
        models = {1: {'pts': [(0,0,0),(1,1,1)]}, 2: {'pts': [(0,0,0),(2,1,1)]}}
        offsets, center, scale = scene_layout(models)
        self.assertLess(offsets[1][0]+1, offsets[2][0])
        self.assertGreater(scale, 0)
