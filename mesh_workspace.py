"""Scene layout, triangle picking and non-destructive UV edits."""
import math

import numpy as np


def scene_layout(models):
    offsets, bounds = {}, []
    cursor = 0.
    for key, state in models.items():
        pts = np.asarray(state['pts'], dtype=float)
        if not len(pts):
            continue
        low, high = pts.min(axis=0), pts.max(axis=0)
        center = (high + low) * .5
        size = max(float((high - low).max()), .05)
        offset = np.array((cursor - low[0], -center[1], -center[2]))
        offsets[key] = tuple(offset)
        bounds.extend((low + offset, high + offset))
        cursor += max(float(high[0] - low[0]), .05) + size * .25
    if not bounds:
        return offsets, (0., 0., 0.), 1.
    low, high = np.min(bounds, axis=0), np.max(bounds, axis=0)
    return offsets, tuple((low + high) * .5), 1.65 / max(float((high - low).max()), .05)


def pick_triangle(start, end, points, triangles):
    if not len(triangles):
        return None
    direction = np.asarray(end, dtype=float) - start
    vertices = np.asarray(points, dtype=float)[np.asarray(triangles, dtype=int)]
    v0 = vertices[:, 0]
    e1, e2 = vertices[:, 1] - v0, vertices[:, 2] - v0
    cross = np.cross(direction, e2)
    det = np.einsum('ij,ij->i', e1, cross)
    valid = abs(det) > 1e-10
    inv = np.divide(1., det, out=np.zeros_like(det), where=valid)
    t = start - v0
    u = inv * np.einsum('ij,ij->i', t, cross)
    q = np.cross(t, e1)
    v = inv * (q @ direction)
    distance = inv * np.einsum('ij,ij->i', e2, q)
    hit = valid & (u >= 0.) & (v >= 0.) & (u + v <= 1.) & (distance >= 0.) & (distance <= 1.)
    if not hit.any():
        return None
    return tuple(triangles[int(np.argmin(np.where(hit, distance, np.inf)))])


def transform_uv(mesh, selected, offset, scale, degrees):
    """Give edited faces new vertex slots so adjacent faces retain their UVs."""
    if not selected or mesh['uvs'] is None or len(mesh['pts']) != len(mesh['uvs']):
        raise ValueError('Выберите грани модели с UV')
    if not all(math.isfinite(value) for value in (*offset, *scale, degrees)):
        raise ValueError('Введите конечные значения UV')
    ids = sorted({i for face in selected for i in face})
    center = np.asarray(mesh['uvs'], dtype=float)[ids].mean(axis=0)
    angle = math.radians(degrees)
    cs, sn = math.cos(angle), math.sin(angle)
    transform = np.array(((cs, -sn), (sn, cs)))
    pts, normals, uv = list(mesh['pts']), list(mesh['nrms']), list(mesh['uvs'])
    lookup = {}
    for i in ids:
        lookup[i] = len(pts)
        pts.append(pts[i])
        normals.append(normals[i])
        moved = transform @ ((np.asarray(uv[i]) - center) * scale) + center + offset
        uv.append(tuple(moved))
    remap = {face: tuple(lookup[i] for i in face) for face in selected}

    def mapped(faces):
        return [remap.get(tuple(face), tuple(face)) for face in faces]

    raw = dict(mesh['raw'])
    raw.update(best_tris=mapped(raw.get('best_tris', mesh['tris'])), pts=pts, nrms=normals, uvs=uv,
               pts_arr=np.asarray(pts, dtype=np.float32), uvs_arr=np.asarray(uv, dtype=np.float32))
    return dict(pts=pts, nrms=normals, uvs=uv, tris=mapped(mesh['tris']),
                mat_groups=[(name, mapped(faces)) for name, faces in mesh['mat_groups']],
                raw=raw, selected=set(remap.values()))
