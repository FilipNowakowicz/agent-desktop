"""A host request nobody could see is refused; one without a notification says so.

Fakes only: the Wayland socket is a file in a temporary directory with nothing
behind it, and neither a session nor a notification is ever started.
"""

import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import core


class HostRequestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="desktop-ask-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        runtime = self.root / "runtime"
        runtime.mkdir(mode=0o700)
        fake = socket.socket(socket.AF_UNIX)
        self.addCleanup(fake.close)
        fake.bind(str(runtime / "wayland-fake"))
        environment = {
            "PATH": str(self.bin),
            "HOME": str(self.root),
            "XDG_RUNTIME_DIR": str(runtime),
            "AGENT_DESKTOP_STATE_DIR": str(self.root / "state"),
            "AGENT_DESKTOP_CLI": "agent-desktop",
        }
        self.create = mock.Mock(side_effect=AssertionError("a session was started"))
        self.popen = mock.Mock()
        for patch in (
            mock.patch.dict(os.environ, environment, clear=True),
            mock.patch.object(core, "create", self.create),
            mock.patch.object(core.subprocess, "Popen", self.popen),
            mock.patch.object(core, "person_browser", lambda: {"dom": False}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def request_file(self):
        return core.state_root() / core.HOST_REQUEST

    def notify_send(self):
        path = self.bin / "notify-send"
        path.write_text("#!/bin/sh\nexit 1\n")
        path.chmod(0o700)

    def test_no_desktop_is_refused_at_once(self):
        self.notify_send()
        for display in (None, "", "wayland-gone"):
            with self.subTest(display=display):
                os.environ.pop("WAYLAND_DISPLAY", None)
                if display is not None:
                    os.environ["WAYLAND_DISPLAY"] = display
                started = time.monotonic()
                with self.assertRaisesRegex(core.DesktopError, "nobody was asked"):
                    core.request_host("test", 1, wait=20)
                self.assertLess(time.monotonic() - started, 5)
                self.assertFalse(self.request_file().exists())
        self.create.assert_not_called()
        self.popen.assert_not_called()

    def test_no_desktop_ignores_an_earlier_approval(self):
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        core.request_host("test", 1, wait=0)
        core.answer_host(True)
        del os.environ["WAYLAND_DISPLAY"]
        with self.assertRaisesRegex(core.DesktopError, "nobody was asked"):
            core.request_host("test", 1, wait=0)
        self.create.assert_not_called()

    def test_without_a_notification_the_reply_names_the_command(self):
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        reply = core.request_host("test", 1, wait=0)
        self.assertEqual(reply["status"], "pending")
        self.assertIn("`agent-desktop host approve`", reply["detail"])
        self.assertTrue(self.request_file().exists())
        self.popen.assert_not_called()
        self.create.assert_not_called()

        self.notify_send()
        os.environ["AGENT_DESKTOP_HOST_NOTIFY"] = "0"
        reply = core.request_host("turned off", 1, wait=0)
        self.assertIn("host approve", reply["detail"])
        self.popen.assert_not_called()

    def test_with_a_notification_the_request_waits_as_before(self):
        self.notify_send()
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        reply = core.request_host("test", 1, wait=0)
        self.assertEqual(reply["status"], "pending")
        self.assertNotIn("host approve", reply["detail"])
        self.assertIn("agent_desktop.hostprompt", self.popen.call_args.args[0])
        self.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
