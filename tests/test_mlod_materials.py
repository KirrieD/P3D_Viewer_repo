import struct
import unittest


BODY = (r'dz\gear\old.paa', r'dz\gear\old.rvmat')
NEW = (r'custom\gear\new_longer.paa', '')
BLANK = ('', '')
PROXY = ('proxy_only.paa', '')


def _face(vertices, slot):
    corners = b''.join(struct.pack('<IIff', vert, 0, 0.25 * vert, -0.0) for vert in vertices)
    if len(vertices) == 3:
        corners += b'preserve padding'
    return (struct.pack('<I', len(vertices)) + corners + struct.pack('<I', 0xFEDCBA98)
            + b''.join(item.encode('utf-8') + b'\0' for item in slot))


def _tag(name, payload=b'', *, active=True):
    return bytes([active]) + name + b'\0' + struct.pack('<I', len(payload)) + payload


def _lod(resolution, faces, tags=b''):
    positions = b''.join(struct.pack('<fffI', i, -0.0, i + .25, i + 128) for i in range(6))
    normal = struct.pack('<fff', 0, 2, -0.0)
    return (struct.pack('<4s6I', b'P3DM', 28, 256, 6, 1, len(faces), 19)
            + positions + normal + b''.join(_face(*face) for face in faces)
            + b'TAGG' + tags + _tag(b'#EndOfFile#') + struct.pack('<f', resolution))


def _model(*lods):
    return struct.pack('<4sII', b'MLOD', 257, len(lods)) + b''.join(lods)


class MlodMaterialsTests(unittest.TestCase):
    def test_lists_distinct_slots_in_file_order_and_preserves_blank_visual_faces(self):
        from mlod_materials import list_material_slots

        data = _model(
            _lod(1e13, [((0, 1, 2), BLANK)]),
            _lod(1, [((0, 1, 2), BODY), ((0, 1, 2, 3), BLANK), ((3, 4, 5), PROXY)],
                 _tag(b'Proxy:\\dz\\item.001', b'\0' * 6 + b'\0\0\1')),
            _lod(3, [((0, 1, 2), BODY), ((0, 1, 2), ('', 'another.rvmat'))]),
        )

        self.assertEqual(list_material_slots(data), [BODY, BLANK, ('', 'another.rvmat')])

    def test_rewrites_only_selected_face_strings_across_lods(self):
        from mlod_materials import rewrite_material_slots

        def sample(first, second):
            tags = _tag(b'#UVSet#', struct.pack('<I36f', 2, *[0.5] * 36))
            tags += _tag(b'#Unknown#', b'\x00literal P3DM TAGG ' + BODY[0].encode(), active=False)
            tags += _tag(b'proxy:\\dz\\bag.001', b'\0\0\0\1\1\1' + b'\0' * 3)
            return _model(
                _lod(1, [((0, 1, 2, 3), first), ((3, 4, 5), BODY), ((0, 1, 2), BLANK)], tags),
                _lod(1e13, [((0, 1, 2), BLANK), ((0, 1, 2), second)]),
                _lod(1e4, [((0, 1, 2), BLANK)]),
            ) + b'opaque trailing data'

        actual = rewrite_material_slots(sample(BODY, BODY), {BODY: ('custom/gear/new_longer.paa', '')})
        self.assertEqual(actual, sample(NEW, NEW))

    def test_assigns_blank_visual_slots_without_painting_proxy_or_geometry(self):
        from mlod_materials import rewrite_material_slots

        tags = _tag(b'proxy:\\dz\\item.001', b'\0' * 6 + b'\0\1')
        body = (0, 1, 2)
        proxy = (3, 4, 5)
        geometry = _lod(1e13, [(body, BLANK)])
        data = _model(_lod(1, [(body, BLANK), (proxy, BLANK)], tags), geometry)
        procedural = ('#(argb,8,8,3)color(1/2,1,0,1,co)', '')

        actual = rewrite_material_slots(data, {BLANK: procedural})
        self.assertEqual(actual, _model(_lod(1, [(body, procedural), (proxy, BLANK)], tags), geometry))

    def test_named_selections_report_only_member_faces_that_can_be_rewritten(self):
        from mlod_materials import list_selection_material_slots

        tags = _tag(b'camo', b'\1' * 6 + b'\1\0\1')
        tags += _tag(b'camo2', b'\1' * 6 + b'\0\1\0')
        tags += _tag(b'proxy:\\dz\\bag.001', b'\0' * 6 + b'\0\0\1')
        tags2 = _tag(b'camo', b'\1' * 6 + b'\1')
        other = ('other.paa', '')
        data = _model(
            _lod(1, [((0, 1, 2), BODY), ((1, 2, 3), BLANK), ((3, 4, 5), PROXY)], tags),
            _lod(3, [((1, 2, 3), other)], tags2),
        )

        self.assertEqual(list_selection_material_slots(data), {'camo': {BODY, other}, 'camo2': {BLANK}})

    def test_rejects_truncated_models_and_embedded_nul_replacements(self):
        from mlod_materials import rewrite_material_slots

        data = _model(_lod(1, [((0, 1, 2), BODY)]))
        with self.assertRaises(ValueError):
            rewrite_material_slots(data[:-1], {BODY: NEW})
        with self.assertRaises(ValueError):
            rewrite_material_slots(data, {BODY: ('new.paa\0orphaned', '')})

    def test_preserves_an_unedited_reference_exactly_when_the_other_changes(self):
        from mlod_materials import rewrite_material_slots

        face = (0, 1, 2)
        old = ('pbo/path/odd.paa', 'old.rvmat')
        new = (old[0], r'custom\new.rvmat')
        data = _model(_lod(1, [(face, old)]))

        self.assertEqual(rewrite_material_slots(data, {old: new}), _model(_lod(1, [(face, new)])))
