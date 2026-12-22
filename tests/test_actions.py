"""Action sequences run several steps but stop at the first surprise."""

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_runtime import wait_for

from agent_desktop import core
from agent_desktop.worker import owned_processes


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "foot", "dbus-daemon")),
    "desktop tools unavailable",
)
class ActionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-actions-")
        self.root = Path(self.temporary.name)
        self.previous = {
            k: os.environ.get(k) for k in ("AGENT_DESKTOP_STATE_DIR", "XDG_RUNTIME_DIR")
        }
        (self.root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(self.root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.root / "runtime")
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

    def fixture(self, name, wait=True):
        directory = self.root / name
        directory.mkdir()
        script = Path(__file__).resolve().parents[1] / "scripts/m0_terminal.py"
        core.request(
            self.session,
            "launch",
            argv=[
                "foot",
                "--config=/dev/null",
                f"--title={name}",
                sys.executable,
                str(script),
                str(directory),
            ],
        )
        if wait:
            wait_for((directory / "ready").exists)
            # Keys sent before the window has keyboard focus are dropped, while
            # later ones arrive: wait for activation, not just the process.
            wait_for(
                lambda: any(
                    w["title"] == name and "activated" in w["states"]
                    for w in core.request(self.session, "windows")["windows"]
                )
            )
            time.sleep(0.2)
        return directory

    def test_steps_run_in_order(self):
        first = self.fixture("first")
        observation = core.request(self.session, "screenshot")["observation"]
        result = core.run_actions(
            self.session,
            [
                {"action": "type", "text": "one "},
                {"action": "type", "text": "café"},
                {"action": "key", "key": "Return"},
            ],
            observation,
        )
        self.assertEqual(result, {"completed": 3, "total": 3, "stopped": None})
        wait_for((first / "typed.txt").exists)
        self.assertEqual((first / "typed.txt").read_text(), "one café")

    def test_expectations_and_run_timeout(self):
        first = self.fixture("first")
        unmet = core.run_actions(
            self.session,
            [
                {
                    "action": "type",
                    "text": "x",
                    "expect": {"title": "Nope", "timeout": 0.5},
                },
                {"action": "type", "text": "never"},
            ],
        )
        self.assertEqual(unmet["completed"], 1)
        self.assertEqual(unmet["stopped"]["step"], 0)
        self.assertTrue(unmet["stopped"]["expectation"])
        self.assertIn("no window", unmet["stopped"]["reason"])
        met = core.run_actions(
            self.session,
            [{"action": "key", "key": "Return", "expect": {"title": "first"}}],
        )
        self.assertIsNone(met["stopped"], met)
        wait_for((first / "typed.txt").exists)
        self.assertEqual((first / "typed.txt").read_text(), "x")
        late = core.run_actions(
            self.session,
            [{"action": "wait", "seconds": 1}, {"action": "type", "text": "late"}],
            timeout=0.5,
        )
        self.assertEqual(late["completed"], 1)
        self.assertIn("run timeout", late["stopped"]["reason"])
        for bad in ({"titel": "x"}, {}, "first"):
            with self.subTest(expect=bad), self.assertRaises(core.DesktopError):
                core.run_actions(
                    self.session, [{"action": "key", "key": "a", "expect": bad}]
                )

    def test_chords_scroll_position_and_tokens(self):
        first = self.fixture("first")
        core.request(self.session, "key", key="shift+a")
        with self.assertRaisesRegex(core.DesktopError, "chord syntax"):
            core.request(self.session, "key", key="ctrl+nokey")
        core.request(self.session, "scroll", dy=1, x=10, y=10)
        with self.assertRaisesRegex(core.DesktopError, "outside|desktop"):
            core.request(self.session, "scroll", dy=1, x=99999, y=10)
        core.request(self.session, "key", key="Return")
        wait_for((first / "typed.txt").exists)
        self.assertEqual((first / "typed.txt").read_text(), "A")
        # The manifest holds the session token: only the user can read it.
        mode = (core.session_path(self.session) / "session.json").stat().st_mode
        self.assertEqual(mode & 0o777, 0o600)
        # A token from another session does not validate here.
        other = core.create()["session"]
        try:
            token = core.request(other, "screenshot")["observation"]
        finally:
            core.destroy(other)
        with self.assertRaisesRegex(core.DesktopError, "StaleObservation"):
            core.request(self.session, "move", x=5, y=5, observation=token)

    def test_expected_window_with_wait_step(self):
        self.fixture("first")
        observation = core.request(self.session, "screenshot")["observation"]
        second = self.fixture("second", wait=False)
        result = core.run_actions(
            self.session,
            [
                {"action": "wait", "title": "second", "stable_ms": 300, "timeout": 15},
                {"action": "type", "text": "after wait"},
                {"action": "key", "key": "Return"},
            ],
            observation,
        )
        self.assertIsNone(result["stopped"], result)
        wait_for((second / "typed.txt").exists)
        self.assertEqual((second / "typed.txt").read_text(), "after wait")

    def test_screenshot_steps_show_the_screen_on_the_way(self):
        first = self.fixture("first")
        half = core.request(self.session, "screenshot", scale=0.5)
        steps = [
            {"action": "type", "text": "one"},
            {"action": "screenshot"},
            {"action": "type", "text": " two"},
            {"action": "screenshot", "region": [0, 0, 100, 80]},
            {"action": "key", "key": "Return"},
            {"action": "screenshot"},
        ]
        result = core.run_actions(
            self.session, steps, half["observation"], look={"scale": 0.5}
        )
        self.assertIsNone(result["stopped"], result)
        pictures = result["screenshots"]
        self.assertEqual([p["step"] for p in pictures], [1, 3, 5])
        self.assertEqual(
            [(p["width"], p["height"]) for p in pictures],
            [
                (half["width"], half["height"]),
                (100, 80),
                (half["width"], half["height"]),
            ],
        )
        images = [Path(p["path"]).read_bytes() for p in pictures]
        self.assertEqual(len(set(images)), 3)
        self.assertTrue(all(p["settled"] in ("quiet", "changing") for p in pictures))
        wait_for((first / "typed.txt").exists)
        self.assertEqual((first / "typed.txt").read_text(), "one two")
        # Only the last screen can be acted from, and only when nothing follows it.
        self.assertEqual(["observation" in p for p in pictures], [False, False, True])
        core.request(
            self.session, "move", x=5, y=5, observation=pictures[-1]["observation"]
        )
        followed = core.run_actions(
            self.session, [{"action": "screenshot"}], release_held=False
        )
        self.assertNotIn("observation", followed["screenshots"][0])

    def test_screenshots_survive_a_later_failure_and_accept_no_surprise(self):
        first = self.fixture("first")
        stale = core.request(self.session, "screenshot")["observation"]
        self.fixture("second")
        # The new window is a surprise to the typing, although a picture shows it.
        result = core.run_actions(
            self.session,
            [{"action": "screenshot"}, {"action": "type", "text": "never\n"}],
            stale,
        )
        self.assertEqual(result["completed"], 1)
        self.assertIn("StaleObservation", result["stopped"]["reason"])
        self.assertEqual([p["step"] for p in result["screenshots"]], [0])
        self.assertTrue(Path(result["screenshots"][0]["path"]).is_file())
        self.assertNotIn("observation", result["screenshots"][0])
        self.assertFalse((first / "typed.txt").exists())
        refused = core.run_actions(
            self.session, [{"action": "screenshot", "region": [0, 0, 99999, 10]}]
        )
        self.assertEqual(refused["completed"], 0)
        self.assertNotIn("uncertain", refused["stopped"])
        self.assertNotIn("screenshots", refused)

    def test_surprises_stop_before_input(self):
        first = self.fixture("first")
        stale = core.request(self.session, "screenshot")["observation"]
        second = self.fixture("second")
        result = core.run_actions(
            self.session,
            [{"action": "type", "text": "never"}, {"action": "key", "key": "Return"}],
            stale,
        )
        self.assertEqual(result["completed"], 0)
        self.assertEqual(result["stopped"]["step"], 0)
        self.assertIn("changed", result["stopped"]["reason"])
        failed = core.run_actions(
            self.session,
            [
                {"action": "wait", "title": "absent", "timeout": 0.2},
                {"action": "type", "text": "never"},
            ],
        )
        self.assertEqual(failed["stopped"], {"step": 0, "reason": "wait: no window"})
        unknown = core.run_actions(
            self.session,
            [{"action": "key", "key": "Return"}, {"action": "focus", "window": "w99"}],
        )
        self.assertEqual(unknown["completed"], 1)
        self.assertIn("Unknown window", unknown["stopped"]["reason"])
        time.sleep(0.5)
        self.assertFalse((first / "typed.txt").exists())
        self.assertEqual((second / "typed.txt").read_text(), "")
        for bad in (
            [],
            [{"action": "launch", "argv": ["foot"]}],
            [{"action": "type", "text": "x", "observation": stale}],
            [{"action": "key"}] * 51,
            "type",
        ):
            with self.subTest(bad=bad), self.assertRaises(core.DesktopError):
                core.run_actions(self.session, bad)


if __name__ == "__main__":
    unittest.main()
