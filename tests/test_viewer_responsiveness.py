from types import SimpleNamespace
from concurrent.futures import Future
from unittest.mock import Mock, patch
import unittest

from p3d_viewer import App


class ViewerResponsivenessTests(unittest.TestCase):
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
