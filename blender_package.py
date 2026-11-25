"""Write self-contained, independent packages for Blender."""
import json
from pathlib import Path
import re
import shutil
import tempfile

from PIL import Image


def _json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def _write_mesh(path, mesh, texture_files=None):
    points, normals, uv = mesh['pts'], mesh['nrms'], mesh['uvs']
    with path.open('w', encoding='utf-8') as output:
        if texture_files is not None:
            output.write('mtllib model.mtl\n')
        for x, y, z in points:
            output.write(f'v {x:.8g} {-z:.8g} {y:.8g}\n')
        if normals:
            for x, y, z in normals:
                output.write(f'vn {x:.8g} {-z:.8g} {y:.8g}\n')
        if uv:
            for u, v in uv:
                output.write(f'vt {u:.8g} {1-v:.8g}\n')
        for index, (_, triangles) in enumerate(mesh['mat_groups']):
            if texture_files is not None:
                output.write(f'usemtl material_{index}\n')
            for triangle in triangles:
                refs = []
                for i in triangle:
                    v = i + 1
                    refs.append(f'{v}/{v}/{v}' if uv and normals else
                                f'{v}/{v}' if uv else f'{v}//{v}' if normals else str(v))
                output.write('f ' + ' '.join(refs) + '\n')
    if texture_files is not None:
        lines = []
        for index, material in enumerate(texture_files):
            lines.extend((f'newmtl material_{index}', 'Kd 1 1 1'))
            for key, directive in (('color', 'map_Kd'), ('alpha', 'map_d'), ('normal', 'map_Bump')):
                if material.get(key):
                    lines.append(f'{directive} {material[key]}')
        path.with_suffix('.mtl').write_text('\n'.join(lines), encoding='utf-8')


def write_model_package(destination, name, mesh, textures, proxies, offset=(0, 0, 0), *, native=None, surfaces=None):
    destination = Path(destination)
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:80] or 'P3D'
    index = 1
    while True:
        folder = destination / (base if index == 1 else f'{base} ({index})')
        try:
            folder.mkdir()
            break
        except FileExistsError:
            index += 1
    try:
        materials = []
        for i, (material, _) in enumerate(mesh['mat_groups']):
            channels = {'name': str(material)}
            if surfaces is not None and material in surfaces:
                channels['p3d_texture'], channels['p3d_material'] = surfaces[material]
            color, normal = textures.get(material, (None, None))
            if color is not None:
                image = Image.fromarray(color).convert('RGBA')
                channels['color'] = f'material_{i}_color.png'
                image.save(folder / channels['color'])
                alpha = image.getchannel('A')
                if alpha.getextrema() != (255, 255):
                    channels['alpha'] = f'material_{i}_alpha.png'
                    alpha.save(folder / channels['alpha'])
            if normal is not None:
                channels['normal'] = f'material_{i}_normal.png'
                Image.fromarray(normal).convert('RGB').save(folder / channels['normal'])
            materials.append(channels)
        _write_mesh(folder / 'model.obj', mesh, materials)
        proxy_records = []
        for i, (point, geometry) in enumerate(proxies):
            record = {key: point[key] for key in ('name', 'pos', 'mat') if key in point}
            record['mesh'] = None
            if geometry is not None:
                filename = f'proxy_{i + 1}.obj'
                _write_mesh(folder / filename, geometry)
                record['mesh'] = filename
            proxy_records.append(record)
        _json(folder / 'proxies.json', proxy_records)
        manifest = folder / 'viewer_export.json'
        data = {'version': 1, 'name': name, 'offset': list(offset), 'mesh': 'model.obj',
                'materials': materials, 'proxies': 'proxies.json'}
        if native:
            source, addon_path = native
            source = Path(source)
            shutil.copy2(source, folder / source.name)
            config = source.with_name('model.cfg')
            if config.is_file():
                shutil.copy2(config, folder / config.name)
            data.update(p3d=source.name, addon_path=addon_path, viewer_source=str(source))
        _json(manifest, data)
        return manifest
    except BaseException:
        if folder.resolve().parent == destination.resolve():
            shutil.rmtree(folder)
        raise


def launch_import(blender, manifests):
    """A session with this bridge receives imports on the Blender main thread."""
    import os
    import subprocess
    import sys
    import time

    inbox = Path(tempfile.gettempdir()) / 'p3d_viewer_blender_v4'
    inbox.mkdir(exist_ok=True)
    bridge = Path(__file__).with_name('blender_package_bridge.py')
    with tempfile.NamedTemporaryFile(dir=inbox, suffix='.pending', delete=False) as file:
        pending = Path(file.name)
    _json(pending, [str(path) for path in manifests])
    pending.rename(pending.with_suffix('.json'))
    heartbeat = inbox / 'alive'
    if not heartbeat.exists() or time.time() - heartbeat.stat().st_mtime > 6:
        subprocess.Popen([blender, '--python', str(bridge), '--', str(inbox)],
                         cwd=Path(blender).parent)
