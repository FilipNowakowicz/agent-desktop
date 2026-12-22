"""The errors a newcomer meets first say what to do next."""

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agent_desktop import browser, core, worker

# As installed by Ubuntu 24.04's firefox package, shortened.
SNAP_SCRIPT = """#!/bin/sh
if ! [ -x /snap/bin/firefox ]; then
    echo "Command '$0' requires the firefox snap to be installed." >&2
    exit 1
fi
exec /snap/bin/firefox "$@"
"""


class FirstRunMessageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()

    def script(self, text):
        path = self.bin / "firefox"
        path.write_text(text)
        path.chmod(stat.S_IRWXU)
        return path

    def start_browser(self):
        session = SimpleNamespace(
            browser=None,
            attach_browser=lambda: False,
            info={"mode": "headless"},
            root=self.root,
            env={"PATH": f"{self.root / 'shims'}:{self.bin}:/usr/bin:/bin"},
            apps={},
        )

        def handle(launch):
            log = self.root / "app.log"
            with log.open("wb") as stream:
                process = subprocess.Popen(
                    [str(self.bin / "firefox"), *launch["argv"][1:]],
                    stdout=stream,
                    stderr=stream,
                )
            process.wait(10)
            session.apps["a"] = process
            return {"application": "a", "logs": str(log)}

        session.handle = handle
        worker.Worker.start_browser(session, None)

    def test_missing_runtime_names_doctor_and_the_guide(self):
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            os.environ.pop("AGENT_DESKTOP_LABWC", None)
            with self.assertRaises(core.DesktopError) as raised:
                core.create()
        message = str(raised.exception)
        self.assertIn("Missing executable: labwc", message)
        self.assertIn("doctor", message)
        self.assertIn("runtime/INSTALL.md", message)

    def test_wrong_session_says_how_to_find_one(self):
        state = {"AGENT_DESKTOP_STATE_DIR": str(self.root)}
        with mock.patch.dict(os.environ, state):
            for session in ("nope", "aaaaaaaaaaaa", None):
                with self.assertRaises(core.DesktopError) as raised:
                    core.session_path(session)
                self.assertIn("desktop_status", str(raised.exception))
                self.assertIn(str(session), str(raised.exception))

    def test_snap_launcher_is_recognised(self):
        self.assertTrue(browser.snap_launcher(self.script(SNAP_SCRIPT)))
        self.assertTrue(browser.snap_launcher("/snap/bin/firefox"))
        wrapper = self.script("#!/bin/sh\nexec /usr/lib/firefox/firefox\n")
        self.assertFalse(browser.snap_launcher(wrapper))
        self.assertFalse(browser.snap_launcher(self.root / "missing"))

    def test_missing_firefox_says_how_to_install_it(self):
        with mock.patch.object(worker.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "not installed.*#firefox"):
                self.start_browser()

    def test_snap_firefox_is_named_as_the_cause(self):
        self.script("#!/bin/sh\n# /snap/bin/firefox\nexit 1\n")
        with self.assertRaisesRegex(ValueError, r"status 1\).*snap.*#firefox"):
            self.start_browser()

    def test_other_early_exits_point_to_the_log(self):
        self.script("#!/bin/sh\nexit 3\n")
        with self.assertRaisesRegex(ValueError, r"status 3\).*app\.log"):
            self.start_browser()


if __name__ == "__main__":
    unittest.main()
