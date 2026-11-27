from types import SimpleNamespace
from concurrent.futures import Future
from io import StringIO
import json
from pathlib import Path
import pickle
import tempfile
from unittest.mock import Mock, patch
import unittest

from p3d_viewer import App, _p3d_subprocess_main


class ViewerResponsivenessTests(unittest.TestCase):
    def test_geometry_worker_preserves_material_selection_mapping(self):
        slots = {'camoFemale': [['old_co.paa', 'body.rvmat']]}
        geometry = ([], [], [], [], '', [], {'selection_material_slots': slots})
        with tempfile.TemporaryDirectory() as tmp:
            request = {'cmd': 'parse', 'p3d_path': 'model.p3d',
                       'out_prefix': str(Path(tmp) / 'decoded')}
            output = StringIO()
            with patch('p3d_viewer.parse_p3d', return_value=geometry), \
                    patch('sys.stdin', StringIO(json.dumps(request))), patch('sys.stdout', output):
                _p3d_subprocess_main()
            reply = json.loads(output.getvalue())
            self.assertTrue(reply['ok'], reply)
            metadata = json.loads(Path(reply['result_json']).read_text(encoding='utf-8'))
            with Path(metadata['files']['extra']).open('rb') as file:
                self.assertEqual(pickle.load(file)['selection_material_slots'], slots)
            app = SimpleNamespace(_models={0: {}}, _load_procs={}, _active_idx=None,
                                  _switch_to_model=Mock(), _stop_spinner=Mock(), _set_loading=Mock(),
                                  _load_p3d_error=Mock())
            App._load_p3d_apply(app, 0, 'model.p3d', metadata)
            app._load_p3d_error.assert_not_called()
            self.assertEqual(app._models[0]['raw']['selection_material_slots'], slots)

    def test_reselecting_cached_variant_discards_an_older_texture_job(self):
        key = (('body',), '', (('body', ('base.paa', '')),))
        future = Future()
        future.set_running_or_notify_cancel()
        state = {'status': 'ready', 'mat_groups': [('body', [])], 'path': 'model.p3d',
                 '_studio_refs': {'body': ('base.paa', '')}, 'tex_data': {'key': key},
                 '_texture_job': (('another variant',), future)}
        app = SimpleNamespace(_models={0: state}, _bind_textures_for_model=Mock())
        with patch('p3d_viewer.USE_GL', True):
            App._resolve_textures_for(app, 0)
        self.assertNotIn('_texture_job', state)
        app._bind_textures_for_model.assert_called_once_with(0)

    def test_transform_refreshes_only_coordinates(self):
        variables = {axis: Mock() for axis in 'XYZ'}
        app = SimpleNamespace(_raw_model={'proxies': [{'pos': [1, 2, 3]}]},
                              _selected_proxy_idx=0, _proxy_xyz_vars=variables,
                              _show_proxy_edit=Mock())
        App._on_proxy_transform_live(app, 0)
        app._show_proxy_edit.assert_not_called()
        for axis, value in zip('XYZ', ('1.000000', '2.000000', '3.000000')):
            variables[axis].set.assert_called_once_with(value)

    def test_hidden_material_panel_is_marked_dirty_without_destroying_widgets(self):
        panel = Mock()
        app = SimpleNamespace(_mat_panel=panel, _active_icon=['mods'])
        App._update_mat_panel(app)
        self.assertTrue(app._mat_panel_dirty)
        panel.winfo_children.assert_not_called()

    def test_background_textures_for_previous_model_are_cached_without_binding(self):
        callback = Mock()
        future = Future()
        state = {'status': 'ready', 'path': 'model.p3d', 'mat_groups': [('a.paa', [])]}
        app = SimpleNamespace(_models={0: state}, _active_idx=0, root=SimpleNamespace(after=callback),
                              _prepare_model_textures=Mock(), _bind_textures_for_model=Mock(),
                              _texture_executor=SimpleNamespace(submit=Mock(return_value=future)))
        with patch('p3d_viewer.USE_GL', True):
            App._resolve_textures_for(app, 0)
        app._active_idx = 1
        data = {'key': (('a.paa',), ''), 'populated': True}
        future.set_result(data)
        callback.call_args.args[1]()
        self.assertIs(state['tex_data'], data)
        app._bind_textures_for_model.assert_not_called()
