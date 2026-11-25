"""Keyboard actions and the Viewer's control settings window."""
import re
import sys
import tkinter as tk
from tkinter import ttk


ACTIONS = {
    'undo': ('Отменить правку', 'Ctrl+Z', '', 'Кнопка «Отменить» в редакторе UV'),
    'redo': ('Повторить правку', 'Ctrl+X', 'Ctrl+Y', 'Кнопка «Повторить» в редакторе UV'),
    'uv': ('Открыть редактор UV', 'Ctrl+U', '', 'Меню → Грани / UV'),
    'left': ('Сдвиг влево', 'Left', '', 'Перетаскивание proxy или ввод координат'),
    'right': ('Сдвиг вправо', 'Right', '', 'Перетаскивание proxy или ввод координат'),
    'up': ('Сдвиг вверх', 'Up', '', 'Перетаскивание proxy или ввод координат'),
    'down': ('Сдвиг вниз', 'Down', '', 'Перетаскивание proxy или ввод координат'),
    'axis_x': ('Ограничить ось X', 'X', '', 'Прокси → X'),
    'axis_y': ('Ограничить ось Y', 'Y', '', 'Прокси → Y'),
    'axis_z': ('Ограничить ось Z', 'Z', '', 'Прокси → Z'),
    'space': ('Локальные / мировые оси', 'L', '', 'Прокси → переключатель пространства'),
    'deselect': ('Снять выбор proxy и оси', 'Escape', '', 'Прокси → XZ снимает ограничение оси'),
}
EDIT_FIELDS = ('Entry', 'TEntry', 'Text', 'TCombobox', 'Spinbox', 'TSpinbox')
TOGGLE_ACTIONS = ('axis_x', 'axis_y', 'axis_z', 'space')


def read_bindings(settings):
    old = settings.get('workspace_bindings', {})
    current = settings.get('control_bindings', {})
    keys = {}
    inherited = set()
    for name, (_, main, alt, _) in ACTIONS.items():
        pair = current.get(name)
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair):
            keys[name] = list(pair)
        elif isinstance(old.get(name), str):
            legacy = old[name].strip('<>').replace('Control-', 'Ctrl+').replace('Shift-', 'Shift+').replace('Alt-', 'Alt+')
            parts = legacy.split('+')
            parts[-1] = parts[-1].upper() if len(parts[-1]) == 1 else parts[-1]
            keys[name] = ['+'.join(prefix for prefix in ('Ctrl', 'Shift', 'Alt') if prefix in parts[:-1])
                          + ('+' if parts[:-1] else '') + parts[-1], '']
            inherited.add(keys[name][0])
    for name, (_, main, alt, _) in ACTIONS.items():
        if name not in keys:
            keys[name] = [key if key not in inherited else '' for key in (main, alt)]
    return keys


def event_key(event):
    key = event.keysym
    if sys.platform == 'win32' and (65 <= event.keycode <= 90 or 48 <= event.keycode <= 57):
        key = chr(event.keycode)
    if re.fullmatch(r'(?:Shift|Control|Alt|Meta|Super|Win)_[LR]', key) or key in (
            'Tab', 'ISO_Left_Tab', 'Return', 'KP_Enter', 'space', '??'):
        return ''
    if len(key) == 1:
        key = key.upper()
    # Tk for Windows reserves Mod1 (0x0008) for Num Lock.
    alt_mask = 0x20000 if sys.platform == 'win32' else 0x0008
    return '+'.join([name for name, bit in (('Ctrl', 4), ('Shift', 1), ('Alt', alt_mask))
                     if event.state & bit] + [key])


def binding_dialog(app, settings, save):
    existing = getattr(app, '_controls_window', None)
    if existing and existing.winfo_exists():
        existing.lift()
        return
    keys = read_bindings(settings)
    window = tk.Toplevel(app.root)
    app._controls_window = window
    window.title('Управление')
    window.transient(app.root)
    window.minsize(805, 550)
    window.configure(padx=14, pady=12, bg=app.theme['bg_main'])
    pane = ttk.Notebook(window)
    pane.pack(fill='both', expand=True)
    keyboard = ttk.Frame(pane, padding=10)
    mouse = ttk.Frame(pane, padding=12)
    pane.add(keyboard, text='Клавиатура')
    pane.add(mouse, text='Мышь')
    columns = ('main', 'alt', 'other')
    table = ttk.Treeview(keyboard, columns=columns, height=len(ACTIONS), selectmode='browse')
    for column, title, width in (('#0', 'Действие', 190), ('main', 'Основная', 105),
                                 ('alt', 'Альтернатива', 105), ('other', 'Также доступно', 320)):
        table.heading(column, text=title)
        table.column(column, width=width, stretch=column == 'other')
    table.pack(fill='both', expand=True)

    def refresh():
        for name, (label, _, _, option) in ACTIONS.items():
            values = (*[key or '—' for key in keys[name]], option)
            if table.exists(name):
                table.item(name, values=values)
            else:
                table.insert('', 'end', iid=name, text=label, values=values)

    refresh()
    table.selection_set('undo')
    notice = tk.StringVar(value='Выберите действие, затем назначьте основное или альтернативное сочетание.')
    ttk.Label(keyboard, textvariable=notice, wraplength=745).pack(anchor='w', pady=(8, 5))
    buttons = ttk.Frame(keyboard)
    buttons.pack(fill='x')

    def capture(slot):
        if not table.selection():
            return
        name = table.selection()[0]
        prompt = tk.Toplevel(window)
        prompt.title('Назначение клавиш')
        prompt.transient(window)
        prompt.configure(bg=app.theme['bg_main'])
        ttk.Label(prompt, text=f'{ACTIONS[name][0]} — нажмите клавишу или сочетание.',
                  padding=14).pack()
        ttk.Button(prompt, text='Отмена', command=prompt.destroy).pack(pady=(0, 10))
        prompt.grab_set()
        prompt.focus_force()

        def pressed(event):
            key = event_key(event)
            if not key:
                return 'break'
            for action, pair in keys.items():
                for index, assigned in enumerate(pair):
                    if assigned == key and (action, index) != (name, slot):
                        notice.set(f'{key} уже назначено действию «{ACTIONS[action][0]}».')
                        prompt.destroy()
                        return 'break'
            keys[name][slot] = key
            refresh()
            notice.set(f'{ACTIONS[name][0]} — {key}')
            prompt.destroy()
            return 'break'
        prompt.bind('<KeyPress>', pressed)
        app._apply_palette_recursive(prompt)

    def clear_alternative():
        if table.selection():
            keys[table.selection()[0]][1] = ''
            refresh()

    def restore():
        keys.update({name: [main, alt] for name, (_, main, alt, _) in ACTIONS.items()})
        refresh()
        notice.set('Восстановлены стандартные сочетания. Нажмите «Сохранить».')
    for label, action in (('Назначить основную', lambda: capture(0)),
                          ('Назначить альтернативу', lambda: capture(1)),
                          ('Убрать альтернативу', clear_alternative), ('По умолчанию', restore)):
        ttk.Button(buttons, text=label, command=action).pack(side='left', padx=(0, 5))
    table.bind('<Double-1>', lambda event: capture(1 if table.identify_column(event.x) == '#2' else 0)
               if table.identify_region(event.x, event.y) in ('cell', 'tree') else None)

    for label, gesture in (
        ('Вращение вида', 'ЛКМ и перетаскивание вне маркера proxy'),
        ('Панорамирование', 'Shift + ЛКМ или зажатое колёсико и перетаскивание'),
        ('Масштаб', 'Колёсико'),
        ('Шаг перемещения', 'Shift + колёсико вперёд / назад'),
        ('Выбор грани', 'Ctrl + ЛКМ'),
        ('Выбор и перемещение proxy', 'ЛКМ по маркеру, затем перетаскивание'),
        ('Вращение выбранной proxy', 'ПКМ и перетаскивание'),
        ('Перемещение UV', 'ЛКМ и перетаскивание в окне UV'),
        ('Применение числовых координат', 'Enter в поле ввода или потеря фокуса'),
    ):
        row = ttk.Frame(mouse)
        row.pack(fill='x', pady=4)
        ttk.Label(row, text=label, width=32).pack(side='left')
        ttk.Label(row, text=gesture).pack(side='left')
    bar = ttk.Frame(window)
    bar.pack(fill='x', pady=(10, 0))
    ttk.Button(bar, text='Закрыть', command=window.destroy).pack(side='right')

    def apply():
        settings['control_bindings'] = keys
        save(settings)
        app._bind_workspace_keys()
        window.destroy()
    ttk.Button(bar, text='Сохранить', command=apply).pack(side='right', padx=(0, 6))
    app._apply_palette_recursive(window)

