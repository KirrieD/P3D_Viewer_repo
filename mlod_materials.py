"""Read and replace face material references in DayZ MLOD P3D files."""

from collections.abc import Iterator
from dataclasses import dataclass
import math
import struct


MaterialSlot = tuple[str, str]

_HEADER = struct.Struct('<4sII')
_LOD_HEADER = struct.Struct('<4s6I')
_UINT = struct.Struct('<I')
_FLOAT = struct.Struct('<f')
_POINT_SIZE = 16
_NORMAL_SIZE = 12
_FACE_CORNER_SIZE = 16
# P3DM stores four corner records even on a triangle.
_FACE_HEADER_SIZE = _UINT.size + 4 * _FACE_CORNER_SIZE + _UINT.size


@dataclass(frozen=True, slots=True)
class _FaceMaterial:
    face_start: int
    start: int
    end: int
    slot: MaterialSlot


def _cstring(data: bytes, start: int) -> tuple[bytes, int]:
    end = data.find(b'\0', start)
    if end < 0:
        raise ValueError('Незавершённая строка в MLOD.')
    return data[start:end], end + 1


def _allows_blank_slot(resolution: float) -> bool:
    # Ordinary distance LODs and drawable crew views, including View Commander.
    return 0 <= resolution < 1300 or format(resolution, '.3e') == '1.000e+16'


def _proxy_faces(data: bytes, faces: list[_FaceMaterial], first_vertex: int,
                 point_count: int, face_members: set[int]) -> set[int]:
    if face_members:
        return face_members
    # Some exporters populate only the point membership of proxy selections.
    points = {index for index in range(point_count) if data[first_vertex + index]}
    if not points:
        return set()
    selected = set()
    for index, face in enumerate(faces):
        count_sides = _UINT.unpack_from(data, face.face_start)[0]
        start = face.face_start + _UINT.size
        vertices = (_UINT.unpack_from(data, start + side * _FACE_CORNER_SIZE)[0]
                    for side in range(count_sides))
        if points.issuperset(vertices):
            selected.add(index)
    return selected


def _lod_materials(data: bytes) -> Iterator[tuple[dict[int, _FaceMaterial], dict[str, set[int]]]]:
    """Yield editable face offsets and selection memberships in each LOD."""
    try:
        signature, version, lod_count = _HEADER.unpack_from(data)
        if signature != b'MLOD' or version != 257:
            raise ValueError('Ожидается редактируемый P3D в формате MLOD версии 257.')
        offset = _HEADER.size
        for _ in range(lod_count):
            signature, major, minor, point_count, normal_count, face_count, _ = _LOD_HEADER.unpack_from(data, offset)
            if signature != b'P3DM' or (major, minor) != (28, 256):
                raise ValueError('Неподдерживаемый формат LOD в MLOD.')
            offset += _LOD_HEADER.size + point_count * _POINT_SIZE + normal_count * _NORMAL_SIZE
            faces = []
            for _ in range(face_count):
                side_count = _UINT.unpack_from(data, offset)[0]
                if side_count not in (3, 4):
                    raise ValueError('Неподдерживаемая грань в MLOD.')
                start = offset + _FACE_HEADER_SIZE
                texture, after_texture = _cstring(data, start)
                rvmat, end = _cstring(data, after_texture)
                slot = (texture.decode('utf-8', 'surrogateescape'), rvmat.decode('utf-8', 'surrogateescape'))
                faces.append(_FaceMaterial(offset, start, end, slot))
                offset = end

            if data[offset:offset + 4] != b'TAGG':
                raise ValueError('Отсутствует секция TAGG в MLOD.')
            offset += 4
            proxies = set()
            selections: dict[str, set[int]] = {}
            while offset < len(data):
                active = data[offset]
                name, after_name = _cstring(data, offset + 1)
                size = _UINT.unpack_from(data, after_name)[0]
                payload_start = after_name + _UINT.size
                offset = payload_start + size
                if offset > len(data):
                    raise ValueError('Обрезанные данные TAGG в MLOD.')
                if name == b'#EndOfFile#':
                    if size:
                        raise ValueError('Повреждён маркер конца LOD в MLOD.')
                    break
                if not active or name.startswith(b'#') or name.endswith(b'#'):
                    continue
                is_proxy = name.lower().startswith(b'proxy:')
                if size != point_count + face_count:
                    if is_proxy:
                        raise ValueError('Повреждённое выделение прокси в MLOD.')
                    continue
                members = {index for index, weight in enumerate(data[payload_start + point_count:offset]) if weight}
                if is_proxy:
                    proxies.update(_proxy_faces(data, faces, payload_start, point_count, members))
                elif members:
                    decoded = name.decode('utf-8', 'surrogateescape')
                    selections.setdefault(decoded, set()).update(members)
            else:
                raise ValueError('Отсутствует маркер конца LOD в MLOD.')

            resolution = _FLOAT.unpack_from(data, offset)[0]
            offset += _FLOAT.size
            if not math.isfinite(resolution):
                raise ValueError('Некорректное разрешение LOD в MLOD.')
            allows_blank = _allows_blank_slot(resolution)
            eligible = {index: face for index, face in enumerate(faces)
                        if index not in proxies and (allows_blank or any(face.slot))}
            yield eligible, selections
    except struct.error as exc:
        raise ValueError('Обрезанные данные MLOD.') from exc


def list_material_slots(data: bytes) -> list[MaterialSlot]:
    """Return distinct editable pairs in first occurrence order."""
    return list(dict.fromkeys(face.slot for faces, _ in _lod_materials(data) for face in faces.values()))


def list_selection_material_slots(data: bytes) -> dict[str, set[MaterialSlot]]:
    """Return the editable material pairs used by each named face selection."""
    result: dict[str, set[MaterialSlot]] = {}
    for faces, selections in _lod_materials(data):
        for name, members in selections.items():
            slots = {faces[index].slot for index in members if index in faces}
            if slots:
                result.setdefault(name, set()).update(slots)
    return result


def _encode_replacement(original: MaterialSlot, replacement: MaterialSlot) -> bytes:
    components = []
    for previous, value in zip(original, replacement, strict=True):
        if '\0' in value:
            raise ValueError('Путь материала или текстуры содержит нулевой символ.')
        if value != previous and not value.startswith('#'):
            value = value.replace('/', '\\')
        components.append(value.encode('utf-8', 'surrogateescape') + b'\0')
    return b''.join(components)


def rewrite_material_slots(data: bytes, replacements: dict[MaterialSlot, MaterialSlot]) -> bytes:
    """Replace matching texture/RVMAT pairs without rebuilding the P3D model."""
    encoded = {old: _encode_replacement(old, new) for old, new in replacements.items() if old != new}
    result = bytearray()
    last_end = 0
    for faces, _ in _lod_materials(data):
        for face in faces.values():
            new_bytes = encoded.get(face.slot)
            if new_bytes is None:
                continue
            result.extend(data[last_end:face.start])
            result.extend(new_bytes)
            last_end = face.end
    if not last_end:
        return data
    result.extend(data[last_end:])
    return bytes(result)
