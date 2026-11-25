import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from blender_package import write_model_package


class BlenderPackageTests(unittest.TestCase):
    def test_isolates_two_exports_and_writes_all_texture_channels(self):
        texture = np.array([[[12, 34, 56, 40]]], dtype=np.uint8)
        normals = np.array([[[127, 127, 255, 255]]], dtype=np.uint8)
        mesh = dict(pts=[(0, 0, 0), (1, 0, 0), (0, 1, 0)], nrms=[(0, 0, 1)] * 3,
                    uvs=[(0, 0), (1, 0), (0, 1)], mat_groups=[('body', [(0, 1, 2)])])
        proxy = dict(name='light', pos=[0, 0, 0], mat=[1,0,0,0,1,0,0,0,1])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first = write_model_package(folder, 'Pack', mesh, {'body': (texture, normals)}, [(proxy, None)])
            second = write_model_package(folder, 'Pack', mesh, {'body': (texture, normals)}, [])
            self.assertNotEqual(first.parent, second.parent)
            manifest = json.loads(first.read_text(encoding='utf-8'))
            material = manifest['materials'][0]
            self.assertEqual(Image.open(first.parent / material['alpha']).getpixel((0, 0)), 40)
            self.assertTrue((first.parent / material['normal']).is_file())
            self.assertTrue((first.parent / manifest['mesh']).is_file())
            self.assertEqual(json.loads((first.parent / manifest['proxies']).read_text())[0]['name'], 'light')
