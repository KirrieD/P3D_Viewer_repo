from pathlib import Path
import tempfile
import unittest

from mod_workspace import (Archive, config_classes, effective_fields, edited_config_patch,
                           inheritance_names, patch_config, write_config_pbo)


class ModWorkspaceTests(unittest.TestCase):
    def test_decoded_config_exports_selected_class_and_keeps_inheritance(self):
        original = 'class CfgVehicles { class Item: Base { hiddenSelectionsTextures[]={"old.paa"}; }; };'
        edited = original.replace('old.paa', 'new.paa')
        classes = config_classes(original)['cfgvehicles']
        text = edited_config_patch('Patch', 'Addon', classes['item'], original, edited)
        self.assertEqual(inheritance_names(classes, 'Item'), ['Base'])
        self.assertIn('class Item: Base', text)
        self.assertIn('hiddenSelectionsTextures[]={"new.paa"};', text)
        with self.assertRaises(ValueError):
            edited_config_patch('Patch', 'Addon', classes['item'], original, edited.replace('Base', 'Other'))
    def test_config_inheritance_and_class_specific_slots(self):
        classes = config_classes('''
            class CfgVehicles {
                class Base { weight=200; attachments[]={"Radio"}; };
                class Item: Base { model="probe\\body.p3d"; displayName="A; {name}"; };
                class Variant: Item { attachments[]={}; };
            };''')['cfgvehicles']
        self.assertEqual(effective_fields(classes, 'Variant')['weight'], ('200', 'Base'))
        self.assertEqual(effective_fields(classes, 'Variant')['attachments'], ('{}', 'Variant'))
        self.assertEqual(effective_fields(classes, 'Item')['displayname'], ('"A; {name}"', 'Item'))

    def test_config_patch_holds_only_changes_and_declares_dependency(self):
        text = patch_config('ViewerTest', 'TestAddon', 'Item', {'weight': '400'})
        self.assertIn('requiredAddons[] = {"TestAddon"}', text)
        self.assertIn('weight = 400;', text)
        self.assertNotIn('model', text)
        with self.assertRaises(ValueError):
            patch_config('ViewerTest', 'TestAddon', 'Item', {'weight': '400; malicious=1'})

    def test_config_only_archive_has_prefix_and_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.pbo'
            write_config_pbo(path, 'viewer_test', b'config payload')
            pbo = Archive.read(path)
            self.assertEqual(pbo.prefix, 'viewer_test')
            self.assertEqual(pbo.read_entry('config.bin'), b'config payload')
            with self.assertRaises(FileExistsError):
                write_config_pbo(path, 'viewer_test', b'other payload')
