import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "next_version", ROOT / "scripts" / "next_version.py")
next_version_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(next_version_module)
resolve = next_version_module.resolve


class NextVersionTests(unittest.TestCase):
    def test_bumps_patch_from_latest_release(self):
        self.assertEqual(resolve("0.2.0", "v0.2.14", set()), "0.2.15")

    def test_source_version_wins_when_ahead_of_patch_bump(self):
        self.assertEqual(resolve("0.3.0", "v0.2.14", set()), "0.3.0")

    def test_skips_existing_and_orphan_tags(self):
        tags = {"0.2.15", "0.2.16"}
        self.assertEqual(resolve("0.2.0", "v0.2.14", tags), "0.2.17")

    def test_uses_source_without_published_release(self):
        self.assertEqual(resolve("1.0.0", "", set()), "1.0.0")
        self.assertEqual(resolve("1.0.0", "", {"1.0.0"}), "1.0.1")

    def test_prerelease_source_is_preserved(self):
        self.assertEqual(resolve("0.3.0-rc1", "v0.2.14", set()), "0.3.0-rc1")

    def test_finalizes_prerelease_when_source_matches(self):
        # A developer bumps the source to 0.3.0 after v0.3.0-rc1 shipped.
        self.assertEqual(resolve("0.3.0", "v0.3.0-rc1", {"0.3.0-rc1"}), "0.3.0")

    def test_bumps_past_prerelease_tag(self):
        # An rc release must not make the next automatic version go backwards.
        tags = {"0.2.0", "0.3.0-rc1"}
        self.assertEqual(resolve("0.2.0", "v0.3.0-rc1", tags), "0.3.1")

    def test_requested_version_is_exact(self):
        self.assertEqual(resolve("0.2.0", "v0.2.14", set(), "5.0.0"), "5.0.0")
        self.assertEqual(resolve("0.2.0", "v0.2.14", set(), "v5.0.0"), "5.0.0")

    def test_requested_existing_tag_fails(self):
        with self.assertRaises(ValueError):
            resolve("0.2.0", "v0.2.14", {"5.0.0"}, "5.0.0")

    def test_invalid_version_fails(self):
        with self.assertRaises(ValueError):
            resolve("not-a-version", "v0.2.14", set())
        with self.assertRaises(ValueError):
            resolve("0.2.0", "v0.2.14", set(), "5.0")

    def test_tag_prefix_is_optional(self):
        self.assertEqual(resolve("v0.2.0", "0.2.14", {"v0.2.15"}), "0.2.16")


if __name__ == "__main__":
    unittest.main()
