import io
import json
import os
import unittest
from unittest.mock import MagicMock, mock_open, patch

from eiga_player import detach
from eiga_player.models import PLAY_FLAG, PlayRequest


class DetachTests(unittest.TestCase):
    def test_payload_round_trip(self):
        request = PlayRequest(
            "https://example.com/x.mp4", title="Movie", headers={"X-Test": "1"},
            fallbacks=("https://example.com/y.mp4",))
        restored = PlayRequest.from_json_text(detach.payload(request))
        self.assertEqual(restored, request)

    def test_child_command(self):
        self.assertIn(PLAY_FLAG, detach.child_command())
        with patch.object(detach.sys, "frozen", True, create=True), \
             patch.object(detach.sys, "executable", "/bin/eiga-player"):
            self.assertEqual(detach.child_command(), ["/bin/eiga-player", PLAY_FLAG])

    def test_child_environment_drops_pyi_vars(self):
        with patch.dict(os.environ, {"_PYI_APPLICATION_HOME_DIR": "/tmp/old",
                                     "PATH": "/bin"}):
            environment = detach.child_environment()
        self.assertNotIn("_PYI_APPLICATION_HOME_DIR", environment)
        self.assertEqual(environment["PATH"], "/bin")

    def test_spawn_detaches_from_the_terminal(self):
        process = MagicMock()
        process.pid = 42
        with patch.object(detach.subprocess, "Popen", return_value=process) as popen, \
             patch.object(detach, "_log_path", return_value="/tmp/opencode/eiga.log"), \
             patch("builtins.open", mock_open()):
            self.assertTrue(detach.spawn(PlayRequest("https://example.com/x")))
        options = popen.call_args.kwargs
        self.assertIs(options["stdin"], detach.subprocess.PIPE)
        if os.name == "nt":
            self.assertIn("creationflags", options)
        else:
            self.assertIs(options["start_new_session"], True)
        written = process.stdin.write.call_args.args[0]
        self.assertEqual(json.loads(written.decode("utf-8"))["url"],
                         "https://example.com/x")
        process.stdin.close.assert_called_once_with()

    def test_spawn_failure_is_reported(self):
        with patch.object(detach.subprocess, "Popen", side_effect=OSError("no exec")), \
             patch.object(detach, "_log_path",
                          return_value="/tmp/opencode/eiga-missing.log"), \
             patch("builtins.open", mock_open()):
            self.assertFalse(detach.spawn(PlayRequest("https://example.com/x")))

    def test_spawn_terminates_child_if_payload_write_fails(self):
        process = MagicMock()
        process.pid = 42
        process.poll.return_value = None
        process.stdin.write.side_effect = BrokenPipeError("closed")
        with patch.object(detach.subprocess, "Popen", return_value=process), \
             patch.object(detach, "_log_path", return_value="/tmp/opencode/eiga-terminate.log"), \
             patch("builtins.open", mock_open()):
            self.assertFalse(detach.spawn(PlayRequest("https://example.com/x")))
        process.terminate.assert_called_once_with()

    def test_serve_rejects_bad_input(self):
        with patch("sys.stdin", io.StringIO("not json")):
            self.assertEqual(detach.serve(), 2)


if __name__ == "__main__":
    unittest.main()
