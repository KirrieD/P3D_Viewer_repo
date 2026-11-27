# SPDX-License-Identifier: GPL-3.0-only
"""Standalone process exposing decoded DayZ visual LODs as JSON."""
import json
import sys
from pathlib import Path

from dzob.data_p3d_odol import ODOL_File
from dzob.data_p3d import P3D_MLOD, P3D_LOD_Resolution


def read_model(path):
    with Path(path).open('rb') as source:
        signature = source.read(4)
        source.seek(0)
        if signature == b'MLOD':
            return read_mlod(source)
        model = ODOL_File.read(source)
    drawable = [lod for lod in model.lods if lod.vertices and lod.faces]
    if not drawable:
        errors = '; '.join(str(reason) for _, reason in model.failed_lods[:2])
        raise ValueError(f'No drawable ODOL LOD: {errors}')
    visual = [lod for lod in drawable if 0 <= lod.resolution < 1000]
    lod = min(visual, key=lambda item: (item.resolution, item.index)) if visual else max(
        drawable, key=lambda item: len(item.faces))
    slots = [('', '')] * len(lod.faces)
    for section in lod.sections:
        texture = lod.textures[section.texture_index] if 0 <= section.texture_index < len(lod.textures) else ''
        material = lod.materials[section.material_index] if 0 <= section.material_index < len(lod.materials) else ''
        start, end = max(0, section.face_start), min(len(slots), section.face_end)
        if start < end:
            slots[start:end] = [(texture, material)] * (end - start)

    # Keep native ODOL axes and UVs. The Viewer applies its own display settings.
    return {
        'version': model.version,
        'lod': lod.index,
        'model_origin': model.bounding_center,
        'vertices': lod.vertices,
        'normals': lod.normals,
        'uvs': lod.uvs,
        'faces': lod.faces,
        'face_slots': slots,
        'named_faces': {
            selection.name: selection.faces for selection in lod.named_selections
            if selection.name.casefold().startswith('proxy:')
            or selection.name.casefold() in ('rightshoulder', 'leftshoulder', 'pelvis')
        },
        'selection_faces': {selection.name: selection.faces for selection in lod.named_selections
                            if selection.is_sectional and selection.faces},
    }


def read_mlod(source):
    model = P3D_MLOD.read(source)
    drawable = [(index, lod) for index, lod in enumerate(model.lods) if lod.verts and lod.faces]
    if not drawable:
        raise ValueError('No drawable MLOD LOD')
    visual = [entry for entry in drawable if entry[1].resolution.lod == P3D_LOD_Resolution.VISUAL]
    index, lod = min(visual, key=lambda entry: entry[1].resolution.res) if visual else drawable[0]
    positions = [(x, z, y) for x, y, z, _ in lod.verts]
    vertices, normals, uvs, faces, slots = [], [], [], [], []
    corners = {}
    for points, normal_indices, face_uvs, texture, material, _ in lod.faces:
        face = []
        for vertex, normal, (u, v) in reversed(list(zip(points, normal_indices, face_uvs, strict=True))):
            key = (vertex, normal, u, v)
            if key not in corners:
                corners[key] = len(vertices)
                vertices.append(positions[vertex])
                x, y, z = lod.normals[normal]
                normals.append((x, z, y))
                uvs.append((u, 1 - v))
            face.append(corners[key])
        faces.append(face)
        slots.append((texture, material))
    named = {}
    selections = {}
    proxies = []
    for tag in lod.taggs:
        if not tag.is_proxy():
            if tag.is_selection() and tag.data.weight_faces:
                selections[tag.name] = [i for i, _ in tag.data.weight_faces]
            continue
        selected = [i for i, _ in tag.data.weight_faces]
        if not selected:
            owned = {i for i, _ in tag.data.weight_verts}
            selected = [i for i, face in enumerate(lod.faces) if set(face[0]).issubset(owned)]
        named[tag.name] = selected
        if len(selected) == 1 and len(lod.faces[selected[0]][0]) == 3:
            points = [positions[i] for i in lod.faces[selected[0]][0]]
            anchor = min(points, key=lambda a: sum(sum((x-y)**2 for x,y in zip(a,b)) for b in points))
            arms = [[x-y for x,y in zip(point, anchor)] for point in points if point != anchor]
            if len(arms) != 2 or any(not any(arm) for arm in arms):
                continue
            arms.sort(key=lambda arm: sum(v*v for v in arm))
            z, y = [[v / sum(x*x for x in arm)**.5 for v in arm] for arm in arms]
            x = [y[1]*z[2]-y[2]*z[1], y[2]*z[0]-y[0]*z[2], y[0]*z[1]-y[1]*z[0]]
            proxies.append({'name': tag.name, 'pos': anchor, 'mat': x+y+z,
                            'idx': int(tag.name.rsplit('.', 1)[1])})
    return {'format': 'MLOD', 'version': model.version, 'lod': index, 'vertices': vertices,
            'normals': normals, 'uvs': uvs, 'faces': faces, 'face_slots': slots,
            'named_faces': named, 'selection_faces': selections, 'proxies': proxies}


def main():
    try:
        result = read_model(sys.argv[1])
        with Path(sys.argv[2]).open('w', encoding='utf-8') as destination:
            json.dump(result, destination, allow_nan=False, separators=(',', ':'))
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
