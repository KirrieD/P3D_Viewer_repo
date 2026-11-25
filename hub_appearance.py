"""Adapt the shared Windows HUB-ReFIX palette to P3D Viewer's theme."""

import json
import math
import os
from pathlib import Path
import re
import sys


def find_hub_theme():
    if sys.platform != 'win32':
        return None
    import winreg

    roots = [os.environ.get('LOCALAPPDATA')]
    desktop = Path.home() / 'Desktop'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
            roots.append(os.path.expandvars(winreg.QueryValueEx(key, 'Local AppData')[0]))
            desktop = Path(os.path.expandvars(winreg.QueryValueEx(key, 'Desktop')[0]))
    except OSError:
        pass
    roots.append(str(Path.home() / 'AppData' / 'Local'))
    data_dirs = [Path(root) / 'ReFIXHub' for root in dict.fromkeys(roots) if root]
    for directory in data_dirs:
        if (directory / 'app' / 'HUB-ReFIX.exe').is_file():
            return directory / 'theme.json'
    if any((folder / 'HUB-ReFIXwin11' / 'HUB-ReFIX.exe').is_file()
           for folder in (desktop, Path.home() / 'Desktop')):
        return next((directory / 'theme.json' for directory in data_dirs
                     if (directory / 'theme.json').is_file()), data_dirs[0] / 'theme.json')
    return None


def read_hub_palette(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or not isinstance(data.get('Mode'), str):
        raise ValueError('Invalid HUB theme')

    def color(key, default=None):
        value = data.get(key, default)
        if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError(f'Invalid HUB color {key}')
        return value.lower()

    bg = color('Background')
    text = color('Foreground')
    surface = color('Surface', bg)
    accent = color('Accent')
    muted = color('Muted', text)
    border = color('Border', surface)
    components = [int(accent[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055)**2.4 for x in components]
    luminance = sum(x * weight for x, weight in zip(linear, (.2126, .7152, .0722)))
    palette = dict(bg_main=bg, bg_side=surface, bg_widget=surface, bg_sep=border,
                   gl_bg=bg, fg_text=text, fg_label=text, fg_muted=muted,
                   btn_bg=bg, btn_fg=text, btn_hover=border,
                   accent_bg=accent, accent_hov=accent,
                   accent_fg='#000000' if luminance > .179 else '#ffffff',
                   c_link=color('Tertiary', accent))
    size = data.get('FontSize')
    if type(size) in (int, float) and math.isfinite(size):
        palette['font_sz'] = max(6, min(27, round(size * .75)))
    return palette
