import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from eiga_player import backends
from eiga_player.models import PlayRequest


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.request = PlayRequest(
            "https://example.com/movie.mp4", referer="https://example.com/",
            headers={"User-Agent": "UA", "X-Test": "value"})

    def test_find_executable_override(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fake-vlc"
            path.write_text("#!/bin/sh\n", encoding="utf-8")
            path.chmod(0o755)
            with patch.dict(os.environ, {"EIGA_VLC": str(path)}):
                self.assertEqual(backends.find_executable("vlc", "EIGA_VLC"), str(path))

    def test_find_executable_missing(self):
        with patch.dict(os.environ, {"EIGA_VLC": "", "PATH": ""}), \
             patch.object(backends.shutil, "which", return_value=None), \
             patch.object(backends, "_search_roots", return_value=[]):
            self.assertIsNone(backends.find_executable("vlc", "EIGA_VLC"))

    def test_vlc_command(self):
        command = backends.vlc_command("/usr/bin/vlc", self.request)
        self.assertIn("--play-and-exit", command)
        self.assertIn("--no-one-instance", command)
        self.assertIn("--http-reconnect", command)
        self.assertIn("--http-referrer=https://example.com/", command)
        self.assertEqual(command[-1], self.request.url)

    def test_mpv_command(self):
        command = backends.mpv_command("/usr/bin/mpv", self.request)
        self.assertIn("--referrer=https://example.com/", command)
        self.assertIn("--user-agent=UA", command)
        self.assertIn("--http-header-fields=X-Test: value", command)
        self.assertIn(f"--network-timeout={backends.NETWORK_WAIT_SECONDS}", command)
        self.assertNotIn("--ytdl=yes", command)
        youtube = PlayRequest("https://www.youtube.com/watch?v=abc")
        self.assertIn("--ytdl=yes", backends.mpv_command("/usr/bin/mpv", youtube))

    def test_mpv_command_forwards_cookies_without_duplicates(self):
        request = PlayRequest("https://example.com/movie.mp4", cookies="fallback=1",
                              headers={"Cookie": "session=abc"})
        command = backends.mpv_command("/usr/bin/mpv", request)
        self.assertEqual(
            [part for part in command if part.startswith("--http-header-fields=")],
            ["--http-header-fields=Cookie: session=abc"])

        request = PlayRequest("https://example.com/movie.mp4", cookies="session=abc")
        command = backends.mpv_command("/usr/bin/mpv", request)
        self.assertIn("--http-header-fields=Cookie: session=abc", command)

    def test_case_insensitive_user_agent_reaches_both_players(self):
        request = PlayRequest("https://example.com/movie.mp4",
                              headers={"user-agent": "UA/lowercase"})
        self.assertIn("--http-user-agent=UA/lowercase",
                      backends.vlc_command("/usr/bin/vlc", request))
        self.assertIn("--user-agent=UA/lowercase",
                      backends.mpv_command("/usr/bin/mpv", request))

    def test_failure_rules(self):
        self.assertTrue(backends._failed(1, "", 0.1))
        self.assertTrue(backends._failed(0, "403 Forbidden", 0.1))
        self.assertTrue(backends._failed(0, "error", 0.1))
        self.assertFalse(backends._failed(0, "", 10.0))

    def test_fatal_output_is_a_failure_even_after_a_long_wait(self):
        self.assertTrue(backends._failed(
            0, "avformat demux error: Could not open http://127.0.0.1/stream", 9.0))
        self.assertTrue(backends._failed(0, "moov atom not found", 9.0))

    def test_run_vlc_without_executable(self):
        with patch.object(backends, "find_executable", return_value=None):
            outcome = backends.run_vlc(self.request)
        self.assertFalse(outcome.success)
        self.assertIn("not installed", outcome.reason)

    def test_run_success(self):
        completed = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(backends.subprocess, "run", return_value=completed):
            outcome = backends._run(["player"])
        self.assertTrue(outcome.success)

    def test_frozen_ytdlp_shim_uses_internal_flag(self):
        with patch.object(backends.sys, "frozen", True, create=True), \
             patch.object(backends.sys, "executable", "/bin/eiga-player"):
            directory, environment = backends._ytdlp_shim()
            name = "yt-dlp.cmd" if os.name == "nt" else "yt-dlp"
            try:
                text = (Path(directory.name) / name).read_text(encoding="utf-8")
                self.assertIn("--_yt-dlp", text)
                self.assertNotIn("-m yt_dlp", text)
                self.assertTrue(environment["PATH"].startswith(directory.name))
            finally:
                directory.cleanup()

    def test_open_torrent(self):
        with patch.object(backends.webbrowser, "open", return_value=True) as opener:
            self.assertTrue(backends.open_torrent("magnet:?xt=x"))
        opener.assert_called_once_with("magnet:?xt=x")


if __name__ == "__main__":
    unittest.main()
