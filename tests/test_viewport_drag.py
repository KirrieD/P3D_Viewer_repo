from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from p3d_viewer import USE_GL, Viewport


@unittest.skipUnless(USE_GL, 'OpenGL Viewer is required')
class ViewportDragTests(unittest.TestCase):
    def test_shift_left_drag_pans_even_with_a_selected_proxy(self):
        point = {'pos': [0, 0, 0]}
        view = SimpleNamespace(
            pan_x=0., pan_y=0., rot_x=0., rot_y=0., selected_proxy=0,
            show_proxies=True, proxies=[point], _drag=False, _proxy_drag=None,
            _proxy_key=None, _shift_pan=False, _proxy_screen_cache=[],
            focus_set=Mock(), redraw=Mock(), _proxy_move_drag=Mock(),
        )
        view._pan_start = lambda event: Viewport._pan_start(view, event)
        view._pan_move = lambda event: Viewport._pan_move(view, event)
        Viewport._drag_start(view, SimpleNamespace(x=10, y=12, state=1))
        Viewport._drag_move(view, SimpleNamespace(x=30, y=22, state=0x101))
        Viewport._drag_end(view, None)
        self.assertAlmostEqual(view.pan_x, .1)
        self.assertAlmostEqual(view.pan_y, -.05)
        self.assertEqual((view.rot_x, view.rot_y), (0., 0.))
        self.assertEqual(point['pos'], [0, 0, 0])
        view._proxy_move_drag.assert_not_called()
        self.assertFalse(view._shift_pan)
