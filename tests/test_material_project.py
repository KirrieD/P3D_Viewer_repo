import unittest
from types import SimpleNamespace

from material_project import material_text, resource_path, texture_subfolder, variant_look
from item_material_editor import MaterialEditor, apply_material_variant, material_variants
from item_pbo import render_item_config


class MaterialProjectTests(unittest.TestCase):
    def test_selects_config_and_draft_variants_without_changing_group_identity(self):
        slot = ('base.paa', 'base.rvmat')
        source = (None, None, {'sand': (SimpleNamespace(name='Sand'),
                  {'hiddenselections': ('{"camo"}', ''), 'hiddenselectionstextures': ('{"sand.paa"}', '')}, '')})
        draft = {'_co': ('Textures/Pouch/custom_co.paa', 'custom.paa', None)}
        state = {'raw': {'surface_textures': {'body': list(slot)}, 'selection_material_slots': {'camo': [list(slot)]}},
                 '_material_drafts': {'Custom': {slot: draft}}}
        variants = material_variants(source, state['_material_drafts'])
        self.assertEqual(list(variants), ['Базовый', 'Sand', 'Custom'])
        apply_material_variant(state, variants, 'Sand')
        self.assertEqual(state['_studio_refs']['body'], ('sand.paa', 'base.rvmat'))
        apply_material_variant(state, variants, 'Custom')
        self.assertEqual(state['_studio_preview']['body'], draft)
        apply_material_variant(state, variants, 'Базовый')
        self.assertEqual(state['_studio_refs']['body'], slot)
        self.assertEqual(state['_studio_preview'], {})

    def test_paths_remain_inside_addon(self):
        self.assertEqual(resource_path('MyMod/Data', 'Pack_co.paa'), 'MyMod/Data/Pack_co.paa')
        for path in ('../data', 'C:/data', '/data', 'data//textures'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                resource_path(path, 'pack_co.paa')

    def test_default_and_custom_texture_roots_keep_item_folder(self):
        self.assertEqual(texture_subfolder('', 'ArmyPouch'), 'Textures/ArmyPouch')
        self.assertEqual(texture_subfolder('Data/Custom', 'Army Pouch'), 'Data/Custom/Army_Pouch')

    def test_super_map_slots_and_original_stages(self):
        old = ('PixelShaderID="Super";\nclass Stage1 {texture="original_nohq.paa";};\n'
               'class Stage4 {texture="original_as.paa";};\n'
               'class Stage5 {texture="original_smdi.paa";};\n'
               'class StageTI {texture="keep.paa";};')
        updated = material_text({'_as': 'mymod/data/new_as.paa', '_smdi': 'mymod/data/new_smdi.paa'}, old)
        self.assertIn(r'texture="mymod\data\new_as.paa";', updated)
        self.assertIn(r'texture="mymod\data\new_smdi.paa";', updated)
        self.assertIn('texture="original_nohq.paa";', updated)
        self.assertIn('texture="keep.paa";', updated)
        with self.assertRaises(ValueError):
            material_text({'_as': 'x.paa'}, old.replace('Super', 'Glass'))

    def test_variants_use_named_selections_and_respect_order(self):
        body = ('old.paa', 'body.rvmat')
        parts = ('part.paa', 'part.rvmat')
        lookup = {'body': {body}, 'parts': {parts}}
        values = {'hiddenselections': ('{"parts", "body"}', 'Parent'),
                  'hiddenselectionstextures': ('{"new_part.paa","new_body.paa"}', 'Blue')}
        self.assertEqual(variant_look(values, lookup), {
            parts: ('new_part.paa', 'part.rvmat'), body: ('new_body.paa', 'body.rvmat'),
        })

    def test_recolor_reuses_config_spelling_and_keeps_other_selection(self):
        old = ('from_body.paa', 'body.rvmat')
        fields = {'hiddenselections': ('{"CamoFemale", "CamoMale"}', 'Item'),
                  'hiddenselectionstextures': ('{"from_body.paa", "keep.paa"}', 'Item')}
        editor = SimpleNamespace(variants={'Item': fields}, selections={'camofemale': {old}})
        spec = MaterialEditor.config_spec(
            editor, ['Viewer_Item', 'Item', 'DZ_Data', 'Red'], 'dz/model.p3d', 'model.p3d',
            {'Базовый': {old: ('new_body.paa', 'body.rvmat')}}, {}, config_only=True)
        self.assertEqual(spec.selections, ('CamoFemale', 'CamoMale'))
        self.assertEqual(spec.variants[0].textures, ('new_body.paa', 'keep.paa'))
        self.assertIn('class Viewer_Item_ColorBase', render_item_config(spec))
