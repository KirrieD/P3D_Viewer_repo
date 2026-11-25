from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from mod_browser import ModBrowser


class ModBrowserSettingsTests(unittest.TestCase):
    def test_saved_input_folder_opens_without_a_dialog(self):
        with tempfile.TemporaryDirectory() as folder:
            browser = SimpleNamespace(settings={'mod_input_dir': folder}, choose=Mock(), open_folder=Mock())
            ModBrowser.open_saved_folder(browser)
            browser.open_folder.assert_called_once_with(folder)
            browser.choose.assert_not_called()

    def test_patch_folder_changes_independently_from_mod_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            browser = SimpleNamespace(settings={'mod_input_dir': 'source'}, persist_settings=Mock(),
                                      status=Mock())
            with patch('mod_browser.filedialog.askdirectory', return_value=folder):
                ModBrowser.choose_patch_folder(browser)
            self.assertEqual(browser.settings['mod_input_dir'], 'source')
            self.assertEqual(Path(browser.settings['mod_export_dir']), Path(folder))
            browser.persist_settings.assert_called_once_with(browser.settings)
