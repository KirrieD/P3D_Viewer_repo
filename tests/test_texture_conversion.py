from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from texture_conversion import convert_texture, export_png, texture_destination


def _paa_fixture():
    tag = b'GGATSFFO' + struct.pack('<II', 4, 18)
    mip = struct.pack('<HH', 4, 4) + b'\x08\0\0' + bytes(8)
    return b'\x01\xff' + tag + mip


class TextureConversionTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.folder = Path(workspace.name)
        self.converter = self.folder / 'ImageToPAA.exe'
        self.converter.touch()

    def test_destination_keeps_edited_name_and_switches_known_suffix(self):
        self.assertEqual(texture_destination(self.folder / 'новое.имя_co.PAA', '_nohq'),
                         self.folder / 'новое.имя_nohq.paa')
        self.assertEqual(texture_destination(self.folder / 'новое.имя', '_as'),
                         self.folder / 'новое.имя_as.paa')

    def test_raster_inputs_stage_tga_with_expected_suffix_and_alpha(self):
        def fake_converter(command, **options):
            stage, output = map(Path, command[1:])
            self.assertEqual(stage.name, 'texture_nohq.tga')
            self.assertEqual(output.name, 'texture_nohq.paa')
            with Image.open(stage) as image:
                self.assertEqual(image.mode, 'RGBA')
                self.assertEqual(image.getpixel((0, 0)), expected_pixel)
            output.write_bytes(_paa_fixture())
            return subprocess.CompletedProcess(command, 0, b'', b'')

        for extension, mode, expected_pixel in (
            ('png', 'RGBA', (50, 80, 170, 96)),
            ('tga', 'RGBA', (50, 80, 170, 96)),
            ('bmp', 'RGB', (50, 80, 170, 255)),
        ):
            with self.subTest(extension=extension):
                source = self.folder / f'текстура.{extension}'
                Image.new(mode, (4, 4), expected_pixel[:len(mode)]).save(source)
                original = source.read_bytes()
                with patch('texture_conversion.subprocess.run', side_effect=fake_converter):
                    final = convert_texture(source, self.folder / 'новая.paa', '_nohq', self.converter)
                self.assertEqual(final, self.folder / 'новая_nohq.paa')
                self.assertEqual(final.read_bytes(), _paa_fixture())
                self.assertEqual(source.read_bytes(), original)

    def test_invalid_output_keeps_existing_destination(self):
        source = self.folder / 'source.png'
        Image.new('RGBA', (4, 4)).save(source)
        destination = self.folder / 'output_co.paa'
        destination.write_bytes(b'existing')

        def fake_converter(command, **options):
            Path(command[2]).write_bytes(_paa_fixture()[:-1])
            return subprocess.CompletedProcess(command, 0, b'', b'')

        with patch('texture_conversion.subprocess.run', side_effect=fake_converter):
            with self.assertRaises(ValueError):
                convert_texture(source, destination, '_co', self.converter)
        self.assertEqual(destination.read_bytes(), b'existing')
        self.assertEqual(set(self.folder.iterdir()), {source, destination, self.converter})

    def test_paa_input_reencodes_decoded_rgba_and_protects_source(self):
        source = self.folder / 'source_co.paa'
        source.write_bytes(_paa_fixture())
        rgba = Image.new('RGBA', (4, 4), (128, 128, 255, 42))

        def decode(path):
            self.assertEqual(Path(path), source)
            return rgba

        def fake_converter(command, **options):
            with Image.open(command[1]) as image:
                self.assertEqual(image.tobytes(), rgba.tobytes())
            Path(command[2]).write_bytes(_paa_fixture())
            return subprocess.CompletedProcess(command, 0, b'', b'')

        with patch('texture_conversion.subprocess.run', side_effect=fake_converter) as run:
            with self.assertRaises(ValueError):
                convert_texture(source, source, '_co', self.converter, decode=decode)
            run.assert_not_called()
            output = convert_texture(source, self.folder / 'reencoded', '_nohq', self.converter, decode=decode)
        self.assertEqual(output.name, 'reencoded_nohq.paa')
        self.assertEqual(source.read_bytes(), _paa_fixture())

    def test_export_png_preserves_rgba_and_existing_file_on_decode_failure(self):
        source = self.folder / 'original.paa'
        source.write_bytes(_paa_fixture())
        destination = self.folder / 'export.png'
        rgba = Image.new('RGBA', (4, 4), (5, 6, 7, 80))
        self.assertEqual(export_png(source, destination, lambda path: rgba), destination)
        with Image.open(destination) as image:
            self.assertEqual(image.tobytes(), rgba.tobytes())
        saved = destination.read_bytes()

        def broken_decoder(path):
            raise ValueError('bad texture')

        with self.assertRaisesRegex(ValueError, 'bad texture'):
            export_png(source, destination, broken_decoder)
        self.assertEqual(destination.read_bytes(), saved)
        self.assertEqual(source.read_bytes(), _paa_fixture())
