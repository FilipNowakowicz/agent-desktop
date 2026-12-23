"""The errors a newcomer meets first say what to do next."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agent_desktop import browser, core, doctor, worker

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

    @unittest.skipUnless(
        shutil.which("grim") and shutil.which("dbus-daemon"), "tools unavailable"
    )
    def test_labwc_that_needs_xwayland_says_so(self):
        # What labwc 0.9.6 prints on Fedora 44 without Xwayland, before it exits.
        labwc = self.bin / "labwc"
        labwc.write_text(
            "#!/bin/sh\n"
            """echo '[ERROR] [xwayland/server.c:472] Cannot find Xwayland binary "/usr/bin/Xwayland"' >&2\n"""
            "echo '[ERROR] [../src/xwayland.c:1216] cannot create xwayland server' >&2\n"
            "exit 1\n"
        )
        labwc.chmod(stat.S_IRWXU)
        runtime = self.root / "runtime"
        runtime.mkdir(mode=0o700)
        environment = {
            "AGENT_DESKTOP_STATE_DIR": str(self.root / "state"),
            "XDG_RUNTIME_DIR": str(runtime),
        }
        with mock.patch.dict(os.environ, environment):
            with self.assertRaises(core.DesktopError) as raised:
                core.create(tools={"labwc": str(labwc)})
        self.assertIn("xorg-x11-server-Xwayland", str(raised.exception))

    def test_other_startup_failures_do_not_blame_xwayland(self):
        for log in (
            "cannot create xwayland server",
            'Cannot find Xwayland binary "/usr/bin/Xwayland"',
            "Failed to create renderer",
        ):
            self.assertEqual(core.xwayland_hint(log), "")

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

    def test_only_a_start_that_never_ran_is_reported_as_such(self):
        never = "#!/bin/sh\n# /snap/bin/firefox\nexit 1\n", "#!/bin/sh\nexit 127\n"
        # A crash may come after Firefox opened the page.
        maybe = "#!/bin/sh\nexit 1\n", "#!/bin/sh\nkill -SEGV $$\n"
        for script in never + maybe:
            self.script(script)
            with self.assertRaises(ValueError) as raised:
                self.start_browser()
            self.assertEqual(
                isinstance(raised.exception, worker.BrowserNotStarted),
                script in never,
                script,
            )

    def test_start_that_never_ran_is_an_error_not_uncertain(self):
        def request(error):
            def start_browser(url, controller):
                raise error

            session = SimpleNamespace(
                info={"mode": "headless"}, browser=None, start_browser=start_browser
            )
            return worker.Worker.browser_request(session, {"action": "start"})

        with self.assertRaises(worker.BrowserNotStarted):
            request(worker.BrowserNotStarted("not installed"))
        self.assertTrue(request(ValueError("lost"))["uncertain"])

    def test_doctor_warns_without_a_usable_firefox(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            self.assertEqual(doctor.firefox()["status"], "warn")
            self.script(SNAP_SCRIPT)
            snap = doctor.firefox()
            self.script("#!/bin/sh\nexec /usr/lib/firefox/firefox\n")
            self.assertEqual(doctor.firefox()["status"], "ok")
        self.assertEqual(snap["status"], "warn")
        self.assertIn("snap", snap["detail"])


if __name__ == "__main__":
    unittest.main()
