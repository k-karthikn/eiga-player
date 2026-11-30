import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_bundle_modules import expected_modules, missing_modules

ROOT = Path(__file__).resolve().parent.parent


class BundleModuleTests(unittest.TestCase):
    def test_all_source_modules_are_expected(self):
        expected = expected_modules(ROOT)
        self.assertIn("eiga_player", expected)
        self.assertIn("eiga_player.torrent.stream", expected)
        self.assertNotIn("eiga_player.__init__", expected)

    def test_nothing_is_missing_with_real_pyinstaller_discovery(self):
        self.assertEqual(missing_modules(ROOT), set())

    def test_missing_collected_module_is_reported(self):
        with patch("PyInstaller.utils.hooks.collect_submodules",
                   return_value=["eiga_player"]):
            missing = missing_modules(ROOT)
        self.assertIn("eiga_player.router", missing)
        self.assertIn("eiga_player.webview_player", missing)


if __name__ == "__main__":
    unittest.main()
