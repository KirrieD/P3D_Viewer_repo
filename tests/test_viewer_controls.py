from types import SimpleNamespace
import unittest
from unittest.mock import patch

from viewer_controls import event_key


class ModifierTests(unittest.TestCase):
    @patch('viewer_controls.sys.platform', 'win32')
    def test_num_lock_does_not_modify_windows_shortcuts(self):
        event = SimpleNamespace(keysym='z', keycode=90, state=0x0008 | 0x0004)
        self.assertEqual(event_key(event), 'Ctrl+Z')
        event.state |= 0x20000
        self.assertEqual(event_key(event), 'Ctrl+Alt+Z')

    @patch('viewer_controls.sys.platform', 'linux')
    def test_mod1_remains_alt_outside_windows(self):
        event = SimpleNamespace(keysym='z', keycode=52, state=0x0008)
        self.assertEqual(event_key(event), 'Alt+Z')
