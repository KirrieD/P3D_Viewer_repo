import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from item_pbo import ItemConfig, ItemVariant, asset_reference, export_item_pbo, render_item_config
from mod_workspace import Archive, ModWorkspace, config_classes, dayz_tools_root, string_values


def sample_config():
    return ItemConfig(
        'Example_Item', 'Clothing', 'Example_Base', 'Example_ColorBase',
        asset_reference('example/item', 'model.p3d'),
        selections=('body', 'pouch'), required_addons=('DZ_Characters', 'DZ_Data'),
        attachments=('WalkieTalkie',), inventory_slots=('Vest',),
        variants=(ItemVariant('Example_Green', (r'example\item\green.paa', ''),
                              ('', r'example\item\pouch.rvmat'), 'Green'),),
    )


class ItemConfigTests(unittest.TestCase):
    def test_inheritance_order_and_positional_appearance(self):
        tables = config_classes(render_item_config(sample_config()))
        classes = tables['cfgvehicles']
        self.assertEqual(classes['example_base'].parent, 'Clothing')
        self.assertEqual(classes['example_colorbase'].parent, 'Example_Base')
        self.assertEqual(classes['example_green'].parent, 'Example_ColorBase')
        self.assertEqual(classes['example_green'].fields['scope'], '2')
        self.assertEqual(string_values(classes['example_base'].fields['attachments']), ['WalkieTalkie'])
        self.assertEqual(string_values(classes['example_base'].fields['inventoryslot']), ['Vest'])
        self.assertEqual(string_values(classes['example_base'].fields['hiddenselections']), ['body', 'pouch'])
        self.assertEqual(string_values(classes['example_green'].fields['hiddenselectionstextures']),
                         [r'example\item\green.paa', ''])
        self.assertEqual(string_values(classes['example_green'].fields['hiddenselectionsmaterials']),
                         ['', r'example\item\pouch.rvmat'])
        patch = tables['cfgpatches']['example_item']
        self.assertEqual(string_values(patch.fields['units']), ['Example_Green'])
        self.assertEqual(string_values(patch.fields['requiredaddons']), ['DZ_Characters', 'DZ_Data'])

    def test_inconsistent_appearance_slots_are_rejected(self):
        spec = ItemConfig('Addon', 'Inventory_Base', 'Base', 'ColorBase', 'model.p3d',
                          selections=('body', 'pouch'), variants=(ItemVariant('Green', ('green.paa',)),))
        with self.assertRaises(ValueError):
            render_item_config(spec)

    def test_archive_paths_are_relative(self):
        for path in ('../data.paa', '/data.paa', 'P:\\data.paa'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                asset_reference('example/item', path)


class ItemPboTests(unittest.TestCase):
    def test_replace_preserves_other_entries_and_properties_with_backup(self):
        header = struct.Struct('<5I')
        properties = b'\0' + header.pack(0x56657273, 0, 0, 0, 0) + b'prefix\0example\\item\0author\0Maker\0\0'
        packed_record = b'packed.paa\0' + header.pack(0x43707273, 17, 0, 246, 6)
        config_record = b'config.bin\0' + header.pack(0, 0, 0, 123, 6)
        old_model = b'model.p3d\0' + header.pack(0, 4, 0, 42, 4)
        source_data = properties + packed_record + config_record + old_model + bytes(21) + b'packedconfigbody'
        original = source_data + b'\0' + hashlib.sha1(source_data).digest()
        with tempfile.TemporaryDirectory() as directory:
            pbo = Path(directory) / 'sample.pbo'
            pbo.write_bytes(original)
            export_item_pbo(pbo, 'example/item', None, {'model.p3d': b'new model'}, source_pbo=pbo)
            self.assertEqual(pbo.with_suffix('.pbo.bak').read_bytes(), original)
            archive = Archive.read(pbo)
            self.assertEqual(archive.read_entry('config.bin'), b'config')
            self.assertEqual(archive.read_entry('model.p3d'), b'new model')
            result = pbo.read_bytes()
            self.assertTrue(result.startswith(properties))
            self.assertIn(packed_record, result)
            self.assertIn(config_record, result)
            packed = archive.entries['packed.paa']
            self.assertEqual(result[packed.offset:packed.offset + packed.size], b'packed')
            self.assertEqual(result[-21:], b'\0' + hashlib.sha1(result[:-21]).digest())

    def test_rejected_replacement_keeps_source_and_creates_no_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            pbo = Path(directory) / 'sample.pbo'
            export_item_pbo(pbo, 'example/item', None, {'model.p3d': b'body'})
            original = pbo.read_bytes()
            with self.assertRaises(ValueError):
                export_item_pbo(pbo, 'different/prefix', None, {'model.p3d': b'replacement'},
                                source_pbo=pbo)
            self.assertEqual(pbo.read_bytes(), original)
            self.assertFalse(pbo.with_suffix('.pbo.bak').exists())

    def test_export_new_item_with_native_dayz_tools(self):
        tools = dayz_tools_root()
        if tools is None:
            self.skipTest('DayZ Tools is unavailable')
        with tempfile.TemporaryDirectory() as directory:
            pbo = Path(directory) / 'sample.pbo'
            spec = sample_config()
            assets = {'model.p3d': b'model', 'green.paa': b'texture', 'pouch.rvmat': b'material'}
            export_item_pbo(pbo, 'example/item', spec, assets, tools=tools)
            archive = Archive.read(pbo)
            self.assertEqual(archive.read_entry('model.p3d'), b'model')
            self.assertEqual(archive.read_entry('green.paa'), b'texture')
            self.assertTrue(archive.read_entry('config.bin').startswith(b'\0raP'))

    def test_new_item_merges_into_existing_config_and_preserves_other_classes(self):
        tools = dayz_tools_root()
        if tools is None:
            self.skipTest('DayZ Tools is unavailable')
        old_config = b'''
            class CfgPatches { class ExistingAddon { units[] = {"Existing"}; }; };
            class CfgVehicles { class Clothing; class Existing: Clothing { scope=2; }; };
            class CfgSlots { class Slot_Other { name="Other"; }; };
        '''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pbo = root / 'sample.pbo'
            export_item_pbo(pbo, 'example/item', None, {'config.cpp': old_config, 'existing.paa': b'existing'})
            original = pbo.read_bytes()
            assets = {'model.p3d': b'model', 'green.paa': b'texture', 'pouch.rvmat': b'material'}
            export_item_pbo(pbo, 'example/item', sample_config(), assets, tools=tools, source_pbo=pbo)
            archive = Archive.read(pbo)
            self.assertEqual(archive.read_entry('existing.paa'), b'existing')
            self.assertEqual(pbo.with_suffix('.pbo.bak').read_bytes(), original)
            text = ModWorkspace(root, root, tools)._decode_config(archive.read_entry('config.bin'))
            tables = config_classes(text)
            self.assertEqual(set(tables['cfgpatches']), {'existingaddon', 'example_item'})
            self.assertEqual(tables['cfgvehicles']['existing'].parent, 'Clothing')
            self.assertEqual(tables['cfgvehicles']['example_green'].parent, 'Example_ColorBase')
            self.assertEqual(string_values(tables['cfgslots']['slot_other'].fields['name']), ['Other'])

    def test_missing_asset_within_target_prefix_prevents_export(self):
        with tempfile.TemporaryDirectory() as directory:
            pbo = Path(directory) / 'sample.pbo'
            with self.assertRaisesRegex(ValueError, r'green\.paa'):
                export_item_pbo(pbo, 'example/item', sample_config(), {'model.p3d': b'model'})
            self.assertFalse(pbo.exists())
