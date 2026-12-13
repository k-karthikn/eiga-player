import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eiga_player import config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "config.toml"

    def tearDown(self):
        self.directory.cleanup()

    def test_missing_file_means_no_preferences(self):
        self.assertEqual({}, config.load(self.path))
        self.assertEqual("", config.default_player(self.path))

    def test_saved_value_round_trips(self):
        config.set_default_player("mpv", self.path)
        self.assertEqual("mpv", config.default_player(self.path))
        self.assertEqual('default_player = "mpv"\n',
                         self.path.read_text(encoding="utf-8"))

    def test_saving_none_removes_the_file(self):
        config.set_default_player("mpv", self.path)
        config.set_default_player(None, self.path)
        self.assertFalse(self.path.exists())
        self.assertEqual("", config.default_player(self.path))

    def test_overwriting_keeps_the_file_valid(self):
        config.set_default_player("mpv", self.path)
        config.set_default_player("vlc", self.path)
        self.assertEqual({"default_player": "vlc"}, config.load(self.path))

    def test_comments_and_blank_lines_are_ignored(self):
        self.path.write_text(
            "# my settings\n\n  default_player = \"vlc\"   # inline\n",
            encoding="utf-8")
        self.assertEqual("vlc", config.default_player(self.path))

    def test_unknown_keys_survive_a_save(self):
        self.path.write_text('default_player = "mpv"\nfuture_option = "1"\n',
                             encoding="utf-8")
        config.set_default_player("vlc", self.path)
        self.assertEqual({"default_player": "vlc", "future_option": "1"},
                         config.load(self.path))

    def test_directory_is_created_on_demand(self):
        nested = Path(self.directory.name) / "a" / "b" / "config.toml"
        config.set_default_player("vlc", nested)
        self.assertTrue(nested.is_file())

    def test_unreadable_file_is_treated_as_empty(self):
        self.assertEqual({}, config.load(Path(self.directory.name) / "missing.toml"))

    def test_no_temporary_file_is_left_behind(self):
        config.set_default_player("mpv", self.path)
        leftovers = list(self.path.parent.iterdir())
        self.assertEqual([self.path], leftovers)

    def test_describe_reports_the_path_and_empty_state(self):
        text = config.describe(self.path)
        self.assertIn(str(self.path), text)
        self.assertIn("nothing saved", text)
        config.set_default_player("mpv", self.path)
        self.assertIn("default_player = mpv", config.describe(self.path))

    def test_override_environment_variable_wins(self):
        with patch.dict("os.environ", {"EIGA_CONFIG": str(self.path)}):
            self.assertEqual(self.path, config.config_path())

    def test_default_location_uses_the_platform_convention(self):
        with patch.dict("os.environ", {"XDG_CONFIG_HOME": self.directory.name,
                                       "EIGA_CONFIG": ""}, clear=False), \
             patch.object(config.os, "name", "posix"):
            self.assertEqual(Path(self.directory.name) / "eiga-player" / "config.toml",
                             config.config_path())

    def test_a_read_only_home_is_reported_not_swallowed(self):
        with patch.object(config.os, "replace", side_effect=OSError("read-only")):
            with self.assertRaises(OSError):
                config.set_default_player("mpv", self.path)
        # The half-written temporary file must not be left behind.
        self.assertEqual([], list(self.path.parent.iterdir()))


if __name__ == "__main__":
    unittest.main()
