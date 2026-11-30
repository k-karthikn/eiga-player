import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "set_version", ROOT / "scripts" / "set_version.py")
set_version_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(set_version_module)
set_version = set_version_module.set_version

FIXTURE = {
    "pyproject.toml": '[project]\nversion = "0.0.0"\n',
    "src/eiga_player/__init__.py": '__version__ = "0.0.0"\n',
    "uv.lock": (
        '[[package]]\n'
        'name = "eiga-player"\n'
        'version = "0.0.0"\n'
        'source = { editable = "." }\n'
    ),
}


class SetVersionTests(unittest.TestCase):
    def _root(self, directory: Path) -> Path:
        for relative, text in FIXTURE.items():
            path = directory / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return directory

    def test_updates_all_version_declarations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._root(Path(temporary))
            set_version("1.2.3", root)
            self.assertIn('version = "1.2.3"',
                          (root / "pyproject.toml").read_text(encoding="utf-8"))
            self.assertIn('__version__ = "1.2.3"',
                          (root / "src/eiga_player/__init__.py").read_text(encoding="utf-8"))
            lock = (root / "uv.lock").read_text(encoding="utf-8")
            self.assertIn('name = "eiga-player"\nversion = "1.2.3"', lock)

    def test_invalid_version_leaves_files_untouched(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._root(Path(temporary))
            with self.assertRaises(ValueError):
                set_version("not-a-version", root)
            for relative, text in FIXTURE.items():
                self.assertEqual((root / relative).read_text(encoding="utf-8"), text)

    def test_missing_declaration_fails_loudly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._root(Path(temporary))
            (root / "uv.lock").unlink()
            with self.assertRaises(RuntimeError):
                set_version("1.2.3", root)


if __name__ == "__main__":
    unittest.main()
