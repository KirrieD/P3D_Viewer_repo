"""A 2D editor for the UVs of the selected triangles."""
import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk


class UVEditor(tk.Toplevel):
    def __init__(self, parent, read, select, apply, undo, redo, theme):
        super().__init__(parent)
        self.title('Грани и UV')
        self.geometry('690x640')
        self.minsize(610, 420)
        self.read = read
        self.apply_uv = apply
        self.theme = theme
        self.status = tk.StringVar()
        self.model_label = tk.StringVar()
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill='x')
        ttk.Label(bar, textvariable=self.model_label, wraplength=365).pack(side='left', fill='x', expand=True)
        ttk.Button(bar, text='Выбрать все', command=lambda: select(True)).pack(side='right')
        ttk.Button(bar, text='Снять выбор', command=lambda: select(False)).pack(side='right', padx=5)
        ttk.Label(self, text='Выберите грани Ctrl + ЛКМ в окне 3D или кнопкой «Выбрать все».',
                  padding=(8, 0, 8, 6)).pack(anchor='w')
        self.canvas = tk.Canvas(self, bg=theme()['bg_main'], highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda _: self.refresh())
        self.canvas.bind('<ButtonPress-1>', self.start_drag)
        self.canvas.bind('<ButtonRelease-1>', self.end_drag)
        form = ttk.Frame(self, padding=8)
        form.pack(fill='x')
        self.values = []
        self.fields = []
        for i, (label, default) in enumerate(zip(('Сдвиг U', 'Сдвиг V', 'Масштаб U', 'Масштаб V', 'Угол°'),
                                                    ('0', '0', '1', '1', '0'))):
            ttk.Label(form, text=label).grid(row=0, column=i, padx=4)
            value = tk.StringVar(value=default)
            self.values.append(value)
            field = ttk.Entry(form, textvariable=value, width=8)
            field.grid(row=1, column=i)
            self.fields.append(field)
        self.apply_button = ttk.Button(form, text='Применить', command=self.apply)
        self.apply_button._tooltip_text = 'Применить сдвиг, масштаб и угол к UV выбранных граней.'
        self.apply_button.grid(row=1, column=5, padx=6)
        ttk.Button(form, text='Отменить', command=undo).grid(row=1, column=6)
        ttk.Button(form, text='Повторить', command=redo).grid(row=2, column=6)
        ttk.Label(self, textvariable=self.status, padding=8, wraplength=580).pack(anchor='w')
        self.refresh()

    def refresh(self):
        self.canvas.delete('all')
        name, uv, all_faces, faces, texture, mirror = self.read()
        theme = self.theme()
        self.canvas.configure(bg=theme['bg_main'])
        self.model_label.set(name or 'Активная модель отсутствует')
        self.can_edit = bool(faces)
        for widget in (*self.fields, self.apply_button):
            widget.state(['!disabled'] if faces else ['disabled'])
        if not name or not len(uv):
            self.status.set('Откройте P3D и выберите модель в списке «Загружено».'
                            if not name else 'У активной модели нет UV-координат.')
            return
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        size = max(10, min(width, height) - 32)
        self.drag_scale = size
        large_selection = frozenset(faces) if len(faces) >= 1500 else frozenset()
        key = (id(texture), id(uv), id(all_faces), size, theme['bg_widget'], theme['fg_muted'],
               theme['accent_bg'], large_selection, mirror)
        if key != getattr(self, '_preview_key', None):
            image = (Image.fromarray(texture).convert('RGBA').resize(
                (size, size), Image.Resampling.BILINEAR) if texture is not None else
                Image.new('RGBA', (size, size), theme['bg_widget']))
            if mirror and texture is not None:
                image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            background = Image.new('RGB', (size, size), theme['bg_widget'])
            background.paste(image, mask=image.getchannel('A'))
            draw = ImageDraw.Draw(background)
            if len(all_faces):
                pixels = np.clip(np.asarray(uv, dtype=float)[np.asarray(all_faces, dtype=int)] * size,
                                 -32768, 32768)
                pixels = np.nan_to_num(pixels).astype(int)
                for face, triangle in zip(all_faces, pixels.tolist()):
                    draw.line([tuple(point) for point in (*triangle, triangle[0])], fill=theme['fg_muted'])
                    if large_selection and tuple(face) in large_selection:
                        draw.line([tuple(point) for point in (*triangle, triangle[0])],
                                  fill=theme['accent_bg'], width=2)
            self._preview = ImageTk.PhotoImage(background, master=self)
            self._preview_refs = (uv, all_faces, texture)
            self._preview_key = key
        left, top = (width - size) / 2, (height - size) / 2
        self.canvas.create_image(left, top, image=self._preview, anchor='nw')
        self.canvas.create_rectangle(left, top, left + size, top + size, outline=theme['fg_muted'])
        if not large_selection:
            for face in faces:
                points = [(left + uv[i][0] * size, top + uv[i][1] * size) for i in face]
                self.canvas.create_polygon(*[coord for point in points for coord in point],
                                           outline=theme['accent_bg'], fill='', width=2)
        if faces:
            message = f'Выбрано {len(faces)} из {len(all_faces)}. Задайте параметры или перетащите развёртку.'
        else:
            message = f'Граней в развёртке: {len(all_faces)}. Выберите грани, чтобы изменить UV.'
        if texture is None:
            message += ' Текстура для предпросмотра недоступна.'
        self.status.set(message)

    def apply(self):
        try:
            values = [float(value.get().replace(',', '.')) for value in self.values]
            self.apply_uv(values[:2], values[2:4], values[4])
        except ValueError as exc:
            self.status.set(str(exc))

    def start_drag(self, event):
        self.drag_origin = (event.x, event.y) if self.can_edit else None

    def end_drag(self, event):
        start = getattr(self, 'drag_origin', None)
        self.drag_origin = None
        if start is not None:
            delta = (np.asarray((event.x, event.y)) - start) / self.drag_scale
            if np.any(delta):
                try:
                    self.apply_uv(delta, (1., 1.), 0.)
                except ValueError as exc:
                    self.status.set(str(exc))
