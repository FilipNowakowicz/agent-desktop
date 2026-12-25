"""Waiting for windows and a settled screen instead of polling screenshots."""

import json
import os
import shutil
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_runtime import CHROMIUM, wait_for

from agent_desktop import core
from agent_desktop.worker import changed_box, owned_processes


def image(width, height, painted=()):
    pixels = bytearray(width * height * 3)
    for x, y in painted:
        pixels[(y * width + x) * 3] = 255
    return bytes(pixels)


class ChangedBoxTests(unittest.TestCase):
    def test_boxes(self):
        blank = image(40, 30)
        self.assertFalse(changed_box(blank, blank, 40, 30))
        self.assertEqual(
            changed_box(blank, image(40, 30, [(0, 0)]), 40, 30), [0, 0, 1, 1]
        )
        self.assertEqual(
            changed_box(blank, image(40, 30, [(39, 29)]), 40, 30), [39, 29, 1, 1]
        )
        self.assertEqual(
            changed_box(blank, image(40, 30, [(5, 7), (12, 3), (8, 20)]), 40, 30),
            [5, 3, 8, 18],
        )


class WaitFileTests(unittest.TestCase):
    """`~/` in a file condition is the home the session's applications have."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="desktop-wait-file-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        environment = mock.patch.dict(
            os.environ, {"AGENT_DESKTOP_STATE_DIR": str(self.root / "state")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.session = "a" * 12
        self.own = self.root / "state" / self.session / "home"
        self.own.mkdir(parents=True)

    def waited(self, home):
        (self.own.parent / "session.json").write_text(json.dumps({"home": home}))
        with mock.patch.object(core, "request", return_value={}):
            return core.wait(self.session, file="~/out.txt", contains="x", timeout=0)

    def test_a_session_with_a_profile(self):
        profile = self.root / "state/profiles/work/home"
        profile.mkdir(parents=True)
        (self.own / "out.txt").write_text("x")
        self.assertFalse(self.waited(str(profile))["satisfied"])
        (profile / "out.txt").write_text("x")
        (self.own / "out.txt").unlink()
        self.assertTrue(self.waited(str(profile))["satisfied"])

    def test_a_session_without_a_profile(self):
        self.assertFalse(self.waited(None)["satisfied"])
        (self.own / "out.txt").write_text("x")
        self.assertTrue(self.waited(None)["satisfied"])


def overlap(a, b):
    return (
        a[0] < b[0] + b[2]
        and b[0] < a[0] + a[2]
        and a[1] < b[1] + b[3]
        and b[1] < a[1] + a[3]
    )


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "foot", "dbus-daemon")),
    "desktop tools unavailable",
)
class WaitTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-wait-")
        self.root = root = Path(self.temporary.name)
        self.previous = {
            k: os.environ.get(k) for k in ("AGENT_DESKTOP_STATE_DIR", "XDG_RUNTIME_DIR")
        }
        (root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(root / "runtime")
        self.session = core.create()["session"]
        self.token = core.manifest(self.session)["token"]

    def tearDown(self):
        core.destroy(self.session)
        wait_for(lambda: not owned_processes(self.token))
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temporary.cleanup()

    def launch(self, title, script):
        core.request(
            self.session,
            "launch",
            argv=["foot", "--config=/dev/null", f"--title={title}", "sh", "-c", script],
        )

    def test_window_appears_settles_and_goes(self):
        missing = core.wait(self.session, title="Absent", timeout=0.3)
        self.assertFalse(missing["satisfied"])
        self.assertEqual(missing["reason"], "no window")
        self.launch("Quiet window", "printf ready; sleep 60")
        found = core.wait(self.session, title="Quiet", stable_ms=500, timeout=15)
        self.assertTrue(found["satisfied"], found)
        wrong = core.wait(self.session, title="Loud", timeout=0.3)
        self.assertEqual(wrong["reason"], "no window")
        self.assertEqual(
            wrong["open_windows"], [{"title": "Quiet window", "app_id": "foot"}]
        )
        self.assertEqual(found["windows"][0]["app_id"], "foot")
        self.assertGreaterEqual(found["elapsed_ms"], 500)
        self.assertTrue(core.wait(self.session, app_id="foot", timeout=1)["satisfied"])
        core.request(self.session, "key", key="F4", modifiers=["alt"])
        gone = core.wait(self.session, title="Quiet", gone=True, timeout=10)
        self.assertTrue(gone["satisfied"], gone)

    def test_missing_window_names_exited_applications(self):
        running = core.request(self.session, "launch", argv=["sleep", "60"])
        alive = core.wait(self.session, title="Absent", timeout=0.3)
        self.assertNotIn("exited_applications", alive)
        os.kill(running["pid"], signal.SIGKILL)
        dead = core.wait(self.session, title="Absent", timeout=1)
        self.assertEqual(dead["reason"], "no window")
        self.assertEqual(
            [app["pid"] for app in dead["exited_applications"]], [running["pid"]]
        )
        self.assertNotEqual(dead["exited_applications"][0]["exit_code"], 0)

    def test_plain_pause_and_sequence_hint(self):
        paused = core.wait(self.session, seconds=0.3)
        self.assertTrue(paused["satisfied"])
        self.assertGreaterEqual(paused["elapsed_ms"], 300)
        for bad in (-1, 31, "1"):
            with self.subTest(seconds=bad), self.assertRaises(core.DesktopError):
                core.wait(self.session, seconds=bad)
        result = core.run_actions(
            self.session,
            [{"action": "wait", "delay": 1}, {"action": "key", "key": "a"}],
        )
        self.assertEqual(result["completed"], 0)
        self.assertIn("seconds", result["stopped"]["reason"])

    def test_changing_screen_never_settles(self):
        self.launch("Busy window", "while :; do date +%N; sleep 0.02; done")
        self.assertTrue(core.wait(self.session, title="Busy", timeout=15)["satisfied"])
        started = time.monotonic()
        busy = core.wait(self.session, stable_ms=500, timeout=2)
        self.assertFalse(busy["satisfied"])
        self.assertEqual(busy["reason"], "screen still changing")
        self.assertLess(time.monotonic() - started, 4)
        # A settled screenshot says the screen never went still.
        shot = core.request(
            self.session, "screenshot", settle_ms=300, settle_timeout_ms=1000
        )
        self.assertEqual(shot["settled"], "changing")
        self.assertGreaterEqual(shot["settle_ms"], 1000)
        self.assertTrue(Path(shot["path"]).exists())

    def test_a_region_settles_while_the_rest_changes(self):
        self.launch("Busy window", "while :; do date +%N; sleep 0.02; done")
        self.assertTrue(core.wait(self.session, title="Busy", timeout=15)["satisfied"])
        time.sleep(0.5)
        width, height = core.request(self.session, "status")["size"]
        box = self.changing_box()
        corners = ([0, 0, 40, 40], [width - 40, height - 40, 40, 40])
        still = next(c for c in corners if not overlap(c, box))
        result = core.run_actions(
            self.session, [{"action": "screenshot", "region": still}]
        )
        shot = result["screenshots"][0]
        self.assertEqual(shot["settled"], "quiet")
        self.assertLess(shot["settle_ms"], 1500)
        self.assertIn("observation", shot)
        # The part that changes still counts.
        busy = core.request(
            self.session,
            "screenshot",
            region=box,
            settle_ms=300,
            settle_timeout_ms=1000,
        )
        self.assertEqual(busy["settled"], "changing")
        with self.assertRaisesRegex(core.DesktopError, "Region must lie within"):
            core.request(
                self.session, "screenshot", region=[0, 0, width + 1, 9], settle_ms=300
            )

    def changing_box(self):
        """Around everything that changed on screen within a second."""
        frame = core.request(self.session, "frame")["frame"]
        boxes = []
        for _ in range(10):
            time.sleep(0.1)
            latest = core.request(self.session, "frame", since=frame)
            frame = latest["frame"]
            if latest["changed"]:
                boxes.append(latest["changed"])
        left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
        right = max(b[0] + b[2] for b in boxes)
        bottom = max(b[1] + b[3] for b in boxes)
        return [left, top, right - left, bottom - top]

    def test_frames_report_changed_region(self):
        first = core.request(self.session, "frame")
        self.assertIsNone(first["changed"])
        same = core.request(self.session, "frame", since=first["frame"])
        self.assertFalse(same["changed"])
        self.assertEqual(
            core.request(self.session, "frame", since="unknown")["changed"], "unknown"
        )
        self.launch("Region window", "sleep 60")
        core.wait(self.session, title="Region", timeout=15)
        changed = core.request(self.session, "frame", since=same["frame"])["changed"]
        self.assertGreater(changed[2] * changed[3], 10000)
        still = core.request(
            self.session, "screenshot", settle_ms=200, settle_timeout_ms=3000
        )
        self.assertEqual(still["settled"], "quiet")
        self.assertLess(still["settle_ms"], 3000)
        for bad in ({"settle_ms": 0}, {"settle_ms": 500, "settle_timeout_ms": 100}):
            with self.subTest(bad=bad), self.assertRaises(core.DesktopError):
                core.request(self.session, "screenshot", **bad)
        for bad in ({"timeout": -1}, {"timeout": 121}, {"stable_ms": 1.5}):
            with self.subTest(bad=bad), self.assertRaises(core.DesktopError):
                core.wait(self.session, **bad)

    @unittest.skipUnless(CHROMIUM, "chromium unavailable")
    def test_blinking_caret_counts_as_settled(self):
        page = self.root / "caret.html"
        page.write_text(
            "<!doctype html><title>caret</title>"
            '<input autofocus style="font-size:30px">'
        )
        argv = [
            CHROMIUM,
            f"--user-data-dir={self.root / 'chromium'}",
            "--no-first-run",
            "--ozone-platform=wayland",
            "--disable-gpu",
            "--password-store=basic",
        ]
        if os.geteuid() == 0:  # CI containers; never used for real profiles
            argv.append("--no-sandbox")
        app = core.request(self.session, "launch", argv=[*argv, page.as_uri()])
        found = core.wait(self.session, title="caret", timeout=30)
        if (
            not found["satisfied"]
            and "No usable sandbox" in Path(app["logs"]).read_text()
        ):
            self.skipTest("Chromium sandbox unavailable in this environment")
        self.assertTrue(found["satisfied"], found)
        # The caret blinks about every 0.5 s; 1.5 s must span several blinks.
        settled = core.wait(self.session, stable_ms=1500, timeout=30)
        self.assertTrue(settled["satisfied"], settled)


if __name__ == "__main__":
    unittest.main()
