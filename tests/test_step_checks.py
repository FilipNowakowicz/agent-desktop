"""Steps refuse arguments they don't take before anything runs (no desktop)."""

import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import core, mcp_server, operations
from agent_desktop.worker import Worker


class ActionStepTests(unittest.TestCase):
    def test_unknown_step_keys_are_refused_with_the_right_ones(self):
        steps = [{"action": "scroll", "direction": "up", "amount": 30}]
        with self.assertRaisesRegex(core.DesktopError, "amount, direction.*dx, dy"):
            core.run_actions("no-such-session", steps)

    def test_an_impossible_wait_is_refused_before_the_steps_ahead_of_it(self):
        click = {"action": "click", "x": 1, "y": 2}
        for wait, reason in (
            ({"action": "wait", "seconds": 35}, "seconds must be between 0 and 30"),
            ({"action": "wait", "title": "A", "timeout": 500}, "Timeout must be"),
            ({"action": "wait", "windows": "A"}, "does not take windows"),
            ({**click, "expect": {"element": "A", "state": "on"}}, "state must be"),
            ({**click, "expect": {"file": "report.odt"}}, "file starts with"),
        ):
            with (
                self.subTest(reason=reason),
                mock.patch.object(core, "request") as request,
                self.assertRaisesRegex(
                    core.DesktopError, f"Step 1: .*{reason}.*Nothing was run"
                ),
            ):
                core.run_actions("no-such-session", [click, wait])
            request.assert_not_called()

    def test_known_keys_and_expect_pass_validation(self):
        # Validation passes, so the run fails later, at the missing session.
        steps = [
            {"action": "scroll", "dy": 3, "x": 1, "y": 2},
            {"action": "key", "key": "Return", "expect": {"title": "Saved"}},
            {"action": "wait", "seconds": 1, "title": "Saved", "stable_ms": 300},
            {"action": "wait", "file": "~/a.conf", "key": "a/b", "value": "1"},
        ]
        try:
            core.run_actions("no-such-session", steps)
        except core.DesktopError as error:
            self.assertNotIn("does not take", str(error))


class ScreenshotStepTests(unittest.TestCase):
    def test_a_run_takes_at_most_four(self):
        steps = [{"action": "screenshot"}] * 5
        with self.assertRaisesRegex(core.DesktopError, "at most 4 screenshot steps"):
            core.run_actions("no-such-session", steps)

    def test_a_durable_operation_has_none(self):
        with self.assertRaisesRegex(core.DesktopError, "Invalid action in step 0"):
            operations.validate_actions([{"action": "screenshot"}], "actions")

    def reply(self, sizes, limit):
        """The entries and image bytes of a reply with pictures of these sizes."""
        with tempfile.TemporaryDirectory() as directory:
            entries = []
            for number, size in enumerate(sizes):
                path = Path(directory) / f"{number}.png"
                if size is not None:
                    path.write_bytes(bytes([number]) * size)
                entries.append({"step": number, "path": str(path)})
            with mock.patch.object(mcp_server, "STEP_IMAGE_BYTES", limit):
                images = mcp_server.step_images({"screenshots": entries})
        return entries, [base64.b64decode(image.data) for image in images]

    def test_images_come_in_step_order(self):
        entries, images = self.reply([3, 4, 5], 100)
        self.assertEqual(images, [b"\0" * 3, b"\1" * 4, b"\2" * 5])
        self.assertEqual([e["image"] for e in entries], [1, 2, 3])

    def test_the_reply_size_is_bounded_and_keeps_the_newest(self):
        entries, images = self.reply([3, 60, 50], 100)
        self.assertEqual(images, [b"\2" * 50])
        self.assertEqual([e.get("image") for e in entries], [None, None, 1])
        self.assertIn("open path", entries[0]["image_omitted"])
        # The newest is sent even if it alone is over the limit.
        self.assertEqual(self.reply([200], 100)[1], [b"\0" * 200])

    def test_a_missing_file_does_not_lose_the_others(self):
        entries, images = self.reply([3, None], 100)
        self.assertEqual(images, [b"\0" * 3])
        self.assertIn("unreadable", entries[1]["image_omitted"])


class BrowserStepTests(unittest.TestCase):
    def test_unknown_browser_step_keys_are_refused(self):
        steps = [{"action": "click", "selector": "#a", "button": "left"}]
        with self.assertRaisesRegex(ValueError, "unknown argument button"):
            Worker.browser_steps(object(), steps)


if __name__ == "__main__":
    unittest.main()
