"""Local P3D sources and reusable decoded geometry for proxy previews."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np


def reference_path(name):
    name = name.casefold().replace('\\', '/').removeprefix('proxy:').strip('/')
    name = re.sub(r'\.\d+$', '', name)
    parts = name.split('/')
    if not name or any(part in ('', '.', '..') or ':' in part for part in parts):
        return ''
    return name if name.endswith('.p3d') else name + '.p3d'


def valid_transform(proxy):
    try:
        pos = np.asarray(proxy['pos'], dtype=float)
        matrix = np.asarray(proxy['mat'], dtype=float).reshape(3, 3)
        return (pos.shape == (3,) and np.all(np.abs(pos) < 1e6)
                and np.all(np.abs(matrix) < 1e3) and abs(np.linalg.det(matrix)) > 1e-9)
    except (KeyError, TypeError, ValueError):
        return False


class ProxyLibrary:
    def __init__(self, root):
        self.root = Path(root)

    def folder(self, reference):
        path = reference_path(reference)
        if not path:
            raise ValueError('Неверная ссылка proxy')
        stem = re.sub(r'[^\w-]', '_', Path(path).stem, flags=re.ASCII)[:65]
        digest = hashlib.sha256(path.encode('utf-8')).hexdigest()[:16]
        return self.root / (stem + '_proxy') / digest

    def variants(self, reference):
        if not reference_path(reference):
            return []
        return sorted(p.name for p in self.folder(reference).glob('*.p3d'))

    @staticmethod
    def _publish(destination, write):
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as file:
            temporary = Path(file.name)
        try:
            write(temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    def import_variant(self, reference, source):
        source = Path(source)
        digest = hashlib.sha256(os.fsencode(str(source.resolve()).casefold())).hexdigest()[:12]
        stem = re.sub(r'[^\w -]', '_', source.stem)[:65]
        variant = f'{stem} [{digest}].p3d'
        destination = self.folder(reference) / variant
        if not destination.is_file():
            self._publish(destination, lambda target: shutil.copyfile(source, target))
        return variant

    def load(self, reference, variant, resolve, parse):
        folder = self.folder(reference)
        if variant and (Path(variant).name != variant or not variant.lower().endswith('.p3d')):
            raise ValueError('Неверное имя модели proxy')
        local = folder / (variant or Path(reference_path(reference)).name)
        if local.is_file():
            with local.open('rb') as file:
                modern = file.read(8) == b'ODOL8\0\0\0'
            cache = local.with_suffix('.mesh-v3.npz' if modern else '.mesh-v1.npz')
        else:
            cache = None
        if cache is not None and cache.is_file() and cache.stat().st_mtime_ns >= local.stat().st_mtime_ns:
            try:
                with np.load(cache, allow_pickle=False) as record:
                    return self._mesh(record['pts'], record['tris'])
            except (OSError, ValueError, KeyError, EOFError):
                pass
        if local.is_file():
            source = local
        elif variant:
            return None
        else:
            source = resolve(reference)
            if source is None:
                return None
        pts, tris = parse(str(source))
        mesh = self._mesh(pts, tris)
        if source != local:
            self._publish(local, lambda target: shutil.copyfile(source, target))
        if cache is None:
            with local.open('rb') as file:
                modern = file.read(8) == b'ODOL8\0\0\0'
            cache = local.with_suffix('.mesh-v3.npz' if modern else '.mesh-v1.npz')
        def write_cache(path):
            with path.open('wb') as output:
                np.savez(output, **mesh)
        self._publish(cache, write_cache)
        return mesh

    @staticmethod
    def _mesh(pts, tris):
        pts = np.asarray(pts, dtype=np.float32)
        tris = np.asarray(tris, dtype=np.int32)
        if (pts.ndim != 2 or pts.shape[1] != 3 or not len(pts) or not np.isfinite(pts).all()
                or tris.ndim != 2 or tris.shape[1] != 3 or not len(tris)
                or tris.min() < 0 or tris.max() >= len(pts)):
            raise ValueError('Некорректная геометрия proxy')
        return {'pts': pts, 'tris': tris}
