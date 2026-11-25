import tempfile
import struct
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from proxy_library import ProxyLibrary, reference_path
from p3d_proxy_parser import read_odol_proxies


class ProxyPlacementTests(unittest.TestCase):
    def test_name_and_position_come_from_the_requested_lod(self):
        def lod(name, x):
            transform = struct.pack('<12f4i', 1, 0, 0, 0, 1, 0, 0, 0, 1, x, 2, 3, 1, 2, -1, 0)
            return struct.pack('<I', 1) + name + b'\0' + transform

        first, second = lod(b'\\dz\\radio', 1), lod(b'\\dz\\light', 4)
        start = 40
        middle = start + len(first)
        end = middle + len(second)
        header = b'ODOL' + struct.pack('<II2f4I', 56, 2, 1, 2, middle, start, end, middle)
        data = header.ljust(start, b'\0') + first + second
        one = read_odol_proxies(data, 0)[0]
        two = read_odol_proxies(data, 1)[0]
        self.assertEqual((one['name'], one['pos']), (r'proxy:\dz\light.001', [4, 2, 3]))
        self.assertEqual((two['name'], two['pos']), (r'proxy:\dz\radio.001', [1, 2, 3]))
        self.assertIsNone(read_odol_proxies(data[:-1], 0))


class ProxyLibraryTests(unittest.TestCase):
    def test_known_model_uses_saved_geometry_after_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            asset = root / 'outside' / 'light.p3d'
            asset.parent.mkdir()
            asset.write_bytes(b'fixture')
            reference = r'proxy:\dz\gear\light.001'
            parse = Mock(return_value=([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
            resolve = Mock(return_value=asset)
            lib = ProxyLibrary(root / 'proxies')
            first = lib.load(reference, None, resolve, parse)
            second = ProxyLibrary(lib.root).load(reference, None, resolve, parse)
            self.assertEqual(parse.call_count, 1)
            self.assertEqual(resolve.call_count, 1)
            np.testing.assert_array_equal(first['pts'], second['pts'])
            self.assertEqual(list(lib.folder(reference).glob('*.p3d'))[0].read_bytes(), b'fixture')

    def test_variants_and_reused_reference_keep_their_own_geometry(self):
        with tempfile.TemporaryDirectory() as temp:
            lib = ProxyLibrary(Path(temp) / 'proxies')
            one, two = (Path(temp) / p / 'light.p3d' for p in ('a', 'b'))
            for asset in (one, two):
                asset.parent.mkdir()
                asset.touch()
            ref = r'proxy:\dz\light.001'
            a, b = [lib.import_variant(ref, asset) for asset in (one, two)]
            self.assertNotEqual(a, b)
            self.assertEqual(set(lib.variants(r'proxy:\dz\light.002')), {a, b})
            self.assertEqual(lib.variants(r'proxy:\other\light.001'), [])
            self.assertEqual(reference_path(ref), 'dz/light.p3d')


if __name__ == '__main__':
    unittest.main()
