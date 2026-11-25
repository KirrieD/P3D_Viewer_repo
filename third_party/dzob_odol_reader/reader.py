# SPDX-License-Identifier: GPL-3.0-only
"""Standalone process exposing decoded DayZ visual LODs as JSON."""
import json
import sys
from pathlib import Path

from dzob.data_p3d_odol import ODOL_File


def read_model(path):
    with Path(path).open('rb') as source:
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
    }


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
