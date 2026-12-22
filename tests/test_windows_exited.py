"""`windows` names launched applications that have ended."""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_runtime import wait_for

from agent_desktop import cli, core
from agent_desktop.worker import Worker, owned_processes


class ExitedApplicationsTests(unittest.TestCase):
    """Which ended applications are listed (no desktop)."""

    def worker(self, *apps):
        """A worker with (exit code, seconds since its end or None) per application."""
        worker = Worker.__new__(Worker)
        worker.apps, worker.exits, worker.quit_apps = {}, {}, set()
        for number, (code, ago) in enumerate(apps):
            process = mock.Mock(spec=subprocess.Popen)
            process.pid, process.returncode = 100 + number, code
            process.args = ["/usr/bin/tool", "--token=secret"]
            process.poll.return_value = code
            worker.apps[str(number)] = process
            if ago is not None:
                worker.exits[str(number)] = time.monotonic() - ago
        return worker

    def pids(self, worker):
        return [entry["pid"] for entry in worker.exited_applications()]

    def test_failures_stay_and_normal_ends_only_while_recent(self):
        worker = self.worker((None, None), (0, 5), (0, 3600), (1, 3600), (-9, 20))
        self.assertEqual(self.pids(worker), [101, 104, 103])
        self.assertEqual(
            worker.exited_applications()[0],
            {"pid": 101, "command": "tool", "exit_code": 0, "seconds_ago": 5},
        )

    def test_an_end_is_dated_when_first_noticed(self):
        worker = self.worker((0, None))
        self.assertEqual(worker.exited_applications()[0]["seconds_ago"], 0)
        noticed = dict(worker.exits)
        worker.note_exits()
        self.assertEqual(worker.exits, noticed)

    def test_the_newest_ten_are_listed(self):
        worker = self.worker(*((1, 100 - number) for number in range(15)))
        self.assertEqual(self.pids(worker), list(range(114, 104, -1)))

    def test_what_the_worker_quit_itself_is_left_out(self):
        worker = self.worker((-15, 1), (1, 1))
        worker.stop_firefox(worker.apps["0"], mock.Mock())
        self.assertEqual(self.pids(worker), [101])


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "foot", "dbus-daemon")),
    "desktop tools unavailable",
)
class WindowsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-exited-")
        root = Path(self.temporary.name)
        (root / "runtime").mkdir(mode=0o700)
        environment = {
            "AGENT_DESKTOP_STATE_DIR": str(root / "state"),
            "XDG_RUNTIME_DIR": str(root / "runtime"),
        }
        patch = mock.patch.dict(os.environ, environment)
        patch.start()
        self.addCleanup(patch.stop)
        self.session = core.create()["session"]
        self.token = core.manifest(self.session)["token"]

    def tearDown(self):
        core.destroy(self.session)
        wait_for(lambda: not owned_processes(self.token))
        self.temporary.cleanup()

    def windows(self):
        return core.request(self.session, "windows")

    def test_a_killed_application_is_named(self):
        app = core.request(
            self.session, "launch", argv=["foot", "--config=/dev/null", "sleep", "60"]
        )
        wait_for(lambda: self.windows()["windows"])
        self.assertNotIn("exited_applications", self.windows())
        os.kill(app["pid"], signal.SIGKILL)
        wait_for(lambda: not self.windows()["windows"])
        entry = wait_for(lambda: self.windows().get("exited_applications"))[0]
        self.assertLess(entry.pop("seconds_ago"), 30)
        expected = {"pid": app["pid"], "command": "foot", "exit_code": -9}
        self.assertEqual(entry, expected)
        # The command line prints the same reply.
        output = io.StringIO()
        argv = ["agent-desktop", "windows", self.session]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
            self.assertIn(cli.main(), (0, None), output.getvalue())
        listed = json.loads(output.getvalue())["exited_applications"]
        self.assertEqual([e["pid"] for e in listed], [app["pid"]])


if __name__ == "__main__":
    unittest.main()
