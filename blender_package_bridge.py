"""Executed inside Blender. Jobs are consumed by a Blender application timer."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector


AXES = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def _import_obj(path, collection):
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(path), forward_axis='NEGATIVE_Y', up_axis='Z')
    imported = [obj for obj in bpy.data.objects if obj not in before and obj.type == 'MESH']
    if not imported:
        raise ValueError(f'No mesh found in {path}')
    for obj in imported:
        for owner in list(obj.users_collection):
            owner.objects.unlink(obj)
        collection.objects.link(obj)
    return imported


def _material(folder, data, label):
    material = bpy.data.materials.new(label)
    material.use_nodes = True
    tree = material.node_tree
    shader = tree.nodes.get('Principled BSDF')
    for index, (key, socket) in enumerate((('color', 'Base Color'), ('alpha', 'Alpha'), ('normal', 'Normal'))):
        if not data.get(key):
            continue
        image = bpy.data.images.load(str(folder / data[key]), check_existing=True)
        if key != 'color':
            image.colorspace_settings.name = 'Non-Color'
        node = tree.nodes.new('ShaderNodeTexImage')
        node.image = image
        node.label = key
        node.location = (-540, 240 - index * 280)
        if key == 'normal':
            normal = tree.nodes.new('ShaderNodeNormalMap')
            normal.location = (-250, -300)
            tree.links.new(node.outputs['Color'], normal.inputs['Color'])
            tree.links.new(normal.outputs['Normal'], shader.inputs[socket])
        else:
            tree.links.new(node.outputs['Color'], shader.inputs[socket])
    return material


def import_package(manifest):
    manifest = Path(manifest)
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if data.get('version') != 1:
        raise ValueError(f'Unsupported export manifest {manifest}')
    folder = manifest.parent
    collection = bpy.data.collections.new(folder.name)
    bpy.context.scene.collection.children.link(collection)
    root = bpy.data.objects.new(data['name'], None)
    collection.objects.link(root)
    root.location = AXES @ Vector(data.get('offset', (0, 0, 0)))
    root.empty_display_size = .05
    materials = [_material(folder, material, f'{folder.name} / {material["name"] or i + 1}')
                 for i, material in enumerate(data['materials'])]
    for obj in _import_obj(folder / data['mesh'], collection):
        obj.parent = root
        for i, current in enumerate(obj.data.materials):
            if current and current.name.startswith('material_'):
                index = int(current.name.split('_', 1)[1].split('.', 1)[0])
                if 0 <= index < len(materials):
                    obj.data.materials[i] = materials[index]
    for i, proxy in enumerate(json.loads((folder / data['proxies']).read_text(encoding='utf-8'))):
        path = proxy.get('name', '').replace('\\', '/')
        anchor = bpy.data.objects.new(f'{i + 1:02d} {path.rsplit("/", 1)[-1]}', None)
        collection.objects.link(anchor)
        anchor.parent = root
        anchor.empty_display_type = 'ARROWS'
        anchor.empty_display_size = .04
        basis = Matrix([proxy['mat'][j::3] for j in range(3)])
        transform = (AXES @ basis @ AXES.transposed()).to_4x4()
        transform.translation = AXES @ Vector(proxy['pos'])
        anchor.matrix_basis = transform
        if proxy.get('mesh'):
            for obj in _import_obj(folder / proxy['mesh'], collection):
                obj.parent = anchor
    return collection


def start(inbox):
    inbox = Path(inbox)

    def poll():
        (inbox / 'alive').touch()
        for job in sorted(inbox.glob('*.json')):
            claimed = job.with_suffix('.working')
            try:
                job.rename(claimed)
            except FileNotFoundError:
                continue
            try:
                for path in json.loads(claimed.read_text(encoding='utf-8')):
                    import_package(path)
            except Exception as exc:
                claimed.with_suffix('.error').write_text(str(exc), encoding='utf-8')
                print(f'P3D Viewer import: {exc}')
            finally:
                claimed.unlink(missing_ok=True)
        return 1.0

    bpy.app.timers.register(poll, first_interval=0.0, persistent=True)


if __name__ == '__main__' and '--' in sys.argv:
    start(sys.argv[sys.argv.index('--') + 1])
