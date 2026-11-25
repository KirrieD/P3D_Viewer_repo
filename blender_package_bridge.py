"""Executed inside Blender. Jobs are consumed by a Blender application timer."""
import importlib
import json
import re
import shutil
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector


AXES = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
# DZOB swaps Y and Z from P3D, while our OBJ writer also flips the new Y.
NATIVE_PROXY_AXES = Matrix.Diagonal((1, -1, 1, 1))


def _import_obj(path, collection):
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(path), forward_axis='Y', up_axis='Z')
    imported = [obj for obj in bpy.data.objects if obj not in before and obj.type == 'MESH']
    if not imported:
        raise ValueError(f'No mesh found in {path}')
    for obj in imported:
        for owner in list(obj.users_collection):
            owner.objects.unlink(obj)
        collection.objects.link(obj)
    return imported


def _material(folder, data, label, material=None):
    if material is None:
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


def _native_plugin(path):
    import addon_utils

    if any(name.rsplit('.', 1)[-1] == 'Arma3ObjectBuilder' for name in bpy.context.preferences.addons.keys()):
        raise RuntimeError('Отключите Arma 3 Object Builder перед запуском DayZ Object Builder.')
    if path and path not in sys.path:
        sys.path.insert(0, path)
    matches = [module.__name__ for module in addon_utils.modules()
               if 'DayZ Object Builder' in module.bl_info.get('name', '')]
    for module in dict.fromkeys((*matches, 'DZObjectBuilder')):
        plugin = addon_utils.enable(module, default_set=True)
        if plugin:
            return plugin.__name__
    raise RuntimeError('Нужен DayZ Object Builder (DZOB) для Blender.')


def _proxy_path(path):
    return path.replace('\\', '/').strip('/').casefold().removesuffix('.p3d')


def _import_native_previews(manifest, data, imported):
    anchors = {}
    for obj in imported:
        proxy = obj.a3ob_properties_object_proxy
        if obj.type != 'MESH' or not proxy.is_a3_proxy:
            continue
        obj.hide_set(True)
        obj.hide_render = True
        # Keep each LOD's triangle for export and display one preview per attachment.
        lod = obj.parent.a3ob_properties_object
        priority = (lod.lod != '0', lod.resolution)
        key = _proxy_path(proxy.proxy_path), proxy.proxy_index
        if key not in anchors or priority < anchors[key][0]:
            anchors[key] = priority, obj

    if not data.get('proxies'):
        return
    folder = manifest.parent
    for record in json.loads((folder / data['proxies']).read_text(encoding='utf-8')):
        name = record.get('name', '').casefold().removeprefix('proxy:')
        match = re.fullmatch(r'(.+)\.(\d+)', name)
        if not record.get('mesh') or match is None:
            continue
        key = _proxy_path(match[1]), int(match[2])
        entry = anchors.pop(key, None)
        if entry is None:
            continue
        anchor = entry[1]
        for obj in _import_obj(folder / record['mesh'], anchor.users_collection[0]):
            obj.name = f'Вложение: {key[0].rsplit("/", 1)[-1]} {key[1]}'
            obj.data.transform(NATIVE_PROXY_AXES)
            obj.data.flip_normals()
            obj.parent = anchor


def _import_native(manifest, data):
    folder = manifest.parent
    plugin = _native_plugin(data.get('addon_path'))
    source = folder / data['p3d']
    original_config = folder / 'model.cfg'
    with source.open('rb') as file:
        signature = file.read(4)
        file.seek(0)
        if signature == b'ODOL' and not original_config.exists():
            odol = importlib.import_module(plugin + '.io.data_p3d_odol').ODOL_File.read(file)
            config = importlib.import_module(plugin + '.io.mcfg_from_odol')
            if config.is_worth_writing(odol):
                config.write_file([(source.stem, odol)], str(original_config))
    before = set(bpy.data.objects)
    result = bpy.ops.dzob.import_p3d(filepath=str(source), absolute_paths=False, proxy_action='SEPARATE',
                                    additional_data={'NORMALS', 'FLAGS', 'PROPS', 'MASS', 'SELECTIONS', 'UV', 'MATERIALS'})
    if 'FINISHED' not in result:
        raise ValueError(f'Не удалось импортировать {source.name}')
    imported = [obj for obj in bpy.data.objects if obj not in before]
    meshes = [obj for obj in imported if obj.type == 'MESH' and obj.a3ob_properties_object.is_a3_lod]
    if not meshes:
        raise ValueError(f'В {source.name} не импортировано ни одного LOD')
    for obj in imported:
        obj['p3dv_manifest'] = str(manifest)
    if original_config.is_file():
        text = bpy.data.texts.new(f'{folder.name} / model.cfg')
        text.write(original_config.read_text(encoding='utf-8-sig', errors='replace'))
        if 'cfgskeletons' in text.as_string().casefold():
            bpy.ops.dzob.import_mcfg(filepath=str(original_config), force_lowercase=False)
    channels = {}
    for material in data.get('materials', ()):
        pair = tuple(str(material.get(key, '')).replace('/', '\\').casefold()
                     for key in ('p3d_texture', 'p3d_material'))
        if any(pair):
            channels[pair] = material
    configured = set()
    for obj in meshes:
        for material in obj.data.materials:
            if material is None or material in configured:
                continue
            props = material.a3ob_properties_material
            pair = tuple(value.replace('/', '\\').casefold()
                         for value in (props.texture_path, props.material_path))
            if pair in channels:
                _material(folder, channels[pair], material.name, material)
                configured.add(material)
    _import_native_previews(manifest, data, imported)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = next((obj for obj in meshes if obj.data.polygons), meshes[0])
    return meshes


def _return_native(manifest):
    folder = manifest.parent
    data = json.loads(manifest.read_text(encoding='utf-8'))
    old = bpy.context.selected_objects[:]
    active = bpy.context.view_layer.objects.active
    selected = [obj for obj in bpy.context.visible_objects
                if obj.type == 'MESH' and obj.get('p3dv_manifest') == str(manifest)
                and obj.a3ob_properties_object.is_a3_lod]
    if not selected:
        raise ValueError('Нет видимых LOD выбранной модели.')
    index = 1
    while True:
        out = folder / ('Возврат' if index == 1 else f'Возврат ({index})')
        try:
            out.mkdir()
            break
        except FileExistsError:
            index += 1
    output = out / data['p3d']
    try:
        for obj in old:
            obj.select_set(False)
        for obj in selected:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = selected[0]
        status = bpy.ops.dzob.export_p3d(filepath=str(output), use_selection=True)
        if 'FINISHED' not in status or not output.is_file():
            raise ValueError('DayZ Object Builder не создал P3D.')
        with output.open('rb') as file:
            if file.read(4) != b'MLOD':
                raise ValueError('Результат должен быть MLOD.')
        config = folder / 'model.cfg'
        config_text = bpy.data.texts.get(f'{folder.name} / model.cfg')
        if config_text is not None:
            (out / 'model.cfg').write_text(config_text.as_string(), encoding='utf-8')
        elif config.is_file():
            shutil.copy2(config, out / config.name)
        pending = folder / 'viewer_return.pending'
        pending.write_text(json.dumps({'path': str(output)}, ensure_ascii=False), encoding='utf-8')
        pending.replace(folder / 'viewer_return.json')
        return output
    finally:
        for obj in selected:
            obj.select_set(False)
        for obj in old:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = active


class P3DV_OT_return_model(bpy.types.Operator):
    bl_idname = 'p3dv.return_model'
    bl_label = 'Вернуть P3D в Viewer'
    bl_description = 'Return P3D to Viewer'

    def execute(self, context):
        obj = context.active_object
        if not obj or not obj.get('p3dv_manifest'):
            self.report({'ERROR'}, 'Выберите объект модели, открытой через полный импорт P3D Viewer.')
            return {'CANCELLED'}
        try:
            path = _return_native(Path(obj['p3dv_manifest']))
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, str(path))
        return {'FINISHED'}


def import_package(manifest):
    manifest = Path(manifest)
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if data.get('version') != 1:
        raise ValueError(f'Unsupported export manifest {manifest}')
    if data.get('p3d'):
        return _import_native(manifest, data)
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
    bpy.utils.register_class(P3DV_OT_return_model)
    bpy.types.TOPBAR_MT_file_export.append(_draw_viewer_return)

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
                    try:
                        import_package(path)
                    except Exception as exc:
                        (Path(path).parent / 'viewer_import.error').write_text(str(exc), encoding='utf-8')
                        print(f'P3D Viewer import: {exc}')

            except Exception as exc:
                claimed.with_suffix('.error').write_text(str(exc), encoding='utf-8')
                print(f'P3D Viewer import: {exc}')
            finally:
                claimed.unlink(missing_ok=True)
        return 1.0

    bpy.app.timers.register(poll, first_interval=0.0, persistent=True)


def _draw_viewer_return(self, _context):
    self.layout.operator(P3DV_OT_return_model.bl_idname, text='P3D Viewer (.p3d) — вернуть модель')


if __name__ == '__main__' and '--' in sys.argv:
    start(sys.argv[sys.argv.index('--') + 1])
