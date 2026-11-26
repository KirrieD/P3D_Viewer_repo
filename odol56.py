"""Client for the standalone DayZ ODOL reader and Viewer mesh conversion."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

from p3d_proxy_parser import read_odol_proxies


def load_odol56(path, data):
    command = ([str(Path(sys.executable).parent / 'tools' / 'odol56_reader' / 'odol56_reader.exe')]
               if getattr(sys, 'frozen', False)
               else [sys.executable, '-B', str(Path(__file__).parent / 'third_party' / 'dzob_odol_reader' / 'reader.py')])
    if not Path(command[-1]).is_file():
        raise RuntimeError('Считыватель DayZ ODOL 56 не найден. Проверьте папку tools/odol56_reader.')
    with tempfile.TemporaryDirectory(prefix='p3dv-odol56-') as temp:
        result = Path(temp) / 'model.json'
        try:
            process = subprocess.run(
                [*command, str(Path(path).absolute()), str(result)],
                cwd=temp, capture_output=True, timeout=60,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Считыватель ODOL 56 не завершил разбор за 60 секунд.') from exc
        if process.returncode or not result.is_file():
            error = process.stderr.decode('utf-8', 'replace').strip()[-500:]
            raise RuntimeError(f'Не удалось загрузить ODOL 56: {error or process.returncode}')
        decoded = json.loads(result.read_bytes())
    proxies = decoded['proxies'] if decoded.get('format') == 'MLOD' else read_odol_proxies(data, decoded['lod'])
    return viewer_mesh(decoded, proxies or [])


def viewer_mesh(decoded, proxies):
    mlod = decoded.get('format') == 'MLOD'
    if not mlod and decoded['version'] != 56:
        raise ValueError('Ожидалась модель DayZ ODOL 56')
    pts, nrms, uvs = decoded['vertices'], decoded['normals'], decoded['uvs']
    if not pts or len(nrms) != len(pts) or (uvs and len(uvs) != len(pts)):
        raise ValueError('Несогласованные массивы геометрии ODOL 56')
    pts_arr = np.asarray(pts, dtype=np.float32)
    nrms_arr = np.asarray(nrms, dtype=np.float32)
    uv_arr = np.asarray(uvs, dtype=np.float32) if uvs else None
    if pts_arr.shape != (len(pts), 3) or nrms_arr.shape != pts_arr.shape:
        raise ValueError('Неверная размерность вершин ODOL 56')
    if uv_arr is not None and uv_arr.shape != (len(pts), 2):
        raise ValueError('Неверная размерность UV ODOL 56')
    if not all(np.isfinite(array).all() for array in (pts_arr, nrms_arr, uv_arr) if array is not None):
        raise ValueError('Геометрия ODOL 56 содержит нечисловые значения')

    tris, face_mats, groups = [], [], {}
    surfaces = {}
    group_keys = {}
    proxy_faces, equipment_faces = set(), set()
    for selection, faces in decoded.get('named_faces', {}).items():
        name = selection.casefold()
        if name.startswith('proxy:'):
            proxy_faces.update(faces)
        elif name in ('rightshoulder', 'leftshoulder', 'pelvis'):
            equipment_faces.update(faces)
    # Binarization can duplicate an anchor under a bone selection (with distinct
    # vertex indices). An identical triangle is still a helper, regardless of its slot.
    def triangle_points(face):
        return tuple(sorted(tuple(pts[i]) for i in face))

    anchors = {triangle_points(decoded['faces'][index]) for index in proxy_faces
               if 0 <= index < len(decoded['faces']) and len(decoded['faces'][index]) == 3}
    hidden = 0
    texture_hint = ''
    for index, (face, (texture, material)) in enumerate(
            zip(decoded['faces'], decoded['face_slots'], strict=True)):
        if index in proxy_faces:
            hidden += 1
            continue
        if any(type(i) is not int or not 0 <= i < len(pts) for i in face):
            raise ValueError('Грань ODOL 56 ссылается на несуществующую вершину')
        if len(face) < 3:
            continue
        if anchors and len(face) == 3 and triangle_points(face) in anchors:
            hidden += 1
            continue
        # Equipment anchors may also be stored as an unmaterialed 20 × 40 cm
        # right triangle in a bone selection without a proxy: selection.
        if index in equipment_faces and not texture and not material and len(face) == 3:
            lengths = sorted(math.dist(pts[face[i - 1]], pts[face[i]]) for i in range(3))
            if all(math.isclose(actual, expected, abs_tol=.001)
                   for actual, expected in zip(lengths, (.2, .4, math.hypot(.2, .4)))):
                hidden += 1
                continue
        pair = (texture, material)
        if pair not in group_keys:
            key = material or texture
            if key in surfaces:
                key = f'{key} | {texture or "—"}'
            group_keys[pair] = key
            surfaces[key] = pair
        path = group_keys[pair]
        texture_hint = texture_hint or texture
        group = groups.setdefault(path, [])
        for i in range(1, len(face) - 1):
            triangle = (face[0], face[i], face[i + 1])
            if len(set(triangle)) != 3:
                continue
            tris.append(triangle)
            face_mats.append(path)
            group.append(triangle)
    if not tris:
        raise ValueError('В ODOL 56 нет граней для отображения')
    group_list = [(path, faces) for path, faces in groups.items() if faces]
    if hidden:
        # Helper-only vertices must also stay out of the camera bounds.
        used = sorted({index for triangle in tris for index in triangle})
        if len(used) < len(pts):
            new_index = {old: new for new, old in enumerate(used)}

            def remap(faces):
                return [tuple(new_index[index] for index in triangle) for triangle in faces]

            tris = remap(tris)
            group_list = [(path, remap(faces)) for path, faces in group_list]
            pts_arr, nrms_arr = pts_arr[used], nrms_arr[used]
            pts, nrms = pts_arr.tolist(), nrms_arr.tolist()
            if uv_arr is not None:
                uv_arr = uv_arr[used]
                uvs = uv_arr.tolist()
    count = len(tris)
    # Preserve decoded faces on first display. These limits only seed legacy
    # manual cleanup controls after the user changes their settings.
    sample = pts_arr[np.asarray(tris[::max(1, count // 1000)])]
    lengths = np.linalg.norm(sample - np.roll(sample, 1, axis=1), axis=2)
    base = max(1e-6, float(np.median(lengths)))
    raw = {
        'face_map': [(i, i + 1) for i in range(count)],
        'proxies': proxies, 'mat_list': [path for path, _ in group_list],
        'nf': count, 'n_mats': len(group_list),
        'best_tris': tris, 'pts': pts, 'nrms': nrms, 'uvs': uvs,
        'pts_arr': pts_arr, 'uvs_arr': uv_arr, 'base_limit': base,
        'robust_limit': base, 'limit': base * 50, 'face_mats': face_mats,
        'initial_split': 0, 'exact_materials': True, 'surface_textures': surfaces,
        'model_origin': decoded.get('model_origin', (0., 0., 0.)),
        'diag': {'decoder': 'MLOD' if mlod else 'DayZ ODOL 56', 'lod': decoded['lod'], 'good_tris': count,
                 'hidden_helper_faces': hidden},
    }
    valid_slots = set(surfaces.values())
    raw['selection_material_slots'] = {
        name: [list(pair) for pair in sorted({
            tuple(decoded['face_slots'][i]) for i in faces
            if 0 <= i < len(decoded['face_slots']) and i not in proxy_faces
        } & valid_slots)]
        for name, faces in decoded.get('selection_faces', {}).items()
    }
    return pts, uvs, nrms, tris, texture_hint, group_list, raw
