"""Paths, DayZ material maps and config-backed texture variants."""

import re
from pathlib import Path, PurePosixPath
import shutil
import tempfile

from mod_workspace import string_values


STAGES = {'_nohq': 1, '_as': 4, '_smdi': 5}
DEFAULT_STAGES = {
    1: '#(argb,8,8,3)color(0.5,0.5,1,1,NOHQ)',
    2: '#(argb,8,8,3)color(0.5,0.5,0.5,1,DT)',
    3: '#(argb,8,8,3)color(0,0,0,0,MC)',
    4: '#(argb,8,8,3)color(1,1,1,1,AS)',
    5: '#(argb,8,8,3)color(1,0,0,1,SMDI)',
    6: '#(ai,64,64,1)fresnel(1.3,7)',
    7: '#(argb,8,8,3)color(0,0,0,1,CO)',
}


def resource_path(*parts):
    path = '/'.join(parts).replace('\\', '/')
    if any(not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', part) or part.endswith('.')
           for part in path.split('/')):
        raise ValueError('Путь ресурса должен быть относительным и состоять из латиницы, цифр и _.-')
    return path


def material_text(maps, original=''):
    replacements = {STAGES[kind]: resource_path(ref).replace('/', '\\')
                    for kind, ref in maps.items() if kind in STAGES}
    if not original:
        header = ('ambient[]={1,1,1,1};\ndiffuse[]={1,1,1,1};\n'
                  'forcedDiffuse[]={0,0,0,0};\nemmisive[]={0,0,0,1};\n'
                  'specular[]={0.25,0.25,0.25,1};\nspecularPower=10;\n'
                  'PixelShaderID="Super";\nVertexShaderID="Super";\n')
        return header + ''.join(f'class Stage{stage} {{texture="{replacements.get(stage, default)}"; '
                                f'uvSource="{"tex" if stage < 6 else "none"}";}};\n'
                                for stage, default in DEFAULT_STAGES.items())
    if not re.search(r'\bPixelShaderID\s*=\s*"Super"', original, re.I):
        raise ValueError('Автоматическое назначение карт поддерживает RVMAT с шейдером Super.')
    for stage, path in replacements.items():
        pattern = rf'(\bclass\s+Stage{stage}\s*\{{[^{{}}]*?\btexture\s*=\s*")[^"]*(")'
        original, count = re.subn(pattern, lambda match: match[1] + path + match[2], original,
                                  count=1, flags=re.I)
        if not count:
            raise ValueError(f'В исходном RVMAT не найден Stage{stage}.')
    return original


def variant_look(fields, selections):
    def values(name):
        return string_values(fields.get(name, ('', ''))[0])

    textures = values('hiddenselectionstextures')
    materials = values('hiddenselectionsmaterials')
    lookup = {name.casefold(): slots for name, slots in selections.items()}
    result = {}
    ambiguous = set()
    for i, name in enumerate(values('hiddenselections')):
        texture = textures[i] if i < len(textures) else ''
        material = materials[i] if i < len(materials) else ''
        for pair_found in lookup.get(name.casefold(), ()):
            slot = tuple(pair_found)
            pair = (texture or slot[0], material or slot[1])
            if slot in result and result[slot] != pair:
                ambiguous.add(slot)
            result[slot] = pair
    return {slot: pair for slot, pair in result.items() if slot not in ambiguous}


def asset_name(path):
    return PurePosixPath(path.replace('\\', '/')).name


def texture_subfolder(root, item):
    name = re.sub(r'[^A-Za-z0-9_-]', '_', item).strip('_-') or 'Item'
    return resource_path(root or 'Textures', name)


def texture_assets(prefix, drafts, get_material):
    """Collect imported files, material definitions and face references."""
    assets, looks = {}, {}
    prefix = resource_path(prefix)
    for variant, draft in drafts.items():
        look = looks[variant] = {}
        for slot, maps in draft.items():
            texture, material = slot
            refs = {}
            for kind, (location, local) in maps.items():
                reference = resource_path(prefix, location)
                if location in assets and assets[location] != local:
                    raise ValueError(f'Несколько текстур претендуют на путь {reference}.')
                assets[location] = local
                refs[kind] = reference
            extra = {kind: ref for kind, ref in refs.items() if kind in STAGES}
            if extra:
                first = next(iter(extra.values()))
                base = PurePosixPath(first)
                rvmat = base.with_name(base.stem.rsplit('_', 1)[0] + '.rvmat').as_posix()
                rvmat_entry = rvmat.removeprefix(prefix + '/')
                content = material_text(extra, get_material(material)).encode('utf-8')
                if rvmat_entry in assets and assets[rvmat_entry] != content:
                    raise ValueError(f'Измените имя материала, конфликт пути {rvmat}.')
                assets[rvmat_entry] = content
                material = rvmat
            look[slot] = refs.get('_co', texture), material
    return assets, looks


def project_assets(source, prefix, entry, drafts, get_material):
    """Return the base MLOD, resources and per-variant face references."""
    from mlod_materials import rewrite_material_slots

    entry = resource_path(entry)
    assets, looks = texture_assets(prefix, drafts, get_material)
    assets[entry] = rewrite_material_slots(Path(source).read_bytes(), next(iter(looks.values())))
    config = Path(source).with_name('model.cfg')
    if config.is_file():
        assets[str(PurePosixPath(entry).with_name('model.cfg'))] = config
    return assets, looks


def save_folder(destination, prefix, assets):
    destination = Path(destination)
    folder = destination / resource_path(prefix)
    if folder.exists():
        raise FileExistsError(f'Папка уже существует: {folder}')
    with tempfile.TemporaryDirectory(dir=destination) as temp:
        project = Path(temp) / 'project'
        project.mkdir()
        for name, content in assets.items():
            output = project / resource_path(name)
            output.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                output.write_bytes(content)
            else:
                shutil.copyfile(content, output)
        folder.parent.mkdir(parents=True, exist_ok=True)
        project.rename(folder)
    return folder


def binarize_assets(assets, prefix, entry, tools):
    """Replace an editable model with DayZ Tools' validated compiled output."""
    from mod_workspace import run_tool

    if not tools:
        raise RuntimeError('Для сохранения ODOL и сборки модели в PBO установите DayZ Tools.')
    tools = Path(tools)
    compiler = tools / 'Bin/Binarize/binarize.exe'
    config = compiler.parent / 'bin/config.cpp'
    if not compiler.is_file() or not config.is_file():
        raise RuntimeError('Не найден Binarize с конфигурацией DayZ Tools.')
    with tempfile.TemporaryDirectory(prefix='p3dv-binarize-') as temp:
        folder = Path(temp)
        project = folder / 'source'
        project.mkdir()
        (project / 'bin').mkdir()
        shutil.copyfile(config, project / 'bin/config.cpp')
        addon = save_folder(project, prefix, assets)
        output = folder / 'packed'
        output.mkdir()
        model = addon / entry
        workdrive = Path('P:/')
        cwd = workdrive if (workdrive / 'bin/config.cpp').is_file() else project
        run_tool(compiler, [f'-addon={addon}', model.parent, output, model.name], cwd, timeout=60)
        result = output / model.name
        if not result.is_file():
            raise RuntimeError('Binarize не создал ODOL.')
        compiled = result.read_bytes()
        if not compiled.startswith(b'ODOL'):
            raise RuntimeError('Binarize не создал модель в формате ODOL.')
        assets[entry] = compiled
