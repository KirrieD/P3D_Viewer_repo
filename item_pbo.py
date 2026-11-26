"""Render DayZ item declarations and publish them with their PBO assets."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import tempfile
from threading import Lock

from mod_workspace import (
    Archive, ModWorkspace, _HEADER, _IDENT, _TOKEN, _VERSION, _safe_name,
    _string, dayz_tools_root, normalized, run_tool,
)

_PUBLISH_LOCK = Lock()


@dataclass(frozen=True)
class ItemVariant:
    classname: str
    textures: tuple[str, ...] = ()
    materials: tuple[str, ...] = ()
    display_name: str = ''


@dataclass(frozen=True)
class ItemConfig:
    addon: str
    parent_class: str
    base_class: str
    color_base_class: str
    model: str
    selections: tuple[str, ...] = ()
    required_addons: tuple[str, ...] = ()
    attachments: tuple[str, ...] = ()
    inventory_slots: tuple[str, ...] = ()
    variants: tuple[ItemVariant, ...] = ()
    display_name: str = ''
    description: str = ''


def _archive_path(value):
    name = _safe_name(value)
    if any(ord(char) < 32 for char in name):
        raise ValueError(f'Некорректный путь в PBO: {value!r}')
    return name


def asset_reference(prefix, entry):
    return (_archive_path(prefix) + '/' + _archive_path(entry)).replace('/', '\\')


def _quoted(value):
    if any(ord(char) < 32 for char in value):
        raise ValueError('Значение параметра конфига должно помещаться в одной строке')
    return '"' + value.replace('"', '""') + '"'


def _array(name, values, indent='        '):
    return f'{indent}{name}[] = {{{", ".join(map(_quoted, values))}}};\n'


def _path_value(value, extension):
    if not value:
        return ''
    path = _archive_path(value.removeprefix('\\'))
    if Path(path).suffix.casefold() not in extension:
        raise ValueError(f'Некорректный тип файла в конфиге: {value}')
    return path.replace('/', '\\')


def _declarations(spec):
    variants = tuple(spec.variants)
    classes = (spec.parent_class, spec.base_class, spec.color_base_class, *(v.classname for v in variants))
    if not all(_IDENT.fullmatch(value) for value in (spec.addon, *classes, *spec.required_addons)):
        raise ValueError('Проверьте имена классов и зависимостей CfgPatches')
    if len({value.casefold() for value in classes}) != len(classes):
        raise ValueError('Имена классов предмета должны отличаться')
    if not variants:
        raise ValueError('Добавьте хотя бы один вариант предмета')
    if spec.addon.casefold() in {name.casefold() for name in spec.required_addons}:
        raise ValueError('Аддон не может зависеть от самого себя')
    if (any(not name.strip() for name in spec.selections)
            or len({name.casefold() for name in spec.selections}) != len(spec.selections)):
        raise ValueError('Названия hiddenSelections должны быть непустыми и уникальными')
    model = _path_value(spec.model, {'.p3d'})
    if not model:
        raise ValueError('Укажите модель P3D')

    patch = (f'    class {spec.addon}\n    {{\n'
             '        requiredVersion = 0.1;\n'
             + _array('requiredAddons', spec.required_addons)
             + _array('units', (variant.classname for variant in variants))
             + _array('weapons', ()) + '    };\n')
    vehicles = [
        f'    class {spec.base_class}: {spec.parent_class}\n    {{\n'
        '        scope = 0;\n'
        f'        model = {_quoted(model)};\n'
    ]
    if spec.display_name:
        vehicles.append(f'        displayName = {_quoted(spec.display_name)};\n')
    if spec.description:
        vehicles.append(f'        descriptionShort = {_quoted(spec.description)};\n')
    for field, values in (('hiddenSelections', spec.selections), ('attachments', spec.attachments),
                          ('inventorySlot', spec.inventory_slots)):
        if values:
            vehicles.append(_array(field, values))
    vehicles.append(f'    }};\n    class {spec.color_base_class}: {spec.base_class}\n'
                    '    {\n        scope = 0;\n    };\n')
    for variant in variants:
        vehicles.append(f'    class {variant.classname}: {spec.color_base_class}\n'
                        '    {\n        scope = 2;\n')
        if variant.display_name:
            vehicles.append(f'        displayName = {_quoted(variant.display_name)};\n')
        for field, values, extensions in (
            ('hiddenSelectionsTextures', variant.textures, {'.paa', '.pac'}),
            ('hiddenSelectionsMaterials', variant.materials, {'.rvmat'}),
        ):
            if values:
                if len(values) != len(spec.selections):
                    raise ValueError(f'{variant.classname}: в {field} требуется по одной записи на hiddenSelection')
                vehicles.append(_array(field, (_path_value(value, extensions) for value in values)))
        vehicles.append('    };\n')
    return patch, ''.join(vehicles)


def render_item_config(spec):
    patch, vehicles = _declarations(spec)
    return (f'class CfgPatches\n{{\n{patch}}};\n\n'
            f'class CfgVehicles\n{{\n    class {spec.parent_class};\n{vehicles}}};\n')


def _config_sections(text):
    """Find root sections and names directly declared within them."""
    tokens = [match for match in _TOKEN.finditer(text) if not match.group().startswith(('//', '/*'))]
    sections, current, depth = {}, None, 0
    for index, token in enumerate(tokens):
        word = token.group()
        if word == '{':
            depth += 1
        elif word == '}':
            depth -= 1
            if current and depth == 0:
                name, names = current
                sections[name] = (token.start(), names)
                current = None
        elif word.casefold() == 'class' and index + 2 < len(tokens):
            name = tokens[index + 1].group().casefold()
            declaration = tokens[index + 2].group()
            if depth == 0 and name in ('cfgpatches', 'cfgvehicles') and declaration in ('{', ':'):
                if name in sections:
                    raise ValueError(f'Исходный конфиг содержит несколько секций {name}')
                current = (name, set())
            elif depth == 1 and current:
                current[1].add(name)
    return sections


def _merge_config(text, spec):
    patch, vehicles = _declarations(spec)
    sections = _config_sections(text)
    additions = []
    for section, content, new in (
        ('CfgPatches', patch, (spec.addon,)),
        ('CfgVehicles', vehicles, (spec.base_class, spec.color_base_class, *(v.classname for v in spec.variants))),
    ):
        offset, names = sections.get(section.casefold(), (len(text), set()))
        conflicts = [name for name in new if name.casefold() in names]
        if conflicts:
            raise ValueError(f'Классы уже объявлены в {section}: {", ".join(conflicts)}')
        if section == 'CfgVehicles' and spec.parent_class.casefold() not in names:
            content = f'    class {spec.parent_class};\n' + content
        if offset == len(text):
            content = f'\nclass {section}\n{{\n{content}}};\n'
        additions.append((offset, '\n' + content))
    for offset, content in sorted(additions, reverse=True):
        text = text[:offset] + content + text[offset:]
    return text


@dataclass(frozen=True)
class _Record:
    name: str
    header: bytes
    source: Path | bytes
    offset: int = 0

    @property
    def size(self):
        return _HEADER.unpack(self.header)[4]

    def chunks(self):
        if isinstance(self.source, bytes):
            if len(self.source) != self.size:
                raise ValueError(f'Размер записи изменился: {self.name}')
            yield self.source
            return
        with self.source.open('rb') as stream:
            stream.seek(self.offset)
            remaining = self.size
            while remaining:
                chunk = stream.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise ValueError(f'Размер записи изменился: {self.name}')
                yield chunk
                remaining -= len(chunk)


def _archive_records(archive):
    records = {}
    with archive.path.open('rb') as stream:
        properties = b''
        name = _string(stream)
        header = stream.read(_HEADER.size)
        if not name and _HEADER.unpack(header)[0] == _VERSION:
            while _string(stream):
                _string(stream)
            end = stream.tell()
            stream.seek(0)
            properties = stream.read(end)
            name = _string(stream)
            header = stream.read(_HEADER.size)
        while name:
            key = normalized(name)
            entry = archive.entries[key]
            _archive_path(name)
            if '\ufffd' in name:
                raise ValueError('PBO содержит имя файла с неподдерживаемой кодировкой')
            records[key] = _Record(name, header, archive.path, entry.offset)
            name = _string(stream)
            header = stream.read(_HEADER.size)
        end = stream.tell() + sum(record.size for record in records.values())
        stream.seek(end)
        trailer = stream.read(22)
    return properties, records, end, trailer


def _content_digest(path, limit=None, *, algorithm='sha256'):
    digest = hashlib.new(algorithm)
    with path.open('rb') as stream:
        while limit is None or limit:
            block = stream.read(1024 * 1024 if limit is None else min(1024 * 1024, limit))
            if not block:
                if limit:
                    raise ValueError(f'Файл обрезан: {path}')
                break
            digest.update(block)
            if limit is not None:
                limit -= len(block)
    return digest.digest()


def _write_archive(path, properties, records):
    digest, contents = hashlib.sha1(), {}
    with path.open('xb') as stream:
        def write(data):
            stream.write(data)
            digest.update(data)

        write(properties)
        for record in records.values():
            write(record.name.encode('utf-8') + b'\0' + record.header)
        write(b'\0' * (1 + _HEADER.size))
        for key, record in records.items():
            content = hashlib.sha256()
            for block in record.chunks():
                write(block)
                content.update(block)
            contents[key] = content.digest()
        stream.write(b'\0' + digest.digest())
    return contents


def _verify_archive(path, prefix, properties, records, contents):
    archive = Archive.read(path)
    actual_properties, actual, end, trailer = _archive_records(archive)
    if (archive.prefix != normalized(prefix) or properties != actual_properties
            or actual.keys() != records.keys()
            or trailer != b'\0' + _content_digest(path, end, algorithm='sha1')):
        raise RuntimeError('Заголовок или контрольная сумма нового PBO не прошли проверку')
    for key, record in actual.items():
        digest = hashlib.sha256()
        for chunk in record.chunks():
            digest.update(chunk)
        original = records[key]
        if record.name != original.name or record.header != original.header or digest.digest() != contents[key]:
            raise RuntimeError(f'Содержимое записи PBO не прошло проверку: {record.name}')


def _asset_records(assets):
    records = {}
    for path, source in assets.items():
        name = _archive_path(path).replace('/', '\\')
        key = normalized(name)
        if key in records:
            raise ValueError(f'Путь указан несколько раз: {path}')
        if not isinstance(source, bytes):
            source = Path(source)
            if not source.is_file():
                raise FileNotFoundError(source)
        size = len(source) if isinstance(source, bytes) else source.stat().st_size
        if size > 0xFFFFFFFF:
            raise ValueError(f'Файл слишком большой для PBO: {name}')
        records[key] = _Record(name, _HEADER.pack(0, 0, 0, 0, size), source)
    return records


def _verify_member_paths(records):
    for key in records:
        parent = key.rpartition('/')[0]
        while parent:
            if parent in records:
                raise ValueError(f'Путь PBO конфликтует с файлом: {parent}')
            parent = parent.rpartition('/')[0]


def _verify_local_references(spec, prefix, records):
    prefix = normalized(prefix) + '/'
    references = [spec.model]
    for variant in spec.variants:
        references.extend(variant.textures)
        references.extend(variant.materials)
    for reference in references:
        name = normalized(reference)
        if name.startswith(prefix) and name not in records and name.removeprefix(prefix) not in records:
            raise ValueError(f'В PBO отсутствует файл из конфига: {reference}')


def _compile_config(spec, source, records, stage, workspace):
    config, compiled = stage / 'config.cpp', stage / 'config.bin'
    text = render_item_config(spec)
    if source and ('config.bin' in records or 'config.cpp' in records):
        name = 'config.bin' if 'config.bin' in records else 'config.cpp'
        if source.entries[name].method:
            unpacked = workspace.extract(source)
            data = (unpacked / source.entries[name].name).read_bytes()
        else:
            data = source.read_entry(name)
        text = _merge_config(workspace._decode_config(data), spec)
    config.write_text(text, encoding='utf-8-sig')
    run_tool(workspace.tool('config'), ['-bin', '-dst', compiled, config], stage)
    content = compiled.read_bytes()
    if not content.startswith(b'\0raP'):
        raise RuntimeError('CfgConvert не создал бинарный конфиг')
    return content


def _verify_config(path, content, stage, workspace):
    verify = stage / 'verify'
    verify.mkdir()
    # BankRev can select just config.bin, leaving retained compressed assets untouched.
    run_tool(workspace.tool('bank'), ['-folder', verify, path, 'config.bin'], verify)
    files = list(verify.rglob('config.bin'))
    if len(files) != 1 or files[0].read_bytes() != content:
        raise RuntimeError('DayZ Tools не подтвердил содержимое конфига в PBO')


def _save_backup(source, candidate, fingerprint):
    with source.open('rb') as incoming, candidate.open('xb') as outgoing:
        while chunk := incoming.read(1024 * 1024):
            outgoing.write(chunk)
    if _content_digest(candidate) != fingerprint or _content_digest(source) != fingerprint:
        raise RuntimeError('Исходный PBO изменился во время сборки')
    number = 0
    while True:
        suffix = '.bak' if number == 0 else f'.{number}.bak'
        backup = source.with_name(source.name + suffix)
        try:
            _publish_new(candidate, backup)
        except FileExistsError:
            number += 1
        else:
            return backup


def _publish_new(staged, destination):
    if os.name == 'nt':
        staged.rename(destination)
    else:
        os.link(staged, destination)


def export_item_pbo(destination, prefix, spec, assets, *, tools=None, source_pbo=None):
    """Verify a staged PBO before publishing it, retaining original records on rebuild."""
    destination = Path(destination).absolute()
    if destination.suffix.casefold() != '.pbo':
        raise ValueError('Укажите файл с расширением .pbo')
    source_path = Path(source_pbo).absolute() if source_pbo is not None else None
    replace = source_path is not None and destination.resolve() == source_path.resolve()
    if destination.exists() and not replace:
        raise FileExistsError(destination)
    if replace and (destination.is_symlink() or source_path.is_symlink()):
        raise ValueError('Укажите путь к исходному PBO без символической ссылки')
    prefix = _archive_path(prefix)
    source, records = None, {}
    properties = (b'\0' + _HEADER.pack(_VERSION, 0, 0, 0, 0)
                  + b'prefix\0' + prefix.replace('/', '\\').encode('utf-8') + b'\0\0')
    if source_path is not None:
        fingerprint = _content_digest(source_path)
        source = Archive.read(source_path)
        if normalized(prefix) != (source.prefix or source.path.stem.casefold()):
            raise ValueError('Префикс должен совпадать с префиксом исходного PBO')
        properties, records, _, _ = _archive_records(source)
        if not source.prefix and destination.stem.casefold() != source.path.stem.casefold():
            raise ValueError('Для PBO без заданного префикса сохраните исходное имя файла')
        _verify_member_paths(records)
    additions = _asset_records(assets)
    if spec:
        if additions.keys() & {'config.cpp', 'config.bin'}:
            raise ValueError('Конфиг предмета создаётся из заданных классов')
        _verify_local_references(spec, prefix, records | additions)
    with tempfile.TemporaryDirectory(prefix='.pbo-', dir=destination.parent) as directory:
        stage = Path(directory)
        content = None
        if spec:
            tools = tools or dayz_tools_root()
            if tools is None:
                raise RuntimeError('Для создания конфига установите DayZ Tools')
            workspace = ModWorkspace(stage, stage / 'unpacked', tools)
            content = _compile_config(spec, source, records, stage, workspace)
            records.pop('config.cpp', None)
            additions.update(_asset_records({'config.bin': content}))
        for key, record in additions.items():
            if key in records:
                old_name = records[key].name
                record = _Record(old_name, record.header, record.source)
            records[key] = record
        if not records:
            raise ValueError('В PBO требуется хотя бы один файл')
        _verify_member_paths(records)
        output = stage / destination.name
        contents = _write_archive(output, properties, records)
        _verify_archive(output, source.prefix if source else prefix, properties, records, contents)
        if content is not None:
            _verify_config(output, content, stage, workspace)
        with _PUBLISH_LOCK:
            if source is not None and _content_digest(source_path) != fingerprint:
                raise RuntimeError('Исходный PBO изменился во время сборки')
            if replace:
                _save_backup(source_path, stage / 'backup', fingerprint)
                os.replace(output, destination)
            else:
                _publish_new(output, destination)
    return destination
