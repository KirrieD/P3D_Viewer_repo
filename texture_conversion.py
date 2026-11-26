"""Texture conversion using the naming profiles provided by DayZ Tools."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from PIL import Image


CONVENTIONS = {
    '_co': 'Цветовая карта',
    '_nohq': 'Карта нормалей HQ',
    '_smdi': 'Карта отражений и обратной диффузии',
    '_as': 'Карта затенения',
}
_RASTER_FORMATS = {'.png': 'PNG', '.tga': 'TGA', '.bmp': 'BMP'}
_PAA_FORMATS = {0xff01: 8, 0xff02: 16, 0xff03: 16, 0xff04: 16, 0xff05: 16,
                0x1555: 0, 0x4444: 0, 0x8080: 0, 0x8888: 0}


def texture_destination(destination, kind):
    """Apply the selected profile to the final, user-edited filename."""
    if kind not in CONVENTIONS:
        raise ValueError(f'Неизвестный тип текстуры: {kind}')
    path = Path(destination)
    name = path.stem if path.suffix.lower() == '.paa' else path.name
    for suffix in CONVENTIONS:
        if name.lower().endswith(suffix):
            name = name[:-len(suffix)]
            break
    if not name:
        raise ValueError('Укажи имя текстуры')
    return path.with_name(name + kind + '.paa')


def _check_destination(source, destination):
    if source.resolve() == destination.resolve() or (
        destination.exists() and source.samefile(destination)
    ):
        raise ValueError('Укажи другой файл для результата. Исходная текстура сохранена.')


def _run_converter(converter, source, destination):
    try:
        result = subprocess.run(
            [str(converter), str(source), str(destination)],
            cwd=converter.parent,
            capture_output=True,
            timeout=60,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('ImageToPAA не завершил преобразование за 60 секунд') from exc
    if result.returncode or not destination.is_file():
        message = (result.stderr or result.stdout).decode(errors='replace').strip()
        details = f'\n{message}' if message else ''
        raise RuntimeError(f'ImageToPAA не создал файл (код {result.returncode}){details}')


def _validate_paa(path):
    """Read back the type, mip offset and first mip header from ImageToPAA output."""
    with path.open('rb') as stream:
        size = path.stat().st_size
        encoding = int.from_bytes(stream.read(2), 'little')
        if encoding not in _PAA_FORMATS:
            raise ValueError('ImageToPAA создал файл с неизвестным форматом PAA')
        mip_start = None
        while stream.tell() + 12 <= size:
            tag = stream.read(8)
            if not tag.startswith(b'GGAT'):
                break
            length = int.from_bytes(stream.read(4), 'little')
            end = stream.tell() + length
            if end > size:
                break
            if tag == b'GGATSFFO' and length >= 4 and length % 4 == 0:
                mip_start = int.from_bytes(stream.read(4), 'little')
                stream.seek(end)
                break
            stream.seek(end)
        if mip_start is None or mip_start < stream.tell() or mip_start + 7 > size:
            raise ValueError('ImageToPAA создал PAA без корректного адреса первого мипмапа')
        stream.seek(mip_start)
        encoded_width, height = struct.unpack('<HH', stream.read(4))
        width = encoded_width & 0x7fff
        length = int.from_bytes(stream.read(3), 'little')
        if not width or not height or not length or stream.tell() + length > size:
            raise ValueError('ImageToPAA создал неполный PAA')
        block_size = _PAA_FORMATS[encoding]
        if block_size and not encoded_width & 0x8000:
            expected = ((width + 3) // 4) * ((height + 3) // 4) * block_size
            if length != expected:
                raise ValueError('Размер мипмапа PAA не соответствует его заголовку')


def _decode_image(source, decode):
    pixels = decode(str(source))
    image = pixels if isinstance(pixels, Image.Image) else Image.fromarray(pixels)
    return image.convert('RGBA')


def convert_texture(source, destination, kind, converter, *, decode=None):
    """Convert an image to PAA and return its published path."""
    source = Path(source)
    extension = source.suffix.lower()
    if extension not in _RASTER_FORMATS and extension != '.paa':
        raise ValueError('Выбери текстуру PNG, TGA, BMP или PAA')
    destination = texture_destination(destination, kind)
    _check_destination(source, destination)
    if not converter or not Path(converter).is_file():
        raise FileNotFoundError('ImageToPAA.exe не найден. Установи DayZ Tools или подключи конвертер.')
    converter = Path(converter).resolve()

    with tempfile.TemporaryDirectory(prefix='viewer-texture-') as staging, \
         tempfile.TemporaryDirectory(prefix='.viewer-texture-', dir=destination.parent) as publishing:
        folder = Path(staging)
        staged_input = folder / f'texture{kind}.tga'
        staged_output = folder / f'texture{kind}.paa'
        if extension != '.paa':
            with Image.open(source, formats=[_RASTER_FORMATS[extension]]) as image:
                image.convert('RGBA').save(staged_input)
        elif decode is not None:
            _decode_image(source, decode).save(staged_input)
        else:
            staged_paa = folder / 'source.paa'
            shutil.copyfile(source, staged_paa)
            _run_converter(converter, staged_paa, staged_input)
            with Image.open(staged_input, formats=['TGA']) as decoded:
                decoded.load()
        _run_converter(converter, staged_input, staged_output)
        _validate_paa(staged_output)
        publication = Path(publishing) / 'texture.paa'
        shutil.copyfile(staged_output, publication)
        publication.replace(destination)
    return destination


def export_png(source, destination, decode):
    """Export the decoder's RGBA pixels to PNG and return its published path."""
    source = Path(source)
    destination = Path(destination)
    if source.suffix.lower() != '.paa' or destination.suffix.lower() != '.png':
        raise ValueError('Для экспорта укажи исходный PAA и имя файла PNG')
    _check_destination(source, destination)
    image = _decode_image(source, decode)
    with tempfile.TemporaryDirectory(prefix='.viewer-texture-', dir=destination.parent) as publishing:
        publication = Path(publishing) / 'texture.png'
        image.save(publication)
        with Image.open(publication, formats=['PNG']) as exported:
            exported.verify()
        publication.replace(destination)
    return destination
