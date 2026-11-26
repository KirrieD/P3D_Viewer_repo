"""Tk browser for DayZ mod folders and configuration patches."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from mod_workspace import ModWorkspace, attachment_links, dayz_tools_root, inheritance_names


class ModBrowser(tk.Toplevel):
    def __init__(self, app, cache, persist_settings):
        super().__init__(app.root)
        self.app, self.cache = app, cache
        self.settings = app._app_settings
        self.persist_settings = persist_settings
        self.title('Моды DayZ · PBO и предметы')
        self.geometry('1370x770')
        self.minsize(950, 540)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='dayz-mods')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.workspace = None
        self.models = []
        self.selection_revision = 0
        self.sources = {}
        self.bases = {}
        self.drafts = {}
        self.document = None
        self.matches = {}
        self.slot_links = {}
        self.physical = None
        self.status = tk.StringVar(value='Выберите папку мода или папку с несколькими модами.')
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill='x')
        ttk.Button(bar, text='Открыть папку модов', command=self.choose).pack(side='left')
        self.search = tk.StringVar()
        ttk.Entry(bar, textvariable=self.search).pack(side='left', fill='x', expand=True, padx=8)
        self.search.trace_add('write', lambda *_: self.show_models())
        ttk.Button(bar, text='Ошибки импорта', command=self.show_errors).pack(side='right')
        ttk.Button(bar, text='Папка патчей…', command=self.choose_patch_folder).pack(side='right', padx=6)
        body = ttk.Panedwindow(self, orient='horizontal')
        body.pack(fill='both', expand=True, padx=8)
        left, center, right = (ttk.Frame(body), ttk.Frame(body, padding=8),
                               ttk.Frame(body, padding=(5, 8)))
        body.add(left, weight=1)
        body.add(center, weight=4)
        body.add(right, weight=2)
        scrollbar = ttk.Scrollbar(left)
        scrollbar.pack(side='right', fill='y')
        self.list = tk.Listbox(left, exportselection=False, yscrollcommand=scrollbar.set)
        self.list.pack(side='left', fill='both', expand=True)
        scrollbar.config(command=self.list.yview)
        self.list.bind('<<ListboxSelect>>', self.inspect)
        self.list.bind('<Double-Button-1>', self.open_model)
        fields = ttk.Frame(center)
        fields.pack(fill='x')
        fields.columnconfigure(1, weight=1)
        self.class_name = tk.StringVar()
        ttk.Label(fields, text='Classname').grid(row=0, column=0, sticky='w', padx=(0, 8), pady=3)
        self.item = ttk.Combobox(fields, textvariable=self.class_name, state='readonly', width=18)
        self.item.grid(row=0, column=1, sticky='ew')
        self.item.bind('<<ComboboxSelected>>', lambda _: self.show_item())
        ttk.Label(fields, text='Base').grid(row=1, column=0, sticky='w', padx=(0, 8), pady=3)
        self.base = ttk.Combobox(fields, state='readonly', width=18)
        self.base.grid(row=1, column=1, sticky='ew')
        controls = ttk.Frame(center)
        controls.pack(fill='x', pady=(8, 0))
        ttk.Button(controls, text='Открыть модель в Viewer', command=self.open_model).pack(side='left')
        self.save = ttk.Button(controls, text='Сохранить PBO-патч…', state='disabled', command=self.export)
        self.save.pack(side='right')
        ttk.Label(center, text='Разбинаренный конфиг').pack(anchor='w', pady=(10, 2))
        ttk.Label(center, text='Правки параметров выбранного Classname сохраняются в отдельный PBO.',
                  wraplength=470).pack(anchor='w', pady=(0, 4))
        self.editor = self.text_pane(center, wrap='none', undo=True, width=48)
        ttk.Label(right, text='Proxy основного P3D').pack(anchor='w', pady=(0, 4))
        self.links = self.text_pane(right, wrap='word', width=28)
        ttk.Label(self, textvariable=self.status, padding=8, wraplength=1050).pack(fill='x')

    @staticmethod
    def text_pane(parent, *, wrap, **options):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        vertical = ttk.Scrollbar(frame)
        vertical.pack(side='right', fill='y')
        text = tk.Text(frame, wrap=wrap, state='disabled', relief='flat',
                       yscrollcommand=vertical.set, **options)
        vertical.configure(command=text.yview)
        if wrap == 'none':
            horizontal = ttk.Scrollbar(frame, orient='horizontal', command=text.xview)
            horizontal.pack(side='bottom', fill='x')
            text.configure(xscrollcommand=horizontal.set)
        text.pack(fill='both', expand=True)
        return text

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()

    def submit(self, task, done, failed=None):
        future = self.pool.submit(task)

        def poll():
            if not future.done():
                self.after(35, poll)
                return
            try:
                result = future.result()
            except Exception as exc:
                if failed:
                    failed(exc)
                else:
                    self.status.set(str(exc))
            else:
                done(result)

        self.after(0, poll)
        return future

    def open_saved_folder(self):
        folder = self.settings.get('mod_input_dir')
        if folder and Path(folder).is_dir():
            self.open_folder(folder)
        else:
            self.choose()

    def choose(self):
        folder = filedialog.askdirectory(parent=self, title='Папка модов DayZ',
                                         initialdir=self.settings.get('mod_input_dir') or None)
        if not folder:
            return
        self.open_folder(folder)

    def choose_patch_folder(self):
        folder = filedialog.askdirectory(parent=self, title='Папка для PBO-патчей',
                                         initialdir=self.settings.get('mod_export_dir') or None)
        if folder:
            self.settings['mod_export_dir'] = folder
            self.persist_settings(self.settings)
            self.status.set(f'Папка для патчей: {folder}')

    def open_folder(self, folder):
        self.settings['mod_input_dir'] = folder
        self.persist_settings(self.settings)
        self.selection_revision += 1
        revision = self.selection_revision
        self.workspace = None
        self.matches, self.slot_links, self.physical = {}, {}, None
        self.item.configure(values=[])
        self.class_name.set('')
        self.show_item()
        self.show_models()
        self.status.set('Ищу PBO и P3D…')

        def scan():
            saved = self.settings.get('dayz_tools_dir')
            tools = Path(saved) if saved else dayz_tools_root()
            if saved:
                source = ModWorkspace(Path(folder), self.cache, tools)
                if not all(source.tool(name).is_file() for name in ('bank', 'config')):
                    tools = dayz_tools_root()
            if not tools:
                return None
            return ModWorkspace(Path(folder), self.cache, tools).scan()

        def ready(workspace):
            if revision != self.selection_revision:
                return
            if workspace is None:
                tools = filedialog.askdirectory(parent=self, title='Папка установки DayZ Tools')
                if tools:
                    source = ModWorkspace(Path(folder), self.cache, Path(tools))
                    if not all(source.tool(name).is_file() for name in ('bank', 'config')):
                        self.status.set('В этой папке нет BankRev и CfgConvert.')
                        return
                    self.settings['dayz_tools_dir'] = str(source.tools)
                    self.persist_settings(self.settings)
                    self.submit(source.scan, ready)
                return
            self.workspace = workspace
            self.title(f'Моды DayZ · {workspace.root}')
            self.show_models()

        self.submit(scan, ready)

    def show_models(self):
        if self.workspace and self.selected() is not None:
            self.list.selection_clear(0, 'end')
            self.inspect()
        self.list.delete(0, 'end')
        self.models = []
        if not self.workspace:
            return
        search = self.search.get().strip().casefold()
        count = 0
        for asset in self.workspace.models:
            label = self.workspace.label(asset)
            if search in label.casefold():
                count += 1
                if len(self.models) < 1200:
                    self.models.append(asset)
                    self.list.insert('end', label)
        self.status.set(f'PBO: {len(self.workspace.archives)}. Моделей: {count}. '
                        f'На экране: {len(self.models)}. Ошибок: {len(self.workspace.errors)}.')

    def selected(self):
        selection = self.list.curselection()
        return self.models[selection[0]] if selection else None

    def inspect(self, event=None):
        asset = self.selected()
        if not asset:
            self.selection_revision += 1
            self.matches, self.slot_links, self.physical = {}, {}, None
            self.item.configure(values=[])
            self.class_name.set('')
            self.show_item()
            return
        if (job := getattr(self, '_inspect_job', None)) is not None:
            job.cancel()
        self.selection_revision += 1
        revision = self.selection_revision
        workspace = self.workspace
        self.matches, self.slot_links, self.physical = {}, {}, None
        self.item.configure(values=[])
        self.class_name.set('')
        self.show_item()
        self.status.set('Читаю модели и конфиги…')

        def inspect():
            path, matches, tables, sources = workspace.inspect(asset)
            links = {key: attachment_links(fields, tables) for key, (_, fields, _) in matches.items()}
            bases = {key: inheritance_names(tables.get('cfgvehicles', {}), item.name)
                     for key, (item, _, _) in matches.items()}
            return path, matches, links, workspace.physical_proxies(path), bases, sources

        def done(result):
            if revision != self.selection_revision:
                return
            path, self.matches, self.slot_links, self.physical, self.bases, self.sources = result
            labels = [item.name for item, _, _ in self.matches.values()]
            self.item.configure(values=labels)
            self.class_name.set(labels[0] if labels else '')
            self.show_item()
            self.status.set(f'Классов для {path.name}: {len(labels)}. Ошибок чтения: {len(workspace.errors)}.')

        self._inspect_job = self.submit(inspect, done,
            lambda error: self.status.set(str(error)) if self.selection_revision == revision else None)

    def show_item(self):
        if self.document:
            text = self.editor.get('1.0', 'end-1c')
            if text != self.document[1]:
                self.drafts[self.document] = text
            else:
                self.drafts.pop(self.document, None)
        key = self.class_name.get().casefold()
        current = self.matches.get(key)
        item, fields, addon = current if current else (None, {}, '')
        bases = self.bases.get(key, []) if item else []
        self.base.configure(values=bases)
        self.base.set(bases[0] if bases else '—')
        original = self.sources.get(key, '') if item else ''
        self.document = (key, original) if original else None
        text = self.drafts.get(self.document, original)
        self.editor.configure(state='normal')
        self.editor.delete('1.0', 'end')
        self.editor.insert('1.0', text)
        self.editor.edit_reset()
        self.editor.configure(state='normal' if original else 'disabled')
        if original:
            self.editor.mark_set('insert', f'1.0 + {item.body[0]} chars')
            self.editor.see('insert')
        self.save.configure(state='normal' if addon and original else 'disabled')
        lines = []
        if item:
            lines.append(f'{item.name} · родитель: {item.parent or "—"} · аддон: {addon or "не определён"}')
            for field, label in (('model', 'Модель'), ('inventoryslot', 'Слоты предмета'),
                                 ('scope', 'Доступность')):
                if field in fields:
                    lines.append(f'{label}: {fields[field][0]}')
        if self.physical is not None:
            lines.extend(f'Точка P3D: {point["name"]} · {", ".join(f"{n:.3f}" for n in point["pos"])}'
                         for point in self.physical)
            if not self.physical:
                lines.append('В проверенном LOD нет точек proxy.')
        if item:
            for slot, candidates in self.slot_links.get(item.name.casefold(), {}).items():
                lines.append(f'Слот {slot}')
                lines.extend(f'  {name}: {model or "путь не задан"}' for name, model in candidates)
        self.links.configure(state='normal')
        self.links.delete('1.0', 'end')
        self.links.insert('1.0', '\n'.join(lines))
        self.links.configure(state='disabled')

    def open_model(self, event=None):
        asset = self.selected()
        workspace = self.workspace
        if not asset:
            return

        def ready(result):
            path, matches = result
            self.app._mod_workspaces[str(path)] = workspace
            if hasattr(self.app, '_material_sources'):
                self.app._material_sources[str(path)] = workspace, asset, matches
            self.app._load_p3d(str(path))
            self.status.set(f'Модель отправлена в Viewer: {path.name}')

        def read():
            path = workspace.materialize(asset)
            try:
                return path, workspace.inspect(asset)[1]
            except (OSError, ValueError, RuntimeError):
                return path, {}
        self.submit(read, ready)

    def export(self):
        item, _, addon = self.matches[self.class_name.get().casefold()]
        original = self.document[1]
        edited = self.editor.get('1.0', 'end-1c')
        if original == edited:
            self.status.set('Измените хотя бы одно поле.')
            return
        saved = self.settings.get('mod_export_dir')
        documents = Path.home() / 'Documents'
        initialdir = saved if saved and Path(saved).is_dir() else (documents if documents.is_dir() else Path.home())
        out = filedialog.asksaveasfilename(parent=self, title='Сохранить отдельный PBO-патч',
                    initialdir=str(initialdir),
                    initialfile=f'{item.name}_ViewerPatch.pbo', defaultextension='.pbo',
                    filetypes=[('PBO', '*.pbo')])
        if not out:
            return
        workspace = self.workspace
        self.status.set('Собираю и проверяю PBO-патч…')
        def saved_patch(path):
            self.settings['mod_export_dir'] = str(path.parent)
            self.persist_settings(self.settings)
            self.status.set(f'PBO-патч сохранён: {path}')

        self.submit(lambda: workspace.export_patch(out, addon, item, original=original, edited=edited), saved_patch)

    def show_errors(self):
        errors = self.workspace.errors if self.workspace else []
        messagebox.showinfo('Ошибки импорта', '\n'.join(errors[:25]) or 'Ошибок нет.', parent=self)
