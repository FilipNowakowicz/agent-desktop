"""A host request nobody could see is refused; one without a notification says so.

Fakes only: the Wayland socket is a file in a temporary directory with nothing
behind it, and neither a session nor a notification is ever started.
"""

import json
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import core


class FakeDesktop(unittest.TestCase):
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


class HostRequestTests(FakeDesktop):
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

    def test_a_reader_never_finds_a_request_half_written(self):
        """Each write is a new file: one that is being read stays as it was."""
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        core.request_host("test", 1, wait=0)
        with self.request_file().open() as asked:
            self.assertEqual(core.answer_host(True)["answer"], "approved")
            self.assertNotIn("answer", json.load(asked))
        self.assertEqual(
            json.loads(self.request_file().read_text())["answer"], "approved"
        )
        self.assertEqual(
            [p.name for p in core.state_root().glob("*host-req*")], [core.HOST_REQUEST]
        )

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

        core.answer_host(False)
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

    def test_a_waiting_request_is_not_replaced(self):
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        core.request_host("Read one page", 5, wait=0)
        with self.assertRaisesRegex(core.DesktopError, "Another request"):
            core.request_host("Something else", 240, wait=0)
        answer = core.answer_host(True)
        self.assertEqual(answer["reason"], "Read one page")
        self.assertEqual(answer["minutes"], 5)
        # An answered request no longer blocks the next one.
        reply = core.request_host("Something else", 1, wait=0)
        self.assertEqual(reply["status"], "pending")
        self.create.assert_not_called()

    def test_approving_with_minutes_replaces_the_requested_time(self):
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        core.request_host("test", 240, wait=0)
        with self.assertRaisesRegex(core.DesktopError, "Minutes"):
            core.answer_host(True, 0)
        self.assertEqual(core.answer_host(True, 5)["minutes"], 5)
        self.create.side_effect = None
        self.create.return_value = {"session": "fake"}
        core.request_host("test", 240, wait=0)
        self.create.assert_called_once_with(
            "host", _host_minutes=5, _host_reason="test"
        )


class SecondClientTests(FakeDesktop):
    """Another client's request, with another client's session running or not."""

    def setUp(self):
        super().setUp()
        os.environ["WAYLAND_DISPLAY"] = "wayland-fake"
        self.running = None
        self.destroy = mock.Mock(side_effect=self.ended)
        self.create.side_effect = self.started
        for patch in (
            mock.patch.object(core, "active_host_session", lambda: self.running),
            mock.patch.object(core, "destroy", self.destroy),
            mock.patch.dict(core.HOST_KEYS, clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def ended(self, session):
        self.assertEqual(session, self.running)
        self.running = None

    def started(self, mode, _host_minutes, _host_reason=None):
        self.assertIsNone(self.running, "two host sessions at once")
        return {"session": self.runs("bbbbbbbbbbbb", core.HOST_KEYS)}

    def runs(self, session, keys):
        """A running session whose key is in `keys` (another client's, or ours)."""
        keys[session] = f"key of {session}"
        path = core.private_state() / session
        path.mkdir(exist_ok=True)
        (path / "session.json").write_text(
            json.dumps(
                {
                    "id": session,
                    "mode": "host",
                    "status": "ready",
                    "expires_at": time.time() + 600,
                    "host_key_sha256": core.digest(keys[session]),
                }
            )
        )
        self.running = session
        return session

    def other_client(self):
        return mock.patch.object(core, "CLIENT", "another client")

    def test_it_is_asked_about_and_waits_for_its_own_answer(self):
        first = self.runs("aaaaaaaaaaaa", {})
        reply = core.request_host("Open the report", 5, wait=0)
        self.assertEqual(reply["status"], "pending")
        self.assertNotIn("session", reply)
        self.assertIn("that session ends", reply["detail"])
        self.assertEqual(core.host_status()["request"]["ends_session"], first)
        self.assertEqual(self.running, first)
        self.destroy.assert_not_called()
        self.assertEqual(core.answer_host(True)["ends_session"], first)
        reply = core.request_host("Open the report", 5, wait=0)
        self.assertEqual(reply["ended_session"], first)
        self.destroy.assert_called_once_with(first)
        # Now it is this client's: asking again asks nobody.
        again = core.request_host("Something else", 5, wait=0)
        self.assertEqual(again["session"], reply["session"])
        self.assertEqual(again["approved"], "already running")
        self.assertFalse(self.request_file().exists())

    def test_a_declined_request_leaves_the_first_session(self):
        first = self.runs("aaaaaaaaaaaa", {})
        core.request_host("Open the report", 5, wait=0)
        core.answer_host(False)
        with self.assertRaisesRegex(core.DesktopError, "declined"):
            core.request_host("Open the report", 5, wait=0)
        self.assertEqual(self.running, first)
        self.create.assert_not_called()

    def test_the_client_prompt_does_not_end_another_session(self):
        first = self.runs("aaaaaaaaaaaa", {})
        reply = core.request_host("Report", 5, wait=0, client_approved=True)
        self.assertEqual(reply["status"], "pending")
        self.assertEqual(self.running, first)
        self.create.assert_not_called()

    def test_a_client_prompt_that_says_so_ends_the_other_session(self):
        approves = core.client_approves_host
        self.assertEqual(
            approves({"AGENT_DESKTOP_HOST_APPROVAL": "client-takeover"}), "takeover"
        )
        self.assertIs(approves({"AGENT_DESKTOP_HOST_APPROVAL": "client"}), True)
        self.assertIs(approves({"AGENT_DESKTOP_HOST_APPROVAL": "takeover"}), False)
        self.notify_send()
        first = self.runs("aaaaaaaaaaaa", {})
        reply = core.request_host("Report", 5, wait=0, client_approved="takeover")
        self.assertEqual(reply["ended_session"], first)
        self.assertEqual(self.running, reply["session"])
        self.popen.assert_not_called()
        self.assertFalse(self.request_file().exists())
        # Its own session is given back, not ended and started again.
        again = core.request_host("More", 5, wait=0, client_approved="takeover")
        self.assertEqual(again["session"], reply["session"])
        self.destroy.assert_called_once_with(first)

    def test_a_client_without_a_desktop_ends_nothing(self):
        first = self.runs("aaaaaaaaaaaa", {})
        os.environ.pop("WAYLAND_DISPLAY")
        with self.assertRaises(core.DesktopError):
            core.request_host("Report", 5, wait=0, client_approved="takeover")
        self.assertEqual(self.running, first)
        self.create.assert_not_called()

    def test_an_answer_covers_only_the_session_it_named(self):
        for before in (None, "aaaaaaaaaaaa"):
            with self.subTest(before=before):
                self.running = None
                if before:
                    self.runs(before, {})
                core.request_host("Open the report", 5, wait=0)
                later = self.runs("cccccccccccc", {})
                core.answer_host(True)
                with self.assertRaisesRegex(core.DesktopError, "did not cover"):
                    core.request_host("Open the report", 5, wait=0)
                self.assertEqual(self.running, later)
        self.create.assert_not_called()

    def test_the_same_reason_does_not_collect_anothers_approval(self):
        with self.other_client():
            core.request_host("Open the report", 5, wait=0)
        for answered in (False, True):
            if answered:
                core.answer_host(True)
            with self.assertRaisesRegex(core.DesktopError, "Another request"):
                core.request_host("Open the report", 5, wait=0)
        self.create.assert_not_called()
        with self.other_client():
            self.assertIn("session", core.request_host("Open the report", 5, wait=0))

    def test_a_restarted_client_is_a_new_one(self):
        keys = {}
        first = self.runs("aaaaaaaaaaaa", keys)
        with mock.patch.dict(os.environ, {"AGENT_DESKTOP_CONTROLLER": "agent-1"}):
            reply = core.request_host("Open the report", 5, wait=0)
        self.assertEqual(reply["status"], "pending")
        # A separate CLI command proves itself with the key it was given.
        with mock.patch.dict(os.environ, {core.HOST_KEY: keys[first]}):
            reply = core.request_host("Open the report", 5, wait=0)
        self.assertEqual(reply["session"], first)

    def test_approving_nothing_allows_nothing(self):
        with self.assertRaisesRegex(core.DesktopError, "No request is waiting"):
            core.answer_host(True)
        with mock.patch.object(core, "HOST_REQUEST_SECONDS", -1):
            core.request_host("Lapsed", 5, wait=0)
        with self.assertRaisesRegex(core.DesktopError, "No request is waiting"):
            core.answer_host(True)
        self.create.assert_not_called()
        self.assertIn("session", core.answer_host(True, start=True))


if __name__ == "__main__":
    unittest.main()
