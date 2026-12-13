import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_docs = load("check_docs")
check_package_version = load("check_package_version")
check_sdist = load("check_sdist")
check_vendored_sync = load("check_vendored_sync")


class RepoCheckTests(unittest.TestCase):
    def test_repository_docs_and_versions_are_in_sync(self):
        self.assertEqual(check_docs.problems(ROOT), [])

    def test_version_declarations_report_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "src" / "eiga_player").mkdir(parents=True)
            (root / "pyproject.toml").write_text('version = "1.0.0"\n', encoding="utf-8")
            (root / "src" / "eiga_player" / "__init__.py").write_text(
                '__version__ = "2.0.0"\n', encoding="utf-8")
            (root / "uv.lock").write_text(
                'name = "eiga-player"\nversion = "3.0.0"\n', encoding="utf-8")
            versions = check_docs.version_declarations(root)
        self.assertEqual(len(set(versions.values())), 3)

    def test_package_version_compares_pep440_equivalents(self):
        self.assertTrue(check_package_version.same_version("0.3.0rc1", "0.3.0-rc1"))
        self.assertTrue(check_package_version.same_version("0.3.0", "0.3.0"))
        self.assertFalse(check_package_version.same_version("0.3.0", "0.3.1"))

    def test_find_sdist_requires_exactly_one_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dist = root / "dist"
            dist.mkdir()
            self.assertRaises(RuntimeError, check_sdist.find_sdist, root)
            (dist / "pkg-1.0.tar.gz").write_bytes(b"x")
            self.assertEqual(check_sdist.find_sdist(root).name, "pkg-1.0.tar.gz")
            (dist / "pkg-2.0.tar.gz").write_bytes(b"y")
            self.assertRaises(RuntimeError, check_sdist.find_sdist, root)

    def test_vendored_sync_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "src" / "eiga_player"
            source.mkdir(parents=True)
            (source / "cli.py").write_text("print('one')\n", encoding="utf-8")
            (source / "assets").mkdir()
            asset = source / "assets" / "hls.min.js"
            asset.write_text("alert(1)\n", encoding="utf-8")

            vendored = root / "vendor" / "eiga_player"
            (vendored / "assets").mkdir(parents=True)
            (vendored / "cli.py").write_text("print('one')\n", encoding="utf-8")
            (vendored / "assets" / "hls.min.js").write_text("alert(1)\n", encoding="utf-8")
            self.assertEqual(check_vendored_sync.problems(root, vendored), [])

            (vendored / "cli.py").write_text("print('old')\n", encoding="utf-8")
            problems = check_vendored_sync.problems(root, vendored)
            self.assertEqual(len(problems), 1)
            self.assertTrue(problems[0].startswith("Vendored copy is stale: "))
            self.assertTrue(problems[0].endswith("cli.py"))
            (vendored / "assets" / "hls.min.js").unlink()
            self.assertIn("Vendored copy is missing hls.min.js",
                          check_vendored_sync.problems(root, vendored))


if __name__ == "__main__":
    unittest.main()
