"""Index DayZ PBOs, stage their contents, and write configuration patches."""
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from threading import Lock

from proxy_library import reference_path
from p3d_proxy_parser import read_odol_proxies


_HEADER = struct.Struct('<5I')
_VERSION = 0x56657273
_IDENT = re.compile(r'[A-Za-z_][A-Za-z_0-9]*\Z')
_TOOL_REL = {'bank': 'PboUtils/BankRev.exe', 'config': 'CfgConvert/CfgConvert.exe'}
EDITABLE = {'displayname': 'Название', 'descriptionshort': 'Описание', 'weight': 'Вес',
            'itemsize': 'Размер предмета', 'itemcargosize': 'Размер груза'}
_SPELLING = {'displayname': 'displayName', 'descriptionshort': 'descriptionShort',
             'weight': 'weight', 'itemsize': 'itemSize', 'itemcargosize': 'itemCargoSize'}


def normalized(path):
    return str(path).strip().replace('\\', '/').strip('/').casefold()


def _safe_name(path):
    path = path.replace('\\', '/')
    components = path.split('/')
    if (not path or any(not part or part in ('.', '..') or part.endswith(('.', ' '))
                       or any(c in part for c in ':*?"<>|')
                       or getattr(os.path, 'isreserved', lambda _: False)(part)
                       for part in components)):
        raise ValueError(f'Некорректный путь в архиве: {path!r}')
    return path


def _string(file, limit=8192):
    buf = bytearray()
    for _ in range(limit):
        char = file.read(1)
        if char == b'\0':
            return buf.decode('utf-8', 'replace')
        if not char:
            break
        buf.extend(char)
    raise ValueError('Оборванная строка в заголовке PBO')


@dataclass(frozen=True)
class Entry:
    name: str
    method: int
    offset: int
    size: int


@dataclass
class Archive:
    path: Path
    prefix: str
    entries: dict

    @classmethod
    def read(cls, path):
        path = Path(path)
        records, properties = [], {}
        with path.open('rb') as file:
            while True:
                name = _string(file)
                header = file.read(_HEADER.size)
                if len(header) != _HEADER.size:
                    raise ValueError('Оборванный заголовок PBO')
                method, _, _, _, size = _HEADER.unpack(header)
                if not name:
                    if method == _VERSION and file.tell() == 21:
                        for _ in range(512):
                            key = _string(file)
                            if not key:
                                break
                            properties[key.casefold()] = _string(file)
                        else:
                            raise ValueError('Слишком много свойств PBO')
                        continue
                    if method or size:
                        raise ValueError('Неизвестный заголовок PBO')
                    break
                records.append((_safe_name(name), method, size))
                if len(records) > 200_000:
                    raise ValueError('Слишком много файлов в одном PBO')
            offset = file.tell()
        length = path.stat().st_size
        entries = {}
        for name, method, size in records:
            key = name.casefold()
            if offset + size > length or key in entries:
                raise ValueError('Некорректная таблица файлов PBO')
            entries[key] = Entry(name, method, offset, size)
            offset += size
        prefix = normalized(properties.get('prefix', ''))
        if prefix:
            _safe_name(prefix)
        return cls(path, prefix, entries)

    def read_entry(self, name):
        entry = self.entries[normalized(name)]
        if entry.method:
            raise ValueError('Для упакованной записи требуется BankRev')
        with self.path.open('rb') as file:
            file.seek(entry.offset)
            data = file.read(entry.size)
        if len(data) != entry.size:
            raise ValueError('Размер записи PBO изменился')
        return data


def run_tool(executable, args, cwd, timeout=120):
    result = subprocess.run([str(executable), *map(str, args)], cwd=cwd,
                            capture_output=True, timeout=timeout,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        output = (result.stdout + result.stderr).decode(errors='replace').strip()[-1600:]
        raise RuntimeError(f'{Path(executable).name}: {output or result.returncode}')


def dayz_tools_root():
    candidates = []
    for name in ('DAYZ_TOOLS_PATH', 'DAYZTOOLS'):
        if os.environ.get(name):
            candidates.append(Path(os.environ[name]))
    drives = [Path(f'{letter}:/') for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ']
    steam = [drive / 'Steam' for drive in drives] + [
        Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Steam']
    for directory in steam:
        folders = directory / 'steamapps/libraryfolders.vdf'
        if folders.is_file():
            for value in re.findall(r'"path"\s*"([^"]+)"', folders.read_text(errors='replace')):
                candidates.append(Path(value.replace('\\\\', '\\')) / 'steamapps/common/DayZ Tools')
        candidates.append(directory / 'steamapps/common/DayZ Tools')
        candidates.append(directory.parent / 'SteamLibrary/steamapps/common/DayZ Tools')
    for candidate in candidates:
        if all((candidate / 'Bin' / rel).is_file() for rel in _TOOL_REL.values()):
            return candidate
    return None


_TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:[^"]|"")*"|[A-Za-z_]\w*|[{};:=\[\]]|[^\s]', re.S)


def config_classes(text):
    """Read config class declarations and values, keeping their original spelling."""
    tokens = [m for m in _TOKEN.finditer(text) if not m.group().startswith(('//', '/*'))]
    words = [m.group() for m in tokens]

    def block(start, nested=False):
        fields, children, assignments = {}, {}, {}
        i = start
        while i < len(words) and words[i] != '}':
            token = words[i]
            if token.casefold() == 'class' and i + 1 < len(words) and _IDENT.fullmatch(words[i + 1]):
                name = words[i + 1]
                i += 2
                parent = ''
                if words[i:i + 1] == [':'] and i + 1 < len(words):
                    parent = words[i + 1]
                    i += 2
                if words[i:i + 1] == ['{']:
                    begin = tokens[i].end()
                    props, sub, raw, i = block(i + 1, True)
                    end = tokens[i - 1].start() if i <= len(tokens) else len(text)
                    children[name.casefold()] = ConfigClass(name, parent, props, sub, raw, (begin, end))
                    continue
            elif nested and _IDENT.fullmatch(token):
                j = i + 1
                if words[j:j + 2] == ['[', ']']:
                    j += 2
                if words[j:j + 1] == ['=']:
                    depth, k = 0, j + 1
                    while k < len(words):
                        if words[k] == '}' and depth == 0:
                            break
                        if words[k] == ';' and depth == 0:
                            break
                        if words[k] == '{':
                            depth += 1
                        elif words[k] == '}':
                            depth -= 1
                        k += 1
                    if k > j + 1:
                        fields[token.casefold()] = text[tokens[j + 1].start():tokens[k - 1].end()]
                        assignments[token.casefold()] = text[tokens[i].start():tokens[k - 1].end()] + ';'
                    i = k
                    continue
            i += 1
        return fields, children, assignments, i + 1

    return {key: value.children for key, value in block(0)[1].items()}


@dataclass
class ConfigClass:
    name: str
    parent: str
    fields: dict
    children: dict
    assignments: dict = field(default_factory=dict, compare=False)
    body: tuple = field(default=(0, 0), compare=False)


def inheritance_names(classes, name):
    result, seen = [], {name.casefold()}
    item = classes.get(name.casefold())
    while item and item.parent and item.parent.casefold() not in seen:
        parent = item.parent
        result.append(parent)
        seen.add(parent.casefold())
        item = classes.get(parent.casefold())
    return result


def effective_fields(classes, name):
    chain, visited = [], set()
    key = name.casefold()
    while key in classes and key not in visited:
        visited.add(key)
        item = classes[key]
        chain.append(item)
        key = item.parent.casefold()
    return {key: (value, item.name) for item in reversed(chain) for key, value in item.fields.items()}


def string_values(text):
    return [part.replace('""', '"') for part in re.findall(r'"((?:[^"]|"")*)"', text)]


def attachment_links(fields, tables):
    slots = string_values(fields.get('attachments', ('', ''))[0])
    result = {slot: [] for slot in slots}
    slot_names = {slot.casefold(): slot for slot in slots}
    for table in ('cfgnonaivehicles', 'cfgvehicles'):
        classes = tables.get(table, {})
        for key, item in classes.items():
            props = effective_fields(classes, key)
            models = string_values(props.get('model', ('', ''))[0])
            for value in string_values(props.get('inventoryslot', ('', ''))[0]):
                if value.casefold() in slot_names:
                    result[slot_names[value.casefold()]].append((item.name, models[0] if models else ''))
    return result


def patch_config(patch, addon, target, changes, parent=''):
    for name in (patch, target, *([parent] if parent else [])):
        if not _IDENT.fullmatch(name):
            raise ValueError(f'Некорректное имя класса: {name!r}')
    if not _IDENT.fullmatch(addon):
        raise ValueError('У исходного аддона отсутствует подходящий класс CfgPatches')
    lines = []
    for field, value in changes.items():
        if field not in EDITABLE:
            raise ValueError(f'Поле не поддерживается: {field}')
        if field in ('displayname', 'descriptionshort'):
            if any(ord(char) < 32 for char in value):
                raise ValueError('Введите текст в одну строку')
            rendered = '"' + value.replace('"', '""') + '"'
        elif field == 'weight':
            if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value.strip()):
                raise ValueError('Вес должен быть неотрицательным числом')
            rendered = value.strip()
        else:
            if not re.fullmatch(r'\s*[0-9]+\s*[,xX×]\s*[0-9]+\s*', value):
                raise ValueError('Введите размер как два целых числа через запятую')
            numbers = re.findall(r'[0-9]+', value)
            rendered = '{' + ', '.join(numbers) + '}'
        suffix = '[]' if field in ('itemsize', 'itemcargosize') else ''
        lines.append(f'        {_SPELLING[field]}{suffix} = {rendered};\n')
    return _render_patch(patch, addon, target, parent, lines)


def edited_config_patch(patch, addon, item, original, edited):
    key = item.name.casefold()
    before = config_classes(original).get('cfgvehicles', {}).get(key)
    after = config_classes(edited).get('cfgvehicles', {}).get(key)
    if before is None or after is None or before.parent != after.parent:
        raise ValueError('Сохраните имя и базовый класс выбранного предмета.')
    a, b = before.body
    c, d = after.body
    if original[:a] != edited[:c] or original[b:] != edited[d:]:
        raise ValueError('В PBO-патч можно сохранить только параметры внутри выбранного Classname.')
    if before.children != after.children or before.fields.keys() - after.fields.keys():
        raise ValueError('Патч поддерживает добавление и изменение параметров верхнего уровня выбранного Classname.')
    lines = [f'        {after.assignments[name]}\n' for name, value in after.fields.items()
             if before.fields.get(name) != value]
    return _render_patch(patch, addon, item.name, item.parent, lines)


def _render_patch(patch, addon, target, parent, lines):
    if not all(_IDENT.fullmatch(name) for name in (patch, addon, target, *([parent] if parent else []))):
        raise ValueError('Проверьте имя класса и исходный CfgPatches.')
    if not lines:
        raise ValueError('Нет изменённых полей')
    forward = f'    class {parent};\n' if parent else ''
    inheritance = f': {parent}' if parent else ''
    return (f'class CfgPatches {{\n    class {patch} {{ units[] = {{}}; weapons[] = {{}}; '
            f'requiredVersion = 0.1; requiredAddons[] = {{"{addon}"}}; }};\n}};\n'
            f'class CfgVehicles {{\n{forward}    class {target}{inheritance} {{\n'
            + ''.join(lines) + '    };\n};\n')


def write_config_pbo(path, prefix, config):
    """Write a standard uncompressed PBO containing the compiled config only."""
    _safe_name(prefix)
    payload = (b'\0' + _HEADER.pack(_VERSION, 0, 0, 0, 0)
               + b'prefix\0' + prefix.encode('ascii') + b'\0\0'
               + b'config.bin\0' + _HEADER.pack(0, 0, 0, 0, len(config))
               + b'\0' + _HEADER.pack(0, 0, 0, 0, 0) + config)
    with Path(path).open('xb') as file:
        file.write(payload + b'\0' + hashlib.sha1(payload).digest())


class ModWorkspace:
    def __init__(self, root, cache, tools):
        self.root, self.cache, self.tools = Path(root), Path(cache), Path(tools)
        self.archives, self.models, self.errors = [], [], []
        self.assets = {}
        self._archive_configs = {}
        self._vanilla = None
        self._vanilla_lock = Lock()

    def scan(self):
        for directory, _, names in os.walk(self.root, followlinks=False):
            for name in sorted(names, key=str.casefold):
                path = Path(directory) / name
                if path.suffix.casefold() == '.pbo':
                    try:
                        archive = Archive.read(path)
                    except (OSError, ValueError) as exc:
                        self.errors.append(f'{path.name}: {exc}')
                        continue
                    self.archives.append(archive)
                    for entry in archive.entries.values():
                        suffix = Path(entry.name).suffix.casefold()
                        if suffix in ('.p3d', '.paa', '.pac', '.rvmat'):
                            asset = (archive, entry.name)
                            self._index(asset)
                            if suffix == '.p3d':
                                self.models.append(asset)
                elif path.suffix.casefold() in ('.p3d', '.paa', '.pac', '.rvmat'):
                    asset = (None, str(path))
                    self._index(asset)
                    if path.suffix.casefold() == '.p3d':
                        self.models.append(asset)
        self.models.sort(key=self.label)
        return self

    def label(self, asset):
        archive, name = asset
        return f'{archive.path.relative_to(self.root)} / {name}' if archive else str(Path(name).relative_to(self.root))

    def _index(self, asset):
        archive, name = asset
        if archive:
            path = normalized(name)
            if archive.prefix and not path.startswith(archive.prefix + '/'):
                path = archive.prefix + '/' + path
        else:
            path = normalized(Path(name).relative_to(self.root))
        self.assets.setdefault(path, []).append(asset)

    def tool(self, tool):
        return self.tools / 'Bin' / _TOOL_REL[tool]

    def extract(self, archive):
        stat = archive.path.stat()
        key = hashlib.sha256(os.fsencode(str(archive.path)) + f':{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()[:20]
        self.cache.mkdir(parents=True, exist_ok=True)
        folder = self.cache / key
        with _EXTRACT_LOCK:
            if (folder / '.complete').is_file():
                return folder
            with tempfile.TemporaryDirectory(prefix='unpack-', dir=self.cache) as temp:
                stage = Path(temp) / 'data'
                stage.mkdir()
                run_tool(self.tool('bank'), ['-folder', stage, archive.path], stage)
                root = stage / archive.path.stem
                if not root.is_dir():
                    root = stage
                if not any((root / entry.name).is_file() for entry in archive.entries.values()):
                    raise RuntimeError(f'BankRev не извлёк файлы из {archive.path.name}')
                if root == stage:
                    root = stage.rename(Path(temp) / 'ready')
                (root / '.complete').touch()
                os.replace(root, folder)
        return folder

    def materialize(self, asset):
        archive, name = asset
        if not archive:
            return Path(name)
        result = self.extract(archive) / name
        if not result.is_file():
            raise FileNotFoundError(name)
        return result

    def resolve(self, reference):
        path = reference_path(reference)
        asset = self._find_asset(path) if path else None
        return self._materialize_asset(asset) if asset else None

    def resolve_texture_asset(self, reference):
        path = normalized(reference)
        try:
            _safe_name(path)
        except ValueError:
            return None
        if not path.endswith(('.paa', '.pac', '.rvmat')):
            return None
        asset = self._find_asset(path)
        return self._materialize_asset(asset) if asset else None

    def _materialize_asset(self, asset):
        archive, name = asset
        if archive is None:
            return str(self.materialize(asset))
        entry = archive.entries[normalized(name)]
        if entry.method:
            return str(self.materialize(asset))
        stat = archive.path.stat()
        key = hashlib.sha256(os.fsencode(str(archive.path)) +
                             f':{stat.st_size}:{stat.st_mtime_ns}:{entry.offset}'.encode()).hexdigest()[:24]
        output = self.cache / 'referenced-assets' / key / Path(name).name
        if output.is_file() and output.stat().st_size == entry.size:
            return str(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent) as temp:
            staged = Path(temp) / output.name
            staged.write_bytes(archive.read_entry(name))
            os.replace(staged, output)
        return str(output)

    def _find_asset(self, path):
        matches = self.assets.get(path)
        if matches:
            return matches[0] if len(matches) == 1 else None
        vanilla = self.tools.with_name('DayZ') / 'Addons'
        if path.startswith('dz/') and vanilla.is_dir() and vanilla != self.root:
            with self._vanilla_lock:
                if self._vanilla is None:
                    self._vanilla = ModWorkspace(vanilla, self.cache, self.tools).scan()
            matches = self._vanilla.assets.get(path, [])
            if matches:
                return matches[0] if len(matches) == 1 else None
        matches = [asset for key, assets in self.assets.items() if key.endswith('/' + path)
                   for asset in assets]
        return matches[0] if len(matches) == 1 else None

    def config_paths(self, asset):
        archive, name = asset
        if archive:
            return [self.extract(archive) / entry.name for entry in archive.entries.values()
                    if Path(entry.name).name.casefold() in ('config.bin', 'config.cpp')]
        result = []
        for directory in Path(name).parents:
            for filename in ('config.cpp', 'config.bin'):
                if (directory / filename).is_file():
                    result.append(directory / filename)
            if result or directory == self.root:
                break
        return result

    def read_config(self, path):
        return self._decode_config(path.read_bytes())

    def _decode_config(self, data):
        if data[:4] != b'\0raP':
            return data.decode('utf-8-sig', 'replace')
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'config.bin'
            source.write_bytes(data)
            output = Path(tmp) / 'config.cpp'
            run_tool(self.tool('config'), ['-txt', '-dst', output, source], tmp)
            return output.read_bytes().decode('utf-8-sig', 'replace')

    def _configs(self, archive):
        key = archive.path
        if key not in self._archive_configs:
            documents = []
            configs = {}
            for entry in archive.entries.values():
                filename = Path(entry.name)
                if filename.name.casefold() in ('config.bin', 'config.cpp'):
                    parent = normalized(filename.parent)
                    if parent not in configs or filename.suffix.casefold() == '.bin':
                        configs[parent] = entry
            for entry in configs.values():
                data = ((self.extract(archive) / entry.name).read_bytes() if entry.method
                        else archive.read_entry(entry.name))
                text = self._decode_config(data)
                documents.append((config_classes(text), text))
            self._archive_configs[key] = documents
        return self._archive_configs[key]

    def inspect(self, asset):
        archive, name = asset
        path = self.materialize(asset)
        tables, owners = {}, {}
        stem = Path(name).stem.casefold()
        selected = (self._configs(archive) if archive else
                    [(config_classes(text), text) for path in self.config_paths(asset)
                     if (text := self.read_config(path))])
        sources = {}
        for other in self.archives:
            if other is archive:
                continue
            try:
                for doc, _ in self._configs(other):
                    for tag, items in doc.items():
                        table = tables.setdefault(tag, {})
                        for key, item in items.items():
                            table.setdefault(key, item)
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                error = f'{other.path.name}: {exc}'
                self._archive_configs.setdefault(other.path, [])
                if error not in self.errors:
                    self.errors.append(error)
        for doc, text in selected:
            labels = doc.get('cfgpatches', {})
            for key, item in doc.get('cfgvehicles', {}).items():
                sources[key] = text
                matching_addons = [patch.name for patch in labels.values()
                                   if key in {unit.casefold() for unit in string_values(patch.fields.get('units', ''))}]
                if len(matching_addons) == 1:
                    owners[key] = matching_addons[0]
                elif len(labels) == 1:
                    owners[key] = next(iter(labels.values())).name
            for tag, items in doc.items():
                tables.setdefault(tag, {}).update(items)
        classes = tables.get('cfgvehicles', {})
        matches = {}
        target_path = normalized(name)
        if archive and archive.prefix and not target_path.startswith(archive.prefix + '/'):
            target_path = archive.prefix + '/' + target_path
        selected_keys = sources.keys()
        for key in selected_keys:
            item = classes[key]
            fields = effective_fields(classes, key)
            model_paths = [normalized(part) for part in string_values(fields.get('model', ('', ''))[0])]
            visited, cursor = set(), key
            while cursor in classes and cursor not in visited:
                visited.add(cursor)
                declaration = classes[cursor]
                clothing = declaration.children.get('clothingtypes')
                if clothing:
                    model_paths.extend(normalized(part) for value in clothing.fields.values()
                                       for part in string_values(value))
                    break
                cursor = declaration.parent.casefold()
            for part in model_paths:
                if not part.endswith('.p3d'):
                    part += '.p3d'
                if (part == target_path or target_path.endswith('/' + part)
                        or ('/' not in part and Path(part).stem == stem)):
                    matches[key] = (item, fields, owners.get(key, ''))
                    break
        return path, dict(sorted(matches.items())), tables, sources

    def physical_proxies(self, path):
        return read_odol_proxies(Path(path).read_bytes(), 0)

    def export_patch(self, destination, addon, item, changes=None, *, original=None, edited=None):
        destination = Path(destination)
        if destination.exists():
            raise FileExistsError(destination)
        patch = re.sub(r'[^A-Za-z0-9_]', '_', destination.stem)
        patch = 'P3DV_' + patch
        config = (patch_config(patch, addon, item.name, changes, item.parent) if original is None
                  else edited_config_patch(patch, addon, item, original, edited))
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            folder = Path(tmp)
            cpp, bin_path = folder / 'config.cpp', folder / 'config.bin'
            cpp.write_text(config, encoding='utf-8-sig')
            run_tool(self.tool('config'), ['-bin', '-dst', bin_path, cpp], folder)
            compiled = bin_path.read_bytes()
            if not compiled.startswith(b'\0raP'):
                raise RuntimeError('CfgConvert не создал бинарный конфиг')
            output = folder / destination.name
            write_config_pbo(output, patch.lower(), compiled)
            if Archive.read(output).read_entry('config.bin') != compiled:
                raise RuntimeError('Проверка PBO не прошла')
            verify = folder / 'verify'
            verify.mkdir()
            run_tool(self.tool('bank'), ['-folder', verify, output], verify)
            decoded = list(verify.rglob('config.bin'))
            if len(decoded) != 1 or decoded[0].read_bytes() != compiled:
                raise RuntimeError('DayZ Tools не подтвердил содержимое PBO')
            # Windows rename refuses to overwrite an existing destination.
            output.rename(destination)
        return destination


_EXTRACT_LOCK = Lock()
