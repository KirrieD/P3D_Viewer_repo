"""Material assignments, color variants and DayZ exports for the active model."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from material_project import (asset_name, project_assets, resource_path, save_folder, texture_assets,
                              texture_subfolder, variant_look)
from mlod_materials import list_material_slots, list_selection_material_slots
from texture_conversion import CONVENTIONS, convert_texture, texture_destination


SAVE_COMMANDS = (
    ('Сохранить MLOD…', 'mlod'),
    ('Сохранить ODOL…', 'odol'),
    ('Собрать PBO…', 'pbo'),
    ('Обновить активный PBO…', 'update'),
)


def material_variants(source, drafts):
    variants = {'Базовый': {}}
    if source:
        variants.update({item.name: fields for item, fields, _ in source[2].values()
                         if 'hiddenselectionstextures' in fields or 'hiddenselectionsmaterials' in fields})
    variants.update({name: {} for name in drafts if name not in variants})
    return variants


def apply_material_variant(state, variants, name):
    raw = state.get('raw') or {}
    selections = state.get('_material_selections', raw.get('selection_material_slots', {}))
    replacements = variant_look(variants.get(name, {}), selections)
    drafts = state.get('_material_drafts', {})
    base, current = drafts.get('Базовый', {}), drafts.get(name, {})
    assigned = {slot: {**base.get(slot, {}), **current.get(slot, {})}
                for slot in dict.fromkeys((*base, *current))}
    refs = {group: tuple(pair) for group, pair in raw.get('surface_textures', {}).items()}
    state['_material_variant'] = name
    state['_studio_refs'] = {group: replacements.get(pair, pair) for group, pair in refs.items()}
    state['_studio_preview'] = {group: assigned[pair] for group, pair in refs.items() if pair in assigned}
    return replacements, assigned


class MaterialEditor(tk.Toplevel):
    def __init__(self, app, idx, state, converter, decode, read_material):
        super().__init__(app.root)
        self.app, self.idx, self.state = app, idx, state
        self.converter, self.decode, self.read_material = converter, decode, read_material
        self.path = Path(state['path'])
        self.source = app._material_sources.get(str(self.path))
        self.raw = state.get('raw') or {}
        self.refs = {group: tuple(pair) for group, pair in self.raw.get('surface_textures', {}).items()}
        self.selections = self.raw.get('selection_material_slots', {})
        self.slots = list(dict.fromkeys(self.refs.values()))
        self.native = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='materials')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.busy = False
        self._pending_save = None
        self.drafts = state.setdefault('_material_drafts', {'Базовый': {}})
        self.variants = material_variants(self.source, self.drafts)
        self.title(f'Материалы и расцветки — {self.path.name}')
        self.geometry('980x530')
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        bar = ttk.Frame(body)
        bar.pack(fill='x', pady=(0, 8))
        ttk.Label(bar, text='Вариант').pack(side='left')
        self.choice = tk.StringVar(value=state.get('_material_variant', 'Базовый'))
        self.variant_box = ttk.Combobox(bar, state='readonly', textvariable=self.choice, width=30)
        self.variant_box.pack(side='left', padx=8)
        self.variant_box.bind('<<ComboboxSelected>>', self.refresh)
        for label, action in (('Новый вариант…', self.add_variant), ('Добавить текстуру…', self.add_texture),
                              ('Убрать назначение…', self.remove_assignment)):
            ttk.Button(bar, text=label, command=action).pack(side='left', padx=4)
        table = ttk.Frame(body)
        table.pack(fill='both', expand=True)
        self.rows = ttk.Treeview(table, columns=('color', 'material', 'staged'), show='headings')
        for column, label, width in (('color', 'Цветовая текстура', 350),
                                     ('material', 'RVMAT', 350), ('staged', 'Новые карты', 150)):
            self.rows.heading(column, text=label)
            self.rows.column(column, width=width)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.rows.yview)
        self.rows.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.rows.pack(side='left', fill='both', expand=True)
        self.rows.bind('<Double-1>', lambda _: self.add_texture())
        actions = ttk.Frame(body)
        actions.pack(fill='x', pady=8)
        for label, mode in SAVE_COMMANDS:
            ttk.Button(actions, text=label, command=lambda value=mode: self.save(value)).pack(side='left', padx=4)
        self.status = tk.StringVar(value='Выберите группу граней и добавьте нужную карту.')
        ttk.Label(body, textvariable=self.status, wraplength=900).pack(anchor='w')
        self.refresh()
        self.run(self.read_slots, self.loaded, 'Чтение слоёв и выделений P3D…')

    def read_slots(self):
        with self.path.open('rb') as file:
            if file.read(4) != b'MLOD':
                return None
            file.seek(0)
            data = file.read()
        return list_material_slots(data), list_selection_material_slots(data)

    def loaded(self, result):
        self.native = result is not None
        if result is not None:
            self.slots, self.selections = result
            self.state['_material_selections'] = self.selections
        self.status.set('Выберите группу граней и добавьте нужную карту.' if self.native else
                        'У ODOL можно собрать расцветку через конфиг, если у исходного предмета есть выделения.')
        self.refresh()

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.destroy()

    def run(self, operation, done, status):
        if self.busy:
            return
        self.busy = True
        self.status.set(status)
        job = self.executor.submit(operation)

        def check():
            if not job.done():
                self.after(40, check)
                return
            self.busy = False
            try:
                done(job.result())
            except Exception as error:
                self.status.set(str(error))
                self._pending_save = None
                return
            if self._pending_save:
                mode, self._pending_save = self._pending_save, None
                self.after_idle(self.save, mode)
        self.after(40, check)

    def request_save(self, mode):
        if self.busy:
            self._pending_save = mode
        else:
            self.save(mode)

    def refresh(self, _event=None):
        self.variant_box.configure(values=list(dict.fromkeys((*self.variants, *self.drafts))))
        selected = self.rows.selection()
        self.rows.delete(*self.rows.get_children())
        replacements, assigned = apply_material_variant(self.state, self.variants, self.choice.get())
        for row, slot in enumerate(self.slots):
            texture, material = replacements.get(slot, slot)
            maps = assigned.get(slot, {})
            self.rows.insert('', 'end', iid=str(row), values=(texture or '—', material or '—',
                                                             ', '.join(maps) or '—'))
        if selected and self.rows.exists(selected[0]):
            self.rows.selection_set(selected[0])
        self.app._sync_material_variant_selector()
        self.app._refresh_material_preview(self.idx)

    def add_variant(self):
        name = simpledialog.askstring('Новый вариант', 'Название варианта, например Sand:', parent=self)
        if not name:
            return
        name = name.strip()
        if not re.fullmatch(r'[A-Za-z0-9_]+', name):
            self.status.set('Для имени нового варианта используйте латиницу, цифры и подчёркивание.')
            return
        if any(name.casefold() == existing.casefold() for existing in (*self.variants, *self.drafts)):
            self.status.set('Вариант с таким именем уже есть.')
            return
        self.drafts[name] = {}
        self.choice.set(name)
        self.refresh()

    def selected_slot(self):
        ids = self.rows.selection()
        if ids:
            return self.slots[int(ids[0])]
        self.status.set('Сначала выберите строку материала.')
        return None

    def add_texture(self):
        if self.busy or (slot := self.selected_slot()) is None:
            return
        dialog = tk.Toplevel(self)
        dialog.title('Добавить текстуру')
        dialog.transient(self)
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill='both', expand=True)
        kind = tk.StringVar(value='_co')
        source = tk.StringVar()
        stem = tk.StringVar()
        folder = tk.StringVar(value=self.state.get('_material_texture_root', 'Textures'))
        files = ('*.paa *.png *.tga *.bmp', 'Поддерживаемые файлы')

        def choose():
            result = filedialog.askopenfilename(parent=dialog, title='Исходная текстура',
                                               filetypes=[(files[1], files[0])])
            if not result:
                return
            source.set(result)
            stem.set(Path(result).stem)
            for suffix in CONVENTIONS:
                if stem.get().casefold().endswith(suffix):
                    kind.set(suffix)
                    break

        for row, (label, variable) in enumerate((('Тип карты', kind), ('Файл', source),
                                                 ('Имя', stem), ('Родительская папка текстур', folder))):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky='w', padx=4, pady=4)
            field = (ttk.Combobox(body, state='readonly', values=list(CONVENTIONS), textvariable=kind)
                     if row == 0 else ttk.Entry(body, textvariable=variable, width=54))
            field.grid(row=row, column=1, sticky='ew')
        help_text = ttk.Label(body, text=CONVENTIONS[kind.get()])
        help_text.grid(row=0, column=2, padx=5)
        kind.trace_add('write', lambda *_: help_text.configure(text=CONVENTIONS[kind.get()]))
        ttk.Button(body, text='Выбрать файл…', command=choose).grid(row=1, column=2, padx=5)

        def apply():
            try:
                mode = kind.get()
                target = texture_destination(Path(stem.get()), mode)
                archive = self.source[1][0] if self.source else None
                original = slot[0].replace('\\', '/').lstrip('/')
                default_root = folder.get() in ('', 'Textures')
                if archive and default_root and original.casefold().startswith(archive.prefix.casefold() + '/'):
                    existing = original[len(archive.prefix) + 1:].rsplit('/', 1)
                    relative = resource_path(*existing[:-1], target.name)
                else:
                    relative = resource_path(texture_subfolder(folder.get(), self.path.stem), target.name)
                input_file = Path(source.get())
                if not input_file.is_file() or not stem.get().strip() or '/' in stem.get() or '\\' in stem.get():
                    raise ValueError('Укажите файл и имя текстуры без пути.')
            except ValueError as error:
                messagebox.showerror('Текстура', str(error), parent=dialog)
                return
            variant = self.choice.get()
            self.state['_material_texture_root'] = folder.get() or 'Textures'
            dialog.destroy()
            cache = Path(self.app._material_cache)
            cache.mkdir(parents=True, exist_ok=True)
            output = Path(tempfile.mkdtemp(prefix='texture-', dir=cache)) / target.name

            def convert():
                path = convert_texture(input_file, output, mode, self.converter, decode=self.decode)
                return path, self.decode(str(path)) if mode in ('_co', '_nohq') else None

            def done(result):
                path, pixels = result
                self.drafts.setdefault(variant, {}).setdefault(slot, {})[mode] = (relative, path, pixels)
                self.status.set(f'{relative} назначена варианту {variant}.')
                self.refresh()
            self.run(convert, done, 'Подготовка PAA…')

        ttk.Button(body, text='Назначить', command=apply).grid(row=4, column=1, pady=9)
        self.app._apply_palette_recursive(dialog)

    def remove_assignment(self):
        if self.busy or (slot := self.selected_slot()) is None:
            return
        draft = self.drafts.get(self.choice.get(), {})
        current = draft.get(slot, {})
        if not current:
            return
        kind = simpledialog.askstring('Убрать назначение', 'Введите тип карты: ' + ', '.join(current), parent=self)
        if kind in current:
            del current[kind]
            if not current:
                del draft[slot]
            self.refresh()

    def save(self, mode):
        if self.busy:
            return
        recolor = not self.native and mode in ('pbo', 'update') and self.source and self.source[2]
        if not self.native and not recolor:
            self.status.set('Для сохранения модели с изменениями нужен MLOD, например после возврата из Blender.')
            return
        from item_pbo import export_item_pbo
        from mod_workspace import dayz_tools_root

        source_archive = self.source[1][0] if self.source else None
        if mode == 'update' and source_archive is None:
            self.status.set('Откройте исходный PBO через окно модов.')
            return
        options = self.export_options(mode, source_archive, recolor)
        if options is None:
            return
        prefix, entry, destination, config_fields = options
        drafts = {name: {slot: {kind: (path, local) for kind, (path, local, _) in maps.items()}
                         for slot, maps in palette.items()} for name, palette in self.drafts.items()}
        tools = dayz_tools_root()

        def write():
            if recolor:
                assets, looks = texture_assets(prefix, drafts, self.original_material)
                archive, name = self.source[1]
                original_ref = resource_path(name)
                if archive and not original_ref.casefold().startswith(archive.prefix.casefold() + '/'):
                    original_ref = resource_path(archive.prefix or archive.path.stem, original_ref)
            else:
                assets, looks = project_assets(self.path, prefix, entry, drafts, self.original_material)
                original_ref = resource_path(prefix, entry)
            spec = self.config_spec(config_fields, original_ref, entry, looks, assets,
                                    config_only=bool(recolor)) if config_fields else None
            if spec is not None:
                from item_pbo import render_item_config
                if mode in ('mlod', 'odol'):
                    assets['config.cpp'] = render_item_config(spec).encode('utf-8')
            if mode in ('odol', 'pbo', 'update') and not recolor:
                from material_project import binarize_assets
                binarize_assets(assets, prefix, entry, tools)
            if mode in ('pbo', 'update'):
                return export_item_pbo(destination, prefix, spec, assets, tools=tools,
                                       source_pbo=source_archive.path if mode == 'update' else None)
            return save_folder(destination, prefix, assets)

        self.run(write, lambda result: self.status.set(f'Сохранено: {result}'), 'Сохранение модели и ресурсов…')

    def original_material(self, reference):
        if not reference:
            return ''
        workspace = self.source[0] if self.source else None
        path = workspace.resolve_texture_asset(reference) if workspace else None
        if not path:
            local = self.path.parent / asset_name(reference)
            path = str(local) if local.is_file() else None
        if not path:
            raise ValueError(f'Не найден исходный материал {reference}.')
        return self.read_material(path)


    def export_options(self, mode, archive, recolor=False):
        active = mode == 'update'
        default_prefix = (archive.prefix or archive.path.stem) if active else self.path.stem.lower()
        default_prefix = re.sub(r'[^a-z0-9_/-]', '_', default_prefix) or 'viewer_item'
        matches = self.source[2] if self.source else {}
        selected_class = self.choice.get().casefold()
        parent_item = matches.get(selected_class) or next(iter(matches.values()), None)
        parent = parent_item[0].name if parent_item else 'ItemBase'
        dependency = parent_item[2] if parent_item else 'DZ_Data'
        need_config = mode == 'pbo' or bool(recolor) or len(self.drafts) > 1
        default_entry = self.source[1][1] if active else f'Models/{self.path.stem}.p3d'
        if active and default_entry.lower().replace('\\', '/').startswith(default_prefix + '/'):
            default_entry = default_entry.replace('\\', '/')[len(default_prefix) + 1:]
        dialog = tk.Toplevel(self)
        dialog.title('Модель и ресурсы DayZ')
        dialog.transient(self)
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill='both', expand=True)
        fields = [
            ('Префикс PBO', default_prefix, active),
            ('Путь модели внутри проекта', default_entry, active or bool(recolor)),
        ]
        if need_config:
            classname = re.sub(r'[^A-Za-z0-9_]', '_', self.path.stem)
            fields.extend((('Имя класса предмета', 'Viewer_' + classname, False),
                           ('Базовый класс DayZ / мода', parent, False),
                           ('Зависимости CfgPatches через запятую', dependency, False),
                           ('Название предмета', self.path.stem, False)))
        variables = []
        for row, (label, value, locked) in enumerate(fields):
            variable = tk.StringVar(value=value)
            variables.append(variable)
            ttk.Label(body, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=4)
            ttk.Entry(body, width=52, textvariable=variable,
                      state='readonly' if locked else 'normal').grid(row=row, column=1, pady=4)
        result = []

        def accept():
            values = [field.get().strip() for field in variables]
            try:
                prefix = resource_path(values[0])
                entry = resource_path(values[1])
                if not entry.endswith('.p3d'):
                    raise ValueError('Путь модели должен оканчиваться на .p3d.')
            except ValueError as exc:
                messagebox.showerror('Путь ресурса', str(exc), parent=dialog)
                return
            if active:
                destination = archive.path
                if not messagebox.askyesno('Обновление PBO',
                                           f'Заменить {destination.name} после проверки? Сохранится резервная копия.',
                                           parent=dialog):
                    return
            elif mode == 'pbo':
                destination = filedialog.asksaveasfilename(parent=dialog, defaultextension='.pbo',
                                                           initialfile=prefix.rsplit('/', 1)[-1] + '.pbo',
                                                           filetypes=[('PBO', '*.pbo')])
            else:
                destination = filedialog.askdirectory(parent=dialog, title='Папка для модели и ресурсов')
            if destination:
                result.append((prefix, entry, Path(destination), values[2:]))
                dialog.destroy()

        ttk.Button(body, text='Сохранить…', command=accept).grid(row=len(fields), column=1, pady=8)
        self.app._apply_palette_recursive(dialog)
        self.wait_window(dialog)
        return result[0] if result else None

    def config_spec(self, fields, model, entry, looks, assets, *, config_only=False):
        from item_pbo import ItemConfig, ItemVariant
        from mod_workspace import string_values

        name, parent, raw_dependencies, label = fields
        addon = 'P3DV_' + name
        dependencies = tuple(dict.fromkeys(x.strip() for x in raw_dependencies.split(',') if x.strip()))
        parent_fields = self.variants.get(parent, {})
        original_names = string_values(parent_fields.get('hiddenselections', ('', ''))[0])
        original_textures = string_values(parent_fields.get('hiddenselectionstextures', ('', ''))[0])
        original_materials = string_values(parent_fields.get('hiddenselectionsmaterials', ('', ''))[0])
        named = {section: set(map(tuple, pairs)) for section, pairs in self.selections.items()}
        inherited = {section.casefold(): i for i, section in enumerate(original_names)}
        changed = {slot for variant, look in looks.items() if config_only or variant != 'Базовый' for slot in look}
        if config_only and not changed:
            raise ValueError('Добавьте хотя бы одну карту для расцветки PBO.')
        selections = {}
        for slot in changed:
            candidates = [name for name, pairs in named.items() if pairs == {slot}]
            existing = [original_names[inherited[name.casefold()]]
                        for name in candidates if name.casefold() in inherited]
            if existing or config_only:
                candidates = existing
            if config_only and not candidates:
                candidates = [section for i, section in enumerate(original_names)
                              if i < len(original_textures) and original_textures[i]
                              and original_textures[i].replace('\\', '/').casefold() ==
                              slot[0].replace('\\', '/').casefold()]
            if len(candidates) != 1:
                raise ValueError(f'Для расцветки у группы {slot[0] or slot[1] or "без материала"} '
                                 'нужно однозначно определить именованное выделение.')
            selections[candidates[0]] = slot
        existing_selections = original_names if config_only else []
        ordered = list(dict.fromkeys((*existing_selections, *sorted(selections))))
        base = looks['Базовый']
        variants = []
        for variant, look in looks.items():
            pairs = []
            for i, key in enumerate(ordered):
                slot = selections.get(key)
                if slot:
                    pairs.append(look.get(slot, base.get(slot, slot)))
                else:
                    pairs.append((original_textures[i] if i < len(original_textures) else '',
                                  original_materials[i] if i < len(original_materials) else ''))
            textures = tuple(pair[0] for pair in pairs)
            materials = tuple(pair[1] for pair in pairs)
            classname = name if variant == 'Базовый' else f'{name}_{variant}'
            title = label if variant == 'Базовый' else f'{label} ({variant})'
            variants.append(ItemVariant(classname, textures, materials, title))
        if ordered and not config_only:
            cfg_entry = str(Path(entry).with_name('model.cfg')).replace('\\', '/')
            if cfg_entry not in assets:
                names = ', '.join(f'"{value}"' for value in ordered)
                stem = Path(entry).stem
                if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', stem):
                    raise ValueError('Имя P3D должно быть допустимым именем класса model.cfg.')
                assets[cfg_entry] = ('class CfgModels {\n'
                                     f'    class {stem} {{ sections[] = {{{names}}}; }};\n'
                                     '};\n').encode('utf-8')
        return ItemConfig(addon=addon, parent_class=parent, base_class=name + '_Base',
                          color_base_class=name + '_ColorBase', model=model,
                          selections=tuple(ordered), required_addons=dependencies,
                          variants=tuple(variants), display_name=label)
