"""A double click is one, to real GTK applications, however it is requested."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_runtime import wait_for

from agent_desktop import cli, core
from agent_desktop.worker import owned_processes

ROWS = [f"row-{number}" for number in range(60)]


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon")),
    "desktop tools unavailable",
)
class DoubleClickTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-double-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "runtime").mkdir(mode=0o700)
        environment = mock.patch.dict(
            os.environ,
            AGENT_DESKTOP_STATE_DIR=str(self.root / "state"),
            XDG_RUNTIME_DIR=str(self.root / "runtime"),
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.session = core.create()["session"]
        self.addCleanup(self.end)

    def end(self):
        token = core.manifest(self.session)["token"]
        core.destroy(self.session)
        wait_for(lambda: not owned_processes(token))

    def launch(self, *argv):
        """Start an application; its reply, and the middle of the desktop."""
        app = core.request(self.session, "launch", argv=list(argv))
        waited = core.wait(self.session, app_id=argv[0], stable_ms=500, timeout=20)
        if not waited["satisfied"]:  # the app id may be org.xfce.mousepad
            self.assertTrue(core.request(self.session, "windows")["windows"], waited)
        screen = core.request(self.session, "screenshot")
        return app, screen["width"] // 2, screen["height"] // 2

    def exit_code(self, app):
        for entry in core.request(self.session, "status")["applications"]:
            if entry["pid"] == app["pid"]:
                return entry["exit_code"]
        return None

    def by_request(self, x, y):
        core.request(self.session, "click", x=x, y=y, count=2)

    def by_step(self, x, y):
        step = {"action": "click", "x": x, "y": y, "count": 2}
        # The window may close on the second press: only delivery matters here.
        result = core.run_actions(self.session, [step])
        self.assertEqual(result["completed"], 1, result)

    def by_command(self, x, y):
        argv = ["agent-desktop", "click", self.session, str(x), str(y), "--count", "2"]
        output = io.StringIO()
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
            self.assertIn(cli.main(), (0, None), output.getvalue())
        self.assertTrue(json.loads(output.getvalue())["delivered"])

    @unittest.skipUnless(shutil.which("zenity"), "zenity unavailable")
    def test_a_list_row_is_activated(self):
        for double_click in (self.by_request, self.by_step, self.by_command):
            with self.subTest(form=double_click.__name__):
                app, x, y = self.launch(
                    *("zenity", "--list", "--title=Rows", "--column=Name"),
                    *("--width=500", "--height=500", *ROWS),
                )
                # One click only selects the row: the dialog stays open.
                core.request(self.session, "click", x=x, y=y)
                time.sleep(1)
                self.assertIsNone(self.exit_code(app))
                double_click(x, y)
                wait_for(lambda app=app: self.exit_code(app) is not None)
                self.assertEqual(self.exit_code(app), 0)
                chosen = Path(app["logs"]).read_text().strip().splitlines()[-1]
                self.assertIn(chosen, ROWS)

    @unittest.skipUnless(shutil.which("mousepad"), "mousepad unavailable")
    def test_a_word_is_selected_also_right_after_a_click(self):
        path = self.root / "words.txt"
        # One long word fills the middle, so that the click hits it in any font.
        line = f"start {'m' * 300} end"
        path.write_text("\n".join([line] * 60) + "\n")
        _, x, y = self.launch("mousepad", "--disable-server", str(path))
        # Without a pause, GTK would count a third press and select the line.
        core.request(self.session, "click", x=x, y=y)
        core.request(self.session, "click", x=x, y=y, count=2)
        core.request(self.session, "type", text="changed")
        core.request(self.session, "key", key="ctrl+s")
        wait_for(lambda: "changed" in path.read_text())
        edited = [found for found in path.read_text().splitlines() if found != line]
        self.assertEqual(edited, ["start changed end"])

    def test_other_counts_are_refused_before_input(self):
        for count in (0, 3, -1, True, "2", 2.0, None):
            with (
                self.subTest(count=count),
                self.assertRaisesRegex(core.DesktopError, "count must be 1"),
            ):
                core.request(self.session, "click", x=5, y=5, count=count)


if __name__ == "__main__":
    unittest.main()
