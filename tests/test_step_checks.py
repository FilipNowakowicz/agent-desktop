"""Steps refuse arguments they don't take before anything runs (no desktop)."""

import unittest

from agent_desktop import core
from agent_desktop.worker import Worker


class ActionStepTests(unittest.TestCase):
    def test_unknown_step_keys_are_refused_with_the_right_ones(self):
        steps = [{"action": "scroll", "direction": "up", "amount": 30}]
        with self.assertRaisesRegex(core.DesktopError, "amount, direction.*dx, dy"):
            core.run_actions("no-such-session", steps)

    def test_known_keys_and_expect_pass_validation(self):
        # Validation passes, so the run fails later, at the missing session.
        steps = [
            {"action": "scroll", "dy": 3, "x": 1, "y": 2},
            {"action": "key", "key": "Return", "expect": {"title": "Saved"}},
        ]
        try:
            core.run_actions("no-such-session", steps)
        except core.DesktopError as error:
            self.assertNotIn("does not take", str(error))


class BrowserStepTests(unittest.TestCase):
    def test_unknown_browser_step_keys_are_refused(self):
        steps = [{"action": "click", "selector": "#a", "button": "left"}]
        with self.assertRaisesRegex(ValueError, "unknown argument button"):
            Worker.browser_steps(object(), steps)


if __name__ == "__main__":
    unittest.main()
